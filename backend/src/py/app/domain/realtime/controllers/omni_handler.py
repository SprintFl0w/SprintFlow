"""Omni WebSocket listener for unified real-time events.

This is a modified version of TopicWebSocketListener that can handle
hierarchical resource subscriptions through a single endpoint.

Path: /ws/omni/{resource_path}

Examples:
  - /ws/omni/topic/{topic_id} → subscribes to topic:{topic_id}
  - /ws/omni/stream/{stream_id} → subscribes to stream:{stream_id}
  - /ws/omni/stream/{stream_id}/topic/{topic_id} → subscribes to BOTH channels

All events for subscribed resources flow through this single connection.
"""

from __future__ import annotations

import contextlib
import json
import logging
import time
from typing import Any

from litestar import WebSocket
from litestar.channels import ChannelsPlugin
from litestar.exceptions import WebSocketDisconnect
from litestar.handlers import WebsocketListener

from app.lib.websocket.auth import authenticate_websocket_connection

logger = logging.getLogger(__name__)

# Throttle windows (seconds): per-socket presence writes/heartbeats are
# coalesced so busy topics don't turn every client ping into a publish storm.
_PRESENCE_TOUCH_THROTTLE_SECONDS = 45.0
_PRESENCE_MIN_PUBLISH_INTERVAL = 5.0


