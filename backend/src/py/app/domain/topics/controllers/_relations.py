"""Topic relation endpoints — blocks / blocked_by / relates_to / duplicates (part of TopicController)."""

from __future__ import annotations

import contextlib
from typing import Annotated
from uuid import UUID

from litestar import delete, get, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException
from litestar.params import Parameter
from sqlalchemy import delete as sa_delete
from sqlalchemy import select

from app.db import models as m
from app.domain.dms.services import DirectMessageService
from app.domain.topics.controllers._shared import topic_stream_visible
from app.domain.topics.services import TopicService


def _relation_payload(rel: m.TopicRelation, target: m.Topic) -> dict:
    """Serialize a relation row with its target topic's board columns."""
    return {
        "id": str(rel.id),
        "relation": rel.relation,
        "source_topic_id": str(rel.source_topic_id),
        "target": {
            "id": str(target.id),
            "subject": target.subject,
            "status": target.status,
            "priority": target.priority,
        },
    }


class TopicRelationEndpoints:
    """Relation endpoints, mixed into :class:`TopicController`."""

    @get(operation_id="ListTopicRelations", path="/api/topics/{topic_id:uuid}/relations")
    async def list_relations(
        self,
        topic_service: TopicService,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> dict:
        """Directed links from/to this topic, with target/source subjects."""
        topic = await topic_service.get(topic_id)
        if not DirectMessageService.is_participant(topic, current_user.id):
            raise HTTPException(status_code=404, detail="Topic not found")

        session = topic_service.repository.session

        def _entry(rel: m.TopicRelation, other: m.Topic) -> dict:
            return {
                "id": str(rel.id),
                "relation": rel.relation,
                "topic": {
                    "id": str(other.id),
                    "subject": other.subject,
                    "status": other.status,
                    "priority": other.priority,
                    # progress + stream_id power the sidebar-style composite
                    # badge and the SPA navigation on the relation rows
                    # (2026-10 user ask: linked tasks are navigable).
                    "progress": other.progress,
                    "stream_id": str(other.stream_id),
                },
            }

        # Two clean joins — an or_-join here matches BOTH endpoint topics per
        # relation and doubles every row with the source as its own target.
        out_rows = (
            await session.execute(
                select(m.TopicRelation, m.Topic)
                .join(m.Topic, m.Topic.id == m.TopicRelation.target_topic_id)
                .where(m.TopicRelation.source_topic_id == str(topic_id))
            )
        ).all()
        in_rows = (
            await session.execute(
                select(m.TopicRelation, m.Topic)
                .join(m.Topic, m.Topic.id == m.TopicRelation.source_topic_id)
                .where(m.TopicRelation.target_topic_id == str(topic_id))
            )
        ).all()
        return {
            "outgoing": [_entry(rel, other) for rel, other in out_rows],
            "incoming": [_entry(rel, other) for rel, other in in_rows],
        }

    @post(operation_id="CreateTopicRelation", path="/api/topics/{topic_id:uuid}/relations")
    async def create_relation(
        self,
        topic_service: TopicService,
        channels: ChannelsPlugin,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        data: dict,
    ) -> dict:
        """Link this topic to another (blocks / blocked_by / relates_to / duplicates)."""
        relation = str(data.get("relation") or "").strip()
        target_id = str(data.get("target_id") or "").strip()
        from app.db.models._topic_relation import RELATION_TYPES

        if relation not in RELATION_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"relation must be one of: {', '.join(RELATION_TYPES)}",
            )
        if target_id == str(topic_id):
            raise HTTPException(status_code=400, detail="A topic cannot relate to itself")

        source = await topic_service.get(topic_id)
        if not await topic_stream_visible(topic_service, source, current_user):
            raise HTTPException(status_code=404, detail="Topic not found")
        target = await topic_service.get(UUID(target_id))
        if target is None or getattr(target, "topic_type", "task") == "dm":
            raise HTTPException(status_code=404, detail="Target topic not found")
        if not await topic_stream_visible(topic_service, target, current_user):
            raise HTTPException(status_code=404, detail="Target topic not found")

        session = topic_service.repository.session
        existing = (
            await session.execute(
                select(m.TopicRelation).where(
                    m.TopicRelation.source_topic_id == str(topic_id),
                    m.TopicRelation.target_topic_id == target_id,
                    m.TopicRelation.relation == relation,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return _relation_payload(existing, target)

        rel = m.TopicRelation(
            source_topic_id=str(topic_id),
            target_topic_id=target_id,
            relation=relation,
            created_by=str(current_user.id),
        )
        session.add(rel)
        await session.commit()

        event = {
            "type": "topic.relation_added",
            "topic_id": str(topic_id),
            "target_id": target_id,
            "relation": relation,
        }
        for tid, sid in ((str(topic_id), str(source.stream_id)), (target_id, str(target.stream_id))):
            # events must never break requests
            with contextlib.suppress(Exception):
                await channels.wait_published(event, f"topic:{tid}")
                if sid:
                    await channels.wait_published(event, f"stream:{sid}")
        return _relation_payload(rel, target)

    @delete(
        operation_id="DeleteTopicRelation",
        path="/api/topics/{topic_id:uuid}/relations/{relation_id:uuid}",
        status_code=200,
    )
    async def delete_relation(
        self,
        topic_service: TopicService,
        channels: ChannelsPlugin,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        relation_id: Annotated[UUID, Parameter(title="Relation ID")],
    ) -> dict:
        """Remove a relation (source topic's participants or superuser)."""
        rel = (
            await topic_service.repository.session.execute(
                select(m.TopicRelation).where(m.TopicRelation.id == str(relation_id))
            )
        ).scalar_one_or_none()
        if rel is None or str(rel.source_topic_id) != str(topic_id):
            raise HTTPException(status_code=404, detail="Relation not found")
        source = await topic_service.get(topic_id)
        if not current_user.is_superuser and not await topic_stream_visible(topic_service, source, current_user):
            raise HTTPException(status_code=404, detail="Relation not found")

        target_stream_id = None
        target = await topic_service.get(rel.target_topic_id)
        if target is not None:
            target_stream_id = str(target.stream_id)
        await topic_service.repository.session.execute(
            sa_delete(m.TopicRelation).where(m.TopicRelation.id == str(relation_id))
        )
        await topic_service.repository.session.commit()

        event = {
            "type": "topic.relation_removed",
            "topic_id": str(topic_id),
            "target_id": str(rel.target_topic_id),
            "relation": rel.relation,
        }
        for tid, sid in ((str(topic_id), str(source.stream_id)), (str(rel.target_topic_id), target_stream_id)):
            # events must never break requests
            with contextlib.suppress(Exception):
                await channels.wait_published(event, f"topic:{tid}")
                if sid:
                    await channels.wait_published(event, f"stream:{sid}")
        return {"removed": True, "id": str(relation_id)}
