"""LiveKit token minting: join tokens (HS256 video grants) + admin tokens.

Mode is enforced SERVER-SIDE via ``canPublishSources``: ``voice`` ->
microphone only; ``meeting`` -> mic + camera + screen_share(+audio).
"""

from __future__ import annotations

import json
import time
from typing import Any

import jwt as pyjwt
from litestar.channels import ChannelsPlugin
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.lib.settings import AppSettings

#: JWT TTL for a join token — 4h covers any realistic meeting.
TOKEN_TTL_S = 4 * 60 * 60

VOICE_SOURCES = ["microphone"]
MEETING_SOURCES = ["microphone", "camera", "screen_share", "screen_share_audio"]


class CallTokensMixin:
    """Token-minting part of ``CallService`` (assembled in the package ``__init__``).

    The shared instance surface is DECLARED here as annotations only —
    ``CallService.__init__`` assigns the real values, and the later mixins
    in the chain (``_rooms``, ``_webhooks``, ``_join``) inherit the types.
    """

    session: AsyncSession
    channels: ChannelsPlugin | None
    settings: AppSettings

    def mint_token(
        self,
        room: str,
        user: m.User,
        mode: str,
        *,
        transcribe: bool = False,
        publish_sources: list[str] | None = None,
    ) -> str:
        """LiveKit access token (HS256, video grants) for ``user`` to join ``room``.

        Voice mode restricts publish sources to the microphone server-side;
        meeting mode allows camera + screen share.

        ``publish_sources`` (2026-12, Classroom edition): explicit grant
        override — e.g. a STUDENT joining a classroom gets ``[]`` (publish
        nothing until the lecturer admits them). ``None`` keeps the
        mode-based default; the value replaces ``canPublishSources`` and
        also forces ``canPublish=False`` when empty (LiveKit treats an
        empty sources list as "no source may be published").

        ``transcribe`` embeds the sf-transcriber agent dispatch into the
        token (live transcription). OPT-IN since 2026-09: transcription
        runs only when the meeting place has ``transcription_enabled`` —
        lobby rooms and un-flagged places spawn no worker at all.
        """
        now = int(time.time())
        effective_sources = publish_sources if publish_sources is not None else (
            VOICE_SOURCES if mode == "voice" else MEETING_SOURCES
        )
        claims: dict[str, Any] = {
            "exp": now + TOKEN_TTL_S,
            "nbf": now - 10,
            "iss": self.settings.LIVEKIT_API_KEY,
            "sub": f"user-{user.id}",
            "name": user.name or user.email,
            # getattr: lightweight stubs (tests, bots) may not carry the
            # avatar column — real m.User rows always do
            "metadata": json.dumps(
                {"user_id": str(user.id), "mode": mode, "avatar_url": getattr(user, "avatar_url", "") or ""}
            ),
            "video": {
                "room": room,
                "roomJoin": True,
                "canPublish": bool(effective_sources),
                "canPublishData": True,
                "canSubscribe": True,
                "canPublishSources": effective_sources,
                # In-call hand raise (2026-12): participant metadata is the
                # ephemeral hand-state transport — late joiners read it from
                # the join payload, and it dies with the room. Without this
                # grant LiveKit 1.13 rejects setMetadata with NOT_ALLOWED and
                # hands degrade to the data-channel fallback (no late-joiner
                # seed).
                "canUpdateOwnMetadata": True,
            },
        }
        # Live transcription (OPT-IN): embed an explicit agent dispatch into
        # the join token ONLY when the meeting place enabled transcription,
        # so LiveKit spawns the sf-transcriber agent (deploy/voice/worker.py,
        # same TRANSCRIBE_AGENT_NAME) into this room when the first
        # participant creates it. Wire shape verified against
        # livekit.api AccessToken serialization:
        #   claims["roomConfig"] = MessageToDict(RoomConfiguration(agents=[RoomAgentDispatch(...)]))  # noqa: ERA001 — illustrative wire-format doc
        # → {"agents": [{"agentName": "..."}]}
        if transcribe:
            transcribe_agent = (getattr(self.settings, "TRANSCRIBE_AGENT_NAME", "") or "").strip()
            if transcribe_agent:
                claims["roomConfig"] = {"agents": [{"agentName": transcribe_agent}]}
        return pyjwt.encode(claims, self.settings.LIVEKIT_API_SECRET, algorithm="HS256")

    @property
    def api_url(self) -> str:
        """HTTP endpoint for the LiveKit server API (ws->http from LIVEKIT_URL)."""
        if self.settings.LIVEKIT_API_URL:
            return self.settings.LIVEKIT_API_URL.rstrip("/")
        url = self.settings.LIVEKIT_URL
        if url.startswith("wss://"):
            return "https://" + url.removeprefix("wss://").rstrip("/")
        if url.startswith("ws://"):
            return "http://" + url.removeprefix("ws://").rstrip("/")
        return url.rstrip("/")

    def _admin_token(self) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "exp": now + 300,
            "iss": self.settings.LIVEKIT_API_KEY,
            "sub": "server-api",
            # ⚠️ roomList is a separate grant — roomAdmin alone does NOT
            # authorize ListRooms; roomRecord is likewise required for
            # ListParticipants (401 without it, which silently broke the
            # regular-user caller check on END MEETING)
            "video": {
                "roomAdmin": True,
                "roomCreate": True,
                "roomList": True,
                "roomRecord": True,
            },
        }
        return pyjwt.encode(claims, self.settings.LIVEKIT_API_SECRET, algorithm="HS256")

    def _room_admin_token(self, room: str) -> str:
        """ROOM-SCOPED admin token: livekit-server 1.14+ accepts ONLY this
        shape on ListParticipants (global admin grants get an instant
        "permissions denied") — see _list_room_participants."""
        now = int(time.time())
        claims: dict[str, Any] = {
            "exp": now + 300,
            "iss": self.settings.LIVEKIT_API_KEY,
            "sub": "server-api",
            "video": {
                "room": room,
                "roomAdmin": True,
                "roomRecord": True,
            },
        }
        return pyjwt.encode(claims, self.settings.LIVEKIT_API_SECRET, algorithm="HS256")
