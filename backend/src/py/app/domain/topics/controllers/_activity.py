"""Topic activity endpoints — per-topic participants and activity log (part of TopicController)."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from litestar import get
from litestar.exceptions import HTTPException
from litestar.params import Parameter
from sqlalchemy import func, select
from sqlalchemy.orm import noload

from app.db import models as m
from app.domain.topics.controllers._shared import topic_stream_visible
from app.domain.topics.services import TopicService
from app.lib import participants_rollup


class TopicActivityEndpoints:
    """Activity endpoints, mixed into :class:`TopicController`."""

    @get(operation_id="StreamTopicParticipants", path="/api/streams/{stream_id:uuid}/participants")
    async def stream_participants(
        self,
        topic_service: TopicService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """Per-topic message activity: participants and counts.

        Returns ``{"topics": {topic_id: {"participants": [...],
        "message_count": n}}}`` where participants are distinct message
        senders with their most recent activity time. One grouped query —
        no N+1.

        perf(2026-12-03): the aggregate covers EVERY message in the stream
        and the client coalescer can't collapse requests across users —
        on a 30-user team this re-ran per browser per activity burst
        (400-700 ms each, 3.8 s cold) and starved every other endpoint of
        pool slots. The payload is user-independent, so it serves through
        the per-worker single-flight + 5s-TTL cache
        (``app/lib/participants_rollup.py``) — concurrent misses share one
        compute, warm hits skip the DB entirely.
        """
        stream_key = str(stream_id)
        return await participants_rollup.get_or_compute(
            stream_key,
            lambda: _compute_participants(topic_service, stream_key),
        )


async def _compute_participants(topic_service: TopicService, stream_id: str) -> dict:
    """The raw rollup — safe to run via the single-flight cache."""
    session = topic_service.repository.session

    topics = await session.execute(
        select(m.Topic.id)
        .where(m.Topic.stream_id == stream_id)
        # DM threads all live in the hidden host stream — counting their
        # senders there would expose every user who ever DM'd, plus how
        # much traffic their private threads carry.
        .where(m.Topic.topic_type != "dm")
    )
    topic_ids = [str(row[0]) for row in topics.all()]
    if not topic_ids:
        return {"topics": {}}

    rows = await session.execute(
        select(
            m.Message.topic_id,
            m.Message.sender_id,
            func.max(m.Message.created_at),
            func.count(m.Message.id),
        )
        .where(m.Message.topic_id.in_(topic_ids))
        .where(m.Message.is_deleted.is_(False))
        .group_by(m.Message.topic_id, m.Message.sender_id)
    )
    activity = list(rows.all())

    sender_ids = {str(row[1]) for row in activity}
    users_by_id: dict[str, m.User] = {}
    if sender_ids:
        # perf(2026-09): noload — only name/email/avatar columns are
        # read below; without it every user entity dragged its whole
        # message history (61 queries for 15 users).
        user_rows = await session.execute(select(m.User).where(m.User.id.in_(sender_ids)).options(noload("*")))
        for user in user_rows.scalars().all():
            users_by_id[str(user.id)] = user

    result: dict[str, dict] = {}
    counts: dict[str, int] = {}
    for topic_id, sender_id, last_at, count in activity:
        tid = str(topic_id)
        counts[tid] = counts.get(tid, 0) + int(count)
        entry = result.setdefault(tid, {"participants": []})
        user = users_by_id.get(str(sender_id))
        entry["participants"].append(
            {
                "id": str(sender_id),
                "name": (user.name if user else None) or "Unknown",
                "email": user.email if user else None,
                "avatar_url": user.avatar_url if user else None,
                "last_active_at": last_at.isoformat() if last_at else None,
                "message_count": int(count),
            }
        )

    out: dict[str, dict] = {"topics": {}}
    for tid in topic_ids:
        out["topics"][tid] = {
            "participants": result.get(tid, {}).get("participants", []),
            "message_count": counts.get(tid, 0),
        }
    return out

    @get(operation_id="GetTopicActivity", path="/api/topics/{topic_id:uuid}/activity")
    async def get_topic_activity(
        self,
        topic_service: TopicService,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> list[dict]:
        """Get activity log for a topic."""
        # The activity log is a topic read: DM threads belong to their two
        # participants, everything else to its stream's audience. Without
        # this, any user could dump a DM's full edit history by id.
        topic = await topic_service.get(topic_id)
        if not await topic_stream_visible(topic_service, topic, current_user):
            raise HTTPException(status_code=404, detail="Topic not found")

        result = await topic_service.repository.session.execute(
            select(m.TaskActivity)
            .where(m.TaskActivity.topic_id == str(topic_id))
            .order_by(m.TaskActivity.created_at.desc())
        )
        activities = result.scalars().all()
        return [
            {
                "id": str(a.id),
                "topic_id": str(a.topic_id),
                "user_id": str(a.user_id) if a.user_id else None,
                "activity_type": a.activity_type,
                "field_changed": a.field_changed,
                "old_value": a.old_value,
                "new_value": a.new_value,
                "message_id": str(a.message_id) if a.message_id else None,
                "created_at": a.created_at.isoformat(),
            }
            for a in activities
        ]
