"""Notification model for SprintFlow."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import Boolean, ForeignKey, Index, String, Text
from sqlalchemy import text as sa_text
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._topic import Topic
    from app.db.models._user import User


class Notification(UUIDv7AuditBase):
    """A per-user notification for events that need attention."""

    __tablename__ = "notification"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    resource_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    resource_id: Mapped[UUID | None] = mapped_column(nullable=True)
    topic_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    stream_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("stream.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    is_read: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, index=True)

    # Relationships
    user: Mapped[User] = relationship(
        foreign_keys=[user_id],
        # perf(2026-09): never accessed — and each loaded User used to drag
        # its full message history (231 queries for a 30-notification page).
        # from_model reads `actor` only; raise if this changes.
        lazy="raise",
        passive_deletes=True,
    )
    actor: Mapped[User | None] = relationship(
        foreign_keys=[actor_id],
        lazy="selectin",
    )
    topic: Mapped[Topic | None] = relationship(
        # perf(2026-09): loading the topic dragged its entire message +
        # activity history on every notification list call. Only the
        # topic_id column is serialized — raise if the row is ever needed.
        lazy="raise",
        passive_deletes=True,
    )

    __table_args__ = (
        # Bell dropdown: per-user newest-first list + unread counts.
        # (Backward index scans make DESC ordering on created_at fine.)
        Index("ix_notification_user_created", "user_id", "created_at"),
        # perf(2026-10): unread-count / unread-only list filter — a partial
        # index keeps `WHERE user_id = ? AND is_read = false` a bounded seek
        # as the per-user history grows (bell refreshes run on every ping).
        Index(
            "ix_notification_user_unread",
            "user_id",
            postgresql_where=sa_text("is_read = false"),
            sqlite_where=sa_text("is_read = 0"),
        ),
    )
