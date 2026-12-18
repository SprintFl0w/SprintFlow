"""Server-side recording via LiveKit Egress (2026-12, Education Edition).

DECIDED (planning session, docs/education-edition-plan.md): recording is
EGRESS-ONLY. The official ``livekit/egress`` worker records the room
SERVER-SIDE (teacher's microphone + screen-share tracks — students are
never recorded) and uploads the file to the SAME S3 bucket the attachment
store uses (``ATTACHMENT_S3_BUCKET``), under ``EGRESS_STORAGE_PREFIX``.
On the ``egress_ended`` webhook the backend pulls the bytes back through
its own storage backend and files them as a topic-bound attachment via
``store_recording_attachment`` — so access control rides
``attachment_readable`` exactly like every other upload, and the existing
``voice_transcribe_recording`` SAQ job transcribes it unchanged. S3 is
NEVER exposed to students.

DEPLOY CONTRACT (documented in .env.production + docs/education-edition-plan.md):

- an egress worker runs beside the SFU (LIVEKIT_URL + REDIS_URL + storage
  sink = the attachment bucket, prefix ``EGRESS_STORAGE_PREFIX``)
- ``LIVEKIT_EGRESS_READY=true`` on the backend env gates the feature
- the attachment storage backend must be ``s3`` (or ``memory`` in tests)
  for ingestion to find the file — the local-disk backend cannot share a
  bucket with the egress container.

Hosts = stream owner + superusers ONLY (DECIDED — no co-teacher
resolution). DM calls are NEVER recordable via egress (two-party consent
problem; the dock's client-side recording was the opt-in path there).
"""

from __future__ import annotations

import asyncio
import os
import time
from typing import Any

import httpx
import structlog
from litestar.exceptions import HTTPException, NotFoundException, PermissionDeniedException
from sqlalchemy import select

from app.db import models as m
from app.domain.calls.services._rooms import CallRoomsMixin, parse_room, room_for_stream, room_for_topic
from app.domain.dms.services import DM_TOPIC_TYPE

logger = structlog.get_logger()


