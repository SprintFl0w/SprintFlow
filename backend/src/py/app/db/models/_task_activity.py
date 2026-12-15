"""TaskActivity model for SprintFlow audit logging."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._topic import Topic
    from app.db.models._user import User


class TaskActivity(UUIDv7AuditBase):
    """Activity log for task changes."""

    __tablename__ = "task_activity"

    topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    activity_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    field_changed: Mapped[str | None] = mapped_column(String(50), nullable=True)
    old_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    new_value: Mapped[str | None] = mapped_column(Text, nullable=True)
    message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("message.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Relationships
    topic: Mapped[Topic] = relationship(
        back_populates="activities",
        lazy="selectin",
    )
    user: Mapped[User] = relationship(
        back_populates="activity_logs",
        foreign_keys=[user_id],
        lazy="selectin",
        overlaps="activity_logs",
    )
