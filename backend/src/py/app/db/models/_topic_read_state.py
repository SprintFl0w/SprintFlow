"""Topic read-state model for SprintFlow (F0 — chat-first unread tracking)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class TopicReadState(UUIDv7AuditBase):
    """Per-user read position for a topic conversation.

    Powers unread badges, mention pills and the "needs attention" inbox
    queries. IDs are UUIDv7 (time-ordered), so ``message.id > last_read_message_id``
    is a cheap unread predicate — no timestamp math required.
    """

    __tablename__ = "topic_read_state"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    last_read_message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("message.id", ondelete="SET NULL"),
        nullable=True,
    )
    last_read_at: Mapped[datetime | None] = mapped_column(nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "topic_id", name="uq_topic_read_state_user_topic"),
        Index("ix_topic_read_state_user_topic", "user_id", "topic_id"),
    )
