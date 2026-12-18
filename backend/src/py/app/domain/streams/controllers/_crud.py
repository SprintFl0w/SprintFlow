"""Stream CRUD endpoints — list / create / get / update / delete.

``StreamController`` is the single registered controller for the stream
domain: it carries the service dependency wiring and inherits the lobby
activity, lobby read-state and sidebar pin/mute endpoint groups from the
sibling mixin modules (route paths and operation_ids are unchanged).
"""

from __future__ import annotations

import contextlib
from datetime import datetime
from typing import TYPE_CHECKING, Annotated, cast
from uuid import UUID

from advanced_alchemy.service.pagination import OffsetPagination
from litestar import Controller, delete, get, post, put
from litestar.channels import ChannelsPlugin
from litestar.params import Dependency, Parameter
from sqlalchemy import func, select
from sqlalchemy.orm import noload, selectinload

from app.db import models as m
from app.domain.moderation import policy as moderation_policy
from app.domain.streams.controllers._activity import StreamActivityEndpoints
from app.domain.streams.controllers._lobby import StreamLobbyEndpoints
from app.domain.streams.controllers._sidebar import StreamSidebarEndpoints
from app.domain.streams.guards import filter_visible_streams, requires_stream_team_membership
from app.domain.streams.schemas import StreamCreate, StreamResponse, StreamUpdate
from app.domain.streams.services import StreamService
from app.domain.topics.deps import provide_topic_service
from app.domain.topics.services import TopicService
from app.lib.deps import create_service_dependencies

if TYPE_CHECKING:
    from advanced_alchemy.filters import FilterTypes

    from app.domain.streams.schemas import StreamStatusDef, StreamTeam


