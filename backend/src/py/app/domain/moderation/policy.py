"""Moderation policy — the SINGLE evaluator for who-may-moderate-whom and
what-a-restricted-user-may-still-do.

Every enforcement point (message POST, topic create, stream join, DM open/
post, the ``can_moderate`` payload stamps) asks this module, so the UI
promise and the server refusal can never drift apart — the same discipline
as ``app.domain.dms.policy``.

Tiers (docs/MODERATION-BRAINSTORM.md):
- superuser: everything, exempt from every restriction.
- stream owner: moderates the stream (structure + members).
- team admin/owner of a team ASSIGNED to the stream: moderates that stream's
  MEMBERS (D1) — but never its structure (bans, team assignment, ownership).
- team admin/owner: moderates their own team's members.

Bots are never moderated (Sprinty et al. are infrastructure).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from litestar.exceptions import PermissionDeniedException
from sqlalchemy import select

from app.db import models as m

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

# Reasons surfaced to the moderated user (private notice + 403 body `title`).
POST_BLOCKED = "You are muted in this stream and cannot post."
POST_BLOCKED_UNTIL = "You are timed out in this stream."
BANNED = "You have been removed from this stream."
DM_BLOCKED = "Direct messaging is restricted for you in this stream."


def _now() -> datetime:
    return datetime.now(UTC)


def _sid(value: object) -> str:
    """Normalize an id to str for set/comparison use (house rule: UUID-vs-str
    comparisons are silently wrong; everything here compares as str)."""
    return str(value)


# ── who may moderate ────────────────────────────────────────────────────


def actor_admin_team_ids(actor: m.User) -> set[str]:
    """Team ids where ``actor`` is a team ADMIN or the team OWNER."""
    ids: set[str] = set()
    for membership in getattr(actor, "teams", None) or []:
        if membership.role == m.TeamRoles.ADMIN or membership.is_owner:
            ids.add(_sid(membership.team_id))
    return ids


def can_moderate_stream(actor: m.User, stream: m.Stream | None, *, admin_team_ids: set[str] | None = None) -> bool:
    """May ``actor`` moderate ``stream``?

    Superuser, the stream owner, or a team ADMIN/OWNER of a team assigned to
    the stream (D1). ``admin_team_ids`` may be precomputed (the list-stamp
    path) to avoid re-deriving it per stream.
    """
    if stream is None:
        return False
    if actor.is_superuser:
        return True
    if stream.owner_id is not None and _sid(stream.owner_id) == _sid(actor.id):
        return True
    team_ids = admin_team_ids if admin_team_ids is not None else actor_admin_team_ids(actor)
    return any(_sid(team.id) in team_ids for team in (stream.teams or []))


def can_moderate_team(actor: m.User, team: m.Team | None) -> bool:
    """May ``actor`` moderate ``team``'s members? Superuser, team admin/owner."""
    if team is None:
        return False
    if actor.is_superuser:
        return True
    for membership in getattr(actor, "teams", None) or []:
        if _sid(membership.team_id) == _sid(team.id) and (membership.role == m.TeamRoles.ADMIN or membership.is_owner):
            return True
    return False


def can_ban_in_stream(actor: m.User, stream: m.Stream | None) -> bool:
    """Bans are stream STRUCTURE: stream owner or superuser only (D1)."""
    if stream is None:
        return False
    if actor.is_superuser:
        return True
    return stream.owner_id is not None and _sid(stream.owner_id) == _sid(actor.id)


# ── restriction / ban lookups ───────────────────────────────────────────


async def get_restriction(session: AsyncSession, user_id: object, stream_id: object) -> m.StreamUserRestriction | None:
    """The user's restriction row on the stream (None = no row)."""
    return await session.scalar(
        select(m.StreamUserRestriction).where(
            m.StreamUserRestriction.user_id == user_id,
            m.StreamUserRestriction.stream_id == stream_id,
        )
    )


async def is_post_restricted(session: AsyncSession, user_id: object, stream_id: object) -> bool:
    """True when the user may NOT post in the stream right now.

    A restriction blocks posting when ``can_post`` is False AND the mute has
    not expired (``muted_until`` NULL = permanent, future = timed-out, past
    = expired → not blocked).
    """
    row = await get_restriction(session, user_id, stream_id)
    if row is None or row.can_post:
        return False
    if row.muted_until is None:
        return True
    muted_until = row.muted_until
    if muted_until.tzinfo is None:
        muted_until = muted_until.replace(tzinfo=UTC)
    return muted_until > _now()


