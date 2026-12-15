"""Moderation domain guards — tier checks at the route boundary.

These guards establish WHO may reach a moderation endpoint (the tier);
target-specific rules (owner/SU protection, the D2 admin-demotion rule)
live in the service where the actor/target rows are loaded.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from litestar.exceptions import NotFoundException, PermissionDeniedException
from sqlalchemy import select

from app.config import alchemy
from app.db import models as m
from app.domain.moderation import policy

if TYPE_CHECKING:
    from typing import Any

    from litestar.connection import ASGIConnection
    from litestar.handlers.base import BaseRouteHandler
    from litestar.security.jwt import Token


async def requires_stream_moderator(connection: ASGIConnection[Any, m.User, Token, Any], _: BaseRouteHandler) -> None:
    """Stream owner, superuser, or a team ADMIN/OWNER of an assigned team (D1)."""
    stream_id = connection.path_params.get("stream_id")
    if stream_id is None:
        return
    session = alchemy.provide_session(connection.app.state, connection.scope)
    stream = await session.scalar(select(m.Stream).where(m.Stream.id == stream_id))
    if stream is None:
        raise NotFoundException(detail="Stream not found.")
    if not policy.can_moderate_stream(connection.user, stream):
        raise PermissionDeniedException(detail="You do not have moderation rights on this stream.")


async def requires_stream_owner(connection: ASGIConnection[Any, m.User, Token, Any], _: BaseRouteHandler) -> None:
    """Stream STRUCTURE actions (bans): stream owner or superuser only."""
    stream_id = connection.path_params.get("stream_id")
    if stream_id is None:
        return
    session = alchemy.provide_session(connection.app.state, connection.scope)
    stream = await session.scalar(select(m.Stream).where(m.Stream.id == stream_id))
    if stream is None:
        raise NotFoundException(detail="Stream not found.")
    if not policy.can_ban_in_stream(connection.user, stream):
        raise PermissionDeniedException(detail="Only the stream owner or a superuser can do this.")


async def requires_team_moderator(connection: ASGIConnection[Any, m.User, Token, Any], _: BaseRouteHandler) -> None:
    """Team admin/owner or superuser."""
    team_id = connection.path_params.get("team_id")
    if team_id is None:
        return
    session = alchemy.provide_session(connection.app.state, connection.scope)
    team = await session.scalar(select(m.Team).where(m.Team.id == team_id))
    if team is None:
        raise NotFoundException(detail="Team not found.")
    if not policy.can_moderate_team(connection.user, team):
        raise PermissionDeniedException(detail="You do not have moderation rights on this team.")


async def requires_superuser(connection: ASGIConnection[Any, m.User, Token, Any], _: BaseRouteHandler) -> None:
    """Superuser only (org-scope moderation: suspend, moderation log)."""
    if not connection.user.is_superuser:
        raise PermissionDeniedException(detail="Superuser access required.")


__all__ = (
    "requires_stream_moderator",
    "requires_stream_owner",
    "requires_team_moderator",
    "requires_superuser",
)