"""WebSocket module for SprintFlow.

This module provides WebSocket functionality including:
- Authentication via JWT tokens
- Channel management for real-time messaging
- Presence tracking
"""

from __future__ import annotations

from app.lib.websocket.auth import (
    authenticate_and_accept,
    authenticate_websocket_connection,
    get_websocket_token,
    get_websocket_user,
    require_websocket_user,
)
from app.lib.websocket.channels import (
    SprintFlowChannels,
    SprintFlowWebSocketListener,
)

__all__ = [
    "SprintFlowChannels",
    "SprintFlowWebSocketListener",
    "authenticate_and_accept",
    "authenticate_websocket_connection",
    "get_websocket_token",
    "get_websocket_user",
    "require_websocket_user",
]
