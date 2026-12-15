"""DocTopicRef model (F5) — topics attached inside doc bodies via [[ref]] tokens."""

from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class DocTopicRef(UUIDv7AuditBase):
    """A live link from a doc topic to a referenced task topic.

    Synced by parsing ``[[<task-id>]]`` / ``[[topic:<uuid>]]`` tokens in the
    doc body (its first message) whenever the body changes. Powers the
    status-colored chips, the doc rollup rail, and backlink events.
    """

    __tablename__ = "doc_topic_ref"

    doc_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    referenced_topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    __table_args__ = (
        UniqueConstraint("doc_id", "referenced_topic_id", name="uq_doc_topic_ref_pair"),
        Index("ix_doc_topic_ref_doc_ref", "doc_id", "referenced_topic_id"),
    )