class CallEgressMixin(CallRoomsMixin):
    """Start/stop room recordings through LiveKit Egress + ingest the file."""

    # ── availability ──────────────────────────────────────────────────────

    @property
    def egress_enabled(self) -> bool:
        """Egress recording is available: LiveKit configured AND the
        deployment declares an egress worker (``LIVEKIT_EGRESS_READY``)."""
        return self.settings.livekit_enabled and bool(self.settings.LIVEKIT_EGRESS_READY)

    def _ensure_egress(self) -> None:
        if not self.settings.livekit_enabled:
            raise HTTPException(status_code=400, detail="Voice calls are not configured on this server.")
        if not self.settings.LIVEKIT_EGRESS_READY:
            raise HTTPException(status_code=400, detail="Server-side recording is not configured (no egress worker).")

    # ── LiveKit Egress API (twirp — same transport as _rooms) ─────────────

    async def _egress_twirp(self, method: str, body: dict[str, Any]) -> dict[str, Any]:
        from httpx import AsyncClient

        async with AsyncClient(timeout=10.0) as client:
            res = await client.post(
                f"{self.api_url}/twirp/livekit.Egress/{method}",
                json=body,
                headers={"Authorization": f"Bearer {self._admin_token()}"},
            )
            res.raise_for_status()
            return dict(res.json())

    async def start_room_recording(self, room: str, *, filepath: str | None = None) -> str:
        """Start a track-composite egress (mic + screen share → mp4) on
        ``room``. Returns the egress id. Idempotent-ish: a second start on
        an already-recorded room raises 409 via the caller guard.

        Track SELECTION: this egress build (v1.14) wants explicit
        ``audio_track_id``/``video_track_id`` — sources are resolved from
        the room's participants via ListParticipants, polling briefly so
        the AUTOSTART path (fired inside the join request, before the
        client's media arrives) still finds the teacher's tracks. Screen
        share is optional — without one the recording is audio-only.

        A twirp 404 ("requested room does not exist") means nobody joined
        the call — a clean 400 with guidance, never a 500."""
        prefix = self.settings.EGRESS_STORAGE_PREFIX or "egress"
        name = filepath or f"{prefix}/{room}/{int(time.time())}.mp4"

        audio_id: str | None = None
        video_id: str | None = None
        saw_participant = False
        deadline = time.monotonic() + 8.0
        while time.monotonic() < deadline:
            for p in await self._list_room_participants(room):
                saw_participant = True
                for t in p.get("tracks", []) or []:
                    sid = str(t.get("sid") or "")
                    if not sid:
                        continue
                    source = str(t.get("source") or "").upper()
                    mime = str(t.get("mime_type") or "").lower()
                    if audio_id is None and (source == "MICROPHONE" or mime.startswith("audio/")):
                        audio_id = sid
                    if video_id is None and (source == "SCREEN_SHARE" or mime.startswith("video/")):
                        video_id = sid
                if audio_id and video_id:
                    break
            if audio_id and video_id:
                break
            await asyncio.sleep(1.0)
        if not saw_participant:
            raise HTTPException(
                status_code=400,
                detail="No one has joined the call yet — start the call first, then record.",
            )
        if not audio_id and not video_id:
            raise HTTPException(
                status_code=400,
                detail="No media tracks in the call yet — open mic or share the screen, then record.",
            )

        body: dict[str, Any] = {
            "room_name": room,
            "file_outputs": [{"file_type": "MP4", "filepath": name}],
        }
        if audio_id:
            body["audio_track_id"] = audio_id
        if video_id:
            body["video_track_id"] = video_id
        try:
            data = await self._egress_twirp("StartTrackCompositeEgress", body)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                body_detail = str((exc.response.json() or {}).get("msg") or (exc.response.json() or {}).get("error") or "")
                if "room does not exist" in body_detail:
                    raise HTTPException(
                        status_code=400,
                        detail="No one has joined the call yet — start the call first, then record.",
                    ) from exc
            raise
        return str(data.get("egress_id") or "")

    async def stop_room_recording(self, room: str) -> int:
        """Stop every active egress on ``room``. Returns how many stopped."""
        stopped = 0
        for item in await self._list_egress(room):
            if str(item.get("status", "")) not in ("EGRESS_ACTIVE", "EGRESS_ENDING"):
                continue
            egress_id = str(item.get("egress_id") or "")
            if not egress_id:
                continue
            await self._egress_twirp("StopEgress", {"egress_id": egress_id})
            stopped += 1
        return stopped

    async def _list_egress(self, room: str = "") -> list[dict[str, Any]]:
        """Active/complete egress items, optionally scoped to one room.

        404s and transport errors fail EMPTY — a missing egress worker must
        degrade to "no recordings", never break the caller."""
        try:
            body: dict[str, Any] = {}
            if room:
                body["room_name"] = room
            data = await self._egress_twirp("ListEgress", body)
            items = data.get("items") or []
            return [dict(item) for item in items]
        except Exception as exc:  # noqa: BLE001 — best-effort, fail empty
            await logger.awarning("calls.egress_list_failed", room=room, error=str(exc)[:200])
            return []

    # ── host gate (DECIDED: owner + superusers only) ─────────────────────

    async def _resolve_recording_target(self, scope: str, resource_id: str, user: m.User) -> str:
        """Authorize the caller as a recording HOST and return the room name.

        Hosts = stream owner + superusers. Non-hosts get 403 — recording is
        a lecturer-only control, and unlike call-join there is nothing to
        wait for, so no waiting-room softness here. DMs are NEVER
        recordable (two-party consent)."""
        if scope == "topic":
            topic = await self._authorize_topic(resource_id, user)
            if getattr(topic, "topic_type", None) == DM_TOPIC_TYPE:
                raise PermissionDeniedException(detail="Direct messages cannot be recorded.")
            stream_id = str(topic.stream_id)
        elif scope == "stream":
            stream = await self._authorize_stream(resource_id, user)
            stream_id = str(stream.id)
        else:
            raise NotFoundException(detail="Unknown call scope.")

        if not user.is_superuser:
            row = (await self.session.execute(select(m.Stream.owner_id).where(m.Stream.id == stream_id))).first()
            owner = str(row[0]) if row and row[0] else None
            if owner != str(user.id):
                raise PermissionDeniedException(detail="Only the stream owner (or an admin) can record this call.")

        return room_for_stream(stream_id) if scope == "stream" else room_for_topic(resource_id)

    # ── public service surface (controller routes) ────────────────────────

    async def start_recording(self, scope: str, resource_id: str, user: m.User) -> dict[str, Any]:
        """HOST-ONLY: start recording the call on this resource."""
        self._ensure_egress()
        room = await self._resolve_recording_target(scope, resource_id, user)
        if any(str(item.get("status", "")) == "EGRESS_ACTIVE" for item in await self._list_egress(room)):
            raise HTTPException(status_code=409, detail="This call is already being recorded.")
        egress_id = await self.start_room_recording(room)
        await self._relay_recording_event(scope, resource_id, room, True)
        await logger.ainfo("calls.egress_started", room=room, scope=scope, by=str(user.id))
        return {"room": room, "recording": True, "egress_id": egress_id}

    async def stop_recording(self, scope: str, resource_id: str, user: m.User) -> dict[str, Any]:
        """HOST-ONLY: stop the active recording on this resource."""
        self._ensure_egress()
        room = await self._resolve_recording_target(scope, resource_id, user)
        stopped = await self.stop_room_recording(room)
        if stopped:
            await self._relay_recording_event(scope, resource_id, room, False)
        await logger.ainfo("calls.egress_stopped", room=room, scope=scope, by=str(user.id), stopped=stopped)
        return {"room": room, "recording": False, "stopped": stopped}

    async def recording_rooms(self) -> set[str]:
        """Room names with an ACTIVE egress right now (one ListEgress call)."""
        if not self.settings.LIVEKIT_EGRESS_READY:
            return set()
        return {
            str(item.get("room_name") or "")
            for item in await self._list_egress()
            if str(item.get("status", "")) == "EGRESS_ACTIVE"
        }

    async def maybe_autostart_recording(self, topic_id: str, stream_id: str) -> None:
        """Classroom orgs with ``recording_autostart`` record the lesson's
        call from the FIRST join — server-side, so any device (iPad included)
        is safe. Best-effort and silent: a missing egress worker, a policy
        rejection or an API hiccup must NEVER fail the join."""
        try:
            from app.domain.classroom.policy import classroom_enabled_for_stream, get_classroom_settings

            if not self.settings.LIVEKIT_EGRESS_READY:
                return
            if not await classroom_enabled_for_stream(self.session, stream_id):
                return
            policy = await get_classroom_settings(self.session)
            if not policy.for_stream(stream_id).recording_autostart:
                return
            room = room_for_topic(topic_id)
            if any(str(i.get("status", "")) == "EGRESS_ACTIVE" for i in await self._list_egress(room)):
                return
            await self.start_room_recording(room)
            await self._relay_recording_event("topic", topic_id, room, True)
            await logger.ainfo("calls.egress_autostarted", room=room, topic=topic_id)
        except Exception as exc:  # noqa: BLE001 — recording is never join-critical
            await logger.awarning("calls.egress_autostart_failed", topic=topic_id, error=str(exc)[:200])

    async def _relay_recording_event(self, scope: str, resource_id: str, room: str, recording: bool) -> None:
        """`call.recording` rides the same audience as `call.ended` — everyone
        who can see the call learns it is (no longer) being recorded."""
        if self.channels is None:
            return
        event = {"type": "call.recording", "room": room, "recording": recording}
        try:
            channels = await self._ended_relay_channels(scope, resource_id)
        except Exception as exc:  # noqa: BLE001 — indicator-only
            await logger.awarning("calls.egress_relay_channels_failed", error=str(exc)[:200])
            return
        for channel in channels:
            await self.channels.wait_published(event, channel)

    # ── ingestion: egress_ended → attachment → transcription job ─────────

    async def handle_egress_ended(self, room_name: str, egress: dict[str, Any]) -> None:
        """Pull the finished recording through the attachment pipeline.

        Contract: the egress container uploads into the attachment store's
        bucket under ``EGRESS_STORAGE_PREFIX``; the file result's path is
        that key (an ``s3://<bucket>/`` prefix is tolerated). Only the
        FIRST mp4 is ingested; the manifest json is ignored. After the
        bytes are re-stored as a topic attachment, the raw egress object is
        deleted and the EXISTING ``voice_transcribe_recording`` job runs —
        transcript, summary and replay appear through the current chain.
        """
        if not room_name:
            return
        parsed = parse_room(room_name)
        if parsed is None:
            await logger.adebug("calls.egress_unknown_room", room=room_name)
            return
        scope, resource_id = parsed

        # The webhook payload casing depends on the sender: the SFU's jsonpb
        # emits camelCase (fileResults), twirp RPC responses snake_case
        # (file_results). Accept both. File result items carry `filename`
        # (egress >= 1.x), older builds `path`/`location`.
        files = [f for f in (egress.get("file_results") or egress.get("fileResults") or []) if isinstance(f, dict)]
        chosen = None
        for item in files:
            path = str(item.get("filename") or item.get("path") or item.get("location") or "")
            if path.endswith(".mp4"):
                chosen = item
                break
        if chosen is None:
            await logger.awarning("calls.egress_no_file", room=room_name, keys=str(list(egress.keys()))[:200])
            return
        # status EGRESS_COMPLETE is expected; EGRESS_FAILED / _PARTIAL are
        # ingested too — a partial recording still beats none (logged).
        status = str(egress.get("status") or "")

        key = self._egress_storage_key(str(chosen.get("filename") or chosen.get("path") or chosen.get("location") or ""))
        if not key:
            await logger.awarning("calls.egress_unreadable_path", room=room_name)
            return

        from app.lib import storage

        try:
            data, filename = await storage.read_file_async(key)
        except Exception as exc:  # noqa: BLE001 — ingestion needs the shared bucket
            await logger.awarning(
                "calls.egress_fetch_failed",
                room=room_name,
                backend=storage.storage_backend(),
                error=str(exc)[:200],
            )
            return

        duration_ns = _to_int(chosen.get("duration"))
        duration_s = duration_ns // 1_000_000_000 if duration_ns > 1_000_000 else duration_ns

        from app.domain.voice.service import resolve_meeting_topic, store_recording_attachment

        topic = await resolve_meeting_topic(self.session, topic_id=None, room=room_name)
        if topic is None:
            await logger.awarning("calls.egress_no_meeting", room=room_name)
            return
        uploader_id = await self._ingest_uploader(topic)
        mime = "video/mp4" if filename.lower().endswith(".mp4") else "video/webm"
        att = await store_recording_attachment(
            self.session,
            uploader_id=uploader_id,
            topic=topic,
            filename=filename,
            mime_type=mime,
            data=data,
            duration_s=int(duration_s or 0),
        )
        # DECIDED 2026-12-17 (user): recording does NOT flip transcription
        # consent. The meeting place's flag stays exactly as its owner set
        # it — the transcript job only runs when it was ALREADY on, and we
        # never enqueue against a disabled gate (the ingestion endpoint
        # would silently drop the segments anyway).
        if getattr(topic, "transcription_enabled", False):
            from saq.queue import Queue

            from app.lib.settings import get_settings

            queue = Queue.from_url(get_settings().saq.REDIS_URL)
            await queue.connect()
            await queue.enqueue(
                "voice_transcribe_recording",
                attachment_id=str(att.id),
                topic_id=str(topic.id),
                room=room_name,
                language=str(getattr(topic, "transcription_language", "") or ""),
                timeout=7200,
            )
        else:
            await logger.ainfo(
                "calls.egress_transcript_skipped",
                room=room_name,
                reason="transcription not enabled on the meeting place",
            )
        # the bytes now live under the attachment's own key — drop the raw
        # egress object so recordings aren't stored twice
        await storage.delete_file_async(key)

        await logger.ainfo(
            "calls.egress_ingested",
            room=room_name,
            attachment=str(att.id),
            status=status,
            duration_s=duration_s,
        )

    @staticmethod
    def _egress_storage_key(path: str) -> str:
        """Normalize an egress file result path to a key INSIDE the
        attachment store's bucket. ``s3://<bucket>/<key>`` is stripped when
        the bucket matches (cross-bucket paths are refused — we never
        reach into someone else's store)."""
        path = (path or "").strip()
        if not path:
            return ""
        if path.startswith("s3://"):
            rest = path.removeprefix("s3://")
            bucket, _, key = rest.partition("/")
            expected = os.environ.get("ATTACHMENT_S3_BUCKET", "")
            if bucket and key and bucket != expected:
                return ""
            return key
        return path.lstrip("/")

    async def _ingest_uploader(self, topic: m.Topic) -> Any:
        """The attachment's uploader = the stream owner (the lecturer —
        they own the recording and its delete rights). Falls back to the
        topic's reporter, then skips (None) — an orphan recording nobody
        owns is worse than none."""
        if getattr(topic, "stream_id", None):
            row = (await self.session.execute(select(m.Stream.owner_id).where(m.Stream.id == topic.stream_id))).first()
            if row and row[0]:
                return row[0]
        return getattr(topic, "reporter_id", None)


def _to_int(value: Any) -> int:
    """Twirp encodes int64 as JSON strings — parse defensively (0 on junk)."""
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


__all__ = ["CallEgressMixin"]
