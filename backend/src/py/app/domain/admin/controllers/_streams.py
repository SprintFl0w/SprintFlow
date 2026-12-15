"""Admin stream management controller — list + direct team/user assignment.

Admin-only endpoints under ``/api/admin/streams``:

- ``GET    /``                                      every stream (management table)
- ``GET    /{stream_id}/members``                  subscribers + assigned teams
- ``POST   /{stream_id}/teams``                    assign teams directly
- ``DELETE /{stream_id}/teams/{team_id}``          unassign a team
- ``POST   /{stream_id}/users``                    subscribe users directly
- ``DELETE /{stream_id}/users/{user_id}``          unsubscribe a user

Mutations of stream fields (rename/archive/visibility) reuse the ordinary
``PUT``/``DELETE /api/streams/{id}`` — superusers pass the access guard.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any, cast
from uuid import UUID

import msgspec
from advanced_alchemy.filters import FilterTypes
from advanced_alchemy.service.pagination import OffsetPagination
from litestar import Controller, delete, get, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException, NotFoundException
from litestar.params import Dependency, Parameter
from sqlalchemy import func, select
from sqlalchemy.orm import noload, selectinload

from app.db import models as m
from app.domain.accounts.guards import requires_superuser
from app.domain.dms.services import DM_STREAM_SLUG
from app.domain.streams.deps import provide_stream_subscription_service
from app.domain.streams.services import StreamService
from app.domain.streams.services.subscriptions import (
    StreamAccessError,
    StreamSubscriptionService,
)
from app.lib.deps import create_service_dependencies

if TYPE_CHECKING:
    from litestar import Request
    from litestar.security.jwt import Token

    from app.domain.admin.schemas import AdminStreamSummary


class AdminAssignTeamsPayload(msgspec.Struct):
    """Teams to assign to a stream."""

    team_ids: list[UUID]


class AdminAssignUsersPayload(msgspec.Struct):
    """Users to subscribe to a stream."""

    user_ids: list[UUID]


class AdminStreamsController(Controller):
    """Admin endpoints to manage streams and assign teams/users directly."""

    tags = ["Admin"]
    path = "/api/admin/streams"
    guards = [requires_superuser]
    dependencies = create_service_dependencies(
        StreamService,
        key="stream_service",
        load=[
            noload("*"),
            selectinload(m.Stream.teams).options(noload("*")),
        ],
        uniquify=True,
        filters={
            "id_filter": UUID,
            "search": "name,slug,description",
            "pagination_type": "limit_offset",
            "pagination_size": 100,
            "created_at": True,
            "updated_at": True,
            "sort_field": "name",
            "sort_order": "asc",
        },
    ) | {
        "subscription_service": provide_stream_subscription_service,
    }

    @get(operation_id="AdminListStreams", path="/")
    async def list_streams(
        self,
        request: Request[m.User, Token, Any],
        stream_service: StreamService,
        filters: Annotated[list[FilterTypes], Dependency(skip_validation=True)],
    ) -> OffsetPagination[AdminStreamSummary]:
        """Every manageable stream for the admin table.

        The DM host container is excluded (a system container, never a
        browsable stream). Cascade pruning: the list reads scalars + teams
        only — the model-level ``topics``/``subscriptions`` selectins are
        noloaded and the numbers ride two grouped count queries instead.
        """
        results, total = await stream_service.list_and_count(
            *filters,
            m.Stream.slug != DM_STREAM_SLUG,
            load=[
                noload("*"),
                selectinload(m.Stream.teams).options(noload("*")),
            ],
        )

        limit = 50
        offset = 0
        for f in filters:
            if hasattr(f, "limit"):
                limit = f.limit
            if hasattr(f, "offset"):
                offset = f.offset

        if not results:
            return OffsetPagination(items=[], limit=limit, offset=offset, total=total)

        session = stream_service.repository.session
        stream_ids = [s.id for s in results]

        sub_rows = await session.execute(
            select(m.StreamSubscription.stream_id, func.count(m.StreamSubscription.id))
            .where(m.StreamSubscription.stream_id.in_(stream_ids))
            .group_by(m.StreamSubscription.stream_id)
        )
        subscriber_counts = {str(row[0]): int(row[1]) for row in sub_rows}

        topic_rows = await session.execute(
            select(m.Topic.stream_id, func.count(m.Topic.id))
            .where(
                m.Topic.stream_id.in_(stream_ids),
                # DMs are private threads — not part of a stream's workload.
                m.Topic.topic_type != "dm",
            )
            .group_by(m.Topic.stream_id)
        )
        topic_counts = {str(row[0]): int(row[1]) for row in topic_rows}

        owner_ids = {s.owner_id for s in results if s.owner_id}
        owner_names: dict[str, str | None] = {}
        if owner_ids:
            user_rows = await session.execute(
                select(m.User.id, m.User.name, m.User.email).where(m.User.id.in_(owner_ids))
            )
            owner_names = {str(row.id): (row.name or row.email or None) for row in user_rows}

        from app.domain.admin.schemas import AdminStreamSummary, AdminStreamTeam

        items = [
            AdminStreamSummary(
                id=s.id,
                name=s.name,
                slug=s.slug,
                description=s.description,
                icon=getattr(s, "icon", None),
                is_private=s.is_private,
                is_active=s.is_active,
                has_custom_workflow=bool(s.statuses),
                logo_url=getattr(s, "logo_url", None),
                # Stream.owner_id is annotated with sqlalchemy's UUID class in
                # the model; the runtime value is a uuid.UUID (or None).
                owner_id=cast("UUID | None", s.owner_id),
                owner_name=owner_names.get(str(s.owner_id)) if s.owner_id else None,
                teams=[AdminStreamTeam(id=t.id, name=t.name, slug=t.slug) for t in (s.teams or [])],
                subscriber_count=subscriber_counts.get(str(s.id), 0),
                topic_count=topic_counts.get(str(s.id), 0),
                created_at=s.created_at,
                updated_at=s.updated_at,
            )
            for s in sorted(results, key=lambda x: x.name.lower())
        ]
        return OffsetPagination(items=items, limit=limit, offset=offset, total=total)

    @get(operation_id="AdminStreamMembers", path="/{stream_id:uuid}/members")
    async def list_members(
        self,
        subscription_service: StreamSubscriptionService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """Subscribers + assigned teams + computed participant ids."""
        try:
            stream = await subscription_service.get_stream(stream_id)
        except StreamAccessError as e:
            raise NotFoundException(detail="Stream not found.") from e

        subscribers = await subscription_service.list_subscribers(stream_id)
        participant_ids = await subscription_service.participant_ids(stream_id)
        return {
            "stream_id": str(stream_id),
            "is_public": await subscription_service.is_public_stream(stream),
            "subscribers": [
                {
                    "user_id": str(sub.user_id),
                    "name": sub.user.name or sub.user.email if sub.user else None,
                    "email": sub.user.email if sub.user else None,
                    "is_muted": sub.is_muted,
                    "subscribed_at": (sub.created_at.isoformat() if sub.created_at else None),
                }
                for sub in subscribers
            ],
            "participant_ids": [str(uid) for uid in participant_ids],
            "participant_count": len(participant_ids),
            "teams": [{"id": str(t.id), "name": t.name, "slug": t.slug} for t in (stream.teams or [])],
        }

    @post(operation_id="AdminAssignStreamTeams", path="/{stream_id:uuid}/teams")
    async def assign_teams(
        self,
        subscription_service: StreamSubscriptionService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: AdminAssignTeamsPayload,
    ) -> dict:
        """Assign teams to the stream directly; members are subscribed."""
        result = await subscription_service.admin_assign_teams(stream_id, data.team_ids)
        await channels.wait_published(
            {
                "type": "stream.teams_assigned",
                "stream_id": str(stream_id),
                "teams": [t["team_id"] for t in result["teams"]],
                "assigned_by": str(current_user.id),
            },
            f"stream:{stream_id}",
        )
        return result

    @delete(
        operation_id="AdminRemoveStreamTeam",
        path="/{stream_id:uuid}/teams/{team_id:uuid}",
        status_code=200,
    )
    async def remove_team(
        self,
        subscription_service: StreamSubscriptionService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        team_id: Annotated[UUID, Parameter(title="Team ID")],
    ) -> dict:
        """Unassign a team from the stream (existing subscriptions stay)."""
        removed = await subscription_service.admin_remove_team(stream_id, team_id)
        if not removed:
            raise NotFoundException(detail="Team is not assigned to this stream.")
        return {"success": True, "removed_team_id": str(team_id)}

    @post(operation_id="AdminAssignStreamUsers", path="/{stream_id:uuid}/users")
    async def assign_users(
        self,
        subscription_service: StreamSubscriptionService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: AdminAssignUsersPayload,
    ) -> dict:
        """Subscribe users to the stream directly."""
        result = await subscription_service.admin_assign_users(stream_id, data.user_ids)
        await channels.wait_published(
            {
                "type": "stream.subscription_added",
                "stream_id": str(stream_id),
                "users": [u["user_id"] for u in result["users"] if u["status"] == "subscribed"],
                "assigned_by": str(current_user.id),
            },
            f"stream:{stream_id}",
        )
        return result

    @delete(
        operation_id="AdminRemoveStreamUser",
        path="/{stream_id:uuid}/users/{user_id:uuid}",
        status_code=200,
    )
    async def remove_user(
        self,
        subscription_service: StreamSubscriptionService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        user_id: Annotated[UUID, Parameter(title="User ID")],
    ) -> dict:
        """Unsubscribe a user from the stream."""
        removed = await subscription_service.admin_remove_user(stream_id, user_id)
        if not removed:
            raise HTTPException(status_code=404, detail="User is not subscribed to this stream.")
        return {"success": True, "removed_user_id": str(user_id)}