class StreamController(
    Controller,
    StreamActivityEndpoints,
    StreamLobbyEndpoints,
    StreamSidebarEndpoints,
):
    """Controller for stream operations."""

    tags = ["Streams"]
    dependencies = {
        **create_service_dependencies(
            StreamService,
            key="stream_service",
            load=[selectinload(m.Stream.subscriptions), selectinload(m.Stream.teams)],
            filters={
                "id_filter": UUID,
                "search": "name",
                "pagination_type": "limit_offset",
                "pagination_size": 1000,
                "created_at": True,
                "updated_at": True,
                "sort_field": "name",
                "sort_order": "asc",
            },
        ),
        "topic_service": provide_topic_service,
    }

    @get(operation_id="ListStreams", path="/api/streams")
    async def list_streams(
        self,
        stream_service: StreamService,
        topic_service: TopicService,
        current_user: m.User,
        filters: Annotated[list[FilterTypes], Dependency(skip_validation=True)],
    ) -> OffsetPagination[StreamResponse]:
        # F7 v3 perf: prune the Stream selectin cascade (topics → messages →
        # users, subscriptions) — the list reads scalars + teams.
        results, total = await stream_service.list_and_count(
            *filters,
            load=[
                noload("*"),
                selectinload(m.Stream.teams).options(noload("*")),
            ],
        )

        if not results:
            limit = 50
            offset = 0
            for f in filters:
                if hasattr(f, "limit"):
                    limit = f.limit
                if hasattr(f, "offset"):
                    offset = f.offset
            return OffsetPagination(items=[], limit=limit, offset=offset, total=total)

        visible_streams = await filter_visible_streams(
            current_user, list(results), session=stream_service.repository.session
        )

        stream_ids = [s.id for s in visible_streams]

        stmt = (
            select(m.Topic.stream_id, func.count(m.Topic.id).label("topic_count"))
            .where(m.Topic.stream_id.in_(stream_ids))
            .group_by(m.Topic.stream_id)
        )
        result = await topic_service.repository.session.execute(stmt)
        topic_counts = {str(row.stream_id): row.topic_count for row in result}

        # Sidebar sorting data: newest message per stream + active sprint count.
        # perf(2026-10): the newest-message lookup used to be
        # ``SELECT topic_id, max(created_at) FROM message JOIN topic … GROUP BY
        # topic_id`` — a full-table aggregate over EVERY message on every
        # /api/streams call (285ms at 4M messages, growing linearly with chat
        # volume). A correlated per-topic ``max(created_at)`` rides the
        # (topic_id, created_at) index as a backward seek per topic instead:
        # ~1.4ms at 4M regardless of message volume.
        session = stream_service.repository.session
        last_activity: dict[str, datetime] = {}
        try:
            rows = await session.execute(
                select(
                    m.Topic.stream_id,
                    select(func.max(m.Message.created_at))
                    .where(m.Message.topic_id == m.Topic.id)
                    .correlate(m.Topic)
                    .scalar_subquery()
                    .label("last_at"),
                ).where(m.Topic.stream_id.in_(stream_ids))
            )
            for row in rows:
                if row.last_at is None:
                    continue
                sid = str(row.stream_id)
                if sid not in last_activity or row.last_at > last_activity[sid]:
                    last_activity[sid] = row.last_at
        except Exception:  # noqa: BLE001 — sorting data is best-effort
            last_activity = {}
        active_sprints = {}
        try:
            srows = await session.execute(
                select(m.Sprint.stream_id, func.count(m.Sprint.id).label("n"))
                .where(m.Sprint.stream_id.in_(stream_ids), m.Sprint.status == "active")
                .group_by(m.Sprint.stream_id)
            )
            active_sprints = {str(row.stream_id): row.n for row in srows}
        except Exception:  # noqa: BLE001
            active_sprints = {}

        # Stream overhaul: unread rollup (caller-scoped), open-task counts
        # (custom status semantics respected), the caller's sidebar pins and
        # the caller's personal mutes (sidebar-hidden streams).
        # (badge data is best-effort)
        unread_counts = {}
        incomplete_counts = {}
        pinned_ids: set[str] = set()
        muted_ids: set[str] = set()
        with contextlib.suppress(Exception):
            unread_counts = await stream_service.unread_counts_for_streams(current_user.id, stream_ids)
            incomplete_counts = await stream_service.incomplete_task_counts(visible_streams)
            pinned_ids = await stream_service.pinned_stream_ids(current_user.id, stream_ids)
            muted_ids = await stream_service.muted_stream_ids(current_user.id, stream_ids)

        team_info = {}
        for stream in visible_streams:
            if stream.teams:
                team_info[str(stream.id)] = [
                    {"id": str(team.id), "name": team.name, "slug": team.slug} for team in stream.teams
                ]

        # Moderation stamp (D1): the caller's admin/owner teams, computed
        # ONCE, drive per-stream ``can_moderate`` (owner / superuser / team
        # admin of an assigned team).
        admin_team_ids = moderation_policy.actor_admin_team_ids(current_user)

        responses = [
            StreamResponse(
                id=stream.id,
                name=stream.name,
                slug=stream.slug,
                description=stream.description,
                icon=getattr(stream, "icon", None),
                is_private=stream.is_private,
                is_active=stream.is_active,
                created_at=stream.created_at,
                updated_at=stream.updated_at,
                topic_count=topic_counts.get(str(stream.id), 0),
                # The model column types as the sqlalchemy UUID type; the
                # runtime value is a uuid.UUID (or None) — cast only.
                owner_id=cast("UUID | None", stream.owner_id),
                last_activity_at=(
                    last_activity[str(stream.id)].isoformat() if str(stream.id) in last_activity else None
                ),
                active_sprint_count=active_sprints.get(str(stream.id), 0),
                unread_count=unread_counts.get(str(stream.id), 0),
                incomplete_task_count=incomplete_counts.get(str(stream.id), 0),
                is_pinned=str(stream.id) in pinned_ids,
                is_muted=str(stream.id) in muted_ids,
                # msgspec structs do not validate field types — the plain
                # dicts serialize identically to the declared schema types.
                teams=cast("list[StreamTeam] | None", team_info.get(str(stream.id))),
                statuses=cast("list[StreamStatusDef] | None", stream.statuses),
                logo_url=getattr(stream, "logo_url", None),
                # Stream Options (2026-10): mode / lobby soft-hide / the
                # read-only lobby switch / the simple-topic opt-in ride
                # every stream row (sidebar + UI).
                mode=getattr(stream, "mode", "project"),
                lobby_enabled=bool(getattr(stream, "lobby_enabled", True)),
                lobby_read_only=bool(getattr(stream, "lobby_read_only", False)),
                allow_simple_topics=bool(getattr(stream, "allow_simple_topics", False)),
                # per-stream sprint kill switch (edition presets gate this
                # org-wide; the sidebar hides its sprint sections on it)
                sprints_disabled=bool(getattr(stream, "sprints_disabled", False)),
                # Host-only call start (2026-12 Phase 2) — EditStreamModal's
                # select + the join gate both read this.
                call_start_policy=getattr(stream, "call_start_policy", "any"),
                can_moderate=moderation_policy.can_moderate_stream(current_user, stream, admin_team_ids=admin_team_ids),
            )
            for stream in visible_streams
        ]

        limit = 50
        offset = 0
        for f in filters:
            if hasattr(f, "limit"):
                limit = f.limit
            if hasattr(f, "offset"):
                offset = f.offset

        return OffsetPagination(items=responses, limit=limit, offset=offset, total=total)

    @post(operation_id="CreateStream", path="/api/streams")
    async def create_stream(
        self,
        channels: ChannelsPlugin,
        stream_service: StreamService,
        current_user: m.User,
        data: StreamCreate,
    ) -> StreamResponse:
        """Create a new stream."""
        stream = await stream_service.create(data, current_user.id)

        # Claim the description composer's detached uploads onto the new
        # stream — the description markdown references their raw URLs.
        # Claim failures must never break stream creation.
        attachment_ids = getattr(data, "attachment_ids", None) or []
        if attachment_ids:
            with contextlib.suppress(Exception):
                from app.domain.files.services import AttachmentService

                await AttachmentService(session=stream_service.repository.session).bind_attachments(
                    attachment_ids, stream_id=stream.id
                )
                await stream_service.repository.session.commit()

        # Realtime: tell every interested socket about the new stream.
        #  - `stream:{id}` for anyone already subscribed
        #  - `user:{owner_id}` so the creator's other sessions/sidebar refresh
        #  - `user:{member_id}` for every member of an assigned team (they are
        #    stream participants the moment the stream exists)
        # The payload `type` uses the dotted event name — the frontend
        # WebSocketService converts dots to underscores on receipt and the
        # Sidebar listens for `stream.created`.
        event = {
            "type": "stream.created",
            "stream_id": str(stream.id),
            "name": stream.name,
            "owner_id": str(current_user.id),
        }
        # ⚠️ every publish below MUST be awaited: `wait_published` is a
        # coroutine — calling it bare schedules nothing and the event is
        # silently dropped (these were no-ops until 2026-09).
        await channels.wait_published(event, channels=f"stream:{stream.id}")
        await channels.wait_published(event, channels=f"user:{current_user.id}")
        for team in stream.teams:
            member_rows = await stream_service.repository.session.execute(
                select(m.TeamMember.user_id).where(m.TeamMember.team_id == team.id)
            )
            for (member_user_id,) in member_rows.all():
                if member_user_id == current_user.id:
                    continue
                await channels.wait_published(event, channels=f"user:{member_user_id}")

        return stream_service.to_schema(stream, schema_type=StreamResponse)

    @get(operation_id="GetStream", path="/api/streams/{stream_id:uuid}", guards=[requires_stream_team_membership])
    async def get_stream(
        self,
        stream_service: StreamService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> StreamResponse:
        """Get a stream by ID."""
        stream = await stream_service.get(
            stream_id,
            load=[noload("*"), selectinload(m.Stream.teams).options(noload("*"))],
        )
        team_info = {}
        if stream.teams:
            team_info[str(stream.id)] = [
                {"id": str(team.id), "name": team.name, "slug": team.slug} for team in stream.teams
            ]

        team_info.get(str(stream.id))
        response = stream_service.to_schema(stream, schema_type=StreamResponse)
        # Moderation stamp (D1) so the stream page can render its menus.
        response.can_moderate = moderation_policy.can_moderate_stream(current_user, stream)
        return response

    @put(operation_id="UpdateStream", path="/api/streams/{stream_id:uuid}", guards=[requires_stream_team_membership])
    async def update_stream(
        self,
        channels: ChannelsPlugin,
        data: StreamUpdate,
        stream_service: StreamService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> StreamResponse:
        """Update a stream."""
        old_stream = await stream_service.get(stream_id)
        old_data = {
            "name": old_stream.name,
            "description": old_stream.description,
            "is_private": old_stream.is_private,
        }

        # StreamUpdate is a plain msgspec Struct — build the update payload
        # from the provided (non-None) fields. The previous `data.to_dict()`
        # call raised AttributeError on EVERY request (AttributeError 500),
        # so stream rename was broken end-to-end, not merely non-realtime.
        import msgspec

        updates = {k: v for k, v in msgspec.to_builtins(data).items() if v is not None}
        # Icon normalization: strip a present emoji; an EMPTY string means
        # "clear back to the glyph fallback" and must survive the None-drop
        # filter above (it becomes an explicit None update).
        if "icon" in updates:
            icon = (updates.pop("icon") or "").strip()
            updates["icon"] = icon[:16] if icon else None
        await stream_service.update(item_id=stream_id, data=updates)
        fresh_obj = await stream_service.get_one(id=stream_id)

        field_changed = None
        old_value = None
        new_value = None
        for key in updates:
            if key in old_data and old_data[key] != getattr(fresh_obj, key):
                field_changed = key
                old_value = old_data[key]
                new_value = getattr(fresh_obj, key)
                break

        # Canonical realtime shape — WebSocketService dispatches on data.type.
        event = {
            "type": "stream.updated",
            "stream_id": str(stream_id),
            "name": fresh_obj.name,
            "description": fresh_obj.description,
            "is_private": fresh_obj.is_private,
            "icon": getattr(fresh_obj, "icon", None),
            "is_active": fresh_obj.is_active,
            "field_changed": field_changed,
            "old_value": old_value,
            "new_value": new_value,
            # Stream Options: open sidebars re-render without a refetch.
            "mode": getattr(fresh_obj, "mode", "project"),
            "lobby_enabled": bool(getattr(fresh_obj, "lobby_enabled", True)),
            "lobby_read_only": bool(getattr(fresh_obj, "lobby_read_only", False)),
            "allow_simple_topics": bool(getattr(fresh_obj, "allow_simple_topics", False)),
            "sprints_disabled": bool(getattr(fresh_obj, "sprints_disabled", False)),
            "call_start_policy": getattr(fresh_obj, "call_start_policy", "any"),
        }
        await channels.wait_published(event, channels=f"stream:{stream_id}")
        await channels.wait_published(event, channels=f"user:{old_stream.owner_id}")

        return stream_service.to_schema(fresh_obj, schema_type=StreamResponse)

    @delete(operation_id="DeleteStream", path="/api/streams/{stream_id:uuid}", guards=[requires_stream_team_membership])
    async def delete_stream(
        self,
        channels: ChannelsPlugin,
        stream_service: StreamService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> None:
        """Delete a stream — and tell open sidebars to drop it."""
        stream = await stream_service.get(stream_id)
        owner_id = str(stream.owner_id) if stream.owner_id else None
        name = stream.name
        await stream_service.delete(stream_id)

        event = {
            "type": "stream.deleted",
            "stream_id": str(stream_id),
            "name": name,
        }
        # Subscribers keep the channel on their omni sockets after the row
        # is gone; the owner's other sessions may not be subscribed at all.
        await channels.wait_published(event, channels=f"stream:{stream_id}")
        if owner_id:
            await channels.wait_published(event, channels=f"user:{owner_id}")
