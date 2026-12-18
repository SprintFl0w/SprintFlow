"""Room registry + access filtering: names, guards, active rooms, labels.

Room name scopes (also used to map webhook events back to channels):
  - ``sf-topic-{topic_id}``  — topic-anchored calls (sprint topics, DMs)
  - ``sf-stream-{stream_id}`` — stream lobby calls

Foreign rooms (any other name) are ignored everywhere.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Any, cast
from uuid import UUID

import structlog
from httpx import AsyncClient
from litestar.exceptions import NotFoundException, PermissionDeniedException
from sqlalchemy import select

from app.db import models as m
from app.domain.calls.services._tokens import CallTokensMixin
from app.domain.dms.services import DM_TOPIC_TYPE, DirectMessageService, is_dm_host_stream

logger = structlog.get_logger()

#: LiveKit's room list can report a brand-new call's ``num_participants``
#: as 0 for its first seconds (verified against the twirp API: the count
#: flips to 1 within ~5s of the first join). A join landing in a room that
#: exists but reports 0 participants is treated as ONGOING while the room
#: is younger than this window — answering a ring quickly must not
#: re-broadcast ``call.active`` (it re-rang the whole audience and
#: re-notified the caller, who is already in the meeting).
CALL_START_LAG_S = 10

#: LiveKit HTTP status for "room does not exist" (DeleteRoom tolerates it).
HTTP_NOT_FOUND = 404


def room_for_topic(topic_id: str) -> str:
    return f"sf-topic-{topic_id}"


def room_for_stream(stream_id: str) -> str:
    return f"sf-stream-{stream_id}"


def parse_room(room: str) -> tuple[str, str] | None:
    """`sf-topic-{uuid}` → `("topic", uuid)`; None for foreign rooms."""
    if room.startswith("sf-topic-"):
        return "topic", room.removeprefix("sf-topic-")
    if room.startswith("sf-stream-"):
        return "stream", room.removeprefix("sf-stream-")
    return None


def _valid_uuids(values: list[str]) -> list[str]:
    """Keep only well-formed UUIDs.

    The LiveKit server may hold rooms we didn't create (another app
    sharing the cluster) whose suffixed id is not a UUID — feeding one
    into `column.in_(...)` raises an asyncpg DataError that would kill
    the WHOLE batched context/label lookup for every live call, not just
    the malformed row.
    """
    out: list[str] = []
    for value in values:
        try:
            out.append(str(uuid.UUID(str(value))))
        except (ValueError, TypeError, AttributeError):
            continue
    return out


class CallRoomsMixin(CallTokensMixin):
    """Authorization, LiveKit room registry and the active-rooms surface."""

    # ── authorization ─────────────────────────────────────────────────────

    async def _authorize_topic(
        self,
        topic_id: str,
        user: m.User,
        *,
        allow_dm_link_join: bool = False,
    ) -> m.Topic:
        """Authorization for topic-anchored call surfaces.

        Sprint topics require stream access. DM threads are participant-only
        for every READ surface — with one deliberate exception: the CALL
        room. ``allow_dm_link_join=True`` (join/end endpoints only) treats
        the topic UUID in the URL as a capability card — anyone holding the
        invite link can JOIN the meeting, exactly like a Zoom/Meet link.
        The thread itself (messages, activity, pins) stays strictly
        participant-only everywhere else; this gate never touches those.
        """
        # Stream guards resolve through the PACKAGE namespace at call time —
        # tests monkeypatch ``app.domain.calls.services.user_can_access_stream``
        # and ``._load_stream_teams`` (the pre-split service module), so the
        # stream-access decision must not bind a private submodule copy.
        from app.domain.calls.services import _load_stream_teams, user_can_access_stream

        topic = await self.session.get(m.Topic, topic_id)
        if topic is None:
            raise NotFoundException(detail="Topic not found.")
        if getattr(topic, "topic_type", None) == DM_TOPIC_TYPE:
            if not DirectMessageService.is_participant(topic, user.id):
                if not allow_dm_link_join:
                    raise PermissionDeniedException(detail="This conversation is private.")
                # Link-capability join: logged so oversight can audit who
                # entered which DM room through an invite link.
                await logger.ainfo(
                    "calls.dm_link_join",
                    topic_id=str(topic.id),
                    user_id=str(user.id),
                )
            return topic
        stream = await _load_stream_teams(self.session, topic.stream_id)
        if stream is None or not await user_can_access_stream(self.session, user, stream):
            raise PermissionDeniedException(detail="You do not have access to this stream.")
        return topic

    async def _authorize_stream(self, stream_id: str, user: m.User) -> m.Stream:
        from app.domain.calls.services import _load_stream_teams, user_can_access_stream

        # SQLAlchemy's UUID bind processor coerces the room-name string at
        # runtime; the cast documents that boundary without changing it.
        stream = await _load_stream_teams(self.session, cast("UUID", stream_id))
        if stream is None:
            raise NotFoundException(detail="Stream not found.")
        # The hidden DM container is resolvable by anyone who has a thread in
        # it (the app routes DMs through it), but it has no lobby: joining its
        # room would pool UNRELATED private conversations into one
        # ``sf-stream-<dmHost>`` call. DM calls belong to a thread and join
        # through the topic route (``sf-topic-<dm id>``), which keeps the pair
        # private and the label meaningful.
        if is_dm_host_stream(stream):
            raise PermissionDeniedException(detail="This conversation is private.")
        if not await user_can_access_stream(self.session, user, stream):
            raise PermissionDeniedException(detail="You do not have access to this stream.")
        return stream

    # ── liveness ──────────────────────────────────────────────────────────

    async def _room_is_ongoing(self, room: str) -> bool:
        """True when a join lands in an ALREADY-LIVE call (silent join).

        ``num_participants > 0`` is the truth. But LiveKit reports 0 for the
        first seconds of a call (CALL_START_LAG_S) — a callee answering a
        ring quickly reads the caller's room as empty, and treating that as
        a fresh call re-broadcast ``call.active``: the audience got rung a
        second time and the caller (already in the meeting) saw call
        notifications again. So a room that EXISTS with 0 reported
        participants counts as ongoing while it is YOUNG (created within
        the lag window — the first join is in flight) and as a fresh call
        only when it is OLD (everyone left and ``empty_timeout`` is
        lingering — a re-call into it must ring again).

        Fails open (False → broadcast): a possibly-extra ring beats a
        missed call.
        """
        try:
            rooms = await self._list_livekit_rooms()
        except Exception as e:  # noqa: BLE001 — media facts are best-effort
            await logger.awarning("calls.room_lookup_failed", room=room, error=str(e)[:200])
            return False
        for raw in rooms:
            if raw.get("name") != room:
                continue
            try:
                if int(raw.get("num_participants") or 0) > 0:
                    return True
            except (TypeError, ValueError):
                pass
            try:
                created = int(raw.get("creation_time") or 0)
            except (TypeError, ValueError):
                created = 0
            age = max(0, int(time.time()) - created) if created else 0
            # young + empty = the first join is still connecting (lag) →
            # ongoing; old + empty = everyone left, empty_timeout lingering
            # → a join here is a RE-CALL and must ring again
            return age <= CALL_START_LAG_S
        return False

    # ── grouping/label helpers ────────────────────────────────────────────

    async def _stream_participant_ids(self, stream_id: Any) -> list:
        """Direct subscribers ∪ assigned-team members (the raid audience)."""
        from app.domain.streams.services.subscriptions import StreamSubscriptionService

        service = StreamSubscriptionService(session=self.session)
        return await service.participant_ids(stream_id)

    async def _stream_name(self, stream_id: str | UUID) -> str:
        """Display name of a stream ('' when the row is gone)."""
        pk: UUID | str
        try:
            pk = uuid.UUID(str(stream_id))
        except (ValueError, TypeError, AttributeError):
            pk = stream_id
        row = (await self.session.execute(select(m.Stream.name).where(m.Stream.id == pk))).first()
        return (row[0] or "").strip() if row else ""

    async def _user_display_name(self, user_id: str) -> str:
        """Human name for one user id ('' when the row is gone)."""
        pk: UUID | str
        try:
            pk = uuid.UUID(str(user_id))
        except (ValueError, TypeError, AttributeError):
            pk = user_id
        row = (await self.session.execute(select(m.User.name, m.User.email).where(m.User.id == pk))).first()
        if row is None:
            return ""
        return (row.name or row.email or "").strip()

    async def _topic_call_label(self, topic: m.Topic, viewer_id: str) -> str:
        """Name of the place a topic call is happening in, viewer-relative.

        Sprint topics → the subject; DMs → the OTHER participant's name
        (DM subjects are uuid pairs — meaningless to humans).
        """
        if getattr(topic, "topic_type", None) == DM_TOPIC_TYPE:
            peer_id = str(topic.assignee_id) if str(topic.reporter_id) == str(viewer_id) else str(topic.reporter_id)
            return await self._user_display_name(peer_id)
        return (topic.subject or "").strip()

    async def _room_labels(
        self,
        rooms: list[dict[str, Any]],
        viewer: m.User | None,
    ) -> dict[str, str]:
        """Display names for live rooms (`sf-topic-{id}` / `sf-stream-{id}` keys).

        Feeds `/api/calls/active` (bell hydration after a page refresh):
        topic subjects, viewer-relative DM peer names, stream names.
        Best-effort — any lookup failure leaves labels empty and the UI
        falls back to its generic "ongoing call" wording.
        """
        topic_ids = [r["resource_id"] for r in rooms if r["scope"] == "topic"]
        stream_ids = [r["resource_id"] for r in rooms if r["scope"] == "stream"]
        labels: dict[str, str] = {}
        try:
            topic_ids = _valid_uuids(topic_ids)
            stream_ids = _valid_uuids(stream_ids)
            dm_peers: dict[str, str] = {}  # room key → peer user id
            if topic_ids:
                rows = (
                    await self.session.execute(
                        select(
                            m.Topic.id,
                            m.Topic.subject,
                            m.Topic.topic_type,
                            m.Topic.reporter_id,
                            m.Topic.assignee_id,
                        ).where(m.Topic.id.in_(topic_ids))
                    )
                ).all()
                for topic_id, subject, topic_type, reporter_id, assignee_id in rows:
                    key = f"sf-topic-{topic_id}"
                    if topic_type == DM_TOPIC_TYPE:
                        if viewer is not None:
                            dm_peers[key] = str(assignee_id) if str(reporter_id) == str(viewer.id) else str(reporter_id)
                        else:
                            labels[key] = "Direct message"
                    else:
                        labels[key] = (subject or "").strip() or "Topic call"
            if dm_peers:
                name_rows = (
                    await self.session.execute(
                        select(m.User.id, m.User.name, m.User.email).where(m.User.id.in_(set(dm_peers.values())))
                    )
                ).all()
                names = {str(r.id): (r.name or r.email or "").strip() for r in name_rows}
                for key, peer_id in dm_peers.items():
                    labels[key] = names.get(peer_id) or "Direct message"
            if stream_ids:
                stream_rows = (
                    await self.session.execute(select(m.Stream.id, m.Stream.name).where(m.Stream.id.in_(stream_ids)))
                ).all()
                for stream_id, name in stream_rows:
                    labels[f"sf-stream-{stream_id}"] = (name or "").strip() or "Lobby call"
        except Exception as exc:  # noqa: BLE001 — labels are cosmetic
            await logger.awarning("calls.room_labels_failed", error=str(exc)[:200])
            return {}
        return labels

    # ── LiveKit server API (server-to-server) ─────────────────────────────

    async def _list_livekit_rooms(self) -> list[dict[str, Any]]:
        """Raw rooms from LiveKit's RoomService (twirp ListRooms)."""
        async with AsyncClient(timeout=5.0) as client:
            res = await client.post(
                f"{self.api_url}/twirp/livekit.RoomService/ListRooms",
                json={},
                headers={"Authorization": f"Bearer {self._admin_token()}"},
            )
            res.raise_for_status()
            return cast("list[dict[str, Any]]", res.json().get("rooms", []))

    async def _list_room_participants(self, room: str) -> list[dict[str, Any]]:
        """Participants of one live room (twirp ListParticipants).

        Empty when the room is gone (LiveKit 404s → []) — ending an
        already-dead room must succeed, not crash.

        ⚠️ LiveKit 1.14+ rejects GLOBAL admin tokens on this RPC with an
        instant "permissions denied" — it wants a ROOM-SCOPED admin grant
        (``video.room`` = the room). Try global first (older servers,
        one fewer token mint), then scoped; 401 on both → [].
        """
        for token in (self._admin_token(), self._room_admin_token(room)):
            try:
                async with AsyncClient(timeout=5.0) as client:
                    res = await client.post(
                        f"{self.api_url}/twirp/livekit.RoomService/ListParticipants",
                        json={"room": room},
                        headers={"Authorization": f"Bearer {token}"},
                    )
                    if res.status_code == HTTP_NOT_FOUND:
                        return []
                    if res.status_code == 401:
                        continue  # global rejected — try the scoped token
                    res.raise_for_status()
                    return cast("list[dict[str, Any]]", res.json().get("participants", []))
            except Exception as e:  # noqa: BLE001 — participant facts are best-effort
                await logger.awarning("calls.list_participants_failed", room=room, error=str(e)[:200])
                return []
        return []

    async def _delete_livekit_room(self, room: str) -> None:
        """Force-delete a live room — every participant is disconnected."""
        async with AsyncClient(timeout=5.0) as client:
            res = await client.post(
                f"{self.api_url}/twirp/livekit.RoomService/DeleteRoom",
                json={"room": room},
                headers={"Authorization": f"Bearer {self._admin_token()}"},
            )
            # 404 = already gone (empty_timeout reaped it) — fine
            if res.status_code not in (200, HTTP_NOT_FOUND):
                res.raise_for_status()

    # ── active rooms ──────────────────────────────────────────────────────

    async def active_rooms(
        self,
        viewer: m.User | None = None,
        include_private: bool = False,
    ) -> list[dict[str, Any]]:
        """Live rooms via LiveKit's RoomService (twirp ListRooms).

        `viewer` personalizes DM labels (the peer's name relative to the
        caller); pass None for viewer-neutral labels ("Direct message").

        `include_private=True` (SUPERUSER-ONLY "see all active calls"
        surface): other people's DM rooms are kept for oversight, labeled
        generically ("Direct message") — peer names stay private.
        """
        if not self.settings.livekit_enabled:
            return []
        try:
            rooms = await self._list_livekit_rooms()
        except Exception as e:  # noqa: BLE001 — an unreachable media server yields an empty list
            await logger.awarning("calls.list_rooms_failed", api_url=self.api_url, error=str(e)[:200])
            return []
        active = []
        for room in rooms:
            parsed = parse_room(room.get("name", ""))
            if parsed is None:
                continue
            scope, resource_id = parsed
            # MEETING-ONLY: rooms carry no mode metadata (LiveKit creates
            # them on first join), so the display default is the product
            # truth — every SprintFlow call is a meeting now.
            try:
                room_mode = (json.loads(room.get("metadata") or "{}") or {}).get("mode", "meeting")
            except Exception:  # noqa: BLE001 — malformed room metadata still yields a meeting-mode row
                room_mode = "meeting"
            active.append(
                {
                    # snake_case: CamelizedBaseStruct takes field names in
                    # the constructor and camelizes only on the wire
                    "room": room["name"],
                    "scope": scope,
                    "resource_id": resource_id,
                    "participants": room.get("num_participants", 0),
                    "started_at": room.get("creation_time"),
                    "mode": room_mode if room_mode in ("voice", "meeting") else "meeting",
                    "topic_id": resource_id if scope == "topic" else None,
                    "stream_id": None,
                    "stream_name": None,
                    "is_dm": False,
                }
            )
        # Where-is-this-call context for the UI's grouped call lists: the
        # owning stream (id + name) and whether a topic call is a DM —
        # resolved in ≤2 batched queries. `viewer` also gates DM rooms to
        # their two participants.
        await self._attach_stream_context(active, viewer=viewer)
        # DM privacy: someone else's DM call must not be discoverable (or
        # ringable) via this list — dropped for every other viewer UNLESS
        # the caller holds the superuser "see all" scope, which keeps them
        # for oversight: labeled generically ("Direct message" via the
        # viewer-neutral label pass below) and stripped of the hidden
        # holder-stream id/name so nothing links the call to a stream.
        kept: list[dict[str, Any]] = []
        for room in active:
            if room.get("is_dm") and not include_private and not room.pop("_dm_mine", False):
                continue
            dm_mine = room.pop("_dm_mine", None)
            if include_private and room.get("is_dm") and not dm_mine:
                room["stream_id"] = None
                room["stream_name"] = None
            kept.append(room)
        active[:] = kept
        # SECURITY (2026-09-29): a non-DM call is only visible to viewers who
        # can access its stream — the same `user_can_access_stream` rule the
        # stream page and the call-join endpoints enforce. Without this the
        # REST list leaked every private/team-restricted stream's calls (and
        # their labels) to users with no access. Superusers (include_private,
        # the 👑 all-calls view) keep the unfiltered list.
        if viewer is not None and not include_private and active:
            from app.domain.calls.services import _load_stream_teams, user_can_access_stream

            accessible: dict[str, bool] = {}
            kept = []
            for room in active:
                sid = room.get("stream_id")
                if not sid:
                    continue  # unresolvable binding — fail closed, drop it
                if sid not in accessible:
                    stream = await _load_stream_teams(self.session, sid)
                    accessible[sid] = stream is not None and await user_can_access_stream(self.session, viewer, stream)
                if accessible[sid]:
                    kept.append(room)
            active[:] = kept
        # Calling-place names for the notification bell (topic subject /
        # stream name / DM peer) — resolved in ≤3 batched queries. The
        # all-scope list resolves viewer-neutrally so DM rows show
        # "Direct message" instead of a participant's name.
        labels = await self._room_labels(active, None if include_private else viewer)
        for room in active:
            room["label"] = labels.get(room["room"]) or None
        return active

    async def _attach_stream_context(self, active: list[dict[str, Any]], viewer: m.User | None = None) -> None:
        """Fill `stream_id` / `stream_name` / `is_dm` on active rooms.

        Topic rooms point at their owning stream (lobby rooms at
        themselves); names come from one batched Stream lookup. DM rooms
        additionally get `_dm_mine` (an internal flag, popped by the
        caller) telling whether `viewer` is one of the DM's two
        participants. Best-effort — a failed lookup just leaves the
        grouping fields empty.
        """
        if not active:
            return
        topic_ids = _valid_uuids([r["resource_id"] for r in active if r["scope"] == "topic"])
        stream_ids: set[str] = set(_valid_uuids([r["resource_id"] for r in active if r["scope"] == "stream"]))
        try:
            if topic_ids:
                rows = (
                    await self.session.execute(
                        select(
                            m.Topic.id,
                            m.Topic.stream_id,
                            m.Topic.topic_type,
                            m.Topic.reporter_id,
                            m.Topic.assignee_id,
                        ).where(m.Topic.id.in_(topic_ids))
                    )
                ).all()
                topic_streams: dict[str, str] = {}
                for topic_id, stream_id, topic_type, reporter_id, assignee_id in rows:
                    key = f"sf-topic-{topic_id}"
                    for room in active:
                        if room["room"] == key:
                            room["is_dm"] = topic_type == DM_TOPIC_TYPE
                            if (
                                topic_type == DM_TOPIC_TYPE
                                and viewer is not None
                                and str(viewer.id) in (str(reporter_id), str(assignee_id))
                            ):
                                room["_dm_mine"] = True
                    if stream_id:
                        topic_streams[key] = str(stream_id)
                        stream_ids.add(str(stream_id))
                for room in active:
                    if room["scope"] == "topic":
                        room["stream_id"] = topic_streams.get(room["room"])
            # a lobby room IS its stream — fill the id straight from the
            # room binding so the bell can group it (and Join can target
            # /api/calls/stream/{id}/join) — it was null before, making
            # lobby Join a silent no-op
            for room in active:
                if room["scope"] == "stream" and not room.get("stream_id"):
                    room["stream_id"] = room["resource_id"]
            if stream_ids:
                stream_rows = (
                    await self.session.execute(select(m.Stream.id, m.Stream.name).where(m.Stream.id.in_(stream_ids)))
                ).all()
                names = {str(r.id): (r.name or "").strip() for r in stream_rows}
                for room in active:
                    if room["stream_id"]:
                        room["stream_name"] = names.get(room["stream_id"]) or None
        except Exception as exc:  # noqa: BLE001 — grouping fields are cosmetic
            await logger.awarning("calls.stream_context_failed", error=str(exc)[:200])
