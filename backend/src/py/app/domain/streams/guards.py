"""Stream domain guards — visibility rules per the subscription spec.

Rules (spec: "streams have teams that can be assigned; if no team is
assigned the stream is public"):

- Superusers can access every stream.
- A stream **with** assigned teams is restricted to members of those
  teams, direct subscribers, and its owner.
- A stream **without** assigned teams is public — unless it is also
  flagged ``is_private``, in which case subscribers/owner only.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from litestar.exceptions import NotFoundException, PermissionDeniedException
from sqlalchemy import or_, select
from sqlalchemy.orm import noload, selectinload

from app.config import alchemy
from app.db import models as m
from app.domain.dms.services import is_dm_host_stream

if TYPE_CHECKING:
    from typing import Any
    from uuid import UUID

    from litestar.connection import ASGIConnection
    from litestar.handlers.base import BaseRouteHandler
    from litestar.security.jwt import Token
    from sqlalchemy.ext.asyncio import AsyncSession


async def _load_stream_teams(session: AsyncSession, stream_id: UUID) -> m.Stream | None:
    """Load a stream with its teams (and subscriptions) in one round trip."""
    # F7 v3 perf: prune the model-level selectin cascade (topics → messages →
    # users, teams → members → users) — guards only need scalar cols + teams.
    stmt = (
        select(m.Stream)
        .where(m.Stream.id == stream_id)
        .options(
            noload("*"),
            selectinload(m.Stream.teams).options(noload("*")),
        )
    )
    # AsyncSession.scalar is Any-typed in the stubs — pin the row type here
    stream: m.Stream | None = await session.scalar(stmt)
    return stream


async def _stream_access_roles(
    session: AsyncSession,
    stream: m.Stream,
    user: m.User,
) -> set[str]:
    """Compute why a user may access a stream (empty set = denied)."""
    roles: set[str] = set()
    if user.is_superuser:
        roles.add("superuser")
    if stream.owner_id == user.id:
        roles.add("owner")

    # The hidden Direct-Messages host stream is not a chat room: it holds only
    # DM topics, is excluded from every stream listing and its DM content is
    # decided per topic (reporter/assignee) everywhere it is read. People who
    # are IN a DM still have to be able to open the shell around it — the app
    # routes a thread through /streams/{host}/topics/{id} — otherwise the
    # layout's stream probe 403s and a normal user gets "permission denied" on
    # their own conversation (only the DM host stream's owner/creator passed
    # the rules below before).
    if is_dm_host_stream(stream):
        in_dm = await session.scalar(
            select(m.Topic.id)
            .where(m.Topic.stream_id == stream.id)
            .where(
                or_(
                    m.Topic.reporter_id == user.id,
                    m.Topic.assignee_id == user.id,
                )
            )
            .limit(1)
        )
        if in_dm is not None:
            roles.add("dm_participant")
        return roles

    stream_team_ids = {team.id for team in (stream.teams or [])}
    if stream_team_ids:
        rows = await session.execute(
            select(m.TeamMember.team_id).where(
                m.TeamMember.user_id == user.id,
                m.TeamMember.team_id.in_(stream_team_ids),
            )
        )
        if rows.scalars().first() is not None:
            roles.add("team_member")
    elif not stream.is_private:
        roles.add("public")

    # Direct subscribers always have access (invited individually).
    subscribed = await session.scalar(
        select(m.StreamSubscription.id).where(
            m.StreamSubscription.stream_id == stream.id,
            m.StreamSubscription.user_id == user.id,
        )
    )
    if subscribed is not None:
        roles.add("subscriber")

    return roles


def _has_access(roles: set[str]) -> bool:
    return bool(roles & {"superuser", "owner", "team_member", "public", "subscriber", "dm_participant"})


async def requires_stream_team_membership(
    connection: ASGIConnection[Any, m.User, Token, Any], _: BaseRouteHandler
) -> None:
    """Verify the user may access the stream in the URL path.

    Allows access if:
    - User is a superuser, or the stream owner
    - Stream has no assigned teams and is not private (public stream)
    - User is a member of a team assigned to the stream
    - User is directly subscribed to the stream

    Raises:
        NotFoundException: Stream does not exist.
        PermissionDeniedException: User lacks access to the stream.
    """
    stream_id = connection.path_params.get("stream_id")
    if stream_id is None:
        return

    session = alchemy.provide_session(connection.app.state, connection.scope)
    stream = await _load_stream_teams(session, stream_id)
    if stream is None:
        raise NotFoundException(detail="Stream not found.")

    roles = await _stream_access_roles(session, stream, connection.user)
    if not _has_access(roles):
        raise PermissionDeniedException(detail="This stream is limited to its assigned teams.")


async def user_can_access_stream(session: AsyncSession, user: m.User, stream: m.Stream) -> bool:
    """Async access check usable from services/controllers with a session."""
    roles = await _stream_access_roles(session, stream, user)
    return _has_access(roles)


async def filter_visible_streams(
    user: m.User,
    streams: list[m.Stream],
    session: AsyncSession | None = None,
) -> list[m.Stream]:
    """Filter streams to only those visible to the user.

    A stream is visible if:
    - User is a superuser or owns it
    - It has no assigned teams and is not private (public)
    - User is a member of any team assigned to the stream
    - User is directly subscribed to the stream

    Args:
        user: The user to check visibility for.
        streams: List of streams to filter (teams must be loaded).
        session: Optional session for subscriber lookups; when omitted,
            only team/ownership/privacy rules are applied.

    Returns:
        Filtered list of visible streams.
    """
    if user.is_superuser:
        return [s for s in streams if not is_dm_host_stream(s)]

    # The DM host stream is a system container, never a browsable stream:
    # its threads live in the direct-messages surface (GET /api/dms). It must
    # stay out of every listing even if an admin un-privates it by hand.
    streams = [s for s in streams if not is_dm_host_stream(s)]

    user_team_ids = {membership.team_id for membership in user.teams}

    # Preload direct-subscription stream ids once, when a session is given.
    subscribed_stream_ids: set[UUID] = set()
    if session is not None and streams:
        stream_ids = [s.id for s in streams]
        rows = await session.execute(
            select(m.StreamSubscription.stream_id).where(
                m.StreamSubscription.user_id == user.id,
                m.StreamSubscription.stream_id.in_(stream_ids),
            )
        )
        subscribed_stream_ids = set(rows.scalars().all())

    visible_streams = []
    for stream in streams:
        if stream.owner_id == user.id or stream.id in subscribed_stream_ids:
            visible_streams.append(stream)
            continue

        stream_team_ids = {team.id for team in (stream.teams or [])}
        if stream_team_ids:
            # Team-assigned stream: visible to members of those teams.
            if stream_team_ids & user_team_ids:
                visible_streams.append(stream)
        elif not stream.is_private:
            # Public stream (no teams assigned, per spec).
            visible_streams.append(stream)

    return visible_streams
