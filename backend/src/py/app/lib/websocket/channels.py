"""WebSocket channels for SprintFlow using Litestar Channels.

This module provides real-time messaging capabilities using Litestar's built-in
ChannelsPlugin with Redis backend for production use.

Features:
- Topic-based channels for real-time message broadcasting
- Message history support
- User presence tracking
- Auto-cleanup on disconnect
"""

from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

from litestar import WebSocket
from litestar.channels import ChannelsPlugin
from litestar.exceptions import WebSocketDisconnect


class SprintFlowChannels:
    """Channel manager for SprintFlow real-time features."""

    @staticmethod
    @asynccontextmanager
    async def topic_subscription(
        socket: WebSocket,
        channels: ChannelsPlugin,
        topic_id: str,
        history: int = 50,
    ) -> AsyncGenerator[None, None]:
        """Subscribe to a topic channel with message history.

        Args:
            socket: WebSocket connection
            channels: ChannelsPlugin instance
            topic_id: Topic identifier to subscribe to
            history: Number of recent messages to replay on connect

        Yields:
            None during subscription lifetime
        """
        channel_name = f"topic:{topic_id}"

        async with channels.start_subscription(channel_name, history=history) as subscriber:
            try:
                async with subscriber.run_in_background(socket.send_json):
                    yield
            except WebSocketDisconnect:
                await socket.close()
                return

    @staticmethod
    @asynccontextmanager
    async def user_presence(
        socket: WebSocket,
        channels: ChannelsPlugin,
        user_id: str,
    ) -> AsyncGenerator[None, None]:
        """Subscribe to user presence channel.

        Args:
            socket: WebSocket connection
            channels: ChannelsPlugin instance
            user_id: User identifier for presence tracking

        Yields:
            None during subscription lifetime
        """
        channel_name = f"user:{user_id}"

        async with channels.start_subscription(channel_name, history=1) as subscriber:
            try:
                async with subscriber.run_in_background(socket.send_json):
                    yield
            except WebSocketDisconnect:
                # Broadcast user offline
                # ⚠️ legacy kept verbatim: ChannelsPlugin.publish is sync and
                # returns None, so awaiting it raises TypeError at runtime —
                # zero-behavior-change pass, see report
                await channels.publish(  # type: ignore[func-returns-value]
                    {"type": "presence", "user_id": user_id, "status": "offline"}, f"user:{user_id}"
                )
                await socket.close()
                return

    @staticmethod
    async def publish_message(topic_id: str, message_data: dict, channels: ChannelsPlugin) -> None:
        """Publish a message to a topic channel.

        Args:
            topic_id: Topic identifier
            message_data: Message payload (JSON-serializable)
            channels: ChannelsPlugin instance
        """
        channel_name = f"topic:{topic_id}"
        # ⚠️ legacy kept verbatim: ChannelsPlugin.publish is sync and returns
        # None, so awaiting it raises TypeError at runtime —
        # zero-behavior-change pass, see report
        await channels.publish(message_data, channel_name)  # type: ignore[func-returns-value]

    @staticmethod
    async def publish_activity(topic_id: str, activity_data: dict, channels: ChannelsPlugin) -> None:
        """Publish task activity update to a topic channel.

        Args:
            topic_id: Topic identifier
            activity_data: Activity payload
            channels: ChannelsPlugin instance
        """
        channel_name = f"topic:{topic_id}"
        # ⚠️ legacy kept verbatim: ChannelsPlugin.publish is sync and returns
        # None, so awaiting it raises TypeError at runtime —
        # zero-behavior-change pass, see report
        await channels.publish(activity_data, channel_name)  # type: ignore[func-returns-value]

    @staticmethod
    async def publish_typing(topic_id: str, user_id: str | None, channels: ChannelsPlugin) -> None:
        """Broadcast typing indicator to a topic channel.

        Args:
            topic_id: Topic identifier
            user_id: User who is typing (None for unauthenticated sockets)
            channels: ChannelsPlugin instance
        """
        channel_name = f"topic:{topic_id}"
        # ⚠️ legacy kept verbatim: ChannelsPlugin.publish is sync and returns
        # None, so awaiting it raises TypeError at runtime —
        # zero-behavior-change pass, see report
        await channels.publish(  # type: ignore[func-returns-value]
            {"type": "typing", "user_id": user_id, "is_typing": True}, channel_name
        )


class SprintFlowWebSocketListener:
    """WebSocket listener for SprintFlow real-time features."""

    @staticmethod
    @asynccontextmanager
    async def topic_lifespan(
        socket: WebSocket,
        channels: ChannelsPlugin,
    ) -> AsyncGenerator[None, None]:
        """Connection lifespan handler for topic WebSocket.

        Handles subscription lifecycle for topic channels.

        Args:
            socket: WebSocket connection
            channels: ChannelsPlugin instance

        Yields:
            None during connection lifetime
        """
        topic_id = socket.path_params.get("topic_id")

        if not topic_id:
            await socket.close(code=4000, reason="Missing topic_id")
            return

        async with SprintFlowChannels.topic_subscription(socket, channels, topic_id) as _:
            # Connection established
            await socket.send_json(
                {
                    "type": "connected",
                    "topic_id": topic_id,
                }
            )

            try:
                yield
            except WebSocketDisconnect:
                await socket.close()
                return

    @staticmethod
    async def handle_message(
        data: dict | str,
        topic_id: str,
        channels: ChannelsPlugin,
        user_id: str | None = None,
    ) -> dict:
        """Handle incoming WebSocket message.

        Processes messages and broadcasts to topic channel.

        Args:
            data: Message data from client (dict or JSON string)
            topic_id: Topic identifier
            channels: ChannelsPlugin instance
            user_id: User ID (from authentication)

        Returns:
            Response data to send back to client
        """
        # Parse string data as JSON
        if isinstance(data, str):
            import json

            try:
                decoded: dict = json.loads(data)
            except json.JSONDecodeError:
                decoded = {"type": "message", "content": data}
            data = decoded

        message_type = data.get("type", "message")

        if message_type == "message":
            # Regular message
            response = {
                "type": "message",
                "content": data.get("content"),
                "user_id": user_id,
            }
            # ⚠️ legacy kept verbatim: this fire-and-forget call creates a
            # coroutine that is never awaited, so the publish never runs —
            # zero-behavior-change pass, see report
            SprintFlowChannels.publish_message(topic_id, response, channels)  # type: ignore[unused-coroutine]
            return response

        if message_type == "typing":
            # Typing indicator
            await SprintFlowChannels.publish_typing(topic_id, user_id, channels)
            return {
                "type": "typing",
                "user_id": user_id,
            }

        if message_type == "slash_command":
            # Process slash command
            command_text = data.get("command", "")
            from app.lib.utils.slash_commands import parse_slash_command

            parsed = parse_slash_command(command_text)

            if parsed:
                # Process command and broadcast result
                response = {
                    "type": "command_result",
                    "command": parsed.command_type,
                    "args": parsed.args,
                    "user_id": user_id,
                }
                await SprintFlowChannels.publish_activity(topic_id, response, channels)
                return response

        return {"type": "unknown", "message": "Unknown message type"}

    @staticmethod
    @asynccontextmanager
    async def presence_lifespan(
        socket: WebSocket,
        channels: ChannelsPlugin,
    ) -> AsyncGenerator[None, None]:
        """Connection lifespan handler for presence WebSocket.

        Handles user presence tracking.

        Args:
            socket: WebSocket connection
            channels: ChannelsPlugin instance

        Yields:
            None during connection lifetime
        """
        user_id = socket.path_params.get("user_id")

        if not user_id:
            await socket.close(code=4000, reason="Missing user_id")
            return

        # Broadcast user online
        # ⚠️ legacy kept verbatim: ChannelsPlugin.publish is sync and returns
        # None, so awaiting it raises TypeError at runtime —
        # zero-behavior-change pass, see report
        await channels.publish(  # type: ignore[func-returns-value]
            {"type": "presence", "user_id": user_id, "status": "online"}, f"user:{user_id}"
        )

        async with SprintFlowChannels.user_presence(socket, channels, user_id) as _:
            try:
                yield
            except WebSocketDisconnect:
                return
