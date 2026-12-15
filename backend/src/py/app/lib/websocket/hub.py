"""WebSocket hub for real-time messaging."""

from __future__ import annotations

import json
import logging
from collections import defaultdict
from typing import Any

from litestar import WebSocket
from litestar.exceptions import WebSocketDisconnect

logger = logging.getLogger(__name__)


class WebSocketHub:
    """Manages WebSocket connections and message broadcasting."""

    def __init__(self) -> None:
        self.connections: dict[str, set[WebSocket]] = defaultdict(set)
        self.user_connections: dict[str, set[WebSocket]] = defaultdict(set)
        self.stream_subscriptions: dict[str, set[str]] = defaultdict(set)
        self.topic_subscriptions: dict[str, set[str]] = defaultdict(set)
        self.connection_metadata: dict[str, dict[str, Any]] = {}
        self.typing_users: dict[str, dict[str, str]] = defaultdict(dict)

        logger.info("WebSocket Hub initialized")

    def add_connection(self, websocket: WebSocket, user_id: str, connection_id: str) -> None:
        self.connections[connection_id].add(websocket)
        self.user_connections[user_id].add(websocket)
        self.connection_metadata[connection_id] = {"user_id": user_id, "connected_at": "now"}
        logger.info("Connection added: %s for user %s", connection_id, user_id)

    def remove_connection(self, connection_id: str) -> None:
        if connection_id in self.connections:
            metadata = self.connection_metadata.get(connection_id, {})
            metadata.get("user_id", "unknown")

            for websocket_set in self.connections.values():
                # ⚠️ legacy kept verbatim: these sets hold WebSocket objects,
                # so discarding the str connection_id is a no-op —
                # zero-behavior-change pass, see report
                websocket_set.discard(connection_id)  # type: ignore[arg-type]
            for websocket_set in self.user_connections.values():
                websocket_set.discard(connection_id)  # type: ignore[arg-type]

            self.connections.pop(connection_id, None)
            self.connection_metadata.pop(connection_id, None)

            for stream_subs in self.stream_subscriptions.values():
                stream_subs.discard(connection_id)
            for topic_subs in self.topic_subscriptions.values():
                topic_subs.discard(connection_id)

            logger.info("Connection removed: %s", connection_id)

    def subscribe_to_stream(self, connection_id: str, stream_id: str) -> None:
        self.stream_subscriptions[stream_id].add(connection_id)
        logger.debug("Connection %s subscribed to stream %s", connection_id, stream_id)

    def subscribe_to_topic(self, connection_id: str, topic_id: str) -> None:
        self.topic_subscriptions[topic_id].add(connection_id)
        logger.debug("Connection %s subscribed to topic %s", connection_id, topic_id)

    def unsubscribe_from_stream(self, connection_id: str, stream_id: str) -> None:
        self.stream_subscriptions[stream_id].discard(connection_id)

    def unsubscribe_from_topic(self, connection_id: str, topic_id: str) -> None:
        self.topic_subscriptions[topic_id].discard(connection_id)

    async def broadcast_to_stream(self, stream_id: str, message: dict[str, Any]) -> None:
        connection_ids = self.stream_subscriptions.get(stream_id, set())
        await self._broadcast_to_connections(connection_ids, message)

    async def broadcast_to_topic(self, topic_id: str, message: dict[str, Any]) -> None:
        connection_ids = self.topic_subscriptions.get(topic_id, set())
        await self._broadcast_to_connections(connection_ids, message)

    async def broadcast_to_user(self, user_id: str, message: dict[str, Any]) -> None:
        connections = self.user_connections.get(user_id, set())
        await self._broadcast_to_websockets(connections, message)

    async def _broadcast_to_connections(self, connection_ids: set[str], message: dict[str, Any]) -> None:
        for conn_id in connection_ids:
            if conn_id in self.connections:
                await self._broadcast_to_websockets(self.connections[conn_id], message)

    async def _broadcast_to_websockets(self, websockets: set[WebSocket], message: dict[str, Any]) -> None:
        message_json = json.dumps(message)
        for websocket in websockets:
            try:
                await websocket.send_text(message_json)
            except WebSocketDisconnect:
                logger.warning("WebSocket disconnected during broadcast")
            except Exception:
                logger.exception("Error sending message to WebSocket")

    def set_typing(self, topic_id: str, user_id: str) -> None:
        import time

        self.typing_users[topic_id][user_id] = str(time.time())

    def clear_typing(self, topic_id: str, user_id: str) -> None:
        if topic_id in self.typing_users:
            self.typing_users[topic_id].pop(user_id, None)

    def get_typing_users(self, topic_id: str) -> list[str]:
        return list(self.typing_users.get(topic_id, {}).keys())

    def get_connection_count(self) -> int:
        return sum(len(conns) for conns in self.connections.values())

    def get_user_count(self) -> int:
        return len(self.user_connections)


websocket_hub = WebSocketHub()
