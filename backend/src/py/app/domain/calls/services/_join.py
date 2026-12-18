"""Join flows: topic/stream meeting joins, raids, END MEETING, rings.

``call.active`` doubles as the incoming-call RING on clients, so it is
broadcast ONLY by the join that STARTS the call; joins to an already-live
room stay silent here (counts update via the webhook relay).
"""

from __future__ import annotations

import contextlib
import time
from typing import Any, cast

import structlog
from litestar.exceptions import HTTPException, NotFoundException, PermissionDeniedException
from sqlalchemy import select

from app.db import models as m
from app.domain.bots.services import BotService
from app.domain.calls.services._rooms import room_for_stream, room_for_topic
from app.domain.calls.services._webhooks import CallWebhooksMixin
from app.domain.dms.services import DM_TOPIC_TYPE

# Call-start policy vocabulary (2026-12 Education Edition Phase 2) — the
# single source of truth shared by the stream service, the join gate and
# the schemas. 'any' = everyone may start (default, today's behavior);
# 'hosts' = stream owner + superusers only (DMs exempt at the gate).
CALL_START_POLICY_ANY = "any"
CALL_START_POLICY_HOSTS = "hosts"

logger = structlog.get_logger()


class CallJoinMixin(CallWebhooksMixin):
    """User-facing call flows on top of tokens + rooms + webhooks."""

    #: Valid call_start_policy values (stream column; unknown → 'any').
    CALL_START_POLICIES = (CALL_START_POLICY_ANY, CALL_START_POLICY_HOSTS)

    def _call_start_policy_of(self, stream: m.Stream | None) -> str:
        """The stream's call-start policy ('any' when unresolvable)."""
        policy = getattr(stream, "call_start_policy", "any") if stream is not None else "any"
        return policy if policy in self.CALL_START_POLICIES else "any"

    def _is_call_host(self, stream: m.Stream | None, user: m.User) -> bool:
        """Host = stream owner + superusers ONLY (2026-12 decision — no
        team/co-teacher resolution; keep it dumb and predictable)."""
        if getattr(user, "is_superuser", False):
            return True
        owner_id = getattr(stream, "owner_id", None) if stream is not None else None
        return owner_id is not None and str(owner_id) == str(user.id)

    def ensure_enabled(self) -> None:
        """Calls are optional — join attempts on an unconfigured server 400 cleanly."""
        if not self.settings.livekit_enabled:
            from litestar.exceptions import HTTPException

            raise HTTPException(
                status_code=400,
                detail="Voice calls are not configured on this server (LIVEKIT_URL / API key / secret missing).",
            )

    async def join_topic_call(
        self, topic_id: str, user: m.User, mode: str, *, transcribe_opt_in: bool = False
    ) -> dict[str, Any]:
        self.ensure_enabled()
        # MEETING-ONLY (2026-10 product decision): every call starts and is
        # answered as a meeting (mic + camera + screen share). The request's
        # `mode` field stays for wire compatibility (old clients, legacy
        # `?call=voice` invite links) but is ignored — tokens are always
        # minted as meetings.
        mode = "meeting"
        # The invite link IS the capability: a non-participant holding the
        # DM/topic URL may join the MEETING (see _authorize_topic).
        topic = await self._authorize_topic(topic_id, user, allow_dm_link_join=True)
        room = room_for_topic(str(topic.id))
        # LiveKit's participant list is the truth about whether this join
        # STARTS the call — see the broadcast gate below. `_room_is_ongoing`
        # also covers the media server's 0-participant startup lag (a quick
        # answer must not re-broadcast the ring).
        room_ongoing = await self._room_is_ongoing(room)
        is_dm = getattr(topic, "topic_type", None) == DM_TOPIC_TYPE
        # ── Host-only call start (2026-12 Education Edition, Phase 2) ────
        # Resolved BEFORE any token/announcement work: when the policy
        # refuses a start, the caller gets HTTP 200 {waiting: true, ...}
        # with NO token — the client shows a waiting pill and flips to a
        # Join affordance when the host's `call.active` lands. NEVER a
        # 403 (nothing to leak). DMs are exempt: both sides may start a
        # conversation. Hosts = owner + superusers only.
        if not room_ongoing and not is_dm:
            stream_row = await self.session.get(m.Stream, topic.stream_id)
            if self._call_start_policy_of(stream_row) == "hosts" and not self._is_call_host(stream_row, user):
                label = await self._topic_call_label(topic, viewer_id=str(user.id))
                return {
                    "room": room,
                    "token": "",
                    "ws_url": self.settings.LIVEKIT_URL,
                    "identity": f"user-{user.id}",
                    "mode": mode,
                    "topic_id": str(topic.id),
                    "stream_id": str(topic.stream_id),
                    "waiting": True,
                    "label": label,
                    "transcription_enabled": False,
                    "transcription_language": "",
                    "meeting_message_id": None,
                    "meeting_topic_id": None,
                }
        # Transcription OPT-IN, PER JOIN (2026-11-12 user ask: "disable
        # automatic transcription on start"): the sf-transcriber dispatch
        # rides the token only when the CLIENT explicitly opted in on THIS
        # join (the dock CC toggle's rejoin) AND the meeting place still
        # consents — the same flag the ingestion gate reads. A consent flag
        # left on by a past recording or CC toggle must never auto-spawn
        # the worker on a fresh call: the response below reports the actual
        # dispatch decision, so the UI seeds CC-off at start.
        transcribe = transcribe_opt_in and bool(getattr(topic, "transcription_enabled", False))
        # WHICH language this place transcribes in — the dock's language
        # dialog persists it; the worker's state check + the recording
        # pipeline map it to the audio.cpp model (burmese for 'my').
        transcribe_language = str(getattr(topic, "transcription_language", "") or "")
        token = self.mint_token(room, user, mode, transcribe=transcribe)
        stream_name = await self._stream_name(topic.stream_id)
        # "Where is this call?" label for the notification bell and refresh
        # surfaces: the topic subject for sprint topics, the OTHER
        # participant's name for DMs (uuid-pair subjects are meaningless to
        # humans). DM rings are per-recipient so each side sees the peer.
        label = await self._topic_call_label(topic, viewer_id=str(user.id))
        # Grouping context so receivers can list several concurrent calls
        # under their stream ("Active calls — where do I join?").
        # dict[str, Any]: the payload is forwarded verbatim via **extra below.
        group_ctx: dict[str, Any] = {"stream_name": stream_name, "is_dm": is_dm}
        # ⚠️ Scalars for the start-join path, captured BEFORE the announcement
        # post (it COMMITS — house rule: commits expire instances on sessions
        # without expire_on_commit=False → MissingGreenlet if read after).
        actor_id_s = str(user.id)
        actor_name = user.name or user.email
        topic_id_s = str(topic.id)
        stream_id_s = str(topic.stream_id)
        identity = f"user-{actor_id_s}"
        # DM ring recipients + their viewer-relative labels — the label
        # helper reads topic attributes, so it must run pre-commit too.
        dm_labels: dict[str, str] = (
            {
                rid: await self._topic_call_label(topic, viewer_id=rid)
                for rid in {str(topic.reporter_id), str(topic.assignee_id)}
            }
            if is_dm
            else {}
        )
        # ⚠️ `call.active` doubles as the incoming-call RING on clients, so
        # it is broadcast ONLY by the join that STARTS the call. A join to
        # an already-live room stays silent here — every late joiner used
        # to re-ring the whole audience. Ongoing-room joins still mint a
        # token and work normally; counts update via the
        # `participant_joined` webhook's `call.participants` relay. The
        # participants lookup failing open (→ [] → broadcast) is
        # deliberate: a possibly-extra ring beats a missed call.
        meeting_message_id: str | None = None
        meeting_topic_id: str | None = None
        if not room_ongoing:
            # ⚠️ DM PRIVACY (2026-10 "admins get rung for other people's DM
            # calls"): the holder stream channel must NEVER carry DM call
            # events — omni authorization admits SUPERUSERS and the holder
            # stream's owner onto `stream:{id}` of that hidden container, so
            # the stream copy here rang every admin for meetings between two
            # people they are not involved with. DM rings ride the topic
            # channel (DM participants only) plus the per-recipient personal
            # copies below; non-DM topic calls keep the stream-channel badge
            # copy for members who never opened the topic.
            active_channels = (
                [f"topic:{topic_id_s}"]
                if is_dm
                else [f"topic:{topic_id_s}", f"stream:{stream_id_s}"]
            )
            # ⭐ MEETING-START ANNOUNCEMENT: the join that flips an empty
            # room live posts ONE Sprinty message into the meeting place's
            # channel — the topic itself (DMs included: the private thread
            # reaches only its two participants) — with a relative
            # click-to-join link. This COMMITS (the bot row + message ride
            # one transaction), so it must stay above every post-commit
            # instance read; the scalars above were captured up-front.
            await self._post_call_start_announcement(
                topic_id=topic_id_s,
                room=room,
                mode=mode,
                actor_id=actor_id_s,
                actor_name=actor_name,
                label=label,
                href=f"/streams/{stream_id_s}/topics/{topic_id_s}?call=meeting",
            )
            # The just-posted announcement is the room's newest — resolve it
            # through the SAME query late joiners hit, so the response and
            # the ring payload carry the ONE reply anchor.
            meeting_message_id, meeting_topic_id = await self._latest_call_start_anchor(room)
            await self._broadcast_call_active(
                room,
                channels=active_channels,
                mode=mode,
                topic_id=topic_id_s,
                stream_id=stream_id_s,
                actor_id=actor_id_s,
                actor_name=actor_name,
                label=label,
                meeting_message_id=meeting_message_id,
                meeting_topic_id=meeting_topic_id,
                **group_ctx,
            )
            if not is_dm:
                # Badge copy to every stream participant's personal channel:
                # team members / public viewers who never subscribed have no
                # stream:{id} in their socket path, so without this they never
                # learn a topic call went live (sidebar icon, header pill).
                # `direct: false` = state only, never a ring.
                participant_ids = await self._stream_participant_ids(stream_id_s)
                personal = [f"user:{pid}" for pid in participant_ids if str(pid) != actor_id_s]
                if personal:
                    await self._broadcast_call_active(
                        room,
                        channels=personal,
                        mode=mode,
                        topic_id=topic_id_s,
                        stream_id=stream_id_s,
                        actor_id=actor_id_s,
                        actor_name=actor_name,
                        label=label,
                        meeting_message_id=meeting_message_id,
                        meeting_topic_id=meeting_topic_id,
                        **group_ctx,
                    )
            if is_dm:
                # DM privacy: the hidden holder-stream channel reaches nobody,
                # so ring the two participants' personal channels directly —
                # their omni sockets always carry `user:{id}`, wherever they
                # are in the app. `direct: true` tells clients this copy is
                # for THEM (ring), while topic/stream copies only badge.
                # One broadcast per recipient so the label is viewer-relative.
                for recipient_id, recipient_label in dm_labels.items():
                    await self._broadcast_call_active(
                        room,
                        channels=[f"user:{recipient_id}"],
                        mode=mode,
                        topic_id=topic_id_s,
                        stream_id=stream_id_s,
                        actor_id=actor_id_s,
                        actor_name=actor_name,
                        direct=True,
                        label=recipient_label,
                        meeting_message_id=meeting_message_id,
                        meeting_topic_id=meeting_topic_id,
                        **group_ctx,
                    )
        else:
            # LATE JOINER: the room is already live — no second announcement,
            # but the response still carries the existing reply anchor so
            # the dock can offer "reply to the call announcement" in-thread.
            meeting_message_id, meeting_topic_id = await self._latest_call_start_anchor(room)
        # Classroom edition (2026-12): joining a LESSON's own call room IS
        # attendance. Idempotent (earliest join wins), no-op for topics
        # without a classroom_lesson row, and deliberately AFTER the scalars
        # above (record_join COMMITS — expired-instance reads would
        # MissingGreenlet here).
        await self._record_classroom_join("topic", topic_id_s, user.id)
        # Egress autostart (2026-12 Education Edition): classroom orgs with
        # `recording_autostart` record the lesson from the FIRST join —
        # server-side, best-effort (never fails the join). Only on the
        # start-join: an ongoing-room join must not restart an active egress.
        if not room_ongoing:
            await self.maybe_autostart_recording(topic_id_s, stream_id_s)
        return {
            "room": room,
            "token": token,
            "ws_url": self.settings.LIVEKIT_URL,
            "identity": identity,
            "mode": mode,
            "topic_id": topic_id_s,
            "stream_id": stream_id_s,
            "transcription_enabled": transcribe,
            "transcription_language": transcribe_language,
            "meeting_message_id": meeting_message_id,
            "meeting_topic_id": meeting_topic_id,
        }

    async def join_stream_call(
        self, stream_id: str, user: m.User, mode: str, *, transcribe_opt_in: bool = False
    ) -> dict[str, Any]:
        self.ensure_enabled()
        # MEETING-ONLY — see join_topic_call: lobby joins are meetings too.
        mode = "meeting"
        stream = await self._authorize_stream(stream_id, user)
        room = room_for_stream(str(stream.id))
        # Same ring gate as the topic flow: only the join that STARTS the
        # lobby call broadcasts `call.active` (joins to an ongoing lobby
        # must not re-ring its audience).
        room_ongoing = await self._room_is_ongoing(room)
        # ── Host-only call start, lobby flavor (Phase 2): the stream row is
        # already authorized — resolve its policy BEFORE the lobby select or
        # any token work. Same waiting shape as the topic join.
        if not room_ongoing and self._call_start_policy_of(stream) == "hosts" and not self._is_call_host(stream, user):
            return {
                "room": room,
                "token": "",
                "ws_url": self.settings.LIVEKIT_URL,
                "identity": f"user-{user.id}",
                "mode": mode,
                "stream_id": str(stream.id),
                "topic_id": None,
                "waiting": True,
                "label": (stream.name or "").strip(),
                "transcription_enabled": False,
                "transcription_language": "",
                "meeting_message_id": None,
                "meeting_topic_id": None,
            }
        # LOBBIES TRANSCRIBE TOO (2026-10 user ask) — but also PER JOIN now
        # (2026-11-12): explicit client opt-in AND the lobby topic's consent
        # flag; a stale flag alone never auto-dispatches on a call start.
        lobby = (
            (
                await self.session.execute(
                    select(m.Topic).where(
                        m.Topic.stream_id == str(stream.id),
                        m.Topic.topic_type == "lobby",
                    )
                )
            )
            .scalars()
            .first()
        )
        transcribe = transcribe_opt_in and bool(
            lobby is not None and getattr(lobby, "transcription_enabled", False)
        )
        token = self.mint_token(room, user, mode, transcribe=transcribe)
        stream_name = (stream.name or "").strip()
        # dict[str, Any]: the payload is forwarded verbatim via **extra below.
        group_ctx: dict[str, Any] = {"stream_name": stream_name, "is_dm": False}
        # ⚠️ Scalars captured BEFORE the announcement post (it COMMITS —
        # see join_topic_call: commits expire instances on sessions without
        # expire_on_commit=False).
        actor_id_s = str(user.id)
        actor_name = user.name or user.email
        stream_id_s = str(stream.id)
        identity = f"user-{actor_id_s}"
        lobby_id_s = str(lobby.id) if lobby is not None else None
        transcribe_language = str(getattr(lobby, "transcription_language", "") or "") if lobby is not None else ""
        meeting_message_id: str | None = None
        meeting_topic_id: str | None = None
        if not room_ongoing:
            if lobby is not None:
                # ⭐ MEETING-START ANNOUNCEMENT into the stream's LOBBY topic
                # (the lobby chat IS the meeting place's channel) — skipped
                # gracefully when the stream has no lobby row. Relative
                # link: the dashboard layout auto-joins + strips
                # `?call=meeting` on whatever origin renders it.
                await self._post_call_start_announcement(
                    topic_id=lobby_id_s,
                    room=room,
                    mode=mode,
                    actor_id=actor_id_s,
                    actor_name=actor_name,
                    label=stream_name,
                    href=f"/streams/{stream_id_s}?call=meeting",
                )
            # Start joiner AND late joiner both resolve the room's reply
            # anchor here — the just-posted row is the newest for a start.
            meeting_message_id, meeting_topic_id = await self._latest_call_start_anchor(room)
            await self._broadcast_call_active(
                room,
                channels=[f"stream:{stream_id_s}"],
                mode=mode,
                stream_id=stream_id_s,
                actor_id=actor_id_s,
                actor_name=actor_name,
                label=stream_name,
                meeting_message_id=meeting_message_id,
                meeting_topic_id=meeting_topic_id,
                **group_ctx,
            )
            # Same badge copies as topic calls: unsubscribed participants
            # (team members / public viewers) have no stream:{id} socket path.
            participant_ids = await self._stream_participant_ids(stream_id_s)
            personal = [f"user:{pid}" for pid in participant_ids if str(pid) != actor_id_s]
            if personal:
                await self._broadcast_call_active(
                    room,
                    channels=personal,
                    mode=mode,
                    stream_id=stream_id_s,
                    actor_id=actor_id_s,
                    actor_name=actor_name,
                    label=stream_name,
                    meeting_message_id=meeting_message_id,
                    meeting_topic_id=meeting_topic_id,
                    **group_ctx,
                )
        else:
            # LATE JOINER: the lobby call is already live — no second
            # announcement; still resolve the existing reply anchor.
            meeting_message_id, meeting_topic_id = await self._latest_call_start_anchor(room)
        return {
            "room": room,
            "token": token,
            "ws_url": self.settings.LIVEKIT_URL,
            "identity": identity,
            "mode": mode,
            "stream_id": stream_id_s,
            # The lobby topic IS the meeting place: transcripts/recordings
            # file under it and the opt-in toggle targets it.
            "topic_id": lobby_id_s,
            "transcription_enabled": transcribe,
            "transcription_language": transcribe_language,
            "meeting_message_id": meeting_message_id,
            "meeting_topic_id": meeting_topic_id,
        }

    async def _record_classroom_join(self, scope: str, resource_id: str, user_id: Any) -> None:
        """Classroom edition (2026-12 consolidation): joining a LESSON's own
        call room IS attendance. Only topic rooms count — the lesson topic
        owns the meeting (``sf-topic-{id}``), and only when a
        ``classroom_lesson`` row exists (the meeting time). Best-effort:
        a classroom hiccup must never fail a call join.
        """
        try:
            if scope != "topic":
                return
            from app.domain.classroom.services.attendance import AttendanceService

            lesson = (
                await self.session.execute(
                    select(m.ClassroomLesson).where(m.ClassroomLesson.topic_id == str(resource_id))
                )
            ).scalar_one_or_none()
            if lesson is None:
                return
            await AttendanceService(session=self.session).record_join(str(resource_id), user_id)
            await logger.adebug("classroom.join_recorded", topic_id=str(resource_id))
        except Exception as exc:  # noqa: BLE001 — attendance is best-effort
            await logger.awarning("classroom.join_hook_failed", error=str(exc)[:200])

    async def raid_stream_call(self, stream_id: str, user: m.User, mode: str) -> dict[str, Any]:
        """Raid call — ring EVERYONE subscribed to the stream lobby.

        Works with or without LiveKit: the ring (realtime `call.raid` event
        on `stream:{id}` + desktop notifications for every participant) is
        pure SprintFlow, so the call button functions on unconfigured
        deployments too. Joining the actual LiveKit room is only possible
        when calls are configured (the event carries `calls_enabled` so
        receivers know whether a Join can connect media).

        Recipients = stream subscribers ∪ members of assigned teams — the
        same audience as `sprint.started` — minus the initiator.
        """
        stream = await self._authorize_stream(stream_id, user)
        # MEETING-ONLY — raids ring people into meetings too, so the ring
        # event / notification wording says "meeting" regardless of what
        # the initiator's client passed.
        mode = "meeting"
        calls_enabled = self.settings.livekit_enabled
        actor_name = user.name or user.email
        room = room_for_stream(str(stream.id))

        if self.channels is not None:
            await self.channels.wait_published(
                {
                    "type": "call.raid",
                    "stream_id": str(stream.id),
                    "actor_id": str(user.id),
                    "actor_name": actor_name,
                    "mode": mode,
                    "calls_enabled": calls_enabled,
                    "room": room,
                    # Human-readable place for the desktop popup body
                    # ("A meeting call was started in the <stream> lobby") —
                    # the raid popup previously fell back to a generic line
                    # because this event carried no name.
                    "stream_name": stream.name,
                },
                f"stream:{stream.id}",
            )

        notified = 0
        from app.domain.notifications.services import NotificationService
        from app.domain.streams.services.subscriptions import (
            StreamSubscriptionService,
        )

        subscription_service = StreamSubscriptionService(session=self.session)
        participant_ids = await subscription_service.participant_ids(stream.id)
        if participant_ids:
            notification_service = NotificationService(session=self.session)
            created = await notification_service.notify(
                self.channels,
                recipient_ids=participant_ids,
                actor_id=user.id,
                type="call_raid",
                title=f"🔊 {actor_name} is raid-calling {stream.name}",
                body=(
                    f"{'Voice' if mode == 'voice' else 'Meeting'} call rung in the "
                    f"{stream.name} lobby — everyone subscribed was pinged."
                ),
                resource_type="stream",
                resource_id=stream.id,
                stream_id=stream.id,
            )
            notified = len(created)

        await logger.ainfo(
            "calls.raid",
            stream_id=str(stream.id),
            actor_id=str(user.id),
            mode=mode,
            notified=notified,
            calls_enabled=calls_enabled,
        )
        return {
            "stream_id": str(stream.id),
            "notified": notified,
            "calls_enabled": calls_enabled,
            "room": room,
            "mode": mode,
        }

    # ── direct nudge (2026-12 user profile cards) ─────────────────────────

    # In-memory nudge throttle: (actor_id, target_id) → last epoch ms.
    # One ring per pair per 10s — a double-click must not double-ring.
    _nudge_at: dict[tuple[str, str], float] = {}
    NUDGE_THROTTLE_MS = 10_000

    async def nudge_user(
        self, target_id: str, user: m.User, stream_id: str | None = None
    ) -> dict[str, Any]:
        """NUDGE — a DIRECT raid ring to ONE user (profile-card action).

        The raid ring (`call.raid`) is normally stream-scoped and arrives on
        the subscribed `stream:{id}` channels; a nudge publishes the SAME
        event shape on the TARGET's personal `user:{id}` channel (every
        authenticated socket subscribes to exactly its own), carrying
        ``direct: true`` so clients render the urgent ring + banner even
        with no stream context. Works with or without LiveKit exactly like
        a raid — `calls_enabled` tells the receiver whether Join can
        connect media.

        An optional `stream_id` (the surface the nudge was fired from)
        rides along so the banner can offer Join; it is access-CHECKED
        against the CALLER (never leak a stream name to someone who cannot
        see it). The hidden DM host stream is refused like every other
        `_authorize_stream` caller — nudge from a DM passes no stream.
        """
        now = time.monotonic() * 1000
        pair = (str(user.id), str(target_id))
        last = self._nudge_at.get(pair)
        if last is not None and now - last < self.NUDGE_THROTTLE_MS:
            raise HTTPException(
                status_code=429, detail="You already nudged this user — give them a moment."
            )

        target = await self.session.get(m.User, cast("UUID", target_id))
        if target is None or not target.is_active or target.is_bot:
            raise NotFoundException(detail="User not found.")
        if str(target.id) == str(user.id):
            raise HTTPException(status_code=400, detail="You cannot nudge yourself.")

        stream_name: str | None = None
        room: str | None = None
        if stream_id:
            stream = await self._authorize_stream(stream_id, user)
            stream_name = stream.name
            room = room_for_stream(str(stream.id))

        self._nudge_at[pair] = now
        # Bound the throttle map (long-lived workers): drop stale entries.
        for key in [k for k, v in self._nudge_at.items() if now - v > 60_000]:
            self._nudge_at.pop(key, None)

        actor_name = user.name or user.email
        calls_enabled = self.settings.livekit_enabled
        if self.channels is not None:
            await self.channels.wait_published(
                {
                    "type": "call.raid",
                    "direct": True,
                    "target_id": str(target.id),
                    "actor_id": str(user.id),
                    "actor_name": actor_name,
                    "mode": "meeting",
                    "calls_enabled": calls_enabled,
                    "room": room,
                    "stream_id": str(stream.id) if stream_id else None,
                    "stream_name": stream_name,
                },
                f"user:{target.id}",
            )

        from app.domain.notifications.services import NotificationService

        notification_service = NotificationService(session=self.session)
        if stream_name:
            title = f"🔊 {actor_name} is raid-calling {stream_name}"
            body = "A direct raid ring — join the lobby or open SprintFlow."
        else:
            title = f"🔔 {actor_name} nudged you"
            body = "A direct ring to get your attention."
        await notification_service.notify(
            self.channels,
            recipient_ids=[target.id],
            actor_id=user.id,
            type="call_raid",
            title=title,
            body=body,
            resource_type="stream" if stream_id else "user",
            resource_id=stream.id if stream_id else target.id,
            stream_id=stream.id if stream_id else None,
        )

        await logger.ainfo(
            "calls.nudge",
            target_id=str(target.id),
            actor_id=str(user.id),
            stream_id=stream_id,
            calls_enabled=calls_enabled,
        )
        return {
            "target_id": str(target.id),
            "direct": True,
            "notified": 1,
            "calls_enabled": calls_enabled,
            "stream_id": str(stream.id) if stream_id else None,
            "stream_name": stream_name,
        }

    # ── meeting-start announcement + reply anchor ──────────────────────────

    async def _post_call_start_announcement(
        self,
        *,
        topic_id: str,
        room: str,
        mode: str,
        actor_id: str,
        actor_name: str,
        label: str,
        href: str,
    ) -> None:
        """Sprinty announces a just-started meeting in its place's channel.

        ONE bot message into the meeting place's topic — the topic itself
        for topic calls (DMs included: the private thread's channel reaches
        only its two participants; no stream-channel copy is ever added for
        DMs) and the stream's LOBBY for lobby calls. The row carries
        ``meta.kind='call_started'`` + the room so every joiner — the
        starter and late ones alike — can resolve the reply anchor
        (``_latest_call_start_anchor``). The link is RELATIVE: it resolves
        against whichever web origin renders it (never an absolute
        settings.APP_URL).

        Commit semantics: ``post_message`` flushes but does NOT commit
        (``commit=False``) because it has no ``meta`` parameter — the
        annotation rides the SAME transaction: set meta on the flushed row,
        then commit exactly once. Callers must not hold pre-call ORM
        attribute reads past this point (see the scalar captures above).

        Best-effort: a failure (missing bot row, DB hiccup, inert session)
        must NEVER break the join itself — the token is already minted, so
        the announcement is skipped with a warning and the anchor fields
        degrade to None (same contract as the webhook relays — "events
        must never break requests").
        """
        content = (
            f"📞 **Meeting call started** by {actor_name} in **{label}**\n\n"
            f"[🎧 Join the meeting]({href})"
        )
        try:
            bot_service = BotService(self.session)
            message = await bot_service.post_message(
                topic_id,
                content,
                channels=self.channels,
                commit=False,
            )
            if message is None:
                return
            message.meta = {"kind": "call_started", "room": room, "mode": mode, "actor_id": actor_id}
            await self.session.commit()
        except Exception as e:  # noqa: BLE001 — the announcement is cosmetic
            await logger.awarning(
                "calls.announcement_failed", topic_id=topic_id, room=room, error=str(e)[:200]
            )
            # leave the request session usable — never poison the join path
            with contextlib.suppress(Exception):
                await self.session.rollback()

    async def _latest_call_start_anchor(self, room: str) -> tuple[str | None, str | None]:
        """``(meeting_message_id, meeting_topic_id)`` of the room's newest
        call-started announcement — the thread reply anchor for joiners.

        Runs for the STARTING join (the just-posted row is the newest) and
        for every late joiner (the room's existing anchor; ``(None, None)``
        until the first announcement exists). UUIDv7 ids are time-ordered,
        so ``id DESC LIMIT 1`` is the newest; ``meta`` is JSONB probed via
        the ``->>`` operators. Column tuples only — no ORM instances, so
        this is safe after the announcement's commit.
        """
        stmt = (
            select(m.Message.id, m.Message.topic_id)
            .where(
                m.Message.meta["kind"].as_string() == "call_started",
                m.Message.meta["room"].as_string() == room,
            )
            .order_by(m.Message.id.desc())
            .limit(1)
        )
        row = (await self.session.execute(stmt)).first()
        if not row:  # None OR an empty row — unpackable either way
            return None, None
        # positional unpack (a Row IS a tuple) — survives NULL-free fakes too
        message_id, anchor_topic_id = row
        return str(message_id), str(anchor_topic_id)

    async def _broadcast_call_active(
        self,
        room: str,
        *,
        channels: list[str],
        mode: str,
        actor_id: str = "",
        actor_name: str = "",
        direct: bool = False,
        label: str = "",
        **extra: Any,
    ) -> None:
        """Announce the call on the resource channels so the UI badges it.

        `actor_id`/`actor_name` let receivers decide whether to ring (own
        calls never ring back at the initiator); `direct=True` marks the
        user-channel copies that should ring regardless of view context.
        `label` names the calling place (topic subject / stream name / DM
        peer) so the notification bell can show WHERE the call is.
        `stream_name`/`is_dm` let receivers group several concurrent calls
        by stream ("where do I join?").
        """
        event = {
            "type": "call.active",
            "room": room,
            "mode": mode,
            "actor_id": actor_id,
            "actor_name": actor_name,
            "direct": direct,
            "label": label,
            **extra,
        }
        if self.channels is None:
            return
        for channel in channels:
            await self.channels.wait_published(event, channel)
        await logger.adebug("call.active broadcast", room=room, channels=channels)

    async def end_call(self, scope: str, resource_id: str, user: m.User) -> dict[str, Any]:
        """END MEETING — hang up the call for EVERY participant.

        Authorization: superusers may end any live call; everyone else
        must BE in the room and be its earliest-joined participant (the
        meeting caller — the person whose join created the room). A caller
        who left loses the button, exactly like a real meeting host.

        Mechanics: LiveKit DeleteRoom force-disconnects every participant
        (their clients see RoomEvent.Disconnected → dock teardown) and
        fires `room_finished` → the webhook relays `call.ended`. We relay
        an explicit `call.ended` ourselves too, so indicators clear even
        if the webhook is slow, and DM rings die on the personal channels.
        """
        self.ensure_enabled()
        if scope == "topic":
            # Link-joiners who are IN the room may end it too (the client
            # shows End to the earliest-joined participant); the real gate
            # is the room-membership + earliest-joiner check below.
            topic = await self._authorize_topic(resource_id, user, allow_dm_link_join=True)
            room = room_for_topic(str(topic.id))
            str(topic.stream_id)
        elif scope == "stream":
            stream = await self._authorize_stream(resource_id, user)
            room = room_for_stream(str(stream.id))
            str(stream.id)
        else:
            raise NotFoundException(detail="Unknown call scope.")

        participants = await self._list_room_participants(room)
        is_superuser = bool(getattr(user, "is_superuser", False))
        if not is_superuser:
            me = f"user-{user.id}"
            mine = next((p for p in participants if p.get("identity") == me), None)
            if mine is None:
                raise PermissionDeniedException(detail="Only the meeting caller (or an admin) can end this call.")

            def _joined(p: dict[str, Any]) -> tuple[int, str]:
                # twirp encodes int64 as a JSON string — parse defensively
                try:
                    at = int(float(p.get("joinedAt") or 0))
                except (TypeError, ValueError):
                    at = 0
                return (at, str(p.get("identity") or ""))

            earliest = min(participants, key=_joined, default=None)
            if earliest is None or earliest.get("identity") != me:
                raise PermissionDeniedException(detail="Only the meeting caller (or an admin) can end this call.")

        # force-disconnect everyone (room_finished webhook follows)
        try:
            await self._delete_livekit_room(room)
        except Exception as e:  # noqa: BLE001
            await logger.awarning("calls.delete_room_failed", room=room, error=str(e)[:200])

        # immediate indicator cleanup — don't wait for the webhook round-trip
        ended_event = {
            "type": "call.ended",
            "room": room,
            "ended_by": user.name or user.email,
            "ended_by_id": str(user.id),
        }
        if self.channels is not None:
            channels = await self._ended_relay_channels(scope, resource_id)
            for channel in channels:
                await self.channels.wait_published(ended_event, channel)

        await logger.ainfo(
            "calls.ended",
            room=room,
            scope=scope,
            ended_by=str(user.id),
            participants=len(participants),
        )
        return {"room": room, "ended": True, "participants": len(participants)}
