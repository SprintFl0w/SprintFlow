"""Stream lobby policy — who may chat when a lobby is read-only.

ONE knob: ``stream.lobby_read_only`` (2026-10-26). When ON, the lobby's
topic/status activity feed keeps flowing exactly as usual (those ride
``topic_activity`` rows, not messages) but HUMAN chat into the lobby
topic is refused — the composer renders disabled client-side and the
post path 403s server-side. Reading is NEVER gated: a read-only lobby
is a broadcast/announcement channel, not a hidden one.

Who may STILL post (mirrors Telegram/Slack broadcast channels):

- **bots** (``user.is_bot``) — Sprinty/stream announcements, transcripts,
  webhook events and scheduled bot sends are system flow, not chat;
- **superusers** — their switch, they need to reach people;
- **the stream owner**;
- **team ADMINs** (or team owners) of teams ASSIGNED to the stream —
  the moderators of that lobby's audience.

Everyone else gets a readable 403 (Litestar puts it in ``detail``; UIs
read ``title || detail``). The check is cheap in the allow path (the
team-admin lookup only runs for non-owner non-superuser humans) and the
deny path is a couple of seeks.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog
from litestar.exceptions import PermissionDeniedException
from sqlalchemy import or_, select

from app.db import models as m

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()

LOBBY_READ_ONLY_DETAIL = (
    "This lobby is read-only — only the stream owner and team admins can post here."
)


async def _stream_of(session: AsyncSession, topic: m.Topic) -> m.Stream | None:
    """The topic's stream row (explicit get — relationships may be noload)."""
    from app.lib.utils.pk import coerce_pk

    stream_id = getattr(topic, "stream_id", None)
    if stream_id is None:
        return None
    # perf(2026-11): UUID pk — a str pk never hits the identity map and
    # re-runs Stream's whole selectin cascade (teams).
    return await session.get(m.Stream, coerce_pk(str(stream_id)))


def _is_team_admin_of_stream(
    stream: m.Stream,
    memberships: list[m.TeamMember],
) -> bool:
    """Whether any of ``memberships`` is an ADMIN/owner of a team assigned
    to ``stream``. ``stream_team`` is the join table; membership rows are
    matched on team id.
    """
    assigned = {str(t.id) for t in getattr(stream, "teams", []) or []}
    if not assigned:
        return False
    for tm in memberships:
        if str(tm.team_id) not in assigned:
            continue
        if tm.is_owner or str(getattr(tm, "role", "")) == "ADMIN":
            return True
    return False


async def can_post_in_lobby(session: AsyncSession, user: m.User | None, topic: m.Topic) -> bool:
    """Whether ``user`` may post a MESSAGE into this topic.

    False ONLY for the read-only-lobby + non-moderator combination;
    everything else (non-lobby topics, switch off, bots, moderators)
    is True. Used by the post gate AND the lobby GET's per-caller
    ``lobby_can_post`` capability.
    """
    if topic is None or user is None:
        return True  # nothing to gate — never lock by default
    if getattr(topic, "topic_type", "task") != "lobby":
        return True
    stream = await _stream_of(session, topic)
    if stream is None or not bool(getattr(stream, "lobby_read_only", False)):
        return True
    # Bots first — every system flow (announcements, transcripts,
    # webhooks, scheduled bot sends) rides bot identities.
    if bool(getattr(user, "is_bot", False)):
        return True
    if bool(getattr(user, "is_superuser", False)):
        return True
    if stream.owner_id is not None and str(stream.owner_id) == str(user.id):
        return True
    # Team moderator: an ADMIN (or team owner) of a team ASSIGNED to this
    # stream. One seek over the join tables — deliberately NOT the
    # `stream.teams` relationship, whose identity-map state can lag a
    # fresh stream_team assignment.
    is_team_mod = (
        (
            await session.execute(
                select(m.TeamMember.id)
                .join(m.stream_team, m.stream_team.c.team_id == m.TeamMember.team_id)
                .where(
                    m.stream_team.c.stream_id == str(stream.id),
                    m.TeamMember.user_id == str(user.id),
                    or_(m.TeamMember.role == "ADMIN", m.TeamMember.is_owner.is_(True)),
                )
                .limit(1)
            )
        ).first()
        is not None
    )
    return bool(is_team_mod)


async def enforce_lobby_post_allowed(session: AsyncSession, user: m.User, topic: m.Topic) -> None:
    """403 when the read-only lobby switch forbids ``user`` from posting.

    Called from the message-create service for lobby topics (and the
    scheduled-send delivery, whose row is failed instead so the author
    sees WHY their send never landed).
    """
    if await can_post_in_lobby(session, user, topic):
        return
    logger.info(
        "lobby.post_denied",
        topic_id=str(getattr(topic, "id", "")),
        user_id=str(getattr(user, "id", "")),
    )
    raise PermissionDeniedException(detail=LOBBY_READ_ONLY_DETAIL)
