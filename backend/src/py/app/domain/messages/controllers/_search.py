"""Full-text message search endpoint (part of :class:`MessageController`).

Zulip/Discord-style operators over messages the caller may read: DM threads
appear only for their two participants, everything else is limited to
streams the caller can see.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from litestar import get
from sqlalchemy import and_, func, or_, select
from sqlalchemy import exists as sa_exists
from sqlalchemy.orm import noload, selectinload

from app.db import models as m
from app.domain.messages.services import MessageService
from app.lib.utils.search_query import (
    due_condition,
    parse_search_operators,
    priority_condition,
    progress_condition,
    resolve_user_id,
    sprint_condition,
    status_condition,
    tag_condition,
)

if TYPE_CHECKING:
    from sqlalchemy.sql.elements import ColumnElement


class MessageSearchEndpoints:
    """Search endpoints, mixed into :class:`MessageController`."""

    @get(operation_id="SearchMessages", path="/search")
    async def search_messages(
        self,
        q: str,
        message_service: MessageService,
        current_user: m.User,
        stream_id: UUID | None = None,
        topic_id: UUID | None = None,
        sender_id: UUID | None = None,
        before: datetime | None = None,
        after: datetime | None = None,
        has: str | None = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Full-text search over messages the caller may read.

        Zulip/Discord-style operators inside ``q``:
        ``from:me|@name``, ``in:<stream name/slug>``, ``topic:<subject>``,
        ``has:link``, ``has:file`` — everything else is free text (Postgres
        websearch syntax: quoted phrases, OR, -exclusions).

        Visibility: non-DM topics are limited to streams the caller can see
        (team/public/subscription guards); DM threads appear only for their
        two participants.
        """
        session = message_service.repository.session
        clean, ops = parse_search_operators(q or "")
        limit = max(1, min(limit, 100))
        offset = max(0, offset)

        has_tokens = {t.strip().lower() for t in (has or "").split(",") if t.strip()}
        has_tokens.update(ops["has"])

        # `from:` — resolve to a user id ("me" → caller; unknown → no hits)
        sender_filter: UUID | None = sender_id
        if ops["from"]:
            if ops["from"].lower() == "me":
                sender_filter = current_user.id
            else:
                resolved = await message_service._resolve_user(ops["from"], str(current_user.id))
                if resolved is None:
                    return {"items": [], "total": 0, "limit": limit, "offset": offset, "query": q}
                sender_filter = resolved.id

        # Visibility: streams the caller can see (guards need user.teams).
        from app.domain.streams.guards import filter_visible_streams

        user_row = (
            await session.execute(
                select(m.User)
                .where(m.User.id == current_user.id)
                .options(
                    noload("*"),
                    selectinload(m.User.teams).options(selectinload(m.TeamMember.team).options(noload("*"))),
                )
            )
        ).scalar_one()
        all_streams = list(
            (
                await session.execute(
                    select(m.Stream).options(
                        noload("*"),
                        selectinload(m.Stream.teams).options(noload("*")),
                    )
                )
            )
            .scalars()
            .all()
        )
        visible = await filter_visible_streams(user_row, all_streams, session=session)
        visible_ids = [s.id for s in visible]

        # `in:` — resolve stream by name/slug among visible streams
        in_stream_id: UUID | None = stream_id
        if ops["in"] and in_stream_id is None:
            needle = ops["in"].lower()
            for s in visible:
                if needle in (s.name or "").lower() or needle in (s.slug or "").lower():
                    in_stream_id = s.id
                    break
            else:
                return {"items": [], "total": 0, "limit": limit, "offset": offset, "query": q}

        # Every guard is a SQLAlchemy boolean element (`is_`/`or_`/`==`/…)
        # with differing concrete classes — collect them as the common base.
        conditions: list[ColumnElement[bool]] = [m.Message.is_deleted.is_(False)]
        # DM threads: only their two participants. Self-notes ("Note to
        # self", reporter == assignee): owner only — same hidden container.
        # Other topics: stream guards.
        dm_guard = or_(
            m.Topic.topic_type.not_in(("dm", "note")),
            and_(
                m.Topic.topic_type == "dm",
                or_(
                    m.Topic.reporter_id == str(current_user.id),
                    m.Topic.assignee_id == str(current_user.id),
                ),
            ),
            and_(
                m.Topic.topic_type == "note",
                or_(
                    # in-stream notes are stream-scoped like any topic…
                    m.Topic.assignee_id.is_(None),
                    # …the self-note is owner-only.
                    m.Topic.reporter_id == str(current_user.id),
                ),
            ),
        )
        stream_guard = m.Topic.topic_type.in_(("dm", "note"))
        if visible_ids:
            stream_guard = or_(stream_guard, m.Topic.stream_id.in_([str(i) for i in visible_ids]))
        conditions.append(and_(dm_guard, stream_guard))

        # Free text: tsquery match OR substring ILIKE (short tokens, code).
        if clean:
            tsq = func.websearch_to_tsquery("simple", clean)
            tsv = func.to_tsvector("simple", m.Message.content)
            conditions.append(or_(tsv.op("@@")(tsq), m.Message.content.ilike(f"%{clean}%")))

        if in_stream_id is not None:
            conditions.append(m.Topic.stream_id == str(in_stream_id))
        if topic_id is not None:
            conditions.append(m.Message.topic_id == str(topic_id))
        if sender_filter is not None:
            conditions.append(m.Message.sender_id == str(sender_filter))
        if before is not None:
            conditions.append(m.Message.created_at < before)
        if after is not None:
            conditions.append(m.Message.created_at > after)
        if ops["topic"]:
            conditions.append(m.Topic.subject.ilike(f"%{ops['topic']}%"))
        if ops["mention"]:
            # mention:me | mention:@name — messages whose content carries a
            # rendered user-mention ref ([@Name](user:<uuid>))
            if ops["mention"].lower() == "me":
                mention_uid: UUID | None = current_user.id
            else:
                resolved_m = await message_service._resolve_user(ops["mention"], str(current_user.id))
                mention_uid = resolved_m.id if resolved_m else None
            if mention_uid is not None:
                conditions.append(m.Message.content.ilike(f"%user:{mention_uid}%"))
            else:
                return {"items": [], "total": 0, "limit": limit, "offset": offset, "query": q}
        if "link" in has_tokens:
            conditions.append(m.Message.content.ilike("%http%"))
        if "file" in has_tokens:
            conditions.append(sa_exists().where(m.Attachment.message_id == m.Message.id))

        # Task-field operators — filter on the owning topic's task metadata.
        if ops["status"]:
            conditions.append(status_condition(m.Topic.status, ops["status"]))
        if ops["priority"]:
            conditions.append(priority_condition(m.Topic.priority, ops["priority"]))
        if ops["progress"]:
            conditions.append(progress_condition(m.Topic.progress, ops["progress"]))
        if ops["due"]:
            due_cond = due_condition(m.Topic.due_date, m.Topic.status, ops["due"])
            if due_cond is not None:
                conditions.append(due_cond)
        if ops["assignee"]:
            assignee_id = await resolve_user_id(session, ops["assignee"], current_user.id)
            if assignee_id is None:
                return {"items": [], "total": 0, "limit": limit, "offset": offset, "query": q}
            conditions.append(m.Topic.assignee_id == assignee_id)
        if ops["sprint"]:
            sprint_cond = sprint_condition(m.Topic.sprint_id, ops["sprint"])
            if sprint_cond is not None:
                conditions.append(sprint_cond)
        if ops["tag"]:
            tag_cond = tag_condition(m.Topic.id, ops["tag"])
            if tag_cond is not None:
                conditions.append(tag_cond)
        if ops["is"]:
            is_val = ops["is"].rstrip("s") if ops["is"].endswith("s") else ops["is"]
            if is_val in ("task", "doc"):
                conditions.append(m.Topic.topic_type == is_val)
            else:
                return {"items": [], "total": 0, "limit": limit, "offset": offset, "query": q}

        tsq = func.websearch_to_tsquery("simple", clean)
        tsv = func.to_tsvector("simple", m.Message.content)
        rank = func.ts_rank_cd(tsv, tsq)
        snippet = func.ts_headline(
            "simple",
            m.Message.content,
            tsq,
            "StartSel=<<, StopSel=>>, MaxWords=18, MinWords=8, MaxFragments=1",
        ).label("snippet")

        stmt = (
            select(
                m.Message,
                m.Topic,
                m.Stream.name.label("stream_name"),
                m.User.name.label("sender_name"),
                snippet,
            )
            .join(m.Topic, m.Message.topic_id == m.Topic.id)
            .join(m.Stream, m.Topic.stream_id == m.Stream.id)
            .join(m.User, m.Message.sender_id == m.User.id)
            .where(*conditions)
            .order_by(rank.desc(), m.Message.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await session.execute(stmt)).all()

        count_stmt = (
            select(func.count())
            .select_from(m.Message)
            .join(m.Topic, m.Message.topic_id == m.Topic.id)
            .join(m.Stream, m.Topic.stream_id == m.Stream.id)
            .where(*conditions)
        )
        total = (await session.execute(count_stmt)).scalar_one()

        items = [
            {
                "id": str(msg.id),
                "topic_id": str(msg.topic_id),
                "topic_subject": topic.subject,
                "topic_type": topic.topic_type,
                "stream_id": str(topic.stream_id),
                "stream_name": stream_name,
                "sender_id": str(msg.sender_id),
                "sender_name": sender_name,
                "content": msg.content,
                "is_first_message": msg.is_first_message,
                "created_at": msg.created_at.isoformat(),
                "snippet": snippet,
            }
            for msg, topic, stream_name, sender_name, snippet in rows
        ]
        return {
            "items": items,
            "total": total,
            "limit": limit,
            "offset": offset,
            "query": q,
            "operators": ops,
        }
