"""Moderation system unit tests (2026-12-07).

Covers the three tiers and the locked decisions:

- **Policy matrix** — who may moderate a stream (owner / SU / team admin of
  an assigned team, D1) and a team (admin/owner/SU); bans are owner+SU only.
- **Restrictions** — mute/timeout expiry semantics, ban detection, and the
  post-enforcement gate (reading never revoked; superusers/bots exempt).
- **D5** — a user banned/DM-blocked on a stream cannot DM that stream's
  members/subscribers.
- **Service ops** — warn, restrict, ban, remove subscriber, kick + the D3
  rejoin-approval flow, the D2 admin-demotion rule, and SU suspend.

The schema is built from model metadata by conftest, so the four moderation
tables exist here without running migrations.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db import models as m
from app.domain.moderation import policy
from app.domain.moderation.services import ModerationError, ModerationService

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.anyio


# ── fixture helpers ─────────────────────────────────────────────────────


async def _make_user(session: AsyncSession, *, superuser: bool = False, bot: bool = False) -> m.User:
    now = datetime.now(UTC)
    user = m.User(
        id=uuid4(),
        email=f"mod{uuid4().hex[:8]}@example.com",
        name=f"Mod Tester {uuid4().hex[:4]}",
        username=f"mod{uuid4().hex[:8]}",
        hashed_password="x",
        is_active=True,
        is_verified=True,
        is_superuser=superuser,
        is_bot=bot,
        verified_at=now.date(),
        joined_at=now.date(),
        last_seen_at=now,
    )
    session.add(user)
    await session.commit()
    return user


async def _make_stream(session: AsyncSession, *, owner: m.User | None = None) -> m.Stream:
    stream = m.Stream(
        id=uuid4(),
        name=f"modstream-{uuid4().hex[:8]}",
        slug=f"modstream-{uuid4().hex[:8]}",
        mode="project",
        owner_id=(owner.id if owner else None),
    )
    session.add(stream)
    await session.commit()
    return stream


async def _make_team(session: AsyncSession, *, owner: m.User) -> m.Team:
    team = m.Team(
        id=uuid4(),
        name=f"modteam-{uuid4().hex[:8]}",
        slug=f"modteam-{uuid4().hex[:8]}",
        is_active=True,
    )
    session.add(team)
    await session.commit()
    session.add(m.TeamMember(team_id=team.id, user_id=owner.id, role=m.TeamRoles.ADMIN, is_owner=True))
    await session.commit()
    return team


async def _add_membership(session: AsyncSession, team: m.Team, user: m.User, *, role=m.TeamRoles.MEMBER, owner: bool = False) -> m.TeamMember:
    membership = m.TeamMember(team_id=team.id, user_id=user.id, role=role, is_owner=owner)
    session.add(membership)
    await session.commit()
    return membership


async def _assign_team_to_stream(session: AsyncSession, stream: m.Stream, team: m.Team) -> None:
    # Insert into the association table directly — appending to
    # ``stream.teams`` would trigger a lazy load (MissingGreenlet in async
    # tests); the stream's in-memory ``teams`` collection is refreshed by
    # ``_reload_stream`` when a policy check needs it.
    await session.execute(
        m.stream_team.insert().values(stream_id=stream.id, team_id=team.id, is_default=False)
    )
    await session.commit()


async def _reload_stream(session: AsyncSession, stream: m.Stream) -> m.Stream:
    """Re-fetch the stream with its teams selectin-loaded (for policy checks)."""
    fresh = await session.scalar(
        select(m.Stream).where(m.Stream.id == stream.id).options(selectinload(m.Stream.teams))
    )
    return fresh if fresh is not None else stream


async def _reload(session: AsyncSession, user: m.User) -> m.User:
    """Force the selectin team/role relationships to reload after fixture writes."""
    await session.refresh(user)
    return user


# ── policy matrix ───────────────────────────────────────────────────────


async def test_stream_owner_moderates(session: AsyncSession) -> None:
    owner = await _make_user(session)
    stream = await _make_stream(session, owner=owner)
    await _reload(session, owner)
    assert policy.can_moderate_stream(owner, stream) is True
    assert policy.can_ban_in_stream(owner, stream) is True


async def test_superuser_moderates_everything(session: AsyncSession) -> None:
    su = await _make_user(session, superuser=True)
    stream = await _make_stream(session)  # no owner
    await _reload(session, su)
    assert policy.can_moderate_stream(su, stream) is True
    assert policy.can_ban_in_stream(su, stream) is True


async def test_team_admin_of_assigned_team_moderates_stream_d1(session: AsyncSession) -> None:
    admin = await _make_user(session)
    stream = await _make_stream(session)
    team = await _make_team(session, owner=admin)  # admin is the team owner
    await _assign_team_to_stream(session, stream, team)
    await _reload(session, admin)
    stream = await _reload_stream(session, stream)
    # D1: a team admin of an assigned team moderates the stream's members.
    assert policy.can_moderate_stream(admin, stream) is True
    # But bans are structure — owner+SU only.
    assert policy.can_ban_in_stream(admin, stream) is False


async def test_plain_member_cannot_moderate_stream(session: AsyncSession) -> None:
    member = await _make_user(session)
    stream = await _make_stream(session)
    team = await _make_team(session, owner=await _make_user(session))
    await _add_membership(session, team, member)
    await _assign_team_to_stream(session, stream, team)
    await _reload(session, member)
    stream = await _reload_stream(session, stream)
    assert policy.can_moderate_stream(member, stream) is False
    assert policy.can_moderate_team(member, team) is False


async def test_team_admin_moderates_own_team(session: AsyncSession) -> None:
    admin = await _make_user(session)
    team = await _make_team(session, owner=admin)
    await _reload(session, admin)
    assert policy.can_moderate_team(admin, team) is True


# ── restriction semantics ───────────────────────────────────────────────


async def test_post_restricted_expiry_semantics(session: AsyncSession) -> None:
    su = await _make_user(session, superuser=True)
    user = await _make_user(session)
    stream = await _make_stream(session)
    svc = ModerationService(session=session)

    # Permanent mute (no muted_until) → blocked.
    await svc.restrict(su, target_user_id=user.id, stream_id=stream.id, mute_minutes=None, block_dm=False)
    assert await policy.is_post_restricted(session, user.id, stream.id) is True

    # Timed-out but not yet expired → blocked.
    await svc.restrict(su, target_user_id=user.id, stream_id=stream.id, mute_minutes=60, block_dm=False)
    assert await policy.is_post_restricted(session, user.id, stream.id) is True

    # Expired mute → allowed.
    row = await policy.get_restriction(session, user.id, stream.id)
    row.muted_until = datetime.now(UTC) - timedelta(minutes=5)
    await session.commit()
    assert await policy.is_post_restricted(session, user.id, stream.id) is False


async def test_ban_detection(session: AsyncSession) -> None:
    su = await _make_user(session, superuser=True)
    user = await _make_user(session)
    stream = await _make_stream(session)
    svc = ModerationService(session=session)
    assert await policy.is_banned(session, user.id, stream.id) is False
    await svc.ban(su, target_user_id=user.id, stream_id=stream.id, reason="spam")
    assert await policy.is_banned(session, user.id, stream.id) is True


async def test_enforce_stream_post_allowed(session: AsyncSession) -> None:
    su = await _make_user(session, superuser=True)
    muted = await _make_user(session)
    normal = await _make_user(session)
    stream = await _make_stream(session)
    svc = ModerationService(session=session)
    await svc.restrict(su, target_user_id=muted.id, stream_id=stream.id, mute_minutes=60, block_dm=False)

    from litestar.exceptions import PermissionDeniedException

    # Muted user is refused.
    with pytest.raises(PermissionDeniedException):
        await policy.enforce_stream_post_allowed(session, muted, stream.id)
    # Normal user passes.
    await policy.enforce_stream_post_allowed(session, normal, stream.id)
    # Superuser is exempt even if a restriction row somehow existed.
    await policy.enforce_stream_post_allowed(session, su, stream.id)


# ── D5: DM blocking ─────────────────────────────────────────────────────


async def test_dm_blocked_for_stream_member_d5(session: AsyncSession) -> None:
    su = await _make_user(session, superuser=True)
    blocked = await _make_user(session)
    peer = await _make_user(session)
    stream = await _make_stream(session)
    # peer is a subscriber of the stream; blocked user is DM-blocked on it.
    session.add(m.StreamSubscription(user_id=peer.id, stream_id=stream.id))
    await session.commit()
    svc = ModerationService(session=session)
    await svc.restrict(su, target_user_id=blocked.id, stream_id=stream.id, mute_minutes=None, block_dm=True)

    assert await policy.dm_blocked_for_peer(session, blocked, peer) is True
    # A peer NOT in the stream is still DM-able.
    outsider = await _make_user(session)
    assert await policy.dm_blocked_for_peer(session, blocked, outsider) is False


async def test_decide_dm_reflects_stream_block(session: AsyncSession) -> None:
    from app.domain.dms.policy import decide_dm

    su = await _make_user(session, superuser=True)
    blocked = await _make_user(session)
    peer = await _make_user(session)
    stream = await _make_stream(session)
    session.add(m.StreamSubscription(user_id=peer.id, stream_id=stream.id))
    await session.commit()
    svc = ModerationService(session=session)
    await svc.restrict(su, target_user_id=blocked.id, stream_id=stream.id, mute_minutes=None, block_dm=True)

    decision = await decide_dm(session, blocked, peer)
    assert decision.allowed is False
    assert decision.source == "stream"


# ── service ops ─────────────────────────────────────────────────────────


async def test_warn_creates_record_and_audit(session: AsyncSession) -> None:
    issuer = await _make_user(session)
    target = await _make_user(session)
    stream = await _make_stream(session, owner=issuer)
    await _reload(session, issuer)
    svc = ModerationService(session=session)

    warning = await svc.warn(issuer, target_user_id=target.id, scope_type="stream", scope_id=stream.id, reason="be nice")
    assert warning.scope_type == "stream"
    assert str(warning.target_user_id) == str(target.id)

    audits = await session.scalars(select(m.AuditLog).where(m.AuditLog.action == "moderation.warning_issued"))
    assert len(list(audits)) == 1


async def test_warn_refuses_superuser_target_for_local(session: AsyncSession) -> None:
    issuer = await _make_user(session)
    su = await _make_user(session, superuser=True)
    svc = ModerationService(session=session)
    with pytest.raises(ModerationError):
        await svc.warn(issuer, target_user_id=su.id, scope_type="org", scope_id=None)


async def test_cannot_moderate_stream_owner(session: AsyncSession) -> None:
    owner = await _make_user(session)
    admin = await _make_user(session)
    stream = await _make_stream(session, owner=owner)
    team = await _make_team(session, owner=admin)
    await _assign_team_to_stream(session, stream, team)
    await _reload(session, admin)
    svc = ModerationService(session=session)
    # The team admin cannot restrict the stream OWNER.
    with pytest.raises(ModerationError):
        await svc.restrict(admin, target_user_id=owner.id, stream_id=stream.id, mute_minutes=10, block_dm=False)


async def test_ban_requires_owner_or_su(session: AsyncSession) -> None:
    admin = await _make_user(session)
    target = await _make_user(session)
    stream = await _make_stream(session)  # no owner
    team = await _make_team(session, owner=admin)
    await _assign_team_to_stream(session, stream, team)
    await _reload(session, admin)
    svc = ModerationService(session=session)
    # Team admin (D1) can mute but NOT ban.
    with pytest.raises(ModerationError):
        await svc.ban(admin, target_user_id=target.id, stream_id=stream.id)


async def test_kick_then_rejoin_approval_d3(session: AsyncSession) -> None:
    owner = await _make_user(session)
    member = await _make_user(session)
    team = await _make_team(session, owner=owner)
    await _add_membership(session, team, member)
    await _reload(session, owner)
    svc = ModerationService(session=session)

    # Kick the member.
    await svc.kick_member(owner, team_id=team.id, target_user_id=member.id, reason="inactivity")
    assert await session.scalar(
        select(m.TeamMember).where(m.TeamMember.team_id == team.id, m.TeamMember.user_id == member.id)
    ) is None

    # Member requests to rejoin.
    req = await svc.request_rejoin(member, team_id=team.id, message="sorry!")
    assert req.status == "pending"

    # A second pending request is idempotent (same row back).
    req2 = await svc.request_rejoin(member, team_id=team.id)
    assert req2.id == req.id

    # Owner approves → membership restored as MEMBER.
    await svc.decide_rejoin(owner, request_id=req.id, approve=True)
    restored = await session.scalar(
        select(m.TeamMember).where(m.TeamMember.team_id == team.id, m.TeamMember.user_id == member.id)
    )
    assert restored is not None
    assert restored.role == m.TeamRoles.MEMBER
    assert restored.is_owner is False


async def test_change_role_d2_admin_cannot_demote_admin(session: AsyncSession) -> None:
    owner = await _make_user(session)
    admin = await _make_user(session)
    member = await _make_user(session)
    team = await _make_team(session, owner=owner)
    await _add_membership(session, team, admin, role=m.TeamRoles.ADMIN)
    await _add_membership(session, team, member)
    await _reload(session, admin)
    svc = ModerationService(session=session)

    # A team ADMIN cannot demote another ADMIN (D2) — contact the owner.
    with pytest.raises(ModerationError):
        await svc.change_role(admin, team_id=team.id, target_user_id=admin.id, new_role=m.TeamRoles.MEMBER)

    # The OWNER can demote an admin.
    await _reload(session, owner)
    await svc.change_role(owner, team_id=team.id, target_user_id=admin.id, new_role=m.TeamRoles.MEMBER)
    demoted = await session.scalar(
        select(m.TeamMember).where(m.TeamMember.team_id == team.id, m.TeamMember.user_id == admin.id)
    )
    assert demoted.role == m.TeamRoles.MEMBER


async def test_team_admin_can_promote_member(session: AsyncSession) -> None:
    owner = await _make_user(session)
    admin = await _make_user(session)
    member = await _make_user(session)
    team = await _make_team(session, owner=owner)
    await _add_membership(session, team, admin, role=m.TeamRoles.ADMIN)
    await _add_membership(session, team, member)
    await _reload(session, admin)
    svc = ModerationService(session=session)
    # Promoting a MEMBER is not a demotion — allowed for team admins.
    await svc.change_role(admin, team_id=team.id, target_user_id=member.id, new_role=m.TeamRoles.ADMIN)
    promoted = await session.scalar(
        select(m.TeamMember).where(m.TeamMember.team_id == team.id, m.TeamMember.user_id == member.id)
    )
    assert promoted.role == m.TeamRoles.ADMIN


async def test_suspend_requires_superuser(session: AsyncSession) -> None:
    local = await _make_user(session)
    target = await _make_user(session)
    su = await _make_user(session, superuser=True)
    svc = ModerationService(session=session)
    with pytest.raises(ModerationError):
        await svc.suspend(local, target_user_id=target.id)
    await svc.suspend(su, target_user_id=target.id, reason="abuse")
    await session.refresh(target)
    assert target.is_active is False