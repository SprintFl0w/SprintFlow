"""Public Users Controller - No admin guard required."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated
from uuid import UUID

from advanced_alchemy.filters import LimitOffset
from advanced_alchemy.service.pagination import OffsetPagination
from litestar import Controller, get
from litestar.di import Provide
from litestar.params import Dependency
from sqlalchemy.orm import noload

from app.db import models as m
from app.domain.accounts.services import UserService
from app.domain.users.schemas import PublicUserSummary
from app.lib.deps import create_service_dependencies

if TYPE_CHECKING:
    from advanced_alchemy.filters import FilterTypes


class PublicUsersController(Controller):
    """User listing endpoint - requires authentication."""

    tags = ["Users"]
    path = "/api/users/public"
    dependencies = create_service_dependencies(
        UserService,
        key="users_service",
        load=[
            # perf(2026-10-25): roles/teams selectins REMOVED —
            # PublicUserSummary serializes columns only, so eager-loading
            # every user's roles + team memberships cost ~225ms of dead
            # hydration on a 240-user workspace (252ms → ~25ms endpoint).
            # Strip the model-level history selectins too (never serialized).
            noload(m.User.messages),
            noload(m.User.reactions),
            noload(m.User.stream_subscriptions),
        ],
        uniquify=True,
        filters={
            "id_filter": UUID,
            "search": "name,email",
            "pagination_type": "limit_offset",
            "pagination_size": 50,
            "created_at": True,
            "updated_at": True,
            "sort_field": "name",
            "sort_order": "asc",
        },
    )

    @get(operation_id="ListPublicUsers", path="/")
    async def list_users(
        self,
        users_service: UserService,
        filters: Annotated[list[FilterTypes], Dependency(skip_validation=True)],
    ) -> OffsetPagination[PublicUserSummary]:
        """List all users (public endpoint).

        Returns basic user information without sensitive data, serialized
        through the camelized DTO (``isSuperuser``, ``isActive``) per the
        litestar-fullstack convention.

        Args:
            users_service: User service
            filters: Filter and pagination parameters

        Returns:
            Paginated user list with basic info
        """
        results, total = await users_service.list_and_count(*filters)

        limit = 50
        offset = 0
        for f in filters:
            if isinstance(f, LimitOffset):
                limit = f.limit
                offset = f.offset

        return OffsetPagination(
            items=[
                PublicUserSummary(
                    id=user.id,
                    email=user.email,
                    name=user.name,
                    username=user.username,
                    avatar_url=user.avatar_url,
                    is_active=user.is_active,
                    is_superuser=user.is_superuser,
                    created_at=user.created_at,
                    profile_fields=user.profile_fields,
                )
                for user in results
            ],
            limit=limit,
            offset=offset,
            total=total,
        )
