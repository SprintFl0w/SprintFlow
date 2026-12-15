"""Doc controllers (F5): create docs, list stream docs, doc refs."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated
from uuid import UUID

import msgspec
from litestar import Controller, get, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException
from litestar.params import Dependency, Parameter
from sqlalchemy.orm import selectinload

from app.db import models as m
from app.domain.docs.services import DocService
from app.lib.deps import create_service_dependencies

if TYPE_CHECKING:
    from advanced_alchemy.filters import FilterTypes
    from sqlalchemy.sql.elements import ColumnElement

    from app.domain.topics.schemas import TopicResponse


class DocCreate(msgspec.Struct):
    """Payload for creating a doc topic."""

    subject: str
    content: str | None = None


class DocController(Controller):
    """Docs are topics (``topic_type='doc'``) — threads/tags/presence apply."""

    tags = ["Docs"]

    dependencies = create_service_dependencies(
        DocService,
        key="doc_service",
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
            "sort_field": "last_activity_at",
            "sort_order": "desc",
        },
    )

    @post(operation_id="CreateDoc", path="/api/streams/{stream_id:uuid}/docs")
    async def create_doc(
        self,
        doc_service: DocService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: DocCreate,
    ) -> dict:
        """Create a doc topic; body becomes the first message and refs sync."""
        doc = await doc_service.create_doc(
            stream_id=stream_id,
            subject=data.subject,
            content=data.content,
            creator_id=current_user.id,
        )
        await channels.wait_published(
            {"type": "doc.created", "stream_id": str(stream_id), "topic_id": str(doc.id), "subject": doc.subject},
            f"stream:{stream_id}",
        )
        return {
            "id": str(doc.id),
            "stream_id": str(doc.stream_id),
            "subject": doc.subject,
            "topic_type": doc.topic_type,
            "first_message_id": str(doc.first_message_id) if doc.first_message_id else None,
            "created_at": doc.created_at.isoformat(),
        }

    @get(operation_id="ListStreamDocs", path="/api/streams/{stream_id:uuid}/docs")
    async def list_docs(
        self,
        doc_service: DocService,
        filters: Annotated[list[FilterTypes], Dependency(skip_validation=True)],
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        include_transcripts: bool = False,
    ) -> list[dict]:
        """Docs in a stream, most recently active first.

        ``include_transcripts=true`` (the reading room) also returns the
        stream's meeting transcripts — rows carry ``topic_type`` so callers
        can split docs from transcripts into their own shelf categories.
        """
        docs = await doc_service.list_stream_docs(stream_id, include_transcripts=include_transcripts)
        return [
            {
                "id": str(d.id),
                "stream_id": str(d.stream_id),
                "subject": d.subject,
                "topic_type": d.topic_type,
                "first_message_id": str(d.first_message_id) if d.first_message_id else None,
                "last_activity_at": d.last_activity_at.isoformat() if d.last_activity_at else None,
                "created_at": d.created_at.isoformat(),
            }
            for d in docs
        ]

    @get(operation_id="GetDocRefs", path="/api/docs/{doc_id:uuid}/refs")
    async def list_refs(
        self,
        doc_service: DocService,
        doc_id: Annotated[UUID, Parameter(title="Doc ID")],
    ) -> dict:
        """Topics attached in the doc body (live status for chips/rollup)."""
        refs = await doc_service.list_refs(doc_id)
        return {
            "doc_id": str(doc_id),
            "refs": refs,
            "by_status": _group_by_status(refs),
        }

    @post(operation_id="SyncDocRefs", path="/api/docs/{doc_id:uuid}/refs/sync")
    async def sync_refs(
        self,
        doc_service: DocService,
        channels: ChannelsPlugin,
        current_user: m.User,
        doc_id: Annotated[UUID, Parameter(title="Doc ID")],
        data: dict,
    ) -> dict:
        """Re-sync refs from a body (used after editing outside the description endpoint)."""
        result = await doc_service.sync_refs(doc_id, data.get("body"), actor_id=current_user.id, notify=False)
        if result["added"] or result["removed"]:
            await channels.wait_published(
                {"type": "doc.refs.updated", "doc_id": str(doc_id), **result},
                f"topic:{doc_id}",
            )
        return result


def _group_by_status(refs: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for ref in refs:
        grouped.setdefault(ref["status"], []).append(ref)
    return grouped