class OmniWebSocketListener(WebsocketListener):
    """Unified WebSocket listener that handles all real-time events.

    Single endpoint that supports hierarchical resource subscriptions:
    - /ws/omni/topic/{topic_id} → topic:{topic_id}
    - /ws/omni/stream/{stream_id} → stream:{stream_id}
    - /ws/omni/stream/{stream_id}/topic/{topic_id} → BOTH channels

    All events for subscribed resources flow through this single connection.
    """

    path = "/ws/omni/{resource_path:path}"
    exclude_from_auth = True  # We handle auth manually in on_accept

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._active_subs: dict[int, dict[str, Any]] = {}
        self._subs: dict[int, list[dict[str, Any]]] = {}
        self._last_activity: dict[int, float] = {}
        self._presence_state: dict[int, dict[str, Any]] = {}  # F2 throttle state
        self._last_seen_write: dict[int, float] = {}  # user-presence ping throttle
        self._user_socket_counts: dict[str, int] = {}  # per-worker socket count per user
        # perf(2026-10-25): the authenticated user per socket, kept for the
        # in-band resubscribe op (path changes must not reconnect — see
        # _handle_resubscribe). Keyed by socket id like every per-socket
        # dict here; popped on disconnect.
        self._socket_users: dict[int, Any] = {}
        # ⚠️ Litestar binds WebsocketListener methods to ONE instance shared
        # by ALL concurrent connections — per-socket state must live in dicts
        # keyed by socket id. A single self._socket slot here made every pong
        # reply go to the most recently accepted connection, starving every
        # other socket (their clients then force-reconnect on the pong
        # timeout in a loop → "realtime stops working" whenever 2+
        # tabs/streams are open).
        #
        # Keepalive: the CLIENT pings every 15s and we answer — that alone
        # keeps traffic flowing in both directions. The server-side 15s ping
        # task was removed: with both timers aligned they fired together and
        # produced a burst of 6 frames every interval.

    async def on_accept(self, socket: WebSocket, channels: ChannelsPlugin) -> None:
        """Runs immediately upon connection. Handles Auth and Resource Subscription."""
        self._channels = channels  # kept for disconnect-time presence cleanup

        resource_path = socket.path_params.get("resource_path")

        if not resource_path:
            # legacy kwarg kept verbatim: Litestar's WebSocketDisconnect rejects
            # `reason` (raises TypeError) — zero-behavior-change pass, see report
            raise WebSocketDisconnect(code=4000, reason="Missing resource path")  # type: ignore[call-arg]

        user = await authenticate_websocket_connection(socket)
        user_id = str(user.id) if user else None

        # Parse resource path to determine channels to subscribe to
        channels_to_subscribe = self._parse_resource_path(resource_path)
        # SECURITY: authorize EVERY requested channel before subscribing —
        # streams/topics the caller cannot access and other people's
        # personal channels are dropped (fail closed). Without this the
        # socket URL was a free eavesdrop on any stream's realtime feed
        # (messages, call events, typing) — the REST guards never applied
        # to the socket path.
        channels_to_subscribe = await self._authorize_channels(channels_to_subscribe, user)
        # User presence (Online/Away/Offline): every authenticated socket
        # also listens on the shared `presence:all` channel for
        # `presence.updated` events. Authorized by authentication itself —
        # presence of other users carries no content (id + status only).
        if user is not None and "presence:all" not in channels_to_subscribe:
            channels_to_subscribe.append("presence:all")
        # per-worker socket count per user — the disconnect handler only
        # broadcasts offline when this worker believes it was the user's
        # last socket (other workers' sockets refresh last_seen via pings).
        if user is not None:
            uid = str(user.id)
            self._user_socket_counts[uid] = self._user_socket_counts.get(uid, 0) + 1

        # Subscribe to all relevant channels BEFORE announcing the
        # connection — `connection.established` must guarantee the
        # subscriptions are live, or a client reacting to it (or to the
        # raw handshake) can publish into the gap and the event is
        # silently dropped (history=0: no replay).
        socket_id = id(socket)
        self._socket_users[socket_id] = user
        self._active_subs[socket_id] = {
            "resource_path": resource_path,
            "channels": channels_to_subscribe,
            "user_id": user_id,
            "user_name": (user.name or user.email) if user else None,
            "user_email": user.email if user else None,
        }
        # F2: presence bookkeeping per socket (throttle state)
        self._presence_state[socket_id] = {"signature": None, "last_publish": 0.0}
        # Subscribe to each channel.
        # history=0: no replay — with the memory backend a replayed event is
        # a stale duplicate (it can re-trigger notification beeps on page load
        # or resurrect deleted messages). Live events only.
        self._subs[socket_id] = []
        for channel_name in channels_to_subscribe:
            await self._subscribe_channel(socket, channels, socket_id, channel_name)

        # Announce AFTER the subscriptions are live (see note above).
        if user:
            logger.info("Client connected to %s as user: %s", resource_path, user.email)
            await socket.send_json(
                {
                    "type": "connection.established",
                    "resource_path": resource_path,
                    "channels": channels_to_subscribe,
                    "user_id": str(user.id),
                    "email": user.email,
                }
            )
        else:
            logger.info("Anonymous client connected to %s", resource_path)
            await socket.send_json(
                {
                    "type": "connection.established",
                    "resource_path": resource_path,
                    "channels": channels_to_subscribe,
                }
            )

        # Track activity (keepalive is client-driven — see the class note)
        self._last_activity[socket_id] = time.time()

    def _parse_resource_path(self, resource_path: str) -> list[str]:
        """Parse resource path to determine which channels to subscribe to.

        Supports hierarchical paths:
        - "topic/{topic_id}" → ["topic:{topic_id}"]
        - "stream/{stream_id}" → ["stream:{stream_id}"]
        - "stream/{stream_id}/topic/{topic_id}" → ["stream:{stream_id}", "topic:{topic_id}"]
        - "user/{user_id}" → ["user:{user_id}"] (notification pings)

        Duplicates are dropped (order preserved) so a path that repeats a
        resource — e.g. "stream/{id} ... user/{id}" segments assembled from
        the current route plus the user's subscribed streams — subscribes
        each channel exactly once. Duplicate subscriptions would deliver
        every event twice (double beeps, double refetches).
        """
        channels: list[str] = []
        parts = resource_path.split("/")

        i = 0
        while i < len(parts):
            if parts[i] == "topic" and i + 1 < len(parts):
                channels.append(f"topic:{parts[i + 1]}")
                i += 2
            elif parts[i] == "stream" and i + 1 < len(parts):
                channels.append(f"stream:{parts[i + 1]}")
                i += 2
            elif parts[i] == "user" and i + 1 < len(parts):
                channels.append(f"user:{parts[i + 1]}")
                i += 2
            else:
                i += 1

        deduped: list[str] = []
        for channel in channels:
            if channel not in deduped:
                deduped.append(channel)

        return deduped if deduped else [f"topic:{resource_path}"]

    async def _authorize_channels(self, channels: list[str], user: Any) -> list[str]:
        """Authorize every requested channel against the caller's access.

        SECURITY (2026-09-29) — the socket URL used to be a free eavesdrop:
        only DM topics were filtered, so ANY authenticated user could
        subscribe to a PRIVATE stream's `stream:{id}` channel (messages,
        call events, typing — the whole realtime feed) or to someone
        else's `user:{id}` notification pings simply by connecting to
        `/ws/omni/stream/{id}`. The rules now:

        - anonymous sockets get NO channels (the app always authenticates);
        - `user:{id}` — only the caller's OWN id;
        - `topic:{id}` — DM: the two participants only; task topic: the
          caller must be able to access the owning stream;
        - `stream:{id}` — the caller must be able to access the stream
          (superuser / owner / team member / public / subscriber).

        Fail CLOSED: if the access lookup fails we cannot prove the right
        to listen, so every channel is dropped (the REST guards remain the
        hard wall for data; this closes the realtime side while the DB is
        unavailable).
        """
        if not channels:
            return channels
        if user is None or not getattr(user, "id", None):
            logger.warning("ws.anonymous_subscription_denied — dropping all channels")
            return []

        own_channel = f"user:{user.id}"
        topic_ids = [c.split(":", 1)[1] for c in channels if c.startswith("topic:")]
        stream_ids = [c.split(":", 1)[1] for c in channels if c.startswith("stream:")]

        # user:{id} channels — self only (checked without any DB lookup)
        allowed: list[str] = []
        for channel in channels:
            if channel.startswith("user:"):
                if channel == own_channel:
                    allowed.append(channel)
                else:
                    logger.warning("ws.user_channel_denied requested=%s by=%s", channel, str(user.id))
            else:
                allowed.append(channel)
        if not allowed:
            return []

        if not topic_ids and not stream_ids:
            return allowed  # only (own) user channels — nothing else to check

        try:
            from sqlalchemy import select
            from sqlalchemy.ext.asyncio import async_sessionmaker

            from app.db import models as m
            from app.domain.dms.services import DM_TOPIC_TYPE
            from app.domain.notes.services import NOTE_TOPIC_TYPE
            from app.lib.settings import get_settings

            engine = get_settings().db.get_engine()
            session_factory = async_sessionmaker(engine, expire_on_commit=False)
            async with session_factory() as session:
                # resolve topic → owning stream (DM topics stay topic-scoped)
                topic_stream: dict[str, str | None] = {}
                # PRIVATE topics authorize per participant tuple, never via
                # the owning stream: DMs (the two participants) and the
                # self-note ("Note to self" — reporter == assignee == owner).
                topic_is_private: dict[str, bool] = {}
                dm_participants: dict[str, tuple[str, str]] = {}
                if topic_ids:
                    rows = (
                        await session.execute(
                            select(
                                m.Topic.id,
                                m.Topic.stream_id,
                                m.Topic.topic_type,
                                m.Topic.reporter_id,
                                m.Topic.assignee_id,
                            ).where(m.Topic.id.in_(topic_ids))
                        )
                    ).all()
                    seen = {str(r.id) for r in rows}
                    for tid in topic_ids:
                        if tid not in seen:
                            continue  # unknown topic — dropped below
                    for r in rows:
                        topic_stream[str(r.id)] = str(r.stream_id) if r.stream_id else None
                        topic_is_private[str(r.id)] = r.topic_type == DM_TOPIC_TYPE or (
                            r.topic_type == NOTE_TOPIC_TYPE
                            and r.reporter_id is not None
                            and r.assignee_id is not None
                            and str(r.reporter_id) == str(r.assignee_id)
                        )
                        dm_participants[str(r.id)] = (str(r.reporter_id), str(r.assignee_id))

                # stream access — BATCHED (a dashboard socket can subscribe to
                # 20+ subscribed streams; per-stream access queries blew the
                # WS handshake budget and delayed connection.established past
                # the client's ping window). Same rules as
                # guards._stream_access_roles: superuser / owner / member of
                # an assigned team / public (no teams, not private) /
                # direct subscriber.
                stream_ok: dict[str, bool] = {}
                need = set(stream_ids)
                for tid in topic_ids:
                    sid = topic_stream.get(tid)
                    if sid and not topic_is_private.get(tid):
                        need.add(sid)
                if user.is_superuser:
                    stream_ok = dict.fromkeys(need, True)
                elif need:
                    stream_rows = (
                        await session.execute(
                            select(m.Stream.id, m.Stream.owner_id, m.Stream.is_private).where(m.Stream.id.in_(need))
                        )
                    ).all()
                    team_rows = (
                        await session.execute(
                            select(m.stream_team.c.stream_id, m.stream_team.c.team_id).where(
                                m.stream_team.c.stream_id.in_(need)
                            )
                        )
                    ).all()
                    user_team_ids = set(
                        (await session.execute(select(m.TeamMember.team_id).where(m.TeamMember.user_id == user.id)))
                        .scalars()
                        .all()
                    )
                    # ⚠️ normalize to str — stream_ok is keyed by str(sid)
                    # and UUID != str comparisons silently fail (the
                    # subscriber path was dead until this cast)
                    subscribed_ids = {
                        str(sid)
                        for sid in (
                            await session.execute(
                                select(m.StreamSubscription.stream_id).where(
                                    m.StreamSubscription.user_id == user.id,
                                    m.StreamSubscription.stream_id.in_(need),
                                )
                            )
                        )
                        .scalars()
                        .all()
                    }
                    stream_teams: dict[str, set] = {}
                    for sid, team_id in team_rows:
                        stream_teams.setdefault(str(sid), set()).add(team_id)
                    for sid, owner_id, is_private in stream_rows:
                        sid = str(sid)
                        teams = stream_teams.get(sid, set())
                        stream_ok[sid] = (
                            owner_id == user.id
                            or (not teams and not is_private)
                            or bool(teams & user_team_ids)
                            or sid in subscribed_ids
                        )

            final: list[str] = []
            for channel in allowed:
                if channel.startswith("topic:"):
                    tid = channel.split(":", 1)[1]
                    if tid not in topic_stream:
                        logger.warning("ws.topic_unknown_denied topic=%s", tid)
                        continue
                    if topic_is_private.get(tid):
                        a, b = dm_participants.get(tid, ("", ""))
                        if str(user.id) not in (a, b):
                            logger.warning("ws.dm_subscription_denied topic=%s user=%s", tid, str(user.id))
                            continue
                    else:
                        sid = topic_stream.get(tid)
                        if not sid or not stream_ok.get(sid):
                            logger.warning("ws.topic_subscription_denied topic=%s user=%s", tid, str(user.id))
                            continue
                elif channel.startswith("stream:"):
                    sid = channel.split(":", 1)[1]
                    if not stream_ok.get(sid):
                        logger.warning("ws.stream_subscription_denied stream=%s user=%s", sid, str(user.id))
                        continue
                final.append(channel)
        except Exception as exc:  # noqa: BLE001
            # Fail CLOSED: without the access lookup we cannot prove the
            # right to listen, so drop every stream/topic channel (the REST
            # guards remain the hard wall for data; this closes realtime
            # eavesdropping while the DB is unavailable).
            logger.warning(
                "ws.authorize_lookup_failed — dropping stream/topic channels: %s: %s",
                type(exc).__name__,
                str(exc)[:200],
            )
            return [c for c in allowed if c.startswith("user:")]
        else:
            return final

    async def on_receive(
        self,
        data: str | dict,
        socket: WebSocket,
        resource_path: str,
        channels: ChannelsPlugin,
    ) -> str | dict:
        """Handles inbound messages from client and routes to appropriate channels."""
        if isinstance(data, str):
            try:
                decoded: dict = json.loads(data)
            except json.JSONDecodeError:
                decoded = {"type": "message", "content": data}
            data = decoded

        # Handle pong responses. ⚠️ Litestar serializes a WebsocketListener's
        # return value straight back to the client — returning None here sent
        # the literal string "null" and the client's JSON.parse(null) threw on
        # every keepalive round-trip. Return a real frame instead: the client
        # treats any {"type": "pong"} as its keepalive answer.
        if data.get("type") == "pong":
            logger.debug("Received pong from client")
            return {"type": "pong"}

        # Answer client pings — the client force-reconnects when its ping goes
        # unanswered for 10s, and every reconnect churns unsubscribe/subscribe
        # windows that silently drop publishes (agent replies, typing stops).
        # The returned pong frame reaches the sending socket; no extra
        # send_text needed (and no "null" frame — see above).
        if data.get("type") == "ping":
            # every ping doubles as a user-presence heartbeat (last_seen_at,
            # throttled) — a live socket is proof of activity
            self._schedule_presence_touch(id(socket))
            return {"type": "pong"}

        # In-band channel re-subscription — the SPA changes the open topic on
        # every navigation; without this the client had to reconnect (a
        # publish-drop window per click). See _handle_resubscribe.
        if data.get("type") == "resubscribe":
            return await self._handle_resubscribe(socket, channels, data)

        socket_id = id(socket)
        socket_data = self._active_subs.get(socket_id, {})
        user_id = socket_data.get("user_id")
        message_type = data.get("type", "message")
        # The URL-injected path is stale after an in-band resubscribe — the
        # stored one always tracks the live subscription set.
        current_path = str(socket_data.get("resource_path") or resource_path)

        # User presence — client-declared Online/Away transitions (the client
        # decides "away" from 15 min without input; only it sees the input
        # events). Broadcast to the shared presence channel.
        if message_type == "presence":
            status = data.get("status")
            if status not in ("online", "away") or not user_id:
                return {"type": "presence", "ok": False}
            from app.domain.realtime.user_presence import record_user_activity

            ok = await record_user_activity(user_id, status, force=True)
            try:
                await channels.wait_published(
                    {"type": "presence.updated", "user_id": user_id, "status": status},
                    "presence:all",
                )
            except Exception:  # noqa: BLE001 — publish failure must not kill the socket
                logger.debug("presence.publish_failed user=%s", user_id, exc_info=True)
            return {"type": "presence", "ok": ok, "status": status}

        target_channels = self._parse_resource_path(current_path)

        # F2: topic presence heartbeat — record viewer, broadcast throttled update
        if message_type == "presence.heartbeat":
            return await self._handle_presence_heartbeat(
                data=data,
                channels=channels,
                socket_id=socket_id,
                socket_data=socket_data,
                user_id=user_id,
                target_channels=target_channels,
            )

        if message_type == "typing":
            is_typing = data.get("is_typing", False)
            event_data = {
                "type": "typing",
                "is_typing": is_typing,
                "user_id": user_id,
            }

            topic_id = data.get("topic_id")
            if topic_id:
                event_data["topic_id"] = topic_id
                stream_id = data.get("stream_id")
                if stream_id:
                    event_data["stream_id"] = stream_id

            for channel in target_channels:
                channels.publish(event_data, channel)

            return event_data

        if message_type == "message":
            response = {
                "type": "message",
                "content": data.get("content"),
                "user_id": user_id,
            }

            if "topic:" in str(target_channels):
                response["topic_id"] = current_path.split("/")[-1]
            if "stream:" in str(target_channels):
                stream_id = current_path.split("/")[1] if len(current_path.split("/")) > 1 else None
                if stream_id:
                    response["stream_id"] = stream_id

            for channel in target_channels:
                channels.publish(response, channel)

            return response

        if message_type == "slash_command":
            command_text = data.get("command", "")
            from app.lib.utils.slash_commands import parse_slash_command

            parsed = parse_slash_command(command_text)

            if parsed:
                response = {
                    "type": "command_result",
                    "command": parsed.command_type,
                    "args": parsed.args,
                    "user_id": user_id,
                }
                for channel in target_channels:
                    channels.publish(response, channel)
                return response

        return {"type": "unknown", "message": "Unknown message type"}

    def _schedule_presence_touch(self, socket_id: int) -> None:
        """Throttled user-presence heartbeat from the client ping loop.

        The client pings every 15s; a live socket is proof of activity, so
        each ping refreshes ``last_seen_at`` (coalesced to ≥45s per user in
        ``record_user_activity``). Fire-and-forget: a presence write must
        never delay the pong answer (10s client force-reconnect window).
        """
        import asyncio

        now = time.monotonic()
        if now - self._last_seen_write.get(socket_id, 0.0) < _PRESENCE_TOUCH_THROTTLE_SECONDS:
            return
        user_id = self._active_subs.get(socket_id, {}).get("user_id")
        if not user_id:
            return
        self._last_seen_write[socket_id] = now

        from app.domain.realtime.user_presence import record_user_activity

        async def _touch() -> None:
            try:
                await record_user_activity(user_id)
            except Exception:  # noqa: BLE001 — background best-effort
                logger.debug("presence.touch_failed user=%s", user_id, exc_info=True)

        # no running loop (defensive) — drop the write silently
        with contextlib.suppress(RuntimeError):
            asyncio.get_running_loop().create_task(_touch())

    async def _handle_presence_heartbeat(
        self,
        *,
        data: dict,
        channels: ChannelsPlugin,
        socket_id: int,
        socket_data: dict,
        user_id: str | None,
        target_channels: list[str],
    ) -> dict:
        """F2: record a viewer heartbeat and publish a throttled presence update."""
        from app.domain.realtime.presence import PRESENCE_TTL_SECONDS, topic_presence

        topic_id = data.get("topic_id")
        # fall back to a topic channel this socket is subscribed to
        if not topic_id:
            for ch in target_channels:
                if ch.startswith("topic:"):
                    topic_id = ch.split(":", 1)[1]
                    break
        if not topic_id or not user_id:
            return {"type": "presence.heartbeat", "ok": False, "reason": "missing topic or user"}

        viewers = topic_presence.heartbeat(
            topic_id,
            user_id,
            name=socket_data.get("user_name"),
            email=socket_data.get("user_email"),
        )
        signature = tuple(v["user_id"] for v in viewers)

        import time as _time

        state = self._presence_state.setdefault(socket_id, {"signature": None, "last_publish": 0.0})
        now = _time.time()
        publish_gap = now - state.get("last_publish", 0.0)
        should_publish = signature != state.get("signature") or publish_gap >= _PRESENCE_MIN_PUBLISH_INTERVAL
        if should_publish:
            event = {"type": "topic.presence.updated", "topic_id": topic_id, "viewers": viewers}
            await channels.wait_published(event, f"topic:{topic_id}")
            for ch in target_channels:
                if ch.startswith("stream:"):
                    await channels.wait_published(event, ch)
            state["signature"] = signature
            state["last_publish"] = now

        return {
            "type": "presence.heartbeat",
            "topic_id": topic_id,
            "viewers": viewers,
            "ttl": PRESENCE_TTL_SECONDS,
        }

    async def on_disconnect(self, socket: WebSocket) -> None:
        """Cleans up per-socket subscription state on disconnect."""
        socket_id = id(socket)

        subs = self._subs.pop(socket_id, None)
        socket_data = self._active_subs.get(socket_id, {})
        if socket_data.get("user_id"):
            # F2: drop this viewer from any topic channels they were watching
            from app.domain.realtime.presence import topic_presence

            channels = getattr(self, "_channels", None)
            for ch in socket_data.get("channels", []):
                if ch.startswith("topic:"):
                    topic_id = ch.split(":", 1)[1]
                    viewers = topic_presence.leave(topic_id, socket_data["user_id"])
                    if channels is not None:
                        # disconnect cleanup must not raise
                        with contextlib.suppress(Exception):
                            await channels.wait_published(
                                {"type": "topic.presence.updated", "topic_id": topic_id, "viewers": viewers},
                                ch,
                            )
            # User presence: when this worker believes the socket was the
            # user's LAST one, broadcast offline immediately (the REST
            # snapshot's 5-min staleness fallback covers crashes/multi-worker
            # residual error). Clients verify a surprising offline via the
            # REST snapshot (the pings of a surviving tab on another worker
            # keep last_seen fresh).
            uid = socket_data.get("user_id")
            if uid:
                remaining = self._user_socket_counts.get(uid, 1) - 1
                if remaining <= 0:
                    self._user_socket_counts.pop(uid, None)
                    if channels is not None:
                        # disconnect cleanup must not raise
                        with contextlib.suppress(Exception):
                            await channels.wait_published(
                                {"type": "presence.updated", "user_id": uid, "status": "offline"},
                                "presence:all",
                            )
                else:
                    self._user_socket_counts[uid] = remaining
        if subs:
            resource_path = self._active_subs.get(socket_id, {}).get("resource_path", "unknown")
            logger.info(
                "Client (ID: %s) disconnected from %s, cleaning up %s subscriptions...",
                socket_id,
                resource_path,
                len(subs),
            )
            for sub_info in subs:
                try:
                    await sub_info["bg_cm"].__aexit__(None, None, None)
                    await sub_info["sub_cm"].__aexit__(None, None, None)
                except Exception:
                    logger.exception("Error cleaning up subscription for %s", sub_info["channel"])

        self._active_subs.pop(socket_id, None)
        self._last_activity.pop(socket_id, None)
        self._presence_state.pop(socket_id, None)
        self._last_seen_write.pop(socket_id, None)
        self._socket_users.pop(socket_id, None)

    async def _subscribe_channel(self, socket: WebSocket, channels: ChannelsPlugin, socket_id: int, channel_name: str) -> dict[str, Any]:
        """Subscribe ONE channel for a socket and register its context
        managers in ``self._subs[socket_id]`` (shared by accept and the
        in-band resubscribe op).
        """
        sub_context_manager = channels.start_subscription(channel_name, history=0)
        subscriber = await sub_context_manager.__aenter__()

        async def send_with_logging(msg: bytes, ch: str = channel_name) -> None:
            # DEBUG, never INFO: this fires on EVERY channel delivery (a busy
            # fanout logged 32k+ full-payload lines/hour in prod 2026-11 —
            # the entire journal, ~4 GB, was this line). INFO is for events,
            # not per-message plumbing.
            logger.debug("Sending to %s: %s", ch, msg)
            await socket.send_text(msg)

        bg_context_manager = subscriber.run_in_background(send_with_logging)
        await bg_context_manager.__aenter__()

        info = {
            "sub_cm": sub_context_manager,
            "bg_cm": bg_context_manager,
            "channel": channel_name,
        }
        self._subs.setdefault(socket_id, []).append(info)
        logger.debug("Client (ID: %s) successfully joined channel: %s", socket_id, channel_name)
        return info

    async def _handle_resubscribe(
        self,
        socket: WebSocket,
        channels: ChannelsPlugin,
        data: dict,
    ) -> dict:
        """In-band channel re-subscription (perf 2026-10-25).

        The omni path embeds the open topic id, so EVERY topic navigation
        used to tear the socket down and re-handshake it — a publish-drop
        window per click plus a ``connected`` refetch wave on the client.
        With this op the client sends the new path on the live socket; the
        handler authorizes it exactly like a fresh connect (fail closed),
        subscribes the NEW channels BEFORE dropping the old ones (zero
        delivery gap), and acks. Any failure leaves the old subscriptions
        intact and answers ``resubscribe_failed`` — the client then falls
        back to the historical reconnect path, so the worst case is today's
        behavior, never a dead socket.
        """
        socket_id = id(socket)
        socket_data = self._active_subs.get(socket_id, {})
        user = self._socket_users.get(socket_id)
        wanted_path = str(data.get("resource_path") or "")
        current_path = socket_data.get("resource_path") or ""

        if not wanted_path or wanted_path == current_path:
            return {
                "type": "resubscribed",
                "resource_path": current_path,
                "channels": socket_data.get("channels", []),
            }
        # fail closed — an unauthenticated (or vanished-user) socket gets no
        # new channels; the client falls back to a reconnect (which would
        # also fail auth, so this matches the connect-time contract)
        if user is None or not getattr(user, "id", None):
            logger.warning("ws.resubscribe_denied path=%s (no authenticated user)", wanted_path)
            return {"type": "resubscribe_failed", "resource_path": wanted_path, "reason": "unauthenticated"}

        old_subs = list(self._subs.get(socket_id, []))
        old_channels = {s["channel"] for s in old_subs}
        try:
            new_channels = self._parse_resource_path(wanted_path)
            new_channels = await self._authorize_channels(new_channels, user)
            if "presence:all" not in new_channels:
                new_channels.append("presence:all")

            # 1) subscribe the NEW channels first — no delivery gap
            added: list[dict[str, Any]] = []
            try:
                for channel_name in new_channels:
                    if channel_name in old_channels:
                        continue  # keep the existing subscription untouched
                    added.append(await self._subscribe_channel(socket, channels, socket_id, channel_name))
            except Exception:
                # roll back just the new subscriptions; old ones stay live
                for info in added:
                    with contextlib.suppress(Exception):
                        await info["bg_cm"].__aexit__(None, None, None)
                        await info["sub_cm"].__aexit__(None, None, None)
                    with contextlib.suppress(ValueError):
                        self._subs.get(socket_id, []).remove(info)
                raise

            # 2) then drop the old channels the new path no longer wants —
            # and leave their topic viewer lists (the reconnect path did
            # this implicitly via on_disconnect; in-band swaps must too,
            # or the old topic shows a stale viewer until the TTL lapses)
            kept: list[dict[str, Any]] = []
            wanted = set(new_channels)
            for info in old_subs:
                if info["channel"] in wanted:
                    kept.append(info)
                    continue
                with contextlib.suppress(Exception):
                    await info["bg_cm"].__aexit__(None, None, None)
                    await info["sub_cm"].__aexit__(None, None, None)
                if info["channel"].startswith("topic:"):
                    await self._leave_topic_presence(socket_id, info["channel"], channels)
            kept.extend(added)
            self._subs[socket_id] = kept
            self._active_subs[socket_id]["resource_path"] = wanted_path
            self._active_subs[socket_id]["channels"] = [s["channel"] for s in kept]
            # the throttle signature described the OLD topic's viewer tuple —
            # reset so the new topic's first heartbeat publishes promptly
            state = self._presence_state.get(socket_id)
            if state is not None:
                state["signature"] = None
                state["last_publish"] = 0.0
            logger.info("ws.resubscribed socket=%s path=%s channels=%s", socket_id, wanted_path, [s["channel"] for s in kept])
            return {"type": "resubscribed", "resource_path": wanted_path, "channels": [s["channel"] for s in kept]}
        except Exception:  # any failure leaves the old subs live (stale, but connected)
            logger.exception("ws.resubscribe_failed path=%s", wanted_path)
            return {"type": "resubscribe_failed", "resource_path": wanted_path}

    async def _leave_topic_presence(self, socket_id: int, channel: str, channels: ChannelsPlugin | None) -> None:
        """Drop this socket's user from a topic's viewer list (mirrors the
        disconnect cleanup for in-band channel swaps; never raises).
        """
        socket_data = self._active_subs.get(socket_id, {})
        user_id = socket_data.get("user_id")
        if not user_id:
            return
        topic_id = channel.split(":", 1)[1]
        try:
            from app.domain.realtime.presence import topic_presence

            viewers = topic_presence.leave(topic_id, user_id)
            if channels is not None:
                with contextlib.suppress(Exception):
                    await channels.wait_published(
                        {"type": "topic.presence.updated", "topic_id": topic_id, "viewers": viewers},
                        channel,
                    )
        except Exception:  # noqa: BLE001 — presence is cosmetic
            logger.debug("ws.resubscribe.presence_leave_failed topic=%s", topic_id, exc_info=True)
