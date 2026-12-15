"""Moderation service — every mutation, its private notice (D4), and its
audit-trail entry.

One service owns the whole moderation surface so the notice + audit +
realtime broadcast can never drift apart between actions. Every public
method:

1. validates the actor's tier + the target-specific rules (owner/SU are
   never moderated by locals; D2 admin-demotion rule; no self-actions),
2. mutates the relevant row(s),
3. sends the moderated user a PRIVATE bell + Sprinty DM with the reason
   (decision D4 — no public shaming),
4. writes an ``audit_log`` entry (``moderation.*``) so superusers can review
   — moderators are moderated too.

Commits are explicit and scalars are captured BEFORE any committing call
(the MissingGreenlet house rule).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

import structlog
from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db import models as m
from app.domain.moderation import policy
from app.lib.utils.pk import coerce_pk

if TYPE_CHECKING:
    from litestar.channels import ChannelsPlugin

logger = structlog.get_logger()

# Audit action vocabulary (all start with ``moderation.`` so the SU review
# endpoint can filter on the prefix).
ACT_WARNING = "moderation.warning_issued"
ACT_RESTRICT = "moderation.restriction_applied"
ACT_RESTRICT_LIFT = "moderation.restriction_lifted"
ACT_BAN = "moderation.banned"
ACT_UNBAN = "moderation.unbanned"
ACT_REMOVED = "moderation.subscriber_removed"
ACT_KICK = "moderation.member_kicked"
ACT_ROLE = "moderation.role_changed"
ACT_REJOIN_REQ = "moderation.rejoin_requested"
ACT_REJOIN_DECIDE = "moderation.rejoin_decided"
ACT_SUSPEND = "moderation.user_suspended"
ACT_REINSTATE = "moderation.user_reinstated"


class ModerationError(Exception):
    """A moderation action was refused (tier, target rule, or state)."""


class ModerationService(service.SQLAlchemyAsyncRepositoryService[m.StreamUserRestriction]):
    """Owns every moderation mutation + its notice + audit trail."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.StreamUserRestriction]):
        """StreamUserRestriction SQLAlchemy Repository."""

        model_type = m.StreamUserRestriction

    repository_type = Repo

    # ── internal helpers ──────────────────────────────────────────────

    @property
    def session(self):  # noqa: ANN201 — convenience alias
        return self.repository.session

    async def _user(self, user_id: object) -> m.User | None:
        return await self.session.get(m.User, coerce_pk(user_id))

    async def _stream(self, stream_id: object) -> m.Stream | None:
        # select + selectinload rather than session.get: the stream may
        # already sit in the identity map WITHOUT its teams collection, and
        # `can_moderate_stream` reads `stream.teams` — a lazy load there
        # would MissingGreenlet. The selectinload guarantees it is loaded.
        stmt = (
            select(m.Stream)
            .where(m.Stream.id == coerce_pk(stream_id))
            .options(selectinload(m.Stream.teams))
        )
        return await self.session.scalar(stmt)

    async def _team(self, team_id: object) -> m.Team | None:
        return await self.session.get(m.Team, coerce_pk(team_id))

    async def _membership(self, team_id: object, user_id: object) -> m.TeamMember | None:
        return await self.session.scalar(
            select(m.TeamMember).where(
                m.TeamMember.team_id == coerce_pk(team_id),
                m.TeamMember.user_id == coerce_pk(user_id),
            )
        )

    async def _subscription(self, stream_id: object, user_id: object) -> m.StreamSubscription | None:
        return await self.session.scalar(
            select(m.StreamSubscription).where(
                m.StreamSubscription.stream_id == coerce_pk(stream_id),
                m.StreamSubscription.user_id == coerce_pk(user_id),
            )
        )

    async def _audit(
        self,
        actor: m.User | None,
        action: str,
        *,
        target_type: str,
        target_id: object,
        target_label: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        entry = m.AuditLog(
            actor_id=str(actor.id) if actor else None,
            actor_email=(actor.email if actor else None),
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            target_label=target_label,
            details=details,
        )
        self.session.add(entry)

    async def _notify(
        self,
        channels: ChannelsPlugin | None,
        *,
        target_user_id: object,
        actor: m.User | None,
        type: str,  # noqa: A002 — mirrors NotificationService.notify keyword
        title: str,
        body: str | None,
        stream_id: object = None,
        dm_body: str | None = None,
    ) -> None:
        """Private bell + Sprinty DM (D4). Never raises — a notice failure
        must not roll back the moderation action itself."""
        from app.domain.notifications.services import NotificationService

        try:
            await NotificationService(self.session).notify(
                channels,
                recipient_ids=[target_user_id],
                type=type,
                title=title,
                body=body,
                actor_id=(actor.id if actor else None),
                actor_name=(actor.name if actor else None),
                stream_id=(str(stream_id) if stream_id is not None else None),
            )
        except Exception:  # noqa: BLE001 — notices are best-effort
            logger.exception("moderation notify failed", type=type, target=str(target_user_id))

        if dm_body:
            try:
                await self._sprinty_dm(target_user_id, dm_body)
            except Exception:  # noqa: BLE001
                logger.exception("moderation sprinty dm failed", target=str(target_user_id))

    async def _sprinty_dm(self, target_user_id: object, content: str) -> None:
        """Deliver a private Sprinty DM (the check-in DM pattern, reused)."""
        from app.domain.bots.services import BotService
        from app.domain.dms.policy import decide_dm
        from app.domain.dms.services import DirectMessageService

        bot = await BotService(self.session).sprinty()
        target = await self._user(target_user_id)
        if target is None or not target.is_active:
            return
        if not (await decide_dm(self.session, bot, target)).allowed:
            return
        dm_topic, _created = await DirectMessageService(self.session).find_or_create(bot.id, target.id)
        await BotService(self.session).post_message(dm_topic.id, content, commit=True)

    # ── warnings (L0) ─────────────────────────────────────────────────

    async def warn(
        self,
        actor: m.User,
        *,
        target_user_id: object,
        scope_type: str,
        scope_id: object | None = None,
        reason: str | None = None,
        channels: ChannelsPlugin | None = None,
    ) -> m.ModerationWarning:
        target = await self._user(target_user_id)
        if target is None:
            raise ModerationError("User not found.")
        if target.is_superuser and not actor.is_superuser:
            raise ModerationError("You cannot warn a superuser.")
        if str(target.id) == str(actor.id):
            raise ModerationError("You cannot warn yourself.")

        warning = m.ModerationWarning(
            target_user_id=target.id,
            issuer_id=actor.id,
            scope_type=scope_type,
            scope_id=coerce_pk(scope_id) if scope_id is not None else None,
            reason=reason,
        )
        self.session.add(warning)
        await self._audit(
            actor,
            ACT_WARNING,
            target_type="user",
            target_id=target.id,
            target_label=target.name or target.email,
            details={"scope_type": scope_type, "scope_id": str(scope_id) if scope_id else None, "reason": reason},
        )
        await self.session.commit()

        scope_label = await self._scope_label(scope_type, scope_id)
        body = reason or "You received a moderation warning."
        await self._notify(
            channels,
            target_user_id=target.id,
            actor=actor,
            type="moderation_warning",
            title=f"Warning in {scope_label}" if scope_label else "Moderation warning",
            body=body,
            stream_id=scope_id if scope_type == "stream" else None,
            dm_body=f"⚠️ **Moderation warning**{(' in ' + scope_label) if scope_label else ''}.\n\n{body}",
        )
        return warning

    async def _scope_label(self, scope_type: str, scope_id: object | None) -> str | None:
        if scope_id is None:
            return None
        if scope_type == "stream":
            stream = await self._stream(scope_id)
            return f"#{stream.name}" if stream else None
        if scope_type == "team":
            team = await self._team(scope_id)
            return team.name if team else None
        return None

    # ── restrictions (mute / timeout / DM-block) ──────────────────────

    async def restrict(
        self,
        actor: m.User,
        *,
        target_user_id: object,
        stream_id: object,
        mute_minutes: int | None = None,
        block_dm: bool = False,
        reason: str | None = None,
        channels: ChannelsPlugin | None = None,
    ) -> m.StreamUserRestriction:
        stream = await self._stream(stream_id)
        if stream is None:
            raise ModerationError("Stream not found.")
        if not policy.can_moderate_stream(actor, stream):
            raise ModerationError("You do not have moderation rights on this stream.")
        target = await self._user(target_user_id)
        if target is None:
            raise ModerationError("User not found.")
        self._assert_not_protected(actor, target, stream)

        now = datetime.now(UTC)
        # Semantics: mute_minutes>0 = timed-out; mute_minutes None with no
        # DM block = PERMANENT mute (until lifted); block_dm True alone =
        # DM-block only (posting stays allowed). At least one effect is
        # always applied, so there is no refused combination.
        if mute_minutes is not None and mute_minutes <= 0:
            mute_minutes = None
        muted_until = now + timedelta(minutes=mute_minutes) if mute_minutes else None
        permanent_mute = mute_minutes is None and not block_dm

        row = await policy.get_restriction(self.session, target.id, stream.id)
        if row is None:
            row = m.StreamUserRestriction(user_id=target.id, stream_id=stream.id)
            self.session.add(row)
        if mute_minutes is not None or permanent_mute:
            row.can_post = False
            row.muted_until = muted_until
        row.dm_blocked = block_dm or row.dm_blocked
        row.reason = reason
        row.imposed_by = actor.id
        row.imposed_at = now
        await self._audit(
            actor,
            ACT_RESTRICT,
            target_type="user",
            target_id=target.id,
            target_label=target.name or target.email,
            details={
                "stream_id": str(stream.id),
                "stream_name": stream.name,
                "mute_minutes": mute_minutes,
                "muted_until": muted_until.isoformat() if muted_until else None,
                "dm_blocked": block_dm,
                "reason": reason,
            },
        )
        await self.session.commit()

        await self._broadcast_restriction(channels, str(stream.id), str(target.id), True)
        until_label = f" until {muted_until:%Y-%m-%d %H:%M} UTC" if muted_until else ""
        body = reason or ("You have been muted in this stream." if mute_minutes else "Direct messaging is restricted.")
        await self._notify(
            channels,
            target_user_id=target.id,
            actor=actor,
            type="moderation_muted",
            title=f"Muted in #{stream.name}",
            body=body + until_label,
            stream_id=stream.id,
            dm_body=(
                f"🔇 **You were muted in #{stream.name}**{until_label}.\n\n{body}"
                if mute_minutes
                else f"🚫 **Direct messaging is restricted for you in #{stream.name}.**\n\n{body}"
            ),
        )
        return row

    async def lift_restriction(
        self,
        actor: m.User,
        *,
        target_user_id: object,
        stream_id: object,
        channels: ChannelsPlugin | None = None,
    ) -> bool:
        stream = await self._stream(stream_id)
        if stream is None:
            raise ModerationError("Stream not found.")
        if not policy.can_moderate_stream(actor, stream):
            raise ModerationError("You do not have moderation rights on this stream.")
        row = await policy.get_restriction(self.session, target_user_id, stream.id)
        if row is None:
            return False
        target_label = str(target_user_id)
        target = await self._user(target_user_id)
        if target is not None:
            target_label = target.name or target.email
        await self._audit(
            actor,
            ACT_RESTRICT_LIFT,
            target_type="user",
            target_id=target_user_id,
            target_label=target_label,
            details={"stream_id": str(stream.id)},
        )
        await self.session.delete(row)
        await self.session.commit()
        await self._broadcast_restriction(channels, str(stream.id), str(target_user_id), False)
        return True

    async def list_stream_restrictions(self, stream_id: object) -> list[dict[str, Any]]:
        rows = await self.session.scalars(
            select(m.StreamUserRestriction).where(m.StreamUserRestriction.stream_id == coerce_pk(stream_id))
        )
        out: list[dict[str, Any]] = []
        for row in rows:
            user = await self._user(row.user_id)
            out.append(
                {
                    "user_id": str(row.user_id),
                    "user_name": (user.name or user.email) if user else None,
                    "can_post": row.can_post,
                    "muted_until": row.muted_until.isoformat() if row.muted_until else None,
                    "dm_blocked": row.dm_blocked,
                    "reason": row.reason,
                    "imposed_at": row.imposed_at.isoformat() if row.imposed_at else None,
                }
            )
        return out

    # ── bans (stream structure — owner/SU only) ───────────────────────

    async def ban(
        self,
        actor: m.User,
        *,
        target_user_id: object,
        stream_id: object,
        reason: str | None = None,
        channels: ChannelsPlugin | None = None,
    ) -> m.StreamBan:
        stream = await self._stream(stream_id)
        if stream is None:
            raise ModerationError("Stream not found.")
        if not policy.can_ban_in_stream(actor, stream):
            raise ModerationError("Only the stream owner or a superuser can ban from a stream.")
        target = await self._user(target_user_id)
        if target is None:
            raise ModerationError("User not found.")
        self._assert_not_protected(actor, target, stream)

        existing = await self.session.scalar(
            select(m.StreamBan).where(
                m.StreamBan.user_id == target.id,
                m.StreamBan.stream_id == stream.id,
            )
        )
        if existing is not None:
            return existing
        ban_row = m.StreamBan(user_id=target.id, stream_id=stream.id, banned_by=actor.id, reason=reason)
        self.session.add(ban_row)
        # A ban also drops any direct subscription (access recomputes anyway,
        # but the row should not linger as a phantom membership).
        sub = await self._subscription(stream.id, target.id)
        if sub is not None:
            await self.session.delete(sub)
        await self._audit(
            actor,
            ACT_BAN,
            target_type="user",
            target_id=target.id,
            target_label=target.name or target.email,
            details={"stream_id": str(stream.id), "stream_name": stream.name, "reason": reason},
        )
        await self.session.commit()

        await self._publish(channels, "stream.member_removed", {"stream_id": str(stream.id), "user_id": str(target.id)})
        body = reason or "You have been removed from this stream."
        await self._notify(
            channels,
            target_user_id=target.id,
            actor=actor,
            type="moderation_banned",
            title=f"Removed from #{stream.name}",
            body=body,
            stream_id=stream.id,
            dm_body=f"🚫 **You were removed from #{stream.name}.**\n\n{body}",
        )
        return ban_row

    async def unban(
        self,
        actor: m.User,
        *,
        target_user_id: object,
        stream_id: object,
        channels: ChannelsPlugin | None = None,
    ) -> bool:
        stream = await self._stream(stream_id)
        if stream is None:
            raise ModerationError("Stream not found.")
        if not policy.can_ban_in_stream(actor, stream):
            raise ModerationError("Only the stream owner or a superuser can unban from a stream.")
        row = await self.session.scalar(
            select(m.StreamBan).where(
                m.StreamBan.user_id == coerce_pk(target_user_id),
                m.StreamBan.stream_id == stream.id,
            )
        )
        if row is None:
            return False
        await self._audit(
            actor,
            ACT_UNBAN,
            target_type="user",
            target_id=target_user_id,
            details={"stream_id": str(stream.id)},
        )
        await self.session.delete(row)
        await self.session.commit()
        return True

    async def list_stream_bans(self, stream_id: object) -> list[dict[str, Any]]:
        rows = await self.session.scalars(select(m.StreamBan).where(m.StreamBan.stream_id == coerce_pk(stream_id)))
        out: list[dict[str, Any]] = []
        for row in rows:
            user = await self._user(row.user_id)
            out.append(
                {
                    "user_id": str(row.user_id),
                    "user_name": (user.name or user.email) if user else None,
                    "reason": row.reason,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
            )
        return out

    # ── subscriber removal (stream scope) ─────────────────────────────

    async def remove_subscriber(
        self,
        actor: m.User,
        *,
        target_user_id: object,
        stream_id: object,
        channels: ChannelsPlugin | None = None,
    ) -> bool:
        stream = await self._stream(stream_id)
        if stream is None:
            raise ModerationError("Stream not found.")
        if not policy.can_moderate_stream(actor, stream):
            raise ModerationError("You do not have moderation rights on this stream.")
        target = await self._user(target_user_id)
        if target is None:
            raise ModerationError("User not found.")
        self._assert_not_protected(actor, target, stream)
        sub = await self._subscription(stream.id, target.id)
        if sub is None:
            return False
        await self._audit(
            actor,
            ACT_REMOVED,
            target_type="user",
            target_id=target.id,
            target_label=target.name or target.email,
            details={"stream_id": str(stream.id), "stream_name": stream.name},
        )
        await self.session.delete(sub)
        await self.session.commit()
        await self._publish(channels, "stream.member_removed", {"stream_id": str(stream.id), "user_id": str(target.id)})
        await self._notify(
            channels,
            target_user_id=target.id,
            actor=actor,
            type="moderation_removed",
            title=f"Removed from #{stream.name}",
            body="You were removed from this stream.",
            stream_id=stream.id,
            dm_body=f"📤 **You were removed from #{stream.name}.**",
        )
        return True

    # ── team kick + rejoin approval (D3) ──────────────────────────────

    async def kick_member(
        self,
        actor: m.User,
        *,
        team_id: object,
        target_user_id: object,
        reason: str | None = None,
        channels: ChannelsPlugin | None = None,
    ) -> bool:
        team = await self._team(team_id)
        if team is None:
            raise ModerationError("Team not found.")
        if not policy.can_moderate_team(actor, team):
            raise ModerationError("You do not have moderation rights on this team.")
        target = await self._user(target_user_id)
        if target is None:
            raise ModerationError("User not found.")
        membership = await self._membership(team.id, target.id)
        if membership is None:
            raise ModerationError("User is not a member of this team.")
        # Owner protection: an admin cannot kick the team owner; only the
        # owner themself (or SU) can.
        if membership.is_owner and not (actor.is_superuser or membership.user_id == coerce_pk(actor.id)):
            raise ModerationError("You cannot remove the team owner.")
        if str(target.id) == str(actor.id) and not actor.is_superuser:
            raise ModerationError("You cannot remove yourself — leave the team instead.")

        await self._audit(
            actor,
            ACT_KICK,
            target_type="user",
            target_id=target.id,
            target_label=target.name or target.email,
            details={"team_id": str(team.id), "team_name": team.name, "reason": reason},
        )
        await self.session.delete(membership)
        await self.session.commit()

        await self._notify_team_admins(
            channels,
            team_id=team.id,
            actor=actor,
            type="team_rejoin_requested",
            title=f"{target.name or target.email} may request to rejoin {team.name}",
            body=reason,
        )
        await self._notify(
            channels,
            target_user_id=target.id,
            actor=actor,
            type="moderation_removed",
            title=f"Removed from {team.name}",
            body=reason or "You were removed from this team.",
            dm_body=(
                f"📤 **You were removed from the team {team.name}.**\n\n"
                f"{reason or ''}\n\nYou can request to rejoin from the team page."
            ),
        )
        return True

    async def request_rejoin(
        self,
        user: m.User,
        *,
        team_id: object,
        message: str | None = None,
        channels: ChannelsPlugin | None = None,
    ) -> m.TeamRejoinRequest:
        team = await self._team(team_id)
        if team is None:
            raise ModerationError("Team not found.")
        # Already a member? Nothing to request.
        if await self._membership(team.id, user.id) is not None:
            raise ModerationError("You are already a member of this team.")
        pending = await self.session.scalar(
            select(m.TeamRejoinRequest).where(
                m.TeamRejoinRequest.team_id == team.id,
                m.TeamRejoinRequest.user_id == user.id,
                m.TeamRejoinRequest.status == "pending",
            )
        )
        if pending is not None:
            return pending
        req = m.TeamRejoinRequest(
            user_id=user.id,
            team_id=team.id,
            status="pending",
            message=message,
            requested_at=datetime.now(UTC),
        )
        self.session.add(req)
        await self._audit(
            user,
            ACT_REJOIN_REQ,
            target_type="team",
            target_id=team.id,
            target_label=team.name,
            details={"user_id": str(user.id)},
        )
        await self.session.commit()
        await self._notify_team_admins(
            channels,
            team_id=team.id,
            actor=user,
            type="team_rejoin_requested",
            title=f"{user.name or user.email} requested to rejoin {team.name}",
            body=message,
        )
        return req

    async def decide_rejoin(
        self,
        actor: m.User,
        *,
        request_id: object,
        approve: bool,
        note: str | None = None,
        channels: ChannelsPlugin | None = None,
    ) -> m.TeamRejoinRequest:
        req = await self.session.get(m.TeamRejoinRequest, coerce_pk(request_id))
        if req is None:
            raise ModerationError("Rejoin request not found.")
        if req.status != "pending":
            raise ModerationError("This request has already been decided.")
        team = await self._team(req.team_id)
        if team is None:
            raise ModerationError("Team not found.")
        if not policy.can_moderate_team(actor, team):
            raise ModerationError("You do not have moderation rights on this team.")
        requester = await self._user(req.user_id)

        req.status = "approved" if approve else "denied"
        req.decided_by = actor.id
        req.decided_at = datetime.now(UTC)
        req.decision_note = note
        if approve and requester is not None:
            # Re-add as MEMBER — never restores a prior admin/owner role.
            existing = await self._membership(team.id, requester.id)
            if existing is None:
                self.session.add(m.TeamMember(user_id=requester.id, team_id=team.id, role=m.TeamRoles.MEMBER))
        await self._audit(
            actor,
            ACT_REJOIN_DECIDE,
            target_type="team",
            target_id=team.id,
            target_label=team.name,
            details={"request_id": str(req.id), "user_id": str(req.user_id), "approve": approve, "note": note},
        )
        await self.session.commit()
        if requester is not None:
            await self._notify(
                channels,
                target_user_id=requester.id,
                actor=actor,
                type="team_rejoin_decided",
                title=f"Rejoin {team.name}: {'approved' if approve else 'denied'}",
                body=note,
                dm_body=(
                    f"✅ **Your request to rejoin {team.name} was approved.**"
                    if approve
                    else f"❌ **Your request to rejoin {team.name} was denied.**"
                ),
            )
        return req

    async def list_rejoin_requests(self, team_id: object, *, pending_only: bool = True) -> list[dict[str, Any]]:
        stmt = select(m.TeamRejoinRequest).where(m.TeamRejoinRequest.team_id == coerce_pk(team_id))
        if pending_only:
            stmt = stmt.where(m.TeamRejoinRequest.status == "pending")
        rows = await self.session.scalars(stmt.order_by(m.TeamRejoinRequest.requested_at))
        out: list[dict[str, Any]] = []
        for row in rows:
            user = await self._user(row.user_id)
            out.append(
                {
                    "id": str(row.id),
                    "user_id": str(row.user_id),
                    "user_name": (user.name or user.email) if user else None,
                    "message": row.message,
                    "status": row.status,
                    "requested_at": row.requested_at.isoformat() if row.requested_at else None,
                }
            )
        return out

    # ── role changes (D2) ─────────────────────────────────────────────

    async def change_role(
        self,
        actor: m.User,
        *,
        team_id: object,
        target_user_id: object,
        new_role: str,
        channels: ChannelsPlugin | None = None,
    ) -> m.TeamMember:
        team = await self._team(team_id)
        if team is None:
            raise ModerationError("Team not found.")
        if not policy.can_moderate_team(actor, team):
            raise ModerationError("You do not have moderation rights on this team.")
        if new_role not in (m.TeamRoles.ADMIN, m.TeamRoles.MEMBER):
            raise ModerationError("Invalid role.")
        target_membership = await self._membership(team.id, target_user_id)
        if target_membership is None:
            raise ModerationError("User is not a member of this team.")
        if str(target_membership.user_id) == str(actor.id):
            raise ModerationError("You cannot change your own role.")
        if target_membership.is_owner:
            raise ModerationError("You cannot change the team owner's role — transfer ownership instead.")

        actor_is_owner = any(
            mem.team_id == target_membership.team_id and mem.is_owner for mem in (actor.teams or [])
        ) or actor.is_superuser
        # D2: a team ADMIN may not demote another ADMIN — contact the owner.
        if (
            not actor_is_owner
            and target_membership.role == m.TeamRoles.ADMIN
            and new_role == m.TeamRoles.MEMBER
        ):
            raise ModerationError("Only the team owner can demote an admin. Contact the owner.")

        old_role = target_membership.role
        target_membership.role = new_role
        await self._audit(
            actor,
            ACT_ROLE,
            target_type="user",
            target_id=target_user_id,
            details={"team_id": str(team.id), "old_role": str(old_role), "new_role": new_role},
        )
        await self.session.commit()
        target = await self._user(target_user_id)
        if target is not None:
            await self._notify(
                channels,
                target_user_id=target.id,
                actor=actor,
                type="moderation_role_changed",
                title=f"Your role in {team.name} changed",
                body=f"Your role is now {new_role}.",
            )
        return target_membership

    # ── superuser: suspend / reinstate ────────────────────────────────

    async def suspend(
        self,
        actor: m.User,
        *,
        target_user_id: object,
        reason: str | None = None,
        channels: ChannelsPlugin | None = None,
    ) -> m.User:
        if not actor.is_superuser:
            raise ModerationError("Only a superuser can suspend an account.")
        target = await self._user(target_user_id)
        if target is None:
            raise ModerationError("User not found.")
        if target.is_superuser:
            raise ModerationError("You cannot suspend another superuser.")
        if str(target.id) == str(actor.id):
            raise ModerationError("You cannot suspend yourself.")
        target.is_active = False
        await self._audit(
            actor,
            ACT_SUSPEND,
            target_type="user",
            target_id=target.id,
            target_label=target.name or target.email,
            details={"reason": reason},
        )
        await self.session.commit()
        return target

    async def reinstate(
        self,
        actor: m.User,
        *,
        target_user_id: object,
        channels: ChannelsPlugin | None = None,
    ) -> m.User:
        if not actor.is_superuser:
            raise ModerationError("Only a superuser can reinstate an account.")
        target = await self._user(target_user_id)
        if target is None:
            raise ModerationError("User not found.")
        target.is_active = True
        await self._audit(
            actor,
            ACT_REINSTATE,
            target_type="user",
            target_id=target.id,
            target_label=target.name or target.email,
            details={},
        )
        await self.session.commit()
        return target

    # ── shared guards + broadcasts ────────────────────────────────────

    def _assert_not_protected(self, actor: m.User, target: m.User, stream: m.Stream) -> None:
        """Locals never moderate the stream owner or a superuser."""
        if str(target.id) == str(actor.id):
            raise ModerationError("You cannot moderate yourself.")
        if target.is_superuser and not actor.is_superuser:
            raise ModerationError("You cannot moderate a superuser.")
        if stream.owner_id is not None and str(stream.owner_id) == str(target.id) and not actor.is_superuser:
            raise ModerationError("You cannot moderate the stream owner.")

    async def _publish(self, channels: ChannelsPlugin | None, event_type: str, payload: dict[str, Any]) -> None:
        if channels is None:
            return
        try:
            await channels.wait_published({"type": event_type, **payload}, f"stream:{payload.get('stream_id')}")
        except Exception:  # noqa: BLE001
            logger.exception("moderation publish failed", event=event_type)

    async def _broadcast_restriction(
        self,
        channels: ChannelsPlugin | None,
        stream_id: str,
        user_id: str,
        restricted: bool,
    ) -> None:
        """Tell the moderated user's open tabs (personal channel) and the
        stream's listeners (stream channel) that a restriction changed."""
        if channels is None:
            return
        event_type = "user.restricted" if restricted else "user.restriction_lifted"
        payload = {"type": event_type, "stream_id": stream_id, "user_id": user_id}
        try:
            await channels.wait_published(payload, f"user:{user_id}")
            await channels.wait_published({"type": "stream.restriction_changed", "stream_id": stream_id}, f"stream:{stream_id}")
        except Exception:  # noqa: BLE001
            logger.exception("moderation restriction broadcast failed", stream=stream_id)

    async def _notify_team_admins(
        self,
        channels: ChannelsPlugin | None,
        *,
        team_id: object,
        actor: m.User,
        type: str,  # noqa: A002
        title: str,
        body: str | None,
    ) -> None:
        from app.domain.notifications.services import NotificationService

        admin_ids = await self.session.scalars(
            select(m.TeamMember.user_id).where(
                m.TeamMember.team_id == coerce_pk(team_id),
                (m.TeamMember.role == m.TeamRoles.ADMIN) | (m.TeamMember.is_owner.is_(True)),
            )
        )
        recipients = [uid for uid in admin_ids if str(uid) != str(actor.id)]
        if not recipients:
            return
        try:
            await NotificationService(self.session).notify(
                channels,
                recipient_ids=recipients,
                type=type,
                title=title,
                body=body,
                actor_id=actor.id,
                actor_name=actor.name,
            )
        except Exception:  # noqa: BLE001
            logger.exception("moderation team-admin notify failed", team=str(team_id))


__all__ = ("ModerationError", "ModerationService")