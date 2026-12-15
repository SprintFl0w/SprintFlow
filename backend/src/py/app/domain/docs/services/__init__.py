"""Doc service (F5) — docs are topics; bodies carry attachable [[topic refs]]."""

from __future__ import annotations

import contextlib
import re
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import select

from app.db import models as m

REF_TOKEN = re.compile(r"\[\[([^\]\[]+)\]\]")


def extract_ref_tokens(body: str | None) -> list[str]:
    """Distinct ``[[...]]`` tokens in a doc body, in order of appearance."""
    if not body:
        return []
    seen: list[str] = []
    for token in REF_TOKEN.findall(body):
        token = token.strip()
        if token and token not in seen:
            seen.append(token)
    return seen


class DocService(service.SQLAlchemyAsyncRepositoryService[m.Topic]):
    """Doc-specific topic operations (topic_type='doc')."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.Topic]):
        """Doc SQLAlchemy Repository (topic rows with topic_type='doc')."""

        model_type = m.Topic

    repository_type = Repo

    async def create_doc(
        self,
        *,
        stream_id: UUID,
        subject: str,
        content: str | None,
        creator_id: UUID,
    ) -> m.Topic:
        """Create a doc topic with its body as the first message."""
        doc = await self.create(
            {
                "stream_id": str(stream_id),
                "subject": subject,
                "topic_type": "doc",
                "status": "not_started",
                "priority": "normal",
                "progress": "empty",
                "reporter_id": str(creator_id),
                "last_activity_at": datetime.now(UTC),
            }
        )
        if content:
            message = m.Message(
                topic_id=str(doc.id),
                sender_id=str(creator_id),
                content=content,
                is_first_message=True,
            )
            self.repository.session.add(message)
            await self.repository.session.flush()
            doc.first_message_id = message.id
            await self.repository.session.commit()
            await self.sync_refs(doc.id, content, actor_id=creator_id)
        return doc

    async def sync_refs(
        self,
        doc_id: UUID,
        body: str | None,
        *,
        actor_id: UUID,
        notify: bool = True,
    ) -> dict[str, Any]:
        """Reconcile ``[[ref]]`` tokens in the body with stored refs.

        Tokens resolve to topics by explicit ``topic:<uuid>`` or by
        ``task_id``. Newly added refs post a backlink message in the
        referenced task's thread so the connection is visible in chat.
        """
        doc = await self.get(doc_id)
        if doc is None or doc.topic_type != "doc":
            return {"added": [], "removed": [], "invalid": []}

        tokens = extract_ref_tokens(body)
        wanted: dict[str, UUID] = {}
        invalid: list[str] = []
        for token in tokens:
            if token.startswith("topic:"):
                try:
                    wanted[token] = UUID(token.split(":", 1)[1])
                except ValueError:
                    invalid.append(token)
                continue
            row = (
                await self.repository.session.execute(
                    select(m.Topic).where(
                        m.Topic.task_id == token,
                        m.Topic.stream_id == doc.stream_id,
                    )
                )
            ).scalar_one_or_none()
            if row is None:
                invalid.append(token)
            else:
                wanted[token] = row.id

        # a doc never references itself
        wanted = {token: tid for token, tid in wanted.items() if tid != doc.id}

        existing = (
            (await self.repository.session.execute(select(m.DocTopicRef).where(m.DocTopicRef.doc_id == doc_id)))
            .scalars()
            .all()
        )
        existing_by_topic = {str(r.referenced_topic_id): r for r in existing}

        added: list[UUID] = []
        removed: list[UUID] = []
        for topic_id in wanted.values():
            if str(topic_id) not in existing_by_topic:
                self.repository.session.add(m.DocTopicRef(doc_id=doc_id, referenced_topic_id=topic_id))
                added.append(topic_id)
        for str_topic_id, ref in existing_by_topic.items():
            if str_topic_id not in {str(t) for t in wanted.values()}:
                await self.repository.session.delete(ref)
                removed.append(UUID(str_topic_id))
        await self.repository.session.commit()

        if notify and added:
            await self._post_backlinks(doc, added, actor_id)
        return {"added": [str(t) for t in added], "removed": [str(t) for t in removed], "invalid": invalid}

    async def _post_backlinks(self, doc: m.Topic, referenced_topic_ids: list[UUID], actor_id: UUID) -> None:
        """One chat message per newly referenced task thread."""
        from app.domain.messages.schemas import MessageCreate
        from app.domain.messages.services import MessageService

        message_service = MessageService(session=self.repository.session)
        for topic_id in referenced_topic_ids:
            if topic_id == doc.id:
                continue
            # backlinks must never break saves
            with contextlib.suppress(Exception):
                await message_service.create(
                    MessageCreate(
                        topic_id=str(topic_id),
                        content=f"📄 referenced in doc **{doc.subject}**",
                        is_first_message=False,
                        attachment_ids=[],
                    ),
                    actor_id,
                )

    async def list_refs(self, doc_id: UUID) -> list[dict[str, Any]]:
        """Referenced topics with live status for chips + rollup rail."""
        rows = (
            await self.repository.session.execute(
                select(m.DocTopicRef, m.Topic)
                .join(m.Topic, m.Topic.id == m.DocTopicRef.referenced_topic_id)
                .where(m.DocTopicRef.doc_id == str(doc_id))
                .order_by(m.DocTopicRef.created_at)
            )
        ).all()
        return [
            {
                "doc_id": str(ref.doc_id),
                "topic_id": str(topic.id),
                "task_id": topic.task_id,
                "subject": topic.subject,
                "status": topic.status,
                "priority": topic.priority,
                "progress": topic.progress,
                "assignee_id": str(topic.assignee_id) if topic.assignee_id else None,
                "topic_type": topic.topic_type,
            }
            for ref, topic in rows
        ]

    async def list_stream_docs(
        self, stream_id: UUID, *, include_transcripts: bool = False
    ) -> list[m.Topic]:
        """All docs in a stream, newest activity first.

        ``include_transcripts=True`` (2026-11 — the reading room) folds the
        stream's meeting transcripts (``topic_type='transcript'``) into the
        same list so one fetch covers both readable topic kinds; the caller
        splits them by ``topic_type``. Task surfaces keep calling without
        the flag — transcripts remain invisible to boards/rollups.
        """
        topic_types = ("doc", "transcript") if include_transcripts else ("doc",)
        docs = (
            (
                await self.repository.session.execute(
                    select(m.Topic)
                    .where(m.Topic.stream_id == str(stream_id), m.Topic.topic_type.in_(topic_types))
                    .order_by(m.Topic.last_activity_at.desc())
                )
            )
            .scalars()
            .all()
        )
        return list(docs)
