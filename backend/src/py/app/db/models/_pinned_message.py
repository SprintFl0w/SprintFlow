"""PinnedMessage model — a message pinned to the top of its topic."""

from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class PinnedMessage(UUIDv7AuditBase):
    """A message pinned within a topic (visible to every participant)."""

    __tablename__ = "pinned_message"
    __table_args__ = (UniqueConstraint("topic_id", "message_id"),)

    topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("message.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    pinned_by: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
    )
