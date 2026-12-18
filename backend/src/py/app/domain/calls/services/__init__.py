"""LiveKit-backed voice calls and meetings.

Rooms are ephemeral (LiveKit holds all state); SprintFlow only mints join
tokens for authorized users, advertises active rooms, and relays LiveKit
webhook events onto the websocket channels so the UI can badge ongoing
calls.

``CallService`` is assembled from the cohesive mixins in this package:
``_tokens`` (LiveKit token minting) → ``_rooms`` (room registry, guards,
active rooms, labels) → ``_egress`` (server-side recording) →
``_webhooks`` (webhook verification + relay) → ``_join`` (join/raid/end
flows, ring broadcasts).
"""

from __future__ import annotations

from litestar.channels import ChannelsPlugin
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.accounts.guards import auth
from app.domain.calls.services._join import (
    CALL_START_POLICY_ANY,
    CALL_START_POLICY_HOSTS,
    CallJoinMixin,
)
from app.domain.calls.services._rooms import (
    CALL_START_LAG_S,
    parse_room,
    room_for_stream,
    room_for_topic,
)
from app.domain.calls.services._tokens import MEETING_SOURCES, TOKEN_TTL_S, VOICE_SOURCES
from app.domain.streams.guards import _load_stream_teams as _load_stream_teams
from app.domain.streams.guards import user_can_access_stream as user_can_access_stream
from app.lib.settings import get_settings

__all__ = [
    "CALL_START_LAG_S",
    "CALL_START_POLICY_ANY",
    "CALL_START_POLICY_HOSTS",
    "MEETING_SOURCES",
    "TOKEN_TTL_S",
    "VOICE_SOURCES",
    "CallService",
    "_load_stream_teams",
    "auth",
    "parse_room",
    "room_for_stream",
    "room_for_topic",
    "user_can_access_stream",
]


class CallService(CallJoinMixin):
    """Mints LiveKit join tokens and relays call state to the websocket."""

    def __init__(self, session: AsyncSession, channels: ChannelsPlugin | None = None) -> None:
        self.session = session
        self.channels = channels
        self.settings = get_settings().app
