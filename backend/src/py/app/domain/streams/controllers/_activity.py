"""Stream lobby activity feed — merged messages + task activity (part of StreamController)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, cast
from uuid import UUID

from advanced_alchemy.service.pagination import OffsetPagination
from litestar import get
from litestar.params import Parameter
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload, noload, selectinload

from app.db import models as m
from app.domain.notes.services import exclude_self_notes_clause
from app.domain.streams.guards import requires_stream_team_membership
from app.domain.streams.schemas import StreamActivityActor, StreamActivityItem
from app.domain.streams.services import StreamService
from app.domain.topics.services import TopicService

if TYPE_CHECKING:
    from sqlalchemy.sql.elements import ColumnElement

    from app.domain.messages.services import MessageService


def _activity_type_for(field: str | None) -> str:
    """Map a TaskActivity ``field_changed`` value to a lobby event type."""
    if field == "status":
        return "topic.status_changed"
    if field and field.startswith("sprint"):
        return "topic.sprint_changed"
    return "topic.updated"


class StreamActivityEndpoints:
    """Lobby feed endpoints, mixed into :class:`StreamController`."""

    # ────────────────────────────────────────────────────────────────────
    # F7 — Stream Lobby: merged, paginated activity feed for a stream.
    #
    # Union of child-topic messages and TaskActivity rows (status flips,
    # field changes, sprint moves), newest first. Live updates ride the
    # existing `stream:{id}` WS fan-out — this endpoint only backfills
    # history for the lobby view.
    # ────────────────────────────────────────────────────────────────────
    @get(
        operation_id="GetStreamActivity",
        path="/api/streams/{stream_id:uuid}/activity",
        guards=[requires_stream_team_membership],
    )
    async def get_stream_activity(
        self,
        stream_service: StreamService,
        topic_service: TopicService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        page_size: Annotated[int, Parameter(query="pageSize", ge=1, le=200)] = 50,
        current_page: Annotated[int, Parameter(query="currentPage", ge=1)] = 1,
        topic_id: Annotated[UUID | None, Parameter(query="topicId")] = None,
        types: Annotated[str | None, Parameter(query="types")] = None,
        include_transcripts: Annotated[bool, Parameter(query="includeTranscripts")] = False,
    ) -> OffsetPagination[StreamActivityItem]:
        """Bird's-eye activity feed across every topic in the stream.

        Advanced Alchemy query params only (pageSize/currentPage — never
        search/limit/offset). Optional narrowing via `topicId` (R3) and a
        csv `types` filter of message.created,topic.status_changed,
        topic.sprint_changed,topic.updated.

        Meeting-transcript activity (``topic_type='transcript'`` docs) is
        filtered OUT by default — raw transcript lines are call artifacts
        that would flood the lobby. Opt back in with ``includeTranscripts``
        (the lobby's Transcripts filter chip).
        """
        session = topic_service.repository.session

        want_types = {t.strip() for t in (types or "").split(",") if t.strip()}
        want_messages = not want_types or "message.created" in want_types
        want_status = not want_types or "topic.status_changed" in want_types
        want_sprint = not want_types or "topic.sprint_changed" in want_types
        want_updates = not want_types or "topic.updated" in want_types

        offset = (current_page - 1) * page_size
        per_source_limit = offset + page_size  # top-K of each source ⊇ global top-K

        # transcripts are call artifacts — off the lobby feed by default
        transcript_excluded = m.Topic.topic_type != "transcript"
        if include_transcripts:
            transcript_excluded = m.Topic.stream_id.is_not(None)  # no-op filter

        # ── Source 1: child-topic messages (deleted excluded) ──────────
        message_items: list[m.Message] = []
        message_total = 0
        if want_messages:
            mstmt = (
                select(m.Message)
                .join(m.Topic, m.Message.topic_id == m.Topic.id)
                .where(m.Topic.stream_id == stream_id, m.Message.is_deleted.is_(False))
                # DMs are private — never surface in the activity feed
                .where(m.Topic.topic_type != "dm")
                .where(exclude_self_notes_clause())
                # transcripts are call artifacts — off the lobby by default
                .where(transcript_excluded)
                .options(
                    joinedload(m.Message.sender).options(noload("*")),
                    joinedload(m.Message.topic).options(
                        noload("*"),
                        selectinload(m.Topic.stream).options(noload("*")),
                    ),
                    # perf(2026-09): the lobby serializes no reactions and
                    # batch-loads activity actors separately — skip the
                    # model-level selectins for both.
                    noload(m.Message.reactions),
                )
                .order_by(m.Message.created_at.desc(), m.Message.id.desc())
                .limit(per_source_limit)
            )
            if topic_id:
                mstmt = mstmt.where(m.Message.topic_id == str(topic_id))
            rows = await session.execute(mstmt)
            message_items = rows.scalars().unique().all()
            cstmt = (
                select(func.count())
                .select_from(m.Message)
                .join(m.Topic, m.Message.topic_id == m.Topic.id)
                .where(m.Topic.stream_id == stream_id, m.Message.is_deleted.is_(False))
                # DMs are private — the total must match the filtered rows
                .where(m.Topic.topic_type != "dm")
                .where(exclude_self_notes_clause())
                .where(transcript_excluded)
            )
            if topic_id:
                cstmt = cstmt.where(m.Message.topic_id == str(topic_id))
            message_total = int((await session.execute(cstmt)).scalar_one())

        # ── Source 2: TaskActivity transitions on child topics ─────────
        activity_rows: list[m.TaskActivity] = []
        activity_total = 0
        activity_type_filters: list[tuple[str, ColumnElement[bool]]] = []
        if want_status:
            activity_type_filters.append(("topic.status_changed", m.TaskActivity.field_changed == "status"))
        if want_sprint:
            activity_type_filters.append(("topic.sprint_changed", m.TaskActivity.field_changed.like("sprint%")))
        if want_updates:
            activity_type_filters.append(
                (
                    "topic.updated",
                    (m.TaskActivity.field_changed != "status") & (~m.TaskActivity.field_changed.like("sprint%")),
                )
            )

        if activity_type_filters:
            from sqlalchemy import or_

            astmt = (
                select(m.TaskActivity)
                .join(m.Topic, m.TaskActivity.topic_id == m.Topic.id)
                .where(m.Topic.stream_id == stream_id, or_(*[f for _, f in activity_type_filters]))
                # DM threads never surface in the lobby — rows AND count
                .where(m.Topic.topic_type != "dm")
                .where(exclude_self_notes_clause())
                .where(transcript_excluded)
                .options(
                    joinedload(m.TaskActivity.topic).options(noload("*")),
                    noload(m.TaskActivity.user),
                )
                .order_by(m.TaskActivity.created_at.desc(), m.TaskActivity.id.desc())
                .limit(per_source_limit)
            )
            if topic_id:
                astmt = astmt.where(m.TaskActivity.topic_id == topic_id)
            rows = await session.execute(astmt)
            activity_rows = rows.scalars().all()

            acstmt = (
                select(func.count())
                .select_from(m.TaskActivity)
                .join(m.Topic, m.TaskActivity.topic_id == m.Topic.id)
                .where(m.Topic.stream_id == stream_id, or_(*[f for _, f in activity_type_filters]))
                .where(m.Topic.topic_type != "dm")
                .where(exclude_self_notes_clause())
                .where(transcript_excluded)
            )
            if topic_id:
                acstmt = acstmt.where(m.TaskActivity.topic_id == topic_id)
            activity_total = int((await session.execute(acstmt)).scalar_one())

        # ── Merge, slice the requested page ────────────────────────────
        merged: list[tuple[m.Message | m.TaskActivity, str]] = []  # (row, kind)
        merged.extend((row, "message") for row in message_items)
        merged.extend((row, "activity") for row in activity_rows)
        merged.sort(key=lambda pair: (pair[0].created_at, str(pair[0].id)), reverse=True)
        page_rows = merged[offset : offset + page_size]

        # Batch-load actors for activities on this page (avoid N+1)
        page_activities = [row for row, _kind in page_rows if isinstance(row, m.TaskActivity)]
        user_ids = {row.user_id for row in page_activities if row.user_id}
        users_by_id: dict[UUID, m.User] = {}
        if user_ids:
            urows = await session.execute(select(m.User).where(m.User.id.in_(user_ids)).options(noload("*")))
            users_by_id = {u.id: u for u in urows.scalars().all()}

        # F4: batch-load attachments for the page's messages so the lobby's
        # ChatBox-parity rows render rich previews (same pattern as lists).
        attachments_map: dict[str, list[dict]] = {}
        reactions_map: dict[str, list[dict]] = {}
        page_message_rows = [row for row, _kind in page_rows if isinstance(row, m.Message)]
        if page_message_rows:
            from app.domain.messages.controllers import _attachments_map

            # Only the service's repository session is used — TopicService
            # satisfies the helper's needs at runtime.
            attachments_map = await _attachments_map(cast("MessageService", topic_service), page_message_rows)

            rrows = await session.execute(
                select(
                    m.MessageReaction.message_id,
                    m.MessageReaction.emoji,
                    m.MessageReaction.user_id,
                    m.User.username,
                    m.User.name,
                )
                .join(m.User, m.User.id == m.MessageReaction.user_id)
                .where(m.MessageReaction.message_id.in_([r.id for r in page_message_rows]))
            )
            for row in rrows:
                reactions_map.setdefault(str(row.message_id), []).append(
                    {
                        "emoji": row.emoji,
                        "user_id": str(row.user_id),
                        # Display name = profile name only (username is never
                        # a person's display name).
                        "user_name": row.name,
                    }
                )

        items: list[StreamActivityItem] = []
        for row, _kind in page_rows:
            if isinstance(row, m.Message):
                sender = row.sender
                items.append(
                    StreamActivityItem(
                        id=str(row.id),
                        type="message.created",
                        topic_id=str(row.topic_id),
                        topic_subject=row.topic.subject if row.topic else "",
                        topic_status=row.topic.status if row.topic else None,
                        topic_type=getattr(row.topic, "topic_type", "task") if row.topic else "task",
                        actor=StreamActivityActor(
                            id=str(sender.id),
                            name=sender.name,
                            username=sender.username,
                            avatar_url=sender.avatar_url,
                            is_bot=bool(getattr(sender, "is_bot", False)),
                        )
                        if sender
                        else None,
                        content=row.content,
                        is_first_message=bool(row.is_first_message),
                        meta=getattr(row, "meta", None),
                        attachments=attachments_map.get(str(row.id), []),
                        reactions=reactions_map.get(str(row.id), []),
                        created_at=row.created_at,
                    )
                )
            else:
                actor_user = users_by_id.get(row.user_id) if row.user_id else None
                items.append(
                    StreamActivityItem(
                        id=str(row.id),
                        type=_activity_type_for(row.field_changed),
                        topic_id=str(row.topic_id),
                        topic_subject=row.topic.subject if row.topic else "",
                        topic_status=row.new_value if row.field_changed == "status" else None,
                        actor=StreamActivityActor(
                            id=str(actor_user.id),
                            name=actor_user.name,
                            username=actor_user.username,
                            avatar_url=actor_user.avatar_url,
                            is_bot=bool(getattr(actor_user, "is_bot", False)),
                        )
                        if actor_user
                        else None,
                        field_changed=row.field_changed,
                        old_value=row.old_value,
                        new_value=row.new_value,
                        created_at=row.created_at,
                    )
                )

        return OffsetPagination(
            items=items,
            limit=page_size,
            offset=offset,
            total=message_total + activity_total,
        )
