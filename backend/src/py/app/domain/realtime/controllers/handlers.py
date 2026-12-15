"""WebSocket route handlers for SprintFlow using proper Litestar Channels integration.

This module provides WebSocket listeners for:
1. /ws/stream/{stream_id}/topics/{topic_id} - Dual subscription (stream + topic channels)
2. /ws/stream/{stream_id} - Stream-only subscription (topic overview)
3. /ws/presence/{user_id} - User presence tracking

(The legacy topic-only /ws/topic/{topic_id} listener was removed — the
client subscribes through the unified /ws/omni/ listener.)

Channel patterns:
- topic:{topic_id} - Messages, typing indicators, command results
- stream:{stream_id} - Topic creation, metadata changes, task updates
- user:{user_id} - Presence status updates
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from typing import Any, ClassVar

from litestar import WebSocket
from litestar.channels import ChannelsPlugin
from litestar.exceptions import WebSocketDisconnect
from litestar.handlers import WebsocketListener
from litestar.openapi.spec import SecurityRequirement

from app.lib.websocket.auth import authenticate_websocket_connection

logger = logging.getLogger(__name__)


class StreamWebSocketListener(WebsocketListener):
    """WebSocket listener for stream-only channels.

    Subscribes clients to stream-level events:
    - Topic creation
    - Topic metadata changes (status, priority, progress)
    - Task activity updates

    Path: /ws/stream/{stream_id}
    Channel: stream:{stream_id}
    """

    path = "/ws/stream/{stream_id:str}"
    exclude_from_auth = True
    security: ClassVar[Sequence[SecurityRequirement]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._active_subs: dict[int, dict[str, Any]] = {}
        self._socket: WebSocket | None = None

    async def on_accept(self, socket: WebSocket, channels: ChannelsPlugin) -> None:
        """Runs immediately upon connection. Handles Auth and Stream Subscription."""
        self._socket = socket
        stream_id = socket.path_params.get("stream_id")
        if not stream_id:
            # legacy kwarg kept verbatim: Litestar's WebSocketDisconnect rejects
            # `reason` (raises TypeError) — zero-behavior-change pass, see report
            raise WebSocketDisconnect(code=4000, reason="Missing stream_id")  # type: ignore[call-arg]

        user = await authenticate_websocket_connection(socket)
        user_id = str(user.id) if user else None

        if user:
            socket.logger.info("Client connected to stream: %s as user: %s", stream_id, user.email)
            await socket.send_text(
                json.dumps(
                    {
                        "type": "connected",
                        "stream_id": stream_id,
                        "user_id": str(user.id),
                        "email": user.email,
                    }
                )
            )
        else:
            socket.logger.info("Anonymous client connected to stream: %s", stream_id)
            await socket.send_text(
                json.dumps(
                    {
                        "type": "connected",
                        "stream_id": stream_id,
                    }
                )
            )

        channel_name = f"stream:{stream_id}"
        sub_context_manager = channels.start_subscription(channel_name, history=100)
        subscriber = await sub_context_manager.__aenter__()
        bg_context_manager = subscriber.run_in_background(socket.send_text)
        await bg_context_manager.__aenter__()

        socket_id = id(socket)
        self._active_subs[socket_id] = {
            "sub_cm": sub_context_manager,
            "bg_cm": bg_context_manager,
            "stream_id": stream_id,
            "user_id": user_id,
        }

        logger.debug("Client (ID: %s) successfully joined stream channel: %s", socket_id, channel_name)

    async def on_receive(self, data: str | dict, stream_id: str, channels: ChannelsPlugin) -> str | dict:
        """Handles inbound messages from client for stream channel."""
        # Stream channel is primarily for receiving broadcasts, not sending
        return {"type": "ack", "stream_id": stream_id, "received": True}

    async def on_disconnect(self, socket: WebSocket) -> None:
        """Cleans up subscription context resources gracefully on disconnect."""
        socket_id = id(socket)
        cms = self._active_subs.pop(socket_id, None)

        if cms:
            stream_id = cms.get("stream_id", "unknown")
            socket.logger.info("Client (ID: %s) disconnected from stream: %s, cleaning up...", socket_id, stream_id)
            try:
                await cms["bg_cm"].__aexit__(None, None, None)
                await cms["sub_cm"].__aexit__(None, None, None)
            except Exception:
                logger.exception("Error cleaning up subscription for socket %s", socket_id)


class PresenceWebSocketListener(WebsocketListener):
    """WebSocket listener for user presence tracking.

    This listener:
    1. Authenticates the connection
    2. Verifies user_id matches authenticated user
    3. Subscribes to the user's presence channel
    4. Broadcasts online/offline status

    Path: /ws/presence/{user_id}
    Channel: user:{user_id}
    """

    path = "/ws/presence/{user_id:str}"
    exclude_from_auth = True
    security: ClassVar[Sequence[SecurityRequirement]] = []

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._active_subs: dict[int, dict[str, Any]] = {}
        self._socket: WebSocket | None = None

    async def on_accept(self, socket: WebSocket, channels: ChannelsPlugin) -> None:
        """Runs immediately upon connection. Handles Auth and Presence Subscription."""
        self._socket = socket
        user_id = socket.path_params.get("user_id")
        if not user_id:
            # legacy kwarg kept verbatim: Litestar's WebSocketDisconnect rejects
            # `reason` (raises TypeError) — zero-behavior-change pass, see report
            raise WebSocketDisconnect(code=4000, reason="Missing user_id")  # type: ignore[call-arg]

        user = await authenticate_websocket_connection(socket)

        if user:
            if str(user.id) != user_id:
                logger.warning("Presence connection user_id mismatch: %s vs %s", user_id, user.id)
                # legacy kwarg kept verbatim: Litestar's WebSocketDisconnect rejects
                # `reason` (raises TypeError) — zero-behavior-change pass, see report
                raise WebSocketDisconnect(code=4002, reason="User ID mismatch")  # type: ignore[call-arg]

            socket.logger.info("User presence tracked: %s (%s)", user_id, user.email)

            channels.publish(
                {
                    "type": "presence",
                    "user_id": user_id,
                    "status": "online",
                    "email": user.email,
                    "name": user.name,
                },
                f"user:{user_id}",
            )

            await socket.send_text(
                json.dumps(
                    {
                        "type": "presence",
                        "user_id": user_id,
                        "status": "online",
                        "authenticated": True,
                    }
                )
            )
        else:
            socket.logger.info("Anonymous presence tracked: %s", user_id)

            channels.publish({"type": "presence", "user_id": user_id, "status": "online"}, f"user:{user_id}")
            await socket.send_text(
                json.dumps(
                    {
                        "type": "presence",
                        "user_id": user_id,
                        "status": "online",
                        "authenticated": False,
                    }
                )
            )

        channel_name = f"user:{user_id}"
        sub_context_manager = channels.start_subscription(channel_name, history=1)
        subscriber = await sub_context_manager.__aenter__()
        bg_context_manager = subscriber.run_in_background(socket.send_text)
        await bg_context_manager.__aenter__()

        socket_id = id(socket)
        self._active_subs[socket_id] = {
            "sub_cm": sub_context_manager,
            "bg_cm": bg_context_manager,
            "user_id": user_id,
        }

        logger.debug("Presence subscription started for user: %s", user_id)

    async def on_receive(self, data: str | dict, user_id: str, channels: ChannelsPlugin) -> str | dict:
        """Handles inbound presence updates from the client."""
        if isinstance(data, str):
            try:
                decoded: dict = json.loads(data)
            except json.JSONDecodeError:
                decoded = {"status": "active"}
            data = decoded

        channels.publish(
            {
                "type": "presence",
                "user_id": user_id,
                **data,
            },
            f"user:{user_id}",
        )

        return {"type": "presence", "user_id": user_id, "updated": True}

    async def on_disconnect(self, socket: WebSocket) -> None:
        """Cleans up subscription and broadcasts user offline on disconnect."""
        socket_id = id(socket)
        cms = self._active_subs.pop(socket_id, None)

        if cms:
            user_id = cms.get("user_id", "unknown")
            socket.logger.info("User presence stopped: %s", user_id)

            try:
                channels: ChannelsPlugin = socket.app.state.channels_plugin

                channels.publish(
                    {"type": "presence", "user_id": user_id, "status": "offline"},
                    f"user:{user_id}",
                )

                await cms["bg_cm"].__aexit__(None, None, None)
                await cms["sub_cm"].__aexit__(None, None, None)
            except Exception:
                logger.exception("Error cleaning up presence subscription for user %s", user_id)
