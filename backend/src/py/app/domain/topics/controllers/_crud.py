"""Topic CRUD endpoints — list / create / get / update / delete / search.

``TopicController`` is the single registered controller for the topic
domain: it carries the service dependency wiring and inherits the
update, activity, relation and template endpoint groups from the
sibling mixin modules (route paths and operation_ids are unchanged).
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Annotated, Any
from uuid import UUID

import msgspec
from advanced_alchemy.filters import CollectionFilter
from advanced_alchemy.service.pagination import OffsetPagination
from litestar import Controller, delete, get, patch, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException
from litestar.params import Dependency, Parameter
from msgspec import UnsetType
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.db import models as m
from app.domain.dms.services import DM_NOT_A_TASK_MESSAGE, DirectMessageService
from app.domain.notes.services import (
    NOTE_NOT_A_TASK_MESSAGE,
    NOTES_CANNOT_SPRINT,
    convert_note_to_task,
    is_note,
    is_self_note,
)
from app.domain.notifications.services import NotificationService
from app.domain.topics.controllers._activity import TopicActivityEndpoints
from app.domain.topics.controllers._relations import TopicRelationEndpoints
from app.domain.topics.controllers._shared import (
    with_tag_names,
    TOPIC_LIST_LOAD,
    _coerce_due_date,
    _pagination_params,
    _topic_payload,
)
from app.domain.topics.controllers._templates import TopicTemplateEndpoints
from app.domain.topics.controllers._updates import TopicUpdateEndpoints
from app.domain.topics.deps import provide_topic_read_state_service
from app.domain.topics.schemas import StreamInfo, TopicCreate, TopicResponse, TopicUpdate
from app.domain.tags.services import resolve_tag_rows
from app.domain.topics.services import (
    SIMPLE_NOT_A_TASK_MESSAGE,
    SIMPLE_TOPIC_TYPE,
    TopicReadStateService,
    TopicService,
)
from app.lib.deps import create_service_dependencies
from app.lib.utils.emoji_parser import (
    normalize_priority,
    normalize_progress,
)

if TYPE_CHECKING:
    from advanced_alchemy.filters import FilterTypes
    from sqlalchemy.sql.elements import ColumnElement


class TopicController(
    Controller,
    TopicUpdateEndpoints,
    TopicActivityEndpoints,
    TopicRelationEndpoints,
    TopicTemplateEndpoints,
):
    """Controller for topic (task) operations."""

    tags = ["Topics"]
    dependencies = {
        **create_service_dependencies(
            TopicService,
            key="topic_service",
            load=[
                selectinload(m.Topic.stream),
                selectinload(m.Topic.assignee),
                selectinload(m.Topic.reporter),
            ],
            filters={
                "id_filter": UUID,
                "search": "subject",
                "pagination_type": "limit_offset",
                "pagination_size": 50,
                "created_at": True,
                "updated_at": True,
                "sort_field": "created_at",
                "sort_order": "desc",
            },
        ),
        "read_state_service": provide_topic_read_state_service,
    }

    @get(operation_id="ListTopics", path="/api/topics")
    async def list_topics(
        self,
        topic_service: TopicService,
        read_state_service: TopicReadStateService,
        current_user: m.User,
        filters: Annotated[list[FilterTypes], Dependency(skip_validation=True)],
        stream_id: UUID | None = None,
        status: str | None = None,
        priority: str | None = None,
        progress: str | None = None,
        assignee_id: UUID | None = None,
        sprint_id: str | None = None,
        parent_topic_id: str | None = None,
        exclude_lobby: bool = False,
        exclude_docs: bool = False,
        include_transcripts: bool = False,
        include_notes: bool = False,
        include_simple: bool = False,
        unread: bool = False,
    ) -> OffsetPagination[TopicResponse]:
        """List topics with filtering, search, ordering and pagination.

        Uses the framework's built-in filter dependencies: ``currentPage``/
        ``pageSize`` paginate, ``searchString`` searches the configured
        subject field, ``orderBy``/``sortOrder`` sort (``orderBy=last_activity_at``
        powers the room-list default), and ``createdBefore``/``createdAfter``
        filter by creation date. Domain filters (stream, status, priority,
        assignee) are applied as Advanced Alchemy collection filters on top.

        Task-board group pagination (2026-10): ``sprint_id`` accepts a sprint
        UUID or the literal ``none`` (backlog — topics without a sprint),
        ``status``/``progress`` accept comma-separated multi-values (one
        request per board group), and ``ids`` fetches an explicit topic set
        (the pinned section).

        ``unread=true`` (2026-10 — the board's pager-strip unread badge)
        keeps only topics the CALLER has unread messages in, BEFORE
        pagination — group pages, page numbers and totals stay honest. The
        filter reuses the exact ``unread_summary`` rollup the badges render
        (no read-state row ⇒ everything unread; own messages never count),
        and its result is reused to decorate the rows (no second rollup).

        Every row is decorated with chat room-list metadata: last message
        preview/author/time plus the caller's unread count and mention flag.

        Meeting-transcript docs (``topic_type='transcript'``) are excluded
        unless ``include_transcripts=true`` — they are call artifacts, not
        tasks, and must stay off every task surface (taskboard, sidebar
        task groups, rollups). The sidebar's dedicated TRANSCRIPTS group
        is the one consumer that opts in.

        Note topics (``topic_type='note'``) are drafts — "not in backlog,
        not prioritized on listing" — so they are excluded too unless
        ``include_notes=true``; the sidebar tree opts in and renders them
        under their own NOTES group.

        Simple topics (``topic_type='simple'``, 2026-10) are plain chat
        threads that appear PROMINENTLY in the sidebar — they are excluded
        from every list unless ``include_simple=true``. The sidebar opts
        in; the task-board group pages (``status=``/``sprint_id=``) never
        do, so simple topics stay off the board automatically.

        Lobby soft-hide (2026-10): when a ``stream_id`` filter is present
        and that stream has ``lobby_enabled=False``, the lobby topic rows
        are dropped from the payload as well — the lobby ROW and its data
        are kept (fully reversible), it just stops surfacing here.
        """
        conditions: list[FilterTypes | ColumnElement[bool]] = []
        # Unread-only board (2026-10): computed ONCE per request — the map
        # both filters (id IN unread topics) and decorates the rows.
        unread_map: dict[str, dict[str, Any]] | None = None
        if unread:
            unread_map = await read_state_service.unread_summary(
                user_id=current_user.id, stream_id=stream_id
            )
            if not unread_map:
                # Nothing unread — honest empty page, skip the list query.
                limit, offset = _pagination_params(filters)
                return OffsetPagination(items=[], limit=limit, offset=offset, total=0)
            conditions.append(m.Topic.id.in_([UUID(k) for k in unread_map]))
        if stream_id:
            conditions.append(CollectionFilter(field_name="stream_id", values=[str(stream_id)]))
            # Lobby soft-hide (2026-10): a stream with lobby_enabled=False
            # keeps its lobby ROW (GET /lobby-topic still resolves it) but
            # the lobby stops surfacing in list payloads. One batched PK
            # get — the identity map already holds the row on most paths.
            stream_row = await topic_service.repository.session.get(m.Stream, str(stream_id))
            if stream_row is not None and not getattr(stream_row, "lobby_enabled", True):
                conditions.append(m.Topic.topic_type != "lobby")
        if exclude_lobby:
            # F7 v3: the (lobby) chat topic is not a task — keep it off task lists.
            conditions.append(m.Topic.topic_type != "lobby")
        if exclude_docs:
            # Scope docs are sprint attachments, NOT list items (2026-12-08
            # user mandate): the board's per-group pages opt out so a hub
            # doc never renders as a (droppable) card inside its sprint.
            conditions.append(m.Topic.topic_type != "doc")
        # DM threads are never part of any stream's topic list — they live
        # only in the dedicated direct-messages surface (GET /api/dms and
        # the sidebar's DIRECT MESSAGES section). Direct GET of a DM topic
        # by a participant still works (see get_topic).
        conditions.append(m.Topic.topic_type != "dm")
        # Transcript docs are call artifacts, not tasks — filtered out of
        # every topic list by default (opt back in with include_transcripts).
        if not include_transcripts:
            conditions.append(m.Topic.topic_type != "transcript")
        # Notes are drafts — off every task list by default (the sidebar's
        # NOTES group is the one consumer that opts in).
        if not include_notes:
            conditions.append(m.Topic.topic_type != "note")
        # Simple topics are chat threads — off every list by default (the
        # sidebar opts in via include_simple; board group pages never do).
        if not include_simple:
            conditions.append(m.Topic.topic_type != "simple")
        if status:
            # Comma-separated multi-values — the board's per-group pagination
            # fetches semantic buckets (open / done-like / cancelled-like)
            # with one request per group.
            status_values = [s.strip() for s in status.split(",") if s.strip()]
            if status_values:
                conditions.append(CollectionFilter(field_name="status", values=status_values))
        if priority:
            priority_values = [p.strip() for p in priority.split(",") if p.strip()]
            if priority_values:
                conditions.append(CollectionFilter(field_name="priority", values=priority_values))
        if progress:
            progress_values = [p.strip() for p in progress.split(",") if p.strip()]
            if progress_values:
                conditions.append(CollectionFilter(field_name="progress", values=progress_values))
        if sprint_id:
            # A sprint UUID scopes the group's members; the literal "none" is
            # the backlog (topics without a sprint) — NULL can't ride the
            # CollectionFilter, so it gets a dedicated clause.
            if sprint_id.strip().lower() == "none":
                conditions.append(m.Topic.sprint_id.is_(None))
            else:
                try:
                    sprint_uuid = UUID(sprint_id.strip())
                except ValueError as e:
                    raise HTTPException(
                        status_code=400, detail="sprint_id must be a UUID or 'none'"
                    ) from e
                conditions.append(CollectionFilter(field_name="sprint_id", values=[sprint_uuid]))
        if parent_topic_id:
            # Subtask tree filter (classroom lessons-as-tasks): a lesson UUID
            # scopes the group to its assignments; the literal "none" is the
            # unfiled bucket (topics without a parent) — NULL can't ride the
            # CollectionFilter, so it gets a dedicated clause.
            if parent_topic_id.strip().lower() == "none":
                conditions.append(m.Topic.parent_topic_id.is_(None))
            else:
                try:
                    parent_uuid = UUID(parent_topic_id.strip())
                except ValueError as e:
                    raise HTTPException(
                        status_code=400, detail="parent_topic_id must be a UUID or 'none'"
                    ) from e
                conditions.append(CollectionFilter(field_name="parent_topic_id", values=[parent_uuid]))
        # Explicit topic sets ride the framework's built-in `ids` query
        # param (CollectionFilter on the id column — see the controller's
        # id_filter dependency): the board's pinned section resolves its
        # pin topic ids through it.
        if assignee_id:
            conditions.append(CollectionFilter(field_name="assignee_id", values=[str(assignee_id)]))

        results, total = await topic_service.list_and_count(*conditions, *filters, load=TOPIC_LIST_LOAD)
        schemas = [topic_service.to_schema(topic, schema_type=TopicResponse) for topic in results]

        topic_ids = [str(t.id) for t in results]
        if topic_ids:
            last_messages = await read_state_service.last_message_info(topic_ids)
            if unread_map is not None:
                # Reuse the filter's stream-wide rollup — no second query.
                page_ids = set(topic_ids)
                unread = {k: v for k, v in unread_map.items() if k in page_ids}
            else:
                unread = await read_state_service.unread_summary(
                    user_id=current_user.id, topic_ids=[UUID(t) for t in topic_ids]
                )

            decorated: list[TopicResponse] = []
            for schema, topic_row in zip(schemas, results):
                builtins = msgspec.to_builtins(schema)
                # tag names ride every list row (2026-10 tagging UI)
                with contextlib.suppress(Exception):
                    builtins["tags"] = list(topic_row.tag_names)
                info = last_messages.get(str(schema.id), {})
                extra = unread.get(str(schema.id), {})
                builtins.update(
                    last_message_id=info.get("last_message_id"),
                    last_message_at=info.get("last_message_at"),
                    last_message_preview=info.get("last_message_preview"),
                    last_message_sender_id=info.get("last_message_sender_id"),
                    last_message_sender_name=info.get("last_message_sender_name"),
                    unread_count=extra.get("unread_count", 0),
                    has_mention=extra.get("has_mention", False),
                )
                decorated.append(msgspec.convert(builtins, type=TopicResponse))
            schemas = decorated

        limit, offset = _pagination_params(filters)
        return OffsetPagination(items=schemas, limit=limit, offset=offset, total=total)

    @post(operation_id="CreateTopic", path="/api/topics")
    async def create_topic(
        self,
        topic_service: TopicService,
        channels: ChannelsPlugin,
        current_user: m.User,
        data: TopicCreate,
    ) -> TopicResponse:
        """Create a new topic (task)."""
        # F7 v3: the (lobby) topic is stream infrastructure — created
        # automatically with the stream, never by hand.
        if (getattr(data, "topic_type", None) or "task") == "lobby":
            raise HTTPException(
                status_code=400,
                detail="The (lobby) topic is created automatically with the stream — it cannot be created manually.",
            )
        # ⭐ DMs are born ONLY through POST /api/dms/{user_id}: that flow
        # keys the thread on the canonical sorted id-pair subject and pairs
        # reporter/assignee with the two participants. A "dm" minted here
        # would carry an arbitrary subject and an optional assignee — an
        # unfindable, malformed thread the DM surfaces cannot resolve.
        if (getattr(data, "topic_type", None) or "task") == "dm":
            raise HTTPException(
                status_code=400,
                detail="Direct messages are created by opening a DM (POST /api/dms/{user_id}) — not the topic create endpoint.",
            )
        # ⭐ Notes are a supported create type, but ONLY as in-stream drafts:
        # the self-note ("Note to self") is born exclusively through
        # POST /api/notes/self so the one-thread-per-user rule holds, and a
        # note never carries assignment (task semantics do not apply).
        if (getattr(data, "topic_type", None) or "task") == "note":
            from app.domain.dms.services import is_dm_host_stream

            stream_row = await topic_service.repository.session.get(m.Stream, str(data.stream_id))
            if stream_row is None:
                raise HTTPException(status_code=404, detail="Stream not found")
            if is_dm_host_stream(stream_row):
                raise HTTPException(
                    status_code=400,
                    detail="Notes to self are created via POST /api/notes/self — not the topic create endpoint.",
                )
            data.assignee_id = None
        # ⭐ Simple topics (2026-10) are plain chat threads, allowed only
        # where the stream opts in: mode == 'simple' or
        # allow_simple_topics. They are refused inside the hidden DM host
        # stream (no chat surfaces hang there) and never carry an assignee
        # (no task semantics — the service also skips subject parsing).
        if (getattr(data, "topic_type", None) or "task") == SIMPLE_TOPIC_TYPE:
            from app.domain.dms.services import is_dm_host_stream

            stream_row = await topic_service.repository.session.get(m.Stream, str(data.stream_id))
            if stream_row is None:
                raise HTTPException(status_code=404, detail="Stream not found")
            if is_dm_host_stream(stream_row):
                raise HTTPException(
                    status_code=400,
                    detail="Simple topics are not enabled on this stream.",
                )
            if not (
                getattr(stream_row, "mode", "project") == "simple"
                or getattr(stream_row, "allow_simple_topics", False)
            ):
                raise HTTPException(
                    status_code=400,
                    detail="Simple topics are not enabled on this stream.",
                )
            data.assignee_id = None
        # Bare-date normalization stores a datetime in the str-typed wire
        # field on purpose (see TopicCreate.due_date) — the service accepts it.
        data.due_date = _coerce_due_date(data.due_date)  # type: ignore[assignment]
        topic = None
        try:
            topic = await topic_service.create(data, current_user.id)
        except ValueError as e:
            # custom per-stream workflow rejected the status
            raise HTTPException(status_code=400, detail=str(e)) from e

        stream_id = str(topic.stream_id)
        event: dict[str, object] = {
            "type": "topic.created",
            "topic_id": str(topic.id),
            "stream_id": stream_id,
            "subject": topic.subject,
            "status": topic.status,
            "priority": topic.priority,
            "progress": topic.progress,
            "task_id": topic.task_id,
            "task_type": topic.task_type,
            "reporter_id": str(current_user.id),
        }
        topic_payload = _topic_payload(topic_service, topic)
        if topic_payload is not None:
            event["topic"] = topic_payload
        await channels.wait_published(event, f"stream:{stream_id}")

        return with_tag_names(topic_service.to_schema(topic, schema_type=TopicResponse), topic)

    @get(operation_id="GetTopic", path="/api/topics/{topic_id:uuid}")
    async def get_topic(
        self,
        topic_service: TopicService,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> TopicResponse:
        """Get a topic by ID with description and stream info."""
        topic = await topic_service.get(topic_id, load=TOPIC_LIST_LOAD)

        # DMs are hidden channels: non-participants get a 404 that reveals
        # nothing about the thread's existence.
        if not DirectMessageService.is_participant(topic, current_user.id):
            raise HTTPException(status_code=404, detail="Topic not found")

        # The self-note ("Note to self") is owner-private the same way —
        # a stranger probing the id gets the same 404.
        if is_self_note(topic) and str(topic.reporter_id) != str(current_user.id):
            raise HTTPException(status_code=404, detail="Topic not found")

        # Fetch first message content for description
        description = None
        if topic.first_message_id:
            result = await topic_service.repository.session.execute(
                select(m.Message).where(m.Message.id == topic.first_message_id)
            )
            first_message = result.scalar_one_or_none()
            if first_message:
                description = first_message.content

        # Include stream info if available
        stream_info = None
        if topic.stream:
            stream_info = StreamInfo(
                id=topic.stream.id,
                name=topic.stream.name,
                description=topic.stream.description,
                logo_url=topic.stream.logo_url,
            )

        return TopicResponse(
            id=topic.id,
            stream_id=topic.stream_id,
            stream=stream_info,
            subject=topic.subject,
            first_message_id=topic.first_message_id,
            description=description,
            task_id=topic.task_id,
            task_type=topic.task_type,
            status=topic.status,
            priority=topic.priority,
            progress=topic.progress,
            topic_type=topic.topic_type,
            transcription_enabled=bool(getattr(topic, "transcription_enabled", False)),
            sprint_id=topic.sprint_id,
            assignee_id=topic.assignee_id,
            reporter_id=topic.reporter_id,
            due_date=topic.due_date,
            parent_topic_id=topic.parent_topic_id,
            created_at=topic.created_at,
            updated_at=topic.updated_at,
            tags=list(topic.tag_names),
        )

    @patch(operation_id="UpdateTopic", path="/api/topics/{topic_id:uuid}")
    async def update_topic(
        self,
        data: TopicUpdate,
        topic_service: TopicService,
        channels: ChannelsPlugin,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        current_user: m.User,
    ) -> TopicResponse:
        """Update topic fields with activity logging."""
        topic = await topic_service.get(topic_id)

        # A DM thread is writable only by its two participants — a stranger
        # must not rename/reprioritise someone else's conversation (404 so
        # the thread's existence is not even confirmed). Same for someone
        # else's "Note to self".
        if getattr(topic, "topic_type", "task") == "dm" and not DirectMessageService.is_participant(
            topic, current_user.id
        ):
            raise HTTPException(status_code=404, detail="Topic not found")
        if is_self_note(topic) and str(topic.reporter_id) != str(current_user.id):
            raise HTTPException(status_code=404, detail="Topic not found")

        # ⭐ DMs are conversations, not task surfaces (2026-10 regression).
        # The two participant columns ARE the DM: PATCHing ``assignee_id``
        # overwrote the peer with the sender and silently turned the thread
        # into a self-DM — the real peer lost participant status (every read
        # path 404s "Topic not found"), ``dm.message`` fan-out (keyed on
        # reporter/assignee) never reached them again, and the sender's own
        # sidebar/header showed their own name. ``subject`` is the canonical
        # sorted id pair ``find_or_create`` keys on — rewriting it orphans
        # the thread (the next POST /api/dms/{user} mints a duplicate).
        # Same spirit as the lobby guard below and the bot update_task DM
        # refusal ("DM threads are private conversations").
        if getattr(topic, "topic_type", "task") == "dm" and (
            data.subject is not None
            or data.status is not None
            or data.priority is not None
            or data.progress is not None
            or not isinstance(data.assignee_id, UnsetType)
            or not isinstance(data.sprint_id, UnsetType)
            or not isinstance(data.due_date, UnsetType)
        ):
            raise HTTPException(status_code=400, detail=DM_NOT_A_TASK_MESSAGE)

        changes: list[dict] = []

        # ⭐ Notes are drafts — task semantics do not apply, but the door to
        # becoming a task is exactly the task commands (spec: "using any
        # Task commands will convert it to task topic").
        # - self-note ("Note to self"): never converts (the DM container has
        #   no board to land on) → task-field PATCHes are refused;
        # - in-stream note: a PATCH carrying status/priority/progress/
        #   assignee/due CONVERTS the note into a task first (same stream)
        #   and then applies; sprint membership stays refused — convert
        #   first, then add the task to the sprint.
        if is_note(topic) and (
            data.status is not None
            or data.priority is not None
            or data.progress is not None
            or not isinstance(data.assignee_id, UnsetType)
            or not isinstance(data.due_date, UnsetType)
            or not isinstance(data.sprint_id, UnsetType)
        ):
            if is_self_note(topic):
                raise HTTPException(status_code=400, detail=NOTE_NOT_A_TASK_MESSAGE)
            if not isinstance(data.sprint_id, UnsetType) and data.sprint_id:
                raise HTTPException(status_code=400, detail=NOTES_CANNOT_SPRINT)
            converts = (
                data.status is not None
                or data.priority is not None
                or data.progress is not None
                or not isinstance(data.assignee_id, UnsetType)
                or not isinstance(data.due_date, UnsetType)
            )
            if converts:
                changes.append(await convert_note_to_task(topic))

        # ⭐ Simple topics (2026-10) are chat threads — task semantics do
        # not apply and they NEVER convert (unlike notes). Any task-field
        # PATCH (status/priority/progress/assignee/due/sprint) is refused.
        if getattr(topic, "topic_type", "task") == SIMPLE_TOPIC_TYPE and (
            data.status is not None
            or data.priority is not None
            or data.progress is not None
            or not isinstance(data.assignee_id, UnsetType)
            or not isinstance(data.due_date, UnsetType)
            or not isinstance(data.sprint_id, UnsetType)
        ):
            raise HTTPException(status_code=400, detail=SIMPLE_NOT_A_TASK_MESSAGE)

        # F7 v3: the (lobby) topic is plain stream chat — no task semantics.
        # ⚠ The assignee clause is an IDENTITY check against the UnsetType
        # CLASS (not isinstance) and is intentionally preserved verbatim:
        # it always passes, so a lobby PATCH that touches no recognized
        # field at all still 400s — quirk kept for zero behavior change.
        if getattr(topic, "topic_type", "task") == "lobby" and (
            data.status is not None
            or data.priority is not None
            or data.progress is not None
            or not isinstance(data.due_date, UnsetType)
            or data.assignee_id is not UnsetType  # type: ignore[comparison-overlap]
            or not isinstance(data.sprint_id, UnsetType)
        ):
            raise HTTPException(
                status_code=400,
                detail="The (lobby) topic is plain stream chat — status, priority, progress and assignment do not apply.",
            )

        if data.subject is not None and data.subject != topic.subject:
            changes.append({"field": "subject", "old_value": topic.subject, "new_value": data.subject})
            topic.subject = data.subject

        if data.status is not None:
            # Custom per-stream workflow: resolve + validate the vocabulary.
            from app.lib.utils.stream_statuses import resolve_status_input

            try:
                new_status = await resolve_status_input(topic_service.repository.session, topic.stream_id, data.status)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
            if new_status != topic.status:
                changes.append({"field": "status", "old_value": topic.status, "new_value": new_status})
                topic.status = new_status

        if data.priority is not None:
            new_priority = normalize_priority(data.priority)
            if new_priority != topic.priority:
                changes.append({"field": "priority", "old_value": topic.priority, "new_value": new_priority})
                topic.priority = new_priority

        if data.progress is not None:
            new_progress = normalize_progress(data.progress)
            if new_progress != topic.progress:
                changes.append({"field": "progress", "old_value": topic.progress, "new_value": new_progress})
                topic.progress = new_progress

        # ── Linked transitions (2026-10): status ⇄ progress move together ──
        # The approved matrix lives in ONE authority (see field_links.py);
        # every applied transition lands in `changes` → TaskActivity +
        # its own topic.updated event, exactly like an explicit edit.
        from app.domain.topics.services.field_links import apply_status_progress_links

        linked_changes = await apply_status_progress_links(
            topic,
            session=topic_service.repository.session,
            stream_id=topic.stream_id,
            explicit_status=data.status is not None,
            explicit_progress=data.progress is not None,
        )
        for field, old_value, new_value in linked_changes:
            changes.append({"field": field, "old_value": old_value, "new_value": new_value})

        # F6 sprint membership: UNSET = leave, null = remove, UUID = set
        if not isinstance(data.sprint_id, UnsetType):
            new_sprint_str = str(data.sprint_id) if data.sprint_id else None
            old_sprint_str = str(topic.sprint_id) if topic.sprint_id else None
            if new_sprint_str != old_sprint_str and new_sprint_str is not None:
                # validate the sprint exists and belongs to the same stream —
                # a cross-stream sprint_id would corrupt the board grouping
                from sqlalchemy import select as _select

                sprint_row = (
                    await topic_service.repository.session.execute(
                        _select(m.Sprint.id, m.Sprint.stream_id).where(m.Sprint.id == data.sprint_id)
                    )
                ).first()
                if sprint_row is None or str(sprint_row.stream_id) != str(topic.stream_id):
                    raise HTTPException(
                        status_code=400,
                        detail="Sprint not found in this stream",
                    )
            if new_sprint_str != old_sprint_str:
                changes.append(
                    {
                        "field": "sprint_id",
                        "old_value": old_sprint_str,
                        "new_value": new_sprint_str,
                    }
                )
            topic.sprint_id = data.sprint_id if data.sprint_id else None

        if not isinstance(data.assignee_id, UnsetType):
            old_assignee_id = topic.assignee_id
            new_assignee_str = str(data.assignee_id) if data.assignee_id else None
            if (str(topic.assignee_id) if topic.assignee_id else None) != new_assignee_str:
                changes.append(
                    {
                        "field": "assignee_id",
                        "old_value": str(old_assignee_id) if old_assignee_id else None,
                        "new_value": new_assignee_str,
                    }
                )
            topic.assignee_id = data.assignee_id if data.assignee_id else None

        if not isinstance(data.due_date, UnsetType):
            old_due_date = topic.due_date
            coerced_due_date = _coerce_due_date(data.due_date)
            new_due_date_str = coerced_due_date.isoformat() if coerced_due_date else None
            old_due_date_str = old_due_date.isoformat() if old_due_date else None
            if old_due_date_str != new_due_date_str:
                changes.append(
                    {
                        "field": "due_date",
                        "old_value": old_due_date_str,
                        "new_value": new_due_date_str,
                    }
                )
            topic.due_date = coerced_due_date

        # Tag names (2026-10): UNSET = leave, list = REPLACE the tag set
        # (empty list clears). Names resolve get-or-create by slug.
        if not isinstance(data.tags, UnsetType):
            old_tag_names = [t.name for t in topic.tag_objs]
            tag_rows = await resolve_tag_rows(topic_service.repository.session, data.tags or [])
            new_tag_names = [t.name for t in tag_rows]
            if sorted(old_tag_names) != sorted(new_tag_names):
                changes.append(
                    {
                        "field": "tags",
                        "old_value": ", ".join(old_tag_names) or None,
                        "new_value": ", ".join(new_tag_names) or None,
                    }
                )
            topic.tag_objs = tag_rows  # ROWS, not names — relationship side

        # Lesson grouping (2026-12): the parent topic. UNSET = leave, null =
        # clear (unfile), UUID = nest under that lesson. Validated against
        # the SAME stream (a lesson can't come from another course) and
        # never itself.
        if not isinstance(data.parent_topic_id, UnsetType):
            if data.parent_topic_id is not None:
                if str(data.parent_topic_id) == str(topic.id):
                    raise HTTPException(
                        status_code=400, detail="A topic cannot be its own lesson."
                    )
                lesson = await topic_service.repository.session.get(
                    m.Topic, data.parent_topic_id
                )
                if lesson is None or lesson.stream_id != topic.stream_id:
                    raise HTTPException(
                        status_code=400,
                        detail="Lesson must be a topic in the same stream.",
                    )
            old_parent = str(topic.parent_topic_id) if topic.parent_topic_id else None
            new_parent = str(data.parent_topic_id) if data.parent_topic_id else None
            if old_parent != new_parent:
                changes.append(
                    {
                        "field": "parent_topic_id",
                        "old_value": old_parent,
                        "new_value": new_parent,
                    }
                )
            topic.parent_topic_id = new_parent

        await topic_service.repository.session.commit()
        await topic_service.repository.session.refresh(topic)

        for change in changes:
            activity = m.TaskActivity(
                topic_id=str(topic_id),
                user_id=str(current_user.id),
                activity_type="field_update",
                field_changed=change["field"],
                old_value=str(change["old_value"]) if change["old_value"] is not None else None,
                new_value=str(change["new_value"]) if change["new_value"] is not None else None,
            )
            topic_service.repository.session.add(activity)
        await topic_service.repository.session.commit()

        stream_id = str(topic.stream_id) if topic.stream_id else None
        topic_payload = _topic_payload(topic_service, topic)
        for change in changes:
            event_data: dict[str, object] = {
                "type": "topic.updated",
                "topic_id": str(topic_id),
                "stream_id": stream_id,
                "field": change["field"],
                "old_value": change["old_value"],
                "new_value": change["new_value"],
                "updated_by": str(current_user.id),
            }
            if topic_payload is not None:
                event_data["topic"] = topic_payload

            await channels.wait_published(event_data, f"topic:{topic_id}")

            if stream_id:
                await channels.wait_published(event_data, f"stream:{stream_id}")

        # Notify the new assignee when assignment changed
        # (notifications must never break updates).
        with contextlib.suppress(Exception):
            assignee_changes = [c for c in changes if c["field"] == "assignee_id"]
            if assignee_changes:
                notification_service = NotificationService(session=topic_service.repository.session)
                await notification_service.notify(
                    channels,
                    recipient_ids=[assignee_changes[-1]["new_value"]],
                    actor_id=current_user.id,
                    type="topic_assigned",
                    title=f"You were assigned to {topic.subject}",
                    resource_type="topic",
                    resource_id=str(topic_id),
                    topic_id=str(topic_id),
                    stream_id=stream_id,
                )

        # Notify reporter + assignee about status/progress switches made
        # through this PATCH endpoint. The dedicated /status route notifies
        # separately, but the board/ChatBox quick verbs (s/S cycle status,
        # = cycles progress) and the card progress menu all PATCH here —
        # without this those switches were silent for everyone but the actor.
        # (notifications must never break updates)
        with contextlib.suppress(Exception):
            field_changes = [c for c in changes if c["field"] in ("status", "progress")]
            if field_changes:
                notification_service = NotificationService(session=topic_service.repository.session)
                for change in field_changes:
                    if change["field"] == "status":
                        await notification_service.notify(
                            channels,
                            recipient_ids=[topic.reporter_id, topic.assignee_id],
                            actor_id=current_user.id,
                            type="topic_status_changed",
                            title=f"{topic.subject} moved to {change['new_value']}",
                            resource_type="topic",
                            resource_id=str(topic_id),
                            topic_id=str(topic_id),
                            stream_id=stream_id,
                        )
                    else:
                        await notification_service.notify(
                            channels,
                            recipient_ids=[topic.reporter_id, topic.assignee_id],
                            actor_id=current_user.id,
                            type="topic_progress_changed",
                            title=(
                                f"{topic.subject} progress: "
                                f"{change['old_value'] or 'not started'} → {change['new_value']}"
                            ),
                            resource_type="topic",
                            resource_id=str(topic_id),
                            topic_id=str(topic_id),
                            stream_id=stream_id,
                        )

        return with_tag_names(topic_service.to_schema(topic, schema_type=TopicResponse), topic)

    @delete(operation_id="DeleteTopic", path="/api/topics/{topic_id:uuid}")
    async def delete_topic(
        self,
        topic_service: TopicService,
        channels: ChannelsPlugin,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> None:
        """Delete a topic."""
        # F7 v3: the (lobby) topic is the stream's global chat — permanent.
        topic = await topic_service.get(topic_id)
        # A stranger deleting someone's DM thread would erase a private
        # conversation — participants only, 404 for everyone else.
        if getattr(topic, "topic_type", "task") == "dm" and not DirectMessageService.is_participant(
            topic, current_user.id
        ):
            raise HTTPException(status_code=404, detail="Topic not found")
        # Same for someone else's "Note to self" — owner-private.
        if is_self_note(topic) and str(topic.reporter_id) != str(current_user.id):
            raise HTTPException(status_code=404, detail="Topic not found")
        if getattr(topic, "topic_type", "task") == "lobby":
            raise HTTPException(
                status_code=400,
                detail="The (lobby) topic is the stream's global chat — it cannot be deleted.",
            )
        stream_id = str(topic.stream_id) if topic.stream_id else None
        subject = topic.subject
        await topic_service.delete(topic_id)

        # Sidebar realtime: open sidebars drop the row on this event instead
        # of keeping a ghost link until the next reload.
        # (events must never break the request)
        event = {
            "type": "topic.deleted",
            "topic_id": str(topic_id),
            "stream_id": stream_id,
            "subject": subject,
        }
        with contextlib.suppress(Exception):
            await channels.wait_published(event, f"topic:{topic_id}")
            if stream_id:
                await channels.wait_published(event, f"stream:{stream_id}")

    @get(operation_id="SearchTopics", path="/api/topics/search")
    async def search_topics(
        self,
        topic_service: TopicService,
        read_state_service: TopicReadStateService,
        current_user: m.User,
        q: str,
        stream_id: UUID | None = None,
        limit: int = 50,
        exclude_lobby: bool = False,
    ) -> list[TopicResponse]:
        """Search topics by text and task operators.

        ``exclude_lobby`` drops the stream's chat lobby topic — the task
        board's filter mode sends it so a group's search token narrows to
        exactly that board group (the omnibox/global search keep the lobby).

        ``seen:yes`` / ``seen:no`` (alias ``read:`` — 2026-10, the task
        filter bar's unread lens) narrow to the caller's read state via the
        same rollup the badges render, scoped to ``stream_id`` when present.
        """
        from app.lib.utils.search_query import parse_search_operators

        _, ops = parse_search_operators(q or "")
        seen_value = (ops.get("seen") or "").lower()
        unread_ids: list[UUID] | None = None
        read_ids: list[UUID] | None = None
        summary: dict = {}
        if seen_value in ("yes", "no"):
            summary = await read_state_service.unread_summary(
                user_id=current_user.id, stream_id=stream_id
            )
            unread_ids = [UUID(k) for k in summary]
            if seen_value == "no":
                if not unread_ids:
                    return []  # nothing unread anywhere in scope — honest empty
            elif unread_ids:
                read_ids = unread_ids  # seen:yes → NOT IN the unread set
                unread_ids = None
        topics = await topic_service.search(
            q, stream_id, limit, load=TOPIC_LIST_LOAD, current_user_id=current_user.id,
            exclude_lobby=exclude_lobby,
            unread_topic_ids=unread_ids,
            read_topic_ids=read_ids,
        )
        # Decorate rows with the caller's read state (2026-10): search rows
        # render the same unread chips as every list row, and the board's
        # unread-only lens filters Matches by them. Reuses the seen: rollup
        # when it already ran (no second query).
        if topics:
            page_ids = [str(t.id) for t in topics]
            if seen_value in ("yes", "no"):
                pid_set = set(page_ids)
                unread_summary = {k: v for k, v in (summary or {}).items() if k in pid_set}
            else:
                unread_summary = await read_state_service.unread_summary(
                    user_id=current_user.id, topic_ids=[UUID(t) for t in page_ids]
                )
            decorated: list[TopicResponse] = []
            for t in topics:
                schema = topic_service.to_schema(t, schema_type=TopicResponse)
                extra = unread_summary.get(str(t.id), {})
                if extra:
                    builtins = msgspec.to_builtins(schema)
                    builtins["unread_count"] = extra.get("unread_count", 0)
                    builtins["has_mention"] = extra.get("has_mention", False)
                    schema = msgspec.convert(builtins, type=TopicResponse)
                # DMs are private — hide threads the caller is not part of.
                if DirectMessageService.is_participant(t, current_user.id):
                    decorated.append(with_tag_names(schema, t))
            return decorated
        # DMs are private — hide threads the caller is not part of.
        return [
            with_tag_names(topic_service.to_schema(t, schema_type=TopicResponse), t)
            for t in topics
            if DirectMessageService.is_participant(t, current_user.id)
        ]
