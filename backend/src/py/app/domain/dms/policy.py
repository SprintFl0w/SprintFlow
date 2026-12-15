"""Direct-messaging policy — who may use DMs at all.

Two independent knobs (both default ON, so an upgrade changes nothing):

1. **Org-wide** (superuser-managed): ``system_setting['dm_policy']['allow_dms']``.
   Turning it off removes direct messaging for everyone except superusers —
   they keep it (it is their switch, and they need to reach people).
2. **Per team** (team-admin-managed): ``team.allow_dms``. Turning it off
   removes direct messaging for that team's MEMBERS — they cannot open or
   post in any one-to-one thread, and nobody else can start one with them.
   The rule is about the member, so it holds no matter who reaches out; a
   superuser initiating still hits it (otherwise the team's setting would be
   advisory). Members of several teams are blocked by ANY of them.

Blocked users can still READ threads that existed before the switch flipped
(history is theirs) — only opening a thread and posting are refused. That is
what makes the setting safe to flip mid-conversation. When one side of an
existing pair is blocked, writing is refused for BOTH of them (the other half
would keep messaging someone who cannot answer); reading stays open.

Bots have no teams, so bot threads (Sprinty, webhook bots) are unaffected by
the team rule; the org-wide switch still applies to whoever initiates.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import structlog
from litestar.exceptions import PermissionDeniedException
from sqlalchemy import select

from app.db import models as m

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()

DM_POLICY_KEY = "dm_policy"
ALLOW_DMS_FIELD = "allow_dms"

GLOBAL_DENIED = "Direct messages are disabled by your administrator."
TEAM_DENIED = "Direct messages are disabled for your team."
PEER_TEAM_DENIED = "This user's team has disabled direct messages."
STREAM_DM_DENIED = "Direct messaging is restricted for you in this stream."


@dataclass(frozen=True)
class DmDecision:
    """Result of a policy evaluation. ``source`` names the knob that refused."""

    allowed: bool
    reason: str | None = None
    source: str | None = None  # None | "global" | "team" | "peer_team" | "stream"

    def as_dict(self) -> dict:
        return {"allowed": self.allowed, "reason": self.reason, "source": self.source}


async def get_dm_policy_value(session: AsyncSession) -> dict:
    """The stored org-wide DM policy payload (``{}`` when unset)."""
    row = await session.scalar(select(m.SystemSetting.value).where(m.SystemSetting.key == DM_POLICY_KEY))
    return row if isinstance(row, dict) else {}


async def global_allow_dms(session: AsyncSession) -> bool:
    """Org-wide switch — True unless a superuser explicitly turned it off."""
    return bool((await get_dm_policy_value(session)).get(ALLOW_DMS_FIELD, True))


async def set_global_allow_dms(
    session: AsyncSession,
    allow_dms: bool,
    *,
    actor_id: object | None = None,
) -> dict:
    """Upsert the org-wide switch. Returns the stored payload."""
    value = {ALLOW_DMS_FIELD: bool(allow_dms)}
    setting = await session.scalar(select(m.SystemSetting).where(m.SystemSetting.key == DM_POLICY_KEY))
    if setting is None:
        setting = m.SystemSetting(
            key=DM_POLICY_KEY,
            value=value,
            description="Org-wide direct messaging policy (superuser managed).",
        )
        session.add(setting)
    else:
        setting.value = value
    # SystemSetting.updated_by_id is a str column; the actor UUID is stringified
    setting.updated_by_id = actor_id if actor_id is None else str(actor_id)  # type: ignore[assignment]
    await session.commit()
    logger.info("dm.policy.global_changed", allow_dms=value[ALLOW_DMS_FIELD], actor=str(actor_id))
    return value


async def dm_disabled_teams(session: AsyncSession, user_id: object) -> list[str]:
    """Names of active teams the user belongs to that switched DMs off."""
    rows = (
        (
            await session.execute(
                select(m.Team.name)
                .join(m.TeamMember, m.TeamMember.team_id == m.Team.id)
                .where(
                    m.TeamMember.user_id == str(user_id),
                    m.Team.is_active.is_(True),
                    m.Team.allow_dms.is_(False),
                )
            )
        )
        .scalars()
        .all()
    )
    return sorted(rows)


async def decide_dm(
    session: AsyncSession,
    user: m.User,
    peer: m.User | None = None,
) -> DmDecision:
    """May ``user`` use direct messaging (optionally with ``peer``) right now?

    Single evaluation point — the open-thread endpoint, the DM post guard and
    the client-facing policy endpoint all ask this, so the UI promise and the
    server refusal can never drift apart.

    Exemptions are deliberate:
    - a superuser is never blocked by the org switch (it is their switch);
    - a bot is never blocked by the org switch either — a bot "sending" is
      the reply half of a human's message, and the human side was already
      checked when they posted (blocking it would just silence the assistant);
    - a team's ``allow_dms`` off IS enforced on its members even when a
      superuser knocks: the block belongs to the member, not the visitor.
    """
    is_bot = bool(getattr(user, "is_bot", False))

    if not (user.is_superuser or is_bot) and not await global_allow_dms(session):
        return DmDecision(False, GLOBAL_DENIED, "global")

    if not user.is_superuser and not is_bot and await dm_disabled_teams(session, user.id):
        return DmDecision(False, TEAM_DENIED, "team")

    if peer is not None and not peer.is_bot and await dm_disabled_teams(session, peer.id):
        return DmDecision(False, PEER_TEAM_DENIED, "peer_team")

    # D5 (2026-12-07): stream moderation can revoke a user's DM ability —
    # a user banned or DM-blocked on a stream may not DM anyone who is a
    # member/subscriber of that stream. Superusers and bots are exempt (the
    # helper returns False for them). Only evaluated when a peer is known.
    if peer is not None:
        from app.domain.moderation.policy import dm_blocked_for_peer

        if await dm_blocked_for_peer(session, user, peer):
            return DmDecision(False, STREAM_DM_DENIED, "stream")

    return DmDecision(True)


async def decide_dm_by_id(
    session: AsyncSession,
    user: m.User,
    peer_id: object,
) -> DmDecision:
    """``decide_dm`` with a peer id — no peer row loaded by the caller."""
    peer = await session.get(m.User, str(peer_id))
    if peer is None:
        return DmDecision(True)
    return await decide_dm(session, user, peer)


async def decide_dm_for_topic(session: AsyncSession, user: m.User, topic: m.Topic) -> DmDecision:
    """Policy for posting into an existing DM thread (the peer is the other side)."""
    peer_id = topic.assignee_id if str(topic.reporter_id) == str(user.id) else topic.reporter_id
    if peer_id is None:
        return DmDecision(True)
    return await decide_dm_by_id(session, user, peer_id)


async def enforce_dm_post_allowed(session: AsyncSession, user: m.User, topic: m.Topic) -> None:
    """403 when policy forbids ``user`` from writing into this DM thread.

    Called from the message-post path for ``topic_type == "dm"`` only. Reading
    is intentionally NOT gated: a policy flip must never hide a conversation
    from the two people who wrote it.
    """
    decision = await decide_dm_for_topic(session, user, topic)
    if not decision.allowed:
        logger.info(
            "dm.post_denied",
            topic_id=str(topic.id),
            user_id=str(user.id),
            source=decision.source,
        )
        # detail stays verbatim (may be None — Litestar substitutes its own
        # default title); UIs read `title || detail`, so no fallback here.
        raise PermissionDeniedException(detail=decision.reason)  # type: ignore[arg-type]
