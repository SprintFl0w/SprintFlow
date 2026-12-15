"""Read-state controllers (F0): mark-read + unread summary endpoints."""

from __future__ import annotations

import contextlib
from typing import Annotated
from uuid import UUID

from litestar import Controller, get, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException
from litestar.params import Parameter
from sqlalchemy import select

from app.db import models as m
from app.domain.topics.deps import provide_topic_read_state_service
from app.domain.topics.services import TopicReadStateService


class TopicReadStateController(Controller):
    """Chat-first unread tracking endpoints."""

    tags = ["Topics"]

    dependencies = {
        "read_state_service": provide_topic_read_state_service,
    }

    @post(operation_id="MarkTopicRead", path="/api/topics/{topic_id:uuid}/read")
    async def mark_read(
        self,
        read_state_service: TopicReadStateService,
        channels: ChannelsPlugin,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        data: dict | None = None,
    ) -> dict:
        """Mark a topic read up to a message (or to the latest message).

        Body: ``{"last_read_message_id": "<uuid>"}`` — omit to catch up to
        the newest message in the thread. Idempotent and never moves the
        read position backwards.

        Realtime: publishes ``topic.read`` on the READER's personal
        ``user:{id}`` channel so the sidebar badges of the reader's OTHER
        tabs/sessions clear the moment this write lands (unread counts
        were otherwise stuck until a full reload — reads are per-user
        state, so the personal channel is the correct fan-out; other
        participants never receive it).
        """
        last_read_message_id = None
        if data and data.get("last_read_message_id"):
            last_read_message_id = UUID(str(data["last_read_message_id"]))

        # Writing read-state is a topic interaction — a stranger must not be
        # able to stamp read rows onto someone else's DM thread (which also
        # confirms the thread exists). is_participant passes non-DMs through.
        from app.domain.dms.services import DirectMessageService
        from app.lib.utils.pk import coerce_pk

        # perf(2026-11): UUID pk — a str pk never hits the identity map, so
        # this get re-SELECTed the topic and its whole selectin cascade.
        topic = await read_state_service.repository.session.get(m.Topic, coerce_pk(str(topic_id)))
        if topic is not None and not DirectMessageService.is_participant(topic, current_user.id):
            raise HTTPException(status_code=404, detail="Topic not found")

        # Capture the publish scalars NOW — the IntegrityError retry below
        # rolls the session back, and a rollback expires loaded instances
        # (async lazy refresh → MissingGreenlet). Same rule as everywhere
        # else: capture every scalar BEFORE any committing/rolling call.
        topic_stream_id = str(topic.stream_id) if topic is not None and topic.stream_id else None
        topic_type = getattr(topic, "topic_type", None)
        topic_exists = topic is not None

        # Watermark FK failures are disambiguated inside the service
        # (``TopicReadStateService.mark_read``): an uncommitted
        # `message.created` fanout race is retried, a ghost watermark
        # pointing at a hard-deleted message catches up to the topic's
        # newest message instead of 500ing the reader.
        state = await read_state_service.mark_read(
            user_id=current_user.id,
            topic_id=topic_id,
            last_read_message_id=last_read_message_id,
        )
        # perf(2026-10): publish ONLY when the watermark actually moved.
        # Every viewer of a busy topic POSTs /read per incoming message —
        # at 30 concurrent users the no-op marks outnumbered the real ones
        # and each used to fan a redundant `topic.read` onto the reader's
        # personal channel (sidebar refetch churn on the other tabs).
        if topic_exists and getattr(state, "_advanced", False):
            event = {
                "type": "topic.read",
                "topic_id": str(topic_id),
                "stream_id": topic_stream_id,
                "topic_type": topic_type,
                "user_id": str(current_user.id),
                "last_read_message_id": (str(state.last_read_message_id) if state.last_read_message_id else None),
                "last_read_at": (state.last_read_at.isoformat() if state.last_read_at else None),
            }
            with contextlib.suppress(Exception):  # realtime must never break reads
                await channels.wait_published(event, f"user:{current_user.id}")
        return {
            "topic_id": str(topic_id),
            "user_id": str(current_user.id),
            "last_read_message_id": str(state.last_read_message_id) if state.last_read_message_id else None,
            "last_read_at": state.last_read_at.isoformat() if state.last_read_at else None,
        }

    @get(operation_id="GetUnreadSummary", path="/api/topics/unread")
    async def unread_summary(
        self,
        read_state_service: TopicReadStateService,
        current_user: m.User,
        stream_id: UUID | None = None,
    ) -> dict:
        """Unread counts + mention flags per topic for the current user.

        Query with ``stream_id`` to scope to one stream (sidebar badges);
        omit it for the global inbox summary. Topics with zero unread are
        absent from the payload.
        """
        summary = await read_state_service.unread_summary(user_id=current_user.id, stream_id=stream_id)
        return {"topics": summary}

    @get(operation_id="GetVisitedTopics", path="/api/topics/visited")
    async def visited_topics(
        self,
        read_state_service: TopicReadStateService,
        current_user: m.User,
        stream_id: UUID | None = None,
    ) -> dict:
        """The caller's last-visit timestamp per topic (User's Recent sort).

        Returns ``{"topics": {"<topic_id>": "<iso last_read_at>"}}`` — only
        topics the caller actually opened carry a row. Scoped to one stream
        with ``?stream_id=``. Own read-state rows only, so nothing about
        other users (or other people's DM threads) can leak through.
        """
        session = read_state_service.repository.session
        stmt = (
            select(m.TopicReadState.topic_id, m.TopicReadState.last_read_at)
            .join(m.Topic, m.Topic.id == m.TopicReadState.topic_id)
            .where(m.TopicReadState.user_id == str(current_user.id))
        )
        if stream_id is not None:
            # House style: an outsider probing a private stream gets 404 —
            # confirming the stream's existence is a leak.
            from app.domain.streams.guards import user_can_access_stream
            from app.lib.utils.pk import coerce_pk

            stream = await session.get(m.Stream, coerce_pk(str(stream_id)))
            if stream is None:
                raise HTTPException(status_code=404, detail="Stream not found")
            if not await user_can_access_stream(session, current_user, stream):
                raise HTTPException(status_code=404, detail="Stream not found")
            stmt = stmt.where(m.Topic.stream_id == str(stream_id))

        rows = (await session.execute(stmt)).all()
        return {
            "topics": {
                str(topic_id): last_read_at.isoformat() for topic_id, last_read_at in rows if last_read_at is not None
            }
        }
