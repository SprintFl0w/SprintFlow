"""Moderation controllers — the REST surface for the three tiers.

Stream scope (``/api/streams/{stream_id}/moderation/...``): owner + team
admins of assigned teams (D1) moderate members; bans are owner/SU only.
Team scope (``/api/teams/{team_id}/moderation/...``): team admin/owner
moderate members (kick + D2 role rules + rejoin approvals). Org scope
(``/api/admin/moderation/...``): superuser suspend/reinstate + the audit log.

Every mutation returns the acted-upon row (or a small dict); refusals are
403 (tier/target rule) or 404 (missing entity).
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Annotated
from uuid import UUID

from litestar import Controller, delete, get, post
from litestar.di import Provide
from litestar.exceptions import HTTPException
from litestar.params import Parameter

from app.db import models as m
from app.domain.moderation import policy
from app.domain.moderation.deps import provide_moderation_service
from app.domain.moderation.guards import (
    requires_stream_moderator,
    requires_stream_owner,
    requires_superuser,
    requires_team_moderator,
)
from app.domain.moderation.schemas import (
    BanRequest,
    KickRequest,
    RemoveSubscriberRequest,
    RestrictRequest,
    RejoinDecision,
    RejoinRequestRequest,
    RoleRequest,
    SuspendRequest,
    WarnRequest,
)
from app.domain.moderation.services import ModerationError, ModerationService

if TYPE_CHECKING:
    from litestar.channels import ChannelsPlugin


def _refuse(e: ModerationError) -> HTTPException:
    """Map a service refusal to an HTTP error (not-found → 404, else 403)."""
    status = 404 if "not found" in str(e).lower() else 403
    return HTTPException(status_code=status, detail=str(e))


class StreamModerationController(Controller):
    """Stream-scoped moderation (owner + assigned-team admins, D1)."""

    tags = ["Moderation"]
    dependencies = {"moderation_service": Provide(provide_moderation_service)}

    @get(operation_id="ListStreamRestrictions", path="/api/streams/{stream_id:uuid}/moderation/restrictions")
    async def list_restrictions(
        self,
        moderation_service: ModerationService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        rows = await moderation_service.list_stream_restrictions(stream_id)
        return {"stream_id": str(stream_id), "restrictions": rows, "count": len(rows)}

    @post(
        operation_id="ApplyStreamRestriction",
        path="/api/streams/{stream_id:uuid}/moderation/restrictions",
        guards=[requires_stream_moderator],
    )
    async def apply_restriction(
        self,
        moderation_service: ModerationService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: RestrictRequest,
    ) -> dict:
        try:
            row = await moderation_service.restrict(
                current_user,
                target_user_id=data.user_id,
                stream_id=stream_id,
                mute_minutes=data.mute_minutes,
                block_dm=data.block_dm,
                reason=data.reason,
                channels=channels,
            )
        except ModerationError as e:
            raise _refuse(e) from e
        return {
            "user_id": str(row.user_id),
            "stream_id": str(row.stream_id),
            "can_post": row.can_post,
            "muted_until": row.muted_until.isoformat() if row.muted_until else None,
            "dm_blocked": row.dm_blocked,
            "reason": row.reason,
        }

    @delete(
        operation_id="LiftStreamRestriction",
        path="/api/streams/{stream_id:uuid}/moderation/restrictions/{user_id:uuid}",
        guards=[requires_stream_moderator],
        status_code=200,
    )
    async def lift_restriction(
        self,
        moderation_service: ModerationService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        user_id: Annotated[UUID, Parameter(title="User ID")],
    ) -> dict:
        try:
            lifted = await moderation_service.lift_restriction(
                current_user, target_user_id=user_id, stream_id=stream_id, channels=channels
            )
        except ModerationError as e:
            raise _refuse(e) from e
        return {"lifted": lifted, "stream_id": str(stream_id), "user_id": str(user_id)}

    @get(operation_id="ListStreamBans", path="/api/streams/{stream_id:uuid}/moderation/bans")
    async def list_bans(
        self,
        moderation_service: ModerationService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        rows = await moderation_service.list_stream_bans(stream_id)
        return {"stream_id": str(stream_id), "bans": rows, "count": len(rows)}

    @post(
        operation_id="BanStreamUser",
        path="/api/streams/{stream_id:uuid}/moderation/bans",
        guards=[requires_stream_owner],
    )
    async def ban_user(
        self,
        moderation_service: ModerationService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: BanRequest,
    ) -> dict:
        try:
            row = await moderation_service.ban(
                current_user, target_user_id=data.user_id, stream_id=stream_id, reason=data.reason, channels=channels
            )
        except ModerationError as e:
            raise _refuse(e) from e
        return {"user_id": str(row.user_id), "stream_id": str(row.stream_id), "reason": row.reason}

    @delete(
        operation_id="UnbanStreamUser",
        path="/api/streams/{stream_id:uuid}/moderation/bans/{user_id:uuid}",
        guards=[requires_stream_owner],
        status_code=200,
    )
    async def unban_user(
        self,
        moderation_service: ModerationService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        user_id: Annotated[UUID, Parameter(title="User ID")],
    ) -> dict:
        try:
            removed = await moderation_service.unban(current_user, target_user_id=user_id, stream_id=stream_id)
        except ModerationError as e:
            raise _refuse(e) from e
        return {"unbanned": removed, "stream_id": str(stream_id), "user_id": str(user_id)}

    @post(
        operation_id="WarnStreamUser",
        path="/api/streams/{stream_id:uuid}/moderation/warn",
        guards=[requires_stream_moderator],
    )
    async def warn_user(
        self,
        moderation_service: ModerationService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: WarnRequest,
    ) -> dict:
        try:
            warning = await moderation_service.warn(
                current_user,
                target_user_id=data.user_id,
                scope_type="stream",
                scope_id=stream_id,
                reason=data.reason,
                channels=channels,
            )
        except ModerationError as e:
            raise _refuse(e) from e
        return {"id": str(warning.id), "target_user_id": str(warning.target_user_id)}

    @post(
        operation_id="ModerationRemoveStreamSubscriber",
        path="/api/streams/{stream_id:uuid}/moderation/remove/{user_id:uuid}",
        guards=[requires_stream_moderator],
        status_code=200,
    )
    async def remove_subscriber(
        self,
        moderation_service: ModerationService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        user_id: Annotated[UUID, Parameter(title="User ID")],
    ) -> dict:
        try:
            removed = await moderation_service.remove_subscriber(
                current_user, target_user_id=user_id, stream_id=stream_id, channels=channels
            )
        except ModerationError as e:
            raise _refuse(e) from e
        return {"removed": removed, "stream_id": str(stream_id), "user_id": str(user_id)}


class TeamModerationController(Controller):
    """Team-scoped moderation (team admin/owner) + the D3 rejoin flow."""

    tags = ["Moderation"]
    dependencies = {"moderation_service": Provide(provide_moderation_service)}

    @post(
        operation_id="KickTeamMember",
        path="/api/teams/{team_id:uuid}/moderation/kick",
        guards=[requires_team_moderator],
        status_code=200,
    )
    async def kick_member(
        self,
        moderation_service: ModerationService,
        channels: ChannelsPlugin,
        current_user: m.User,
        team_id: Annotated[UUID, Parameter(title="Team ID")],
        data: KickRequest,
    ) -> dict:
        try:
            kicked = await moderation_service.kick_member(
                current_user, team_id=team_id, target_user_id=data.user_id, reason=data.reason, channels=channels
            )
        except ModerationError as e:
            raise _refuse(e) from e
        return {"kicked": kicked, "team_id": str(team_id), "user_id": data.user_id}

    @post(
        operation_id="ChangeTeamMemberRole",
        path="/api/teams/{team_id:uuid}/moderation/role/{user_id:uuid}",
        guards=[requires_team_moderator],
    )
    async def change_role(
        self,
        moderation_service: ModerationService,
        channels: ChannelsPlugin,
        current_user: m.User,
        team_id: Annotated[UUID, Parameter(title="Team ID")],
        user_id: Annotated[UUID, Parameter(title="User ID")],
        data: RoleRequest,
    ) -> dict:
        try:
            membership = await moderation_service.change_role(
                current_user, team_id=team_id, target_user_id=user_id, new_role=data.role, channels=channels
            )
        except ModerationError as e:
            raise _refuse(e) from e
        return {"user_id": str(membership.user_id), "team_id": str(membership.team_id), "role": membership.role}

    @get(
        operation_id="ListTeamRejoinRequests",
        path="/api/teams/{team_id:uuid}/moderation/rejoin-requests",
        guards=[requires_team_moderator],
    )
    async def list_rejoin_requests(
        self,
        moderation_service: ModerationService,
        team_id: Annotated[UUID, Parameter(title="Team ID")],
        include_decided: Annotated[bool, Parameter(query="include_decided", default=False)] = False,
    ) -> dict:
        rows = await moderation_service.list_rejoin_requests(team_id, pending_only=not include_decided)
        return {"team_id": str(team_id), "requests": rows, "count": len(rows)}

    @post(
        operation_id="DecideTeamRejoinRequest",
        path="/api/teams/{team_id:uuid}/moderation/rejoin-requests/{request_id:uuid}",
        guards=[requires_team_moderator],
    )
    async def decide_rejoin(
        self,
        moderation_service: ModerationService,
        channels: ChannelsPlugin,
        current_user: m.User,
        team_id: Annotated[UUID, Parameter(title="Team ID")],
        request_id: Annotated[UUID, Parameter(title="Request ID")],
        data: RejoinDecision,
    ) -> dict:
        try:
            req = await moderation_service.decide_rejoin(
                current_user, request_id=request_id, approve=data.approve, note=data.note, channels=channels
            )
        except ModerationError as e:
            raise _refuse(e) from e
        return {"id": str(req.id), "status": req.status, "user_id": str(req.user_id)}

    @post(
        operation_id="RequestTeamRejoin",
        path="/api/teams/{team_id:uuid}/rejoin-requests",
        status_code=201,
    )
    async def request_rejoin(
        self,
        moderation_service: ModerationService,
        channels: ChannelsPlugin,
        current_user: m.User,
        team_id: Annotated[UUID, Parameter(title="Team ID")],
        data: RejoinRequestRequest,
    ) -> dict:
        try:
            req = await moderation_service.request_rejoin(
                current_user, team_id=team_id, message=data.message, channels=channels
            )
        except ModerationError as e:
            raise _refuse(e) from e
        return {"id": str(req.id), "status": req.status, "team_id": str(req.team_id)}


class ModerationController(Controller):
    """Cross-scope warning list + superuser org moderation."""

    tags = ["Moderation"]
    dependencies = {"moderation_service": Provide(provide_moderation_service)}

    @get(operation_id="ListModerationWarnings", path="/api/moderation/warnings")
    async def list_warnings(
        self,
        moderation_service: ModerationService,
        current_user: m.User,
        user_id: Annotated[str | None, Parameter(query="user_id", default=None)] = None,
        scope_type: Annotated[str | None, Parameter(query="scope_type", default=None)] = None,
        scope_id: Annotated[str | None, Parameter(query="scope_id", default=None)] = None,
    ) -> dict:
        from sqlalchemy import select

        stmt = select(m.ModerationWarning).order_by(m.ModerationWarning.created_at.desc()).limit(200)
        if user_id:
            stmt = stmt.where(m.ModerationWarning.target_user_id == user_id)
        if scope_type:
            stmt = stmt.where(m.ModerationWarning.scope_type == scope_type)
        if scope_id:
            stmt = stmt.where(m.ModerationWarning.scope_id == scope_id)
        rows = await moderation_service.session.scalars(stmt)
        out = []
        for row in rows:
            target = await moderation_service._user(row.target_user_id)
            issuer = await moderation_service._user(row.issuer_id) if row.issuer_id else None
            out.append(
                {
                    "id": str(row.id),
                    "target_user_id": str(row.target_user_id),
                    "target_name": (target.name or target.email) if target else None,
                    "issuer_name": (issuer.name or issuer.email) if issuer else None,
                    "scope_type": row.scope_type,
                    "scope_id": str(row.scope_id) if row.scope_id else None,
                    "reason": row.reason,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
            )
        return {"warnings": out, "count": len(out)}

    @post(
        operation_id="SuspendUser",
        path="/api/admin/moderation/suspend/{user_id:uuid}",
        guards=[requires_superuser],
    )
    async def suspend_user(
        self,
        moderation_service: ModerationService,
        current_user: m.User,
        user_id: Annotated[UUID, Parameter(title="User ID")],
        data: SuspendRequest,
    ) -> dict:
        try:
            target = await moderation_service.suspend(current_user, target_user_id=user_id, reason=data.reason)
        except ModerationError as e:
            raise _refuse(e) from e
        return {"user_id": str(target.id), "is_active": target.is_active}

    @post(
        operation_id="ReinstateUser",
        path="/api/admin/moderation/reinstate/{user_id:uuid}",
        guards=[requires_superuser],
    )
    async def reinstate_user(
        self,
        moderation_service: ModerationService,
        current_user: m.User,
        user_id: Annotated[UUID, Parameter(title="User ID")],
    ) -> dict:
        try:
            target = await moderation_service.reinstate(current_user, target_user_id=user_id)
        except ModerationError as e:
            raise _refuse(e) from e
        return {"user_id": str(target.id), "is_active": target.is_active}

    @get(
        operation_id="ModerationAuditLog",
        path="/api/admin/moderation/log",
        guards=[requires_superuser],
    )
    async def moderation_log(
        self,
        moderation_service: ModerationService,
        limit: Annotated[int, Parameter(query="limit", default=100, ge=1, le=500)] = 100,
        offset: Annotated[int, Parameter(query="offset", default=0, ge=0)] = 0,
    ) -> dict:
        from sqlalchemy import select

        stmt = (
            select(m.AuditLog)
            .where(m.AuditLog.action.startswith("moderation."))
            .order_by(m.AuditLog.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = await moderation_service.session.scalars(stmt)
        out = []
        for row in rows:
            actor = await moderation_service._user(row.actor_id) if row.actor_id else None
            out.append(
                {
                    "id": str(row.id),
                    "action": row.action,
                    "actor_name": (actor.name or actor.email) if actor else (row.actor_email or "system"),
                    "target_type": row.target_type,
                    "target_id": row.target_id,
                    "target_label": row.target_label,
                    "details": row.details,
                    "created_at": row.created_at.isoformat() if row.created_at else None,
                }
            )
        return {"entries": out, "count": len(out)}


__all__ = (
    "ModerationController",
    "StreamModerationController",
    "TeamModerationController",
)