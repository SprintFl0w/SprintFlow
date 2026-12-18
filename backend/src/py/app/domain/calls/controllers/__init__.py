"""Calls controllers — LiveKit voice calls and meetings.

- POST /api/calls/topic/{topic_id}/join    — sprint-topic / DM call join
- POST /api/calls/stream/{stream_id}/join  — stream lobby call join
- GET  /api/calls/active                   — live rooms (badge refresh)
- POST /api/calls/webhook                  — LiveKit server webhook receiver
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from litestar import Controller, Request, get, post
from litestar.params import Body

from app.db import models as m
from app.domain.calls.deps import provide_call_service
from app.domain.calls.schemas import (
    ActiveCall,
    CallEndResponse,
    CallJoinRequest,
    CallsConfig,
    CallSession,
    CallWebhookRequest,
    NudgeResponse,
    NudgeUserRequest,
    RaidCallResponse,
    RecordingState,
)
from app.domain.calls.services import CallService


class CallController(Controller):
    """LiveKit voice calls and meetings."""

    tags = ["Calls"]
    dependencies = {"call_service": provide_call_service}

    @post(operation_id="JoinTopicCall", path="/api/calls/topic/{topic_id:uuid}/join")
    async def join_topic_call(
        self,
        call_service: CallService,
        topic_id: UUID,
        current_user: m.User,
        data: CallJoinRequest = Body(default=CallJoinRequest()),
    ) -> CallSession:
        """Join (or start) a call anchored to a topic — sprint topics and DMs.

        `mode` gates what participants may publish server-side: `voice` allows
        the microphone only, `meeting` adds camera and screen share.
        """
        session = await call_service.join_topic_call(
            str(topic_id), current_user, data.mode, transcribe_opt_in=data.transcribe_opt_in
        )
        return CallSession(**session)

    @post(operation_id="JoinStreamCall", path="/api/calls/stream/{stream_id:uuid}/join")
    async def join_stream_call(
        self,
        call_service: CallService,
        stream_id: UUID,
        current_user: m.User,
        data: CallJoinRequest = Body(default=CallJoinRequest()),
    ) -> CallSession:
        """Join (or start) a call anchored to a stream lobby."""
        session = await call_service.join_stream_call(
            str(stream_id), current_user, data.mode, transcribe_opt_in=data.transcribe_opt_in
        )
        return CallSession(**session)

    @post(operation_id="RaidStreamCall", path="/api/calls/stream/{stream_id:uuid}/raid")
    async def raid_stream_call(
        self,
        call_service: CallService,
        stream_id: UUID,
        current_user: m.User,
        data: CallJoinRequest = Body(default=CallJoinRequest()),
    ) -> RaidCallResponse:
        """Raid call — ring everyone subscribed to the stream lobby.

        Broadcasts a realtime `call.raid` event on the stream channel and
        desktop-notifies every participant (subscribers ∪ assigned-team
        members), initiator excluded. Works even when LiveKit is NOT
        configured — `calls_enabled` in the response tells clients whether
        a Join can connect real media or only open the lobby.
        """
        result = await call_service.raid_stream_call(str(stream_id), current_user, data.mode)
        return RaidCallResponse(**result)

    @post(operation_id="NudgeUser", path="/api/calls/user/{user_id:uuid}/nudge")
    async def nudge_user(
        self,
        call_service: CallService,
        user_id: UUID,
        current_user: m.User,
        data: NudgeUserRequest = Body(default=NudgeUserRequest()),
    ) -> NudgeResponse:
        """NUDGE — a DIRECT raid ring to ONE user (profile-card action).

        Publishes the urgent `call.raid` event on the TARGET's personal
        `user:{id}` channel (ring + banner wherever they are in the app)
        and desktop-notifies them. Works with or without LiveKit exactly
        like a stream raid. Throttled to one ring per caller+target per
        10s. The optional `stream_id` is access-checked against the
        CALLER and only shapes the banner's Join offer.
        """
        result = await call_service.nudge_user(
            str(user_id), current_user, str(data.stream_id) if data.stream_id else None
        )
        return NudgeResponse(**result)

    @post(operation_id="EndTopicCall", path="/api/calls/topic/{topic_id:uuid}/end")
    async def end_topic_call(
        self,
        call_service: CallService,
        topic_id: UUID,
        current_user: m.User,
    ) -> CallEndResponse:
        """END MEETING — hang up a topic/DM call for EVERY participant.

        Only the meeting caller (the room's earliest-joined participant)
        or a superuser may end it; everyone else gets 403. The LiveKit
        room is deleted (all clients disconnect) and `call.ended` is
        relayed immediately so every indicator clears.
        """
        result = await call_service.end_call("topic", str(topic_id), current_user)
        return CallEndResponse(**result)

    @post(operation_id="EndStreamCall", path="/api/calls/stream/{stream_id:uuid}/end")
    async def end_stream_call(
        self,
        call_service: CallService,
        stream_id: UUID,
        current_user: m.User,
    ) -> CallEndResponse:
        """END MEETING — hang up a stream-lobby call for EVERY participant."""
        result = await call_service.end_call("stream", str(stream_id), current_user)
        return CallEndResponse(**result)

    # ── server-side recording (2026-12 Education Edition) ────────────────
    # ⚠️ Per-scope routes (like join/end): `{scope}` as a path param is a
    # reserved Litestar name and 500s the route table at boot.

    @post(operation_id="StartTopicCallRecording", path="/api/calls/topic/{topic_id:uuid}/recording/start")
    async def start_topic_recording(
        self,
        call_service: CallService,
        topic_id: UUID,
        current_user: m.User,
    ) -> RecordingState:
        """Start a server-side egress recording on this call (HOST-ONLY).

        Hosts = the stream owner + superusers. Records the teacher's mic +
        screen share ONLY — students are never recorded. The finished file
        lands on the meeting place as a topic attachment and transcribes
        through the normal pipeline. DMs are never recordable."""
        result = await call_service.start_recording("topic", str(topic_id), current_user)
        return RecordingState(**result)

    @post(operation_id="StartStreamCallRecording", path="/api/calls/stream/{stream_id:uuid}/recording/start")
    async def start_stream_recording(
        self,
        call_service: CallService,
        stream_id: UUID,
        current_user: m.User,
    ) -> RecordingState:
        """Start recording a stream-lobby call (HOST-ONLY)."""
        result = await call_service.start_recording("stream", str(stream_id), current_user)
        return RecordingState(**result)

    @post(operation_id="StopTopicCallRecording", path="/api/calls/topic/{topic_id:uuid}/recording/stop")
    async def stop_topic_recording(
        self,
        call_service: CallService,
        topic_id: UUID,
        current_user: m.User,
    ) -> RecordingState:
        """Stop the active egress recording on this call (HOST-ONLY)."""
        result = await call_service.stop_recording("topic", str(topic_id), current_user)
        return RecordingState(**result)

    @post(operation_id="StopStreamCallRecording", path="/api/calls/stream/{stream_id:uuid}/recording/stop")
    async def stop_stream_recording(
        self,
        call_service: CallService,
        stream_id: UUID,
        current_user: m.User,
    ) -> RecordingState:
        """Stop recording a stream-lobby call (HOST-ONLY)."""
        result = await call_service.stop_recording("stream", str(stream_id), current_user)
        return RecordingState(**result)

    @get(operation_id="GetCallsConfig", path="/api/calls/config")
    async def get_calls_config(self, call_service: CallService) -> CallsConfig:
        """Whether voice calls are configured (the UI hides call buttons when not)."""
        return CallsConfig(
            enabled=call_service.settings.livekit_enabled,
            ws_url=call_service.settings.LIVEKIT_URL,
            # getattr: lightweight stubs (tests) may not carry the egress mixin
            recording_enabled=bool(getattr(call_service, "egress_enabled", False)),
        )

    @get(operation_id="ListActiveCalls", path="/api/calls/active")
    async def list_active_calls(
        self,
        call_service: CallService,
        current_user: m.User,
        # ⚠️ NOT named `scope` — that is a RESERVED Litestar handler param
        # (the ASGI connection scope dict gets injected instead of the
        # query string, and `scope == "all"` could never be true).
        view: str = "mine",
    ) -> list[ActiveCall]:
        """Currently-live rooms (LiveKit server API; empty when unavailable).

        Each room carries `label` — the calling place for the notification
        bell (topic subject / stream name / DM peer, viewer-relative).

        `?view=all` widens the list to EVERY live room on the server —
        superuser-only oversight; any other caller silently gets their own
        scoped list. DM calls appear in the all-view list labeled
        generically ("Direct message") so peer names stay private.
        """
        see_all = view == "all" and bool(getattr(current_user, "is_superuser", False))
        rooms = await call_service.active_rooms(
            viewer=None if see_all else current_user,
            include_private=see_all,
        )
        # ONE extra ListEgress call per poll, only when egress is deployed —
        # marks which live rooms are being recorded right now (dock dot).
        # getattr: lightweight stubs (tests) may not carry the egress mixin.
        recording: set[str] = set()
        egress_settings = getattr(call_service, "settings", None)
        if rooms and egress_settings is not None and getattr(egress_settings, "LIVEKIT_EGRESS_READY", False):
            try:
                recording = await call_service.recording_rooms()
            except Exception:  # noqa: BLE001 — cosmetic flag, never fail the poll
                recording = set()
        return [ActiveCall(**room, recording=room.get("room", "") in recording) for room in rooms]

    @post(operation_id="LiveKitWebhook", path="/api/calls/webhook", exclude_from_auth=True, security=[])
    async def livekit_webhook(
        self,
        call_service: CallService,
        request: Request[Any, Any, Any],
        data: CallWebhookRequest,
    ) -> dict[str, str]:
        """Receiver for LiveKit server webhooks (room_finished, participant_*).

        Events are signature-verified against the LiveKit API secret and
        relayed onto `topic:{id}` / `stream:{id}` channels as `call.ended` /
        `call.participants`.

        The RAW body is passed through (not the CallWebhookRequest
        projection): egress_ended carries the file results OUTSIDE the
        event/room pair, and projecting would drop them before
        handle_webhook can read them.
        """
        raw: dict[str, Any] = await request.json()
        await call_service.handle_webhook(request.headers.get("authorization"), raw)
        return {"status": "ok"}
