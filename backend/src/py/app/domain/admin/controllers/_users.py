"""Admin Users Controller."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any
from uuid import UUID

import msgspec
from litestar import Controller, delete, get, patch, put
from litestar.di import Provide
from litestar.exceptions import HTTPException, NotAuthorizedException
from litestar.params import Dependency
from sqlalchemy.orm import joinedload, load_only, selectinload, undefer_group

from app.db import models as m
from app.domain.accounts.guards import requires_superuser
from app.domain.accounts.services import UserService
from app.domain.admin.deps import provide_audit_log_service
from app.domain.admin.schemas import AdminUserDetail, AdminUserSummary, AdminUserTeamsSet, AdminUserUpdate
from app.lib.deps import create_service_dependencies
from app.lib.schema import Message

if TYPE_CHECKING:
    from advanced_alchemy.filters import FilterTypes
    from advanced_alchemy.service.pagination import OffsetPagination
    from litestar import Request
    from litestar.security.jwt import Token

    from app.domain.admin.services import AuditLogService


class AdminUsersController(Controller):
    """Admin user management endpoints."""

    tags = ["Admin"]
    path = "/api/admin/users"
    guards = [requires_superuser]
    dependencies = create_service_dependencies(
        UserService,
        key="users_service",
        load=[
            selectinload(m.User.roles).options(joinedload(m.UserRole.role, innerjoin=True)),
            selectinload(m.User.oauth_accounts),
            selectinload(m.User.teams).options(
                joinedload(m.TeamMember.team, innerjoin=True).options(load_only(m.Team.name)),
            ),
        ],
        uniquify=True,
        error_messages={"duplicate_key": "This user already exists.", "integrity": "User operation failed."},
        filters={
            "id_filter": UUID,
            "search": "name,email",
            "pagination_type": "limit_offset",
            "pagination_size": 25,
            "created_at": True,
            "updated_at": True,
            "sort_field": "created_at",
            "sort_order": "desc",
        },
    ) | {
        "audit_service": Provide(provide_audit_log_service),
    }

    @get(operation_id="AdminListUsers", path="/")
    async def list_users(
        self,
        request: Request[m.User, Token, Any],
        users_service: UserService,
        filters: Annotated[list[FilterTypes], Dependency(skip_validation=True)],
    ) -> OffsetPagination[AdminUserSummary]:
        """List all users with pagination.

        Args:
            request: Request with authenticated superuser
            users_service: User service
            filters: Filter and pagination parameters

        Returns:
            Paginated user list
        """
        results, total = await users_service.list_and_count(*filters)
        return users_service.to_schema(results, total, filters, schema_type=AdminUserSummary)

    @get(operation_id="AdminGetUser", path="/{user_id:uuid}")
    async def get_user(
        self,
        request: Request[m.User, Token, Any],
        users_service: UserService,
        user_id: UUID,
    ) -> AdminUserDetail:
        """Get detailed user information.

        Args:
            request: Request with authenticated superuser
            users_service: User service
            user_id: ID of user to retrieve

        Returns:
            Detailed user information
        """
        user = await users_service.get(user_id, load=[undefer_group("security_sensitive")])

        return users_service.to_schema(user, schema_type=AdminUserDetail)

    @patch(operation_id="AdminUpdateUser", path="/{user_id:uuid}")
    async def update_user(
        self,
        request: Request[m.User, Token, Any],
        users_service: UserService,
        audit_service: AuditLogService,
        user_id: UUID,
        data: AdminUserUpdate,
    ) -> AdminUserDetail:
        """Update user as admin.

        Args:
            request: Request with authenticated superuser
            users_service: User service
            audit_service: Audit log service
            user_id: ID of user to update
            data: Update payload

        Returns:
            Updated user details
        """
        update_data: dict[str, Any] = {}
        for field in ("name", "username", "phone", "is_active", "is_superuser", "is_verified"):
            value = getattr(data, field)
            if value is not msgspec.UNSET:
                update_data[field] = value

        user = await users_service.update(item_id=user_id, data=update_data, auto_commit=True)

        # perf/UX(2026-10): the per-request auth cache holds a detached copy
        # for TTL seconds — an admin deactivation/role flip must not wait it
        # out, so drop this account's entry now.
        from app.domain.accounts.guards import invalidate_user_cache

        invalidate_user_cache(user.email)

        await audit_service.log_admin_user_update(
            actor_id=request.user.id,
            actor_email=request.user.email,
            user_id=user_id,
            user_email=user.email,
            changes=list(update_data.keys()),
            request=request,
        )

        return users_service.to_schema(user, schema_type=AdminUserDetail)

    @put(operation_id="AdminSetUserTeams", path="/{user_id:uuid}/teams")
    async def set_user_teams(
        self,
        request: Request[m.User, Token, Any],
        users_service: UserService,
        audit_service: AuditLogService,
        user_id: UUID,
        data: AdminUserTeamsSet,
    ) -> AdminUserDetail:
        """Set a user's team memberships in one shot.

        Replaces the user's membership set with ``team_ids``: missing
        memberships are created as MEMBER, others removed. The edit modal
        in /admin/users submits this after (or instead of) the PATCH.

        Args:
            request: Request with authenticated superuser
            users_service: User service
            audit_service: Audit log service
            user_id: ID of the user to update
            data: ``{"team_ids": [...]}`` — the full desired membership list

        Returns:
            Updated user details (with the new teams embedded)
        """
        from app.domain.teams.services import TeamMemberService

        member_service = TeamMemberService(session=users_service.repository.session)
        user = await users_service.get(user_id)
        current = await member_service.list(m.TeamMember.user_id == user_id)
        current_by_team = {str(mem.team_id): mem for mem in current}
        target_ids = [str(tid) for tid in data.team_ids]
        target_set = set(target_ids)
        if len(target_set) != len(target_ids):
            raise HTTPException(status_code=400, detail="Duplicate team ids in payload")

        added = 0
        removed = 0
        for team_id_str, membership in current_by_team.items():
            if team_id_str not in target_set:
                await member_service.delete(membership.id)
                removed += 1
        for tid in target_set:
            if tid not in current_by_team:
                await member_service.create(
                    {
                        "team_id": tid,
                        "user_id": user_id,
                        "role": m.TeamRoles.MEMBER,
                        "is_owner": False,
                    }
                )
                added += 1

        if added or removed:
            await audit_service.log_admin_user_update(
                actor_id=request.user.id,
                actor_email=request.user.email,
                user_id=user_id,
                user_email=user.email,
                changes=[f"teams(+{added}/-{removed})"],
                request=request,
            )

        refreshed = await users_service.get(user_id)
        return users_service.to_schema(refreshed, schema_type=AdminUserDetail)

    @delete(operation_id="AdminDeleteUser", path="/{user_id:uuid}", status_code=200)
    async def delete_user(
        self,
        request: Request[m.User, Token, Any],
        users_service: UserService,
        audit_service: AuditLogService,
        user_id: UUID,
    ) -> Message:
        """Delete a user (admin only).

        Args:
            request: Request with authenticated superuser
            users_service: User service
            audit_service: Audit log service
            user_id: ID of user to delete

        Returns:
            Success message

        Raises:
            NotAuthorizedException: If attempting to delete the current user
        """
        user = await users_service.get(user_id)
        if user.id == request.user.id:
            raise NotAuthorizedException(detail="Cannot delete your own account")
        user_email = user.email
        await users_service.delete(user_id)
        await audit_service.log_admin_user_delete(
            actor_id=request.user.id,
            actor_email=request.user.email,
            user_id=user_id,
            user_email=user_email,
            request=request,
        )
        return Message(message=f"User {user_email} deleted successfully")
