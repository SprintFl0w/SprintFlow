"""Calls schemas (snake_case payloads, consistent with topics/messages)."""

from __future__ import annotations

from typing import Any, Literal
from uuid import UUID

from app.lib.schema import CamelizedBaseStruct


# mypy treats msgspec's dataclass_transform `frozen=True` as a frozen dataclass
# inheriting a non-frozen one; removing frozen=True would change runtime
# mutability, so keep it and silence the dataclass-heritage check.
class CallJoinRequest(CamelizedBaseStruct, kw_only=True, frozen=True):  # type: ignore[misc]
    """Body for a call join request.

    MEETING-ONLY (2026-10 product decision): the service coerces every
    join to a meeting regardless of this field — `voice` is accepted for
    wire compatibility with old clients / invite links only.
    """

    mode: Literal["voice", "meeting"] = "meeting"
    """`meeting` = audio + camera + screen share (the only real mode now)."""

    transcribe_opt_in: bool = False
    """EXPLICIT per-join transcription opt-in (2026-11-12 user ask:
    "disable automatic transcription on start").

    The sf-transcriber agent dispatch rides the join token only when this
    is set AND the meeting place still has ``transcription_enabled`` — the
    same flag the ingestion gate reads. The dock's CC toggle flips that
    flag via POST /api/transcripts/toggle and then REJOINS with this set;
    normal call starts (old clients included — the default is False) never
    spawn the worker, even when the place's consent flag was left on by a
    past recording or toggle."""


class CallSession(CamelizedBaseStruct, kw_only=True):
    """Everything the client needs to connect to a LiveKit room.

    ⚠️ REQUIRED fields carry safe defaults so a WAITING partial response
    (host-only call start, 2026-12 Phase 2) constructs cleanly — the
    controller builds `CallSession(**session)` and a msgspec Struct
    REJECTS unknown keyword arguments AND missing required ones.
    """

    room: str = ""
    token: str = ""
    ws_url: str = ""
    identity: str = ""
    mode: Literal["voice", "meeting"] = "meeting"
    topic_id: str | None = None
    stream_id: str | None = None
    transcription_enabled: bool = False
    """Whether this meeting place opted into live transcription.

    ⚠️ MUST stay in sync with what `CallService.join_topic_call` /
    `join_stream_call` return: the controller builds `CallSession(**session)`
    and a msgspec Struct REJECTS unknown keyword arguments — a key returned
    but missing here is a TypeError → 500 on EVERY call join (this exact
    regression shipped 2026-10: the join response gained this flag, the
    schema didn't, and all calls died with `Unexpected keyword argument
    'transcription_enabled'`). test_calls.py pins the contract.
    """
    transcription_language: str = ""
    """Whisper language code this meeting place transcribes in ('' =
    default: whisper-large-v3, English). Empty for lobbies — they are
    never transcribed."""
    meeting_message_id: str | None = None
    """Id of the meeting place's newest '📞 Meeting call started' bot
    announcement — the thread reply anchor the joiner's client offers
    (None until the first call-started message exists for this room)."""
    meeting_topic_id: str | None = None
    """Topic the announcement lives in (the topic itself for topic calls,
    the stream lobby for lobby calls) — where the reply is posted."""
    waiting: bool = False
    """Host-only call start (2026-12 Education Edition, Phase 2): True
    when the caller may NOT start the room (policy 'hosts', caller is not
    owner/superuser, room not ongoing, DM exempt) — the response carries
    room/ids/label but NO token; the client shows the waiting pill and
    flips to a Join affordance when `call.active` lands. HTTP 200 on
    purpose: nothing to leak, never a 403."""
    label: str | None = None
    """Display name of the calling place on a waiting response (topic
    subject / stream name) — the waiting pill shows WHERE. None on normal
    joins (labels ride `call.active` instead)."""


class ActiveCall(CamelizedBaseStruct, kw_only=True):
    """One currently-live LiveKit room."""

    room: str
    scope: Literal["topic", "stream"]
    resource_id: str
    participants: int
    started_at: int | None = None
    mode: str = "meeting"
    """MEETING-ONLY: every live SprintFlow room is a meeting."""
    label: str | None = None
    """Name of the calling place for the bell: topic subject, stream name,
    or the DM peer's name (viewer-relative)."""
    recording: bool = False
    """Whether an egress recording is live on this room (2026-12 Education
    Edition) — annotated in ListActiveCalls via one ListEgress call."""
    topic_id: str | None = None
    """Anchored topic (sprint topic / DM) — scope == 'topic' only."""
    stream_id: str | None = None
    """Owning stream (the lobby itself, or the stream a topic lives in)."""
    stream_name: str | None = None
    """Display name of `stream_id` — lets the UI group calls by stream."""
    is_dm: bool = False
    """Direct-message calls group separately (the host stream is hidden)."""


class CallWebhookRequest(CamelizedBaseStruct, kw_only=True):
    """Subset of the LiveKit webhook body we consume."""

    event: str = ""
    room: dict[str, Any] | None = None


class RecordingState(CamelizedBaseStruct, kw_only=True):
    """Result of a recording start/stop."""

    room: str
    recording: bool
    egress_id: str | None = None
    stopped: int | None = None


class CallsConfig(CamelizedBaseStruct, kw_only=True):
    """Whether calls are available on this deployment (drives the UI)."""

    enabled: bool = False
    ws_url: str = ""
    recording_enabled: bool = False
    """Server-side recording is configured (egress worker deployed) — the
    dock only shows the record control when true."""


class RaidCallResponse(CamelizedBaseStruct, kw_only=True):
    """Result of a raid call — the ring fires with or without LiveKit."""

    stream_id: str
    notified: int
    """Participants rung (desktop notifications created; initiator excluded)."""
    calls_enabled: bool
    """Whether recipients can actually join a LiveKit room (media available)."""
    room: str
    mode: Literal["voice", "meeting"]


class NudgeUserRequest(CamelizedBaseStruct, kw_only=True, frozen=True):  # type: ignore[misc]
    """Body for a direct nudge — the surface the ring was fired from."""

    stream_id: UUID | None = None
    """Optional stream context (profile card surface) — offered as Join in
    the receiver's banner. None for surfaces without one (DM threads)."""


class NudgeResponse(CamelizedBaseStruct, kw_only=True):
    """Result of a direct nudge ring to ONE user."""

    target_id: str
    direct: bool = True
    notified: int
    calls_enabled: bool
    stream_id: str | None = None
    stream_name: str | None = None


class CallEndResponse(CamelizedBaseStruct, kw_only=True):
    """Result of END MEETING — the room is deleted, everyone is hung up."""

    room: str
    ended: bool = True
    participants: int = 0
    """How many people were connected when the meeting was ended."""
