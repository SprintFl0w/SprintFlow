"""Sprint model (F6) — a time-boxed cycle: topics + one auto-created hub doc."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._stream import Stream
    from app.db.models._topic import Topic


class Sprint(UUIDv7AuditBase):
    """A sprint within a stream.

    The hub doc (``doc_topic_id``) is auto-created at start — NEVER
    pinned automatically (2026-11-16 removed the auto-pin; pinning is a
    manual act). Its Scope section is a live query over ``topic.sprint_id``.
    """

    __tablename__ = "sprint"

    stream_id: Mapped[UUID] = mapped_column(
        ForeignKey("stream.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    # Sprint planning (2026-10): one-line objective — shown on the board's
    # sprint header and the planner strip; nullable planning aid only.
    goal: Mapped[str | None] = mapped_column(String(280), nullable=True)
    doc_topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
    )
    starts_at: Mapped[datetime] = mapped_column(nullable=False)
    ends_at: Mapped[datetime] = mapped_column(nullable=False)
    # planned | active | closed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="active")
    # Set once the end-of-sprint sweep announced the closing (1 day before
    # ends_at) — the closing announcement is one-shot per sprint.
    closing_announced_at: Mapped[datetime | None] = mapped_column(nullable=True)
    # The close's result (2026-11): {completed, carried, carried_topic_ids,
    # next_sprint_id, velocity} — persisted so the sprint report can list
    # what carried even after those topics moved to the next sprint.
    closed_summary: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    stream: Mapped[Stream] = relationship(foreign_keys=[stream_id], lazy="selectin")
    doc_topic: Mapped[Topic] = relationship(foreign_keys=[doc_topic_id], lazy="selectin")

    __table_args__ = (Index("ix_sprint_stream_status", "stream_id", "status"),)
