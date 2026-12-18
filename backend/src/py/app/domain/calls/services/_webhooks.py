"""LiveKit webhook verification + relay onto the websocket channels.

LiveKit signs the webhook with the API secret (Bearer JWT — sometimes
without the scheme). Room events are mapped back to `topic:{id}` /
`stream:{id}` channels via the room-name scope.
"""

from __future__ import annotations

import uuid
from typing import Any, cast

import jwt as pyjwt
import structlog
from litestar.exceptions import PermissionDeniedException
from sqlalchemy import select

from app.db import models as m
from app.domain.calls.services._egress import CallEgressMixin
from app.domain.calls.services._rooms import CallRoomsMixin, parse_room
from app.domain.dms.services import DM_TOPIC_TYPE

logger = structlog.get_logger()


class CallWebhooksMixin(CallEgressMixin):
    """Webhook relay plus the `call.ended` fan-out audience resolution."""

    async def _ended_relay_channels(self, scope: str, resource_id: str) -> list[str]:
        """Channels a `call.ended` event must reach so NO indicator lingers.

        The resource channels (topic + owning stream / the lobby stream)
        cover people currently viewing the call — but users who only know
        the call from the REST hydration (boot list / bell) have no socket
        on those channels, so ends fan out to personal channels too.

        Audience (SECURITY 2026-09-29): `/api/calls/active` now filters by
        stream access, so the wide "every active user" blast is only correct
        for PUBLIC streams (no assigned teams, not private — anyone may open
        them and see their calls). Team-restricted/private streams fan out
        to their participants plus the owner (exactly who can see the call
        in the REST list); DM ends stay scoped to the two participants.
        """
        channels = [f"{scope}:{resource_id}"]
        try:
            is_dm = False
            fan_out_wide = True  # public/unknown streams — everyone may see it
            if scope == "topic":
                pk: uuid.UUID | str
                try:
                    pk = uuid.UUID(resource_id)
                except (ValueError, TypeError, AttributeError):
                    pk = resource_id
                row = (
                    await self.session.execute(
                        select(
                            m.Topic.stream_id,
                            m.Topic.topic_type,
                            m.Topic.reporter_id,
                            m.Topic.assignee_id,
                        ).where(m.Topic.id == pk)
                    )
                ).first()
                if row and row[0]:
                    if row[1] == DM_TOPIC_TYPE:
                        # DM PRIVACY: the hidden holder stream reaches
                        # superusers / its owner — DM call events never ride
                        # it. The end reaches the topic channel (below) and
                        # the two participants' personal channels.
                        is_dm = True
                        fan_out_wide = False
                        channels.extend({f"user:{row[2]}", f"user:{row[3]}"})
                    else:
                        channels.append(f"stream:{row[0]}")
                        fan_out_wide = await self._stream_is_public(row[0])
                        channels.extend(f"user:{pid}" for pid in await self._stream_participant_ids(row[0]))
                        if not fan_out_wide:
                            # the owner can see the call without being a
                            # subscriber/team member
                            owner = await self._stream_owner_id(row[0])
                            if owner:
                                channels.append(f"user:{owner}")
                else:
                    fan_out_wide = False  # unknown binding — keep it scoped
            else:
                participant_ids = await self._stream_participant_ids(resource_id)
                channels.extend(f"user:{pid}" for pid in participant_ids)
                fan_out_wide = await self._stream_is_public(resource_id)
                if not fan_out_wide:
                    owner = await self._stream_owner_id(resource_id)
                    if owner:
                        channels.append(f"user:{owner}")
            if is_dm:
                fan_out_wide = False
            if fan_out_wide and not is_dm:
                # PUBLIC stream: the call is REST-visible to everyone, so the
                # END reaches the same wide audience
                user_rows = (
                    await self.session.execute(
                        select(m.User.id).where(m.User.is_active == True)  # noqa: E712
                    )
                ).all()
                for (uid,) in user_rows:
                    channels.append(f"user:{uid}")
        except Exception as exc:  # noqa: BLE001 — indicator cleanup is best-effort
            await logger.awarning("calls.ended_channels_failed", resource_id=resource_id, error=str(exc)[:200])
        return list(dict.fromkeys(channels))  # dedupe, keep order

    async def _stream_is_public(self, stream_id: str) -> bool:
        """A stream anyone may open (no assigned teams and not private)."""
        # Resolved through the package namespace at call time — tests
        # monkeypatch ``app.domain.calls.services._load_stream_teams`` (the
        # pre-split service module global this method used to read).
        from app.domain.calls.services import _load_stream_teams

        # SQLAlchemy's UUID bind processor coerces the room-name string at
        # runtime; the cast documents that boundary without changing it.
        stream = await _load_stream_teams(self.session, cast("uuid.UUID", stream_id))
        if stream is None:
            return False
        return not (stream.teams or []) and not bool(getattr(stream, "is_private", False))

    async def _stream_owner_id(self, stream_id: str) -> str | None:
        try:
            row = (await self.session.execute(select(m.Stream.owner_id).where(m.Stream.id == stream_id))).first()
            return str(row[0]) if row and row[0] else None
        except Exception:  # noqa: BLE001 — best-effort cleanup
            return None

    # ── webhook events ────────────────────────────────────────────────────

    async def handle_webhook(self, auth_header: str | None, payload: dict[str, Any]) -> None:
        """Validate a LiveKit webhook and relay room events to our channels.

        LiveKit signs the webhook with the API secret (Bearer JWT). Room
        events are mapped back to `topic:{id}` / `stream:{id}` channels via
        the room-name scope.
        """
        settings = self.settings
        if not settings.livekit_enabled:
            return
        if not auth_header:
            await logger.awarning(
                "calls.webhook_missing_auth",
                room=(payload.get("room") or {}).get("name", ""),
            )
            raise PermissionDeniedException(detail="Missing webhook authorization.")
        # LiveKit's webhook notifier sends the JWT WITHOUT the "Bearer "
        # scheme (`Authorization: <token>`) — accept both spellings or every
        # webhook is rejected as unauthorized before the signature check.
        webhook_token = auth_header.removeprefix("Bearer ").strip()
        try:
            pyjwt.decode(
                webhook_token,
                settings.LIVEKIT_API_SECRET,
                algorithms=["HS256"],
                options={"verify_aud": False, "verify_sub": False},
                issuer=settings.LIVEKIT_API_KEY,
            )
        except pyjwt.PyJWTError as exc:
            await logger.awarning(
                "calls.webhook_sig_rejected",
                room=(payload.get("room") or {}).get("name", ""),
                error=f"{type(exc).__name__}: {exc}",
            )
            raise PermissionDeniedException(detail="Invalid webhook signature.") from exc

        event = payload.get("event", "")
        room = payload.get("room") or {}
        room_name = room.get("name", "")

        # EGRESS RECORDING (2026-12): the finished file arrives as
        # `egress_ended` with the room INSIDE the egress object (no top-level
        # `room`) — handle it before the room-name guard below would drop it.
        if event == "egress_ended":
            # The SFU's jsonpb nests the info under `egressInfo` with
            # camelCase roomName (older builds/RPC shapes: `egress`,
            # room_name). handle_egress_ended reads both casings for the
            # file results.
            egress = payload.get("egressInfo") or payload.get("egress") or payload
            egress_room = str(egress.get("room_name") or egress.get("roomName") or room_name or "")
            if not egress_room:
                # last resort: derive from the file path (egress/<room>/ts.mp4)
                for f in egress.get("fileResults") or egress.get("file_results") or []:
                    candidate = str((f or {}).get("filename") or (f or {}).get("path") or "")
                    if candidate.startswith("egress/"):
                        egress_room = candidate.split("/")[1]
                        break
            await self.handle_egress_ended(egress_room, dict(egress))
            return

        parsed = parse_room(room_name)
        # Local alias keeps the None-guard below visible to the `_relay`
        # closure (attribute narrowing on `self.channels` does not survive
        # into nested functions).
        channels_plugin = self.channels
        if parsed is None or channels_plugin is None:
            return
        scope, resource_id = parsed
        if scope == "topic":
            # malformed room ids (another app sharing the server) would
            # crash the topic lookups below with an asyncpg DataError —
            # acknowledge them cleanly instead of 500ing
            try:
                uuid.UUID(resource_id)
            except (ValueError, TypeError, AttributeError):
                await logger.adebug("calls.webhook_skipped_malformed_room", room=room_name)
                return

        # Relay channels: a topic call is badged on BOTH its topic channel
        # and the owning stream's channel (the stream copy is how members
        # who never opened the topic learn about the call) — the end /
        # participant events must reach the same audience or their UI
        # indicators never clear. Stream-lobby rooms use their own channel.
        # `call.ended` additionally rides every stream participant's
        # personal channel: users who only know the call from the REST
        # hydration (boot list / bell) have no socket on the resource
        # channels and would blink at a dead call for a full reconcile
        # minute otherwise.
        channels = [f"{scope}:{resource_id}"]
        if scope == "topic":
            pk: uuid.UUID | str
            try:
                pk = uuid.UUID(resource_id)
            except (ValueError, TypeError, AttributeError):
                pk = resource_id
            row = (
                await self.session.execute(
                    select(m.Topic.stream_id, m.Topic.topic_type).where(m.Topic.id == pk)
                )
            ).first()
            if row and row[0] and getattr(row[1], "value", row[1]) != DM_TOPIC_TYPE:
                # DM PRIVACY: the holder stream reaches superusers / its
                # owner — a DM call's participant/end relays never touch it
                # (participants hear everything on the topic channel).
                channels.append(f"stream:{row[0]}")

        async def _relay(payload_event: dict[str, Any]) -> None:
            target = channels
            if payload_event["type"] == "call.ended":
                target = list(dict.fromkeys([*channels, *(await self._ended_relay_channels(scope, resource_id))]))
            for channel in target:
                await channels_plugin.wait_published(payload_event, channel)

        if event == "room_finished":
            await _relay({"type": "call.ended", "room": room_name})
            if scope == "topic":
                await self._classroom_attendance(scope, resource_id, "finalize", payload)
        elif event == "participant_joined":
            participants = room.get("num_participants", 0)
            if participants > 0:
                await _relay({"type": "call.participants", "room": room_name, "count": participants})
            # ⚠️ num_participants can lag at 0 on the FIRST joiner's webhook —
            # a JOIN never means the call is over, so a 0 here is ignored.
            # Relaying call.ended for it killed every indicator 0.1s after
            # each call started (the webhook carries the stale count).
            if scope == "topic":
                await self._classroom_attendance(scope, resource_id, "join", payload)
        elif event == "participant_left":
            participants = room.get("num_participants", 0)
            if participants > 0:
                await _relay({"type": "call.participants", "room": room_name, "count": participants})
            else:
                # Everyone left — the call is over even if LiveKit hasn't
                # torn the room down yet (empty_timeout grace): clear every
                # indicator now instead of blinking at an empty room.
                await _relay({"type": "call.ended", "room": room_name})
            if scope == "topic":
                await self._classroom_attendance(scope, resource_id, "leave", payload)
        await logger.adebug("calls.webhook_relayed", lk_event=event, room=room_name)

    async def _classroom_attendance(self, scope: str, topic_id: str, direction: str, payload: dict[str, Any]) -> None:
        """Classroom edition (2026-12 consolidation): a lesson's OWN room
        (``sf-topic-{id}``) is the attendance source. The webhook carries
        the participant identity (the user id minted into the LiveKit
        token, ``user-{uuid}``). ``finalize`` runs when the room finishes
        — closes open spans and evaluates ``attended``. Best-effort:
        silently skips topics without a classroom_lesson row."""
        try:
            from app.domain.classroom.services.attendance import AttendanceService

            svc = AttendanceService(session=self.session)
            if direction == "finalize":
                await svc.finalize_lesson(str(topic_id))
                await logger.adebug("classroom.attendance_finalized", topic_id=str(topic_id))
                return
            identity = (payload.get("participant") or {}).get("identity") or ""
            # The minted LiveKit identity is `user-{uuid}` (calls/_join.py) —
            # strip the prefix; bare ids still pass through.
            raw = str(identity).removeprefix("user-")
            user_id = uuid.UUID(raw)
            if direction == "join":
                await svc.record_join(str(topic_id), user_id)
            else:
                await svc.record_leave(str(topic_id), user_id)
            await logger.adebug("classroom.attendance_recorded", topic_id=str(topic_id), direction=direction)
        except Exception as exc:  # noqa: BLE001 — attendance is best-effort
            await logger.awarning("classroom.attendance_hook_failed", error=str(exc)[:200])
