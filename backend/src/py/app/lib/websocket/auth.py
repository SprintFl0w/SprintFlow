"""WebSocket authentication for SprintFlow.

This module provides WebSocket authentication by extracting JWT tokens from
the Authorization header and storing user information in the WebSocket scope.
"""

from __future__ import annotations

import logging
from typing import Any, cast

from litestar import WebSocket
from litestar.exceptions import PermissionDeniedException
from litestar.security.jwt import Token

from app.db import models as m
from app.domain.accounts.guards import current_user_from_token
from app.lib.settings import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

#: Characters of a token kept in failure logs (the rest is redacted).
_TOKEN_LOG_PREVIEW_CHARS = 20


async def authenticate_websocket_connection(
    socket: WebSocket[Any, Any, Any],
) -> m.User | None:
    """Authenticate WebSocket connection using JWT token from Authorization header or query param."""
    token_string = None

    # Try Authorization header first
    auth_header = socket.headers.get("authorization") or socket.headers.get("Authorization")
    if auth_header and auth_header.startswith("Bearer "):
        token_string = auth_header[7:]
        logger.debug("Found token in Authorization header")

    # Fall back to query parameter
    if not token_string:
        token_string = socket.query_params.get("token")
        if token_string:
            logger.debug("Found token in query parameter")

    if not token_string:
        logger.warning("No token found in WebSocket connection")
        return None

    try:
        from litestar.security.jwt import Token as JWTToken

        token = JWTToken.decode(
            token_string,
            secret=settings.app.SECRET_KEY,
            algorithm=settings.app.JWT_ENCRYPTION_ALGORITHM,
        )

        logger.info("Token decoded successfully for sub: %s", token.sub)

        user = await current_user_from_token(token, socket)

        if user is None:
            logger.warning("User not found or inactive for token sub: %s", token.sub)
            return None

        # the ASGI scope is a plain dict at runtime; WebSocketScope just
        # doesn't declare these custom keys
        scope = cast("dict[str, Any]", socket.scope)
        scope["user"] = user
        scope["auth_token"] = token
        scope["user_id"] = str(user.id)

        logger.info("WebSocket authentication successful for user: %s (%s)", user.email, user.id)

    except Exception:
        logger.exception(
            "WebSocket authentication failed for token sub: %s",
            token_string[:_TOKEN_LOG_PREVIEW_CHARS] + "..."
            if len(token_string) > _TOKEN_LOG_PREVIEW_CHARS
            else token_string,
        )
        return None
    else:
        return user


def require_websocket_user(
    socket: WebSocket[Any, Any, Any],
) -> m.User:
    """Require authenticated WebSocket user.

    Args:
        socket: The WebSocket connection

    Returns:
        The authenticated User

    Raises:
        PermissionDeniedException: If user is not authenticated
    """
    user = socket.scope.get("user")
    if user is None:
        raise PermissionDeniedException(detail="WebSocket authentication required")
    return cast("m.User", user)


def get_websocket_user(socket: WebSocket[Any, Any, Any]) -> m.User | None:
    """Get the authenticated user from WebSocket scope.

    Args:
        socket: The WebSocket connection

    Returns:
        The authenticated User if available, None otherwise
    """
    return cast("m.User | None", socket.scope.get("user"))


def get_websocket_token(socket: WebSocket[Any, Any, Any]) -> Token | None:
    """Get the auth token from WebSocket scope.

    Args:
        socket: The WebSocket connection

    Returns:
        The auth Token if available, None otherwise
    """
    return cast("Token | None", socket.scope.get("auth_token"))


async def authenticate_and_accept(
    socket: WebSocket[Any, Any, Any],
    required: bool = False,
) -> m.User | None:
    """Authenticate WebSocket connection and accept it.

    This is a convenience function that:
    1. Authenticates the WebSocket connection
    2. Accepts the connection
    3. Returns the user (or None if not authenticated)

    Args:
        socket: The WebSocket connection
        required: If True, raise exception if authentication fails

    Returns:
        The authenticated User if successful, None if not authenticated

    Raises:
        PermissionDeniedException: If authentication is required but fails
    """
    user = await authenticate_websocket_connection(socket)

    if user is None and required:
        await socket.close(code=4001, reason="Authentication required")
        raise PermissionDeniedException(detail="WebSocket authentication required")

    return user