async def is_banned(session: AsyncSession, user_id: object, stream_id: object) -> bool:
    """True when the user is banned from the stream."""
    row = await session.scalar(
        select(m.StreamBan.id).where(
            m.StreamBan.user_id == user_id,
            m.StreamBan.stream_id == stream_id,
        )
    )
    return row is not None


async def restricted_stream_ids(session: AsyncSession, user_id: object) -> set[str]:
    """Streams where the user is banned OR has an active DM block (D5)."""
    ids: set[str] = set()
    ban_rows = await session.scalars(
        select(m.StreamBan.stream_id).where(m.StreamBan.user_id == user_id)
    )
    ids.update(_sid(s) for s in ban_rows)
    restriction_rows = await session.execute(
        select(m.StreamUserRestriction.stream_id).where(
            m.StreamUserRestriction.user_id == user_id,
            m.StreamUserRestriction.dm_blocked.is_(True),
        )
    )
    ids.update(_sid(row[0]) for row in restriction_rows)
    return ids


async def user_in_stream(session: AsyncSession, user_id: object, stream_id: object) -> bool:
    """Is the user a subscriber of, or a member of a team assigned to, the
    stream? (The D5 "anyone in the stream" test.)"""
    sub = await session.scalar(
        select(m.StreamSubscription.id).where(
            m.StreamSubscription.user_id == user_id,
            m.StreamSubscription.stream_id == stream_id,
        )
    )
    if sub is not None:
        return True
    member = await session.scalar(
        select(m.TeamMember.id)
        .join(m.stream_team, m.stream_team.c.team_id == m.TeamMember.team_id)
        .where(
            m.TeamMember.user_id == user_id,
            m.stream_team.c.stream_id == stream_id,
        )
    )
    return member is not None


async def dm_blocked_for_peer(session: AsyncSession, user: m.User, peer: m.User | None) -> bool:
    """D5: may ``user`` DM ``peer``?

    Blocked when the user is banned or DM-blocked on ANY stream the peer
    belongs to (subscriber or member of an assigned team). Superusers and
    bots are never blocked by this rule.
    """
    if peer is None or user.is_superuser or getattr(peer, "is_bot", False) or getattr(user, "is_bot", False):
        return False
    restricted = await restricted_stream_ids(session, user.id)
    if not restricted:
        return False
    for stream_id in restricted:
        if await user_in_stream(session, peer.id, stream_id):
            return True
    return False


# ── enforcement (raise the HTTP refusal) ────────────────────────────────


async def enforce_stream_post_allowed(session: AsyncSession, user: m.User, stream_id: object) -> None:
    """403 when the user is banned or muted/timed-out in the stream.

    Called from the message-post and topic-create paths for NON-DM topics.
    Reading is intentionally NOT gated anywhere (house rule).
    """
    if user.is_superuser or getattr(user, "is_bot", False):
        return
    if await is_banned(session, user.id, stream_id):
        raise PermissionDeniedException(detail=BANNED)
    if await is_post_restricted(session, user.id, stream_id):
        row = await get_restriction(session, user.id, stream_id)
        if row is not None and row.muted_until is not None:
            raise PermissionDeniedException(detail=POST_BLOCKED_UNTIL)
        raise PermissionDeniedException(detail=POST_BLOCKED)


async def enforce_dm_allowed(session: AsyncSession, user: m.User, peer: m.User | None) -> None:
    """403 when D5 forbids the user from DMing the peer."""
    if await dm_blocked_for_peer(session, user, peer):
        raise PermissionDeniedException(detail=DM_BLOCKED)


__all__ = (
    "BANNED",
    "DM_BLOCKED",
    "POST_BLOCKED",
    "POST_BLOCKED_UNTIL",
    "actor_admin_team_ids",
    "can_ban_in_stream",
    "can_moderate_stream",
    "can_moderate_team",
    "dm_blocked_for_peer",
    "enforce_dm_allowed",
    "enforce_stream_post_allowed",
    "get_restriction",
    "is_banned",
    "is_post_restricted",
    "restricted_stream_ids",
    "user_in_stream",
)