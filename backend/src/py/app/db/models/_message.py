"""Message model for SprintFlow."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._message_reaction import MessageReaction
    from app.db.models._topic import Topic
    from app.db.models._user import User


class Message(UUIDv7AuditBase):
    """A chat message in a topic."""

    __tablename__ = "message"

    topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sender_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    content: Mapped[str] = mapped_column(
        String(length=None),  # TEXT
        nullable=False,
    )
    rendered_content: Mapped[str | None] = mapped_column(
        String(length=None),  # TEXT
        nullable=True,
        comment="HTML version with markdown rendering",
    )
    sender_type: Mapped[str] = mapped_column(
        String(length=20),
        nullable=False,
        default="user",
        index=True,
        comment="Author kind: 'user' (human), 'bot' (Sprinty & friends), 'system'",
    )

    # Message metadata (using proper Boolean type)
    is_edited: Mapped[bool] = mapped_column(nullable=False, default=False)
    edited_at: Mapped[datetime | None] = mapped_column(nullable=True)
    is_deleted: Mapped[bool] = mapped_column(nullable=False, default=False)

    # For first messages (task descriptions)
    is_first_message: Mapped[bool] = mapped_column(nullable=False, default=False, index=True)

    # Full-text search vector (for PostgreSQL tsvector)
    search_vector: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Full-text search vector for message search",
    )

    # Structured side-channel metadata (JSONB). The 'meeting call started'
    # announcement stores its reply-anchor facts here
    # ({"kind": "call_started", "room", "mode", "actor_id"}); plain chat
    # messages keep it NULL. JSONB (not plain JSON): anchors are resolved
    # with the ->> operators (meta['kind'] == 'call_started').
    meta: Mapped[dict | None] = mapped_column(JSONB, default=None, nullable=True)

    # Relationships - using lazy="selectin" to avoid eager loading issues
    topic: Mapped[Topic] = relationship(
        back_populates="messages",
        lazy="selectin",
        foreign_keys=[topic_id],
    )
    sender: Mapped[User] = relationship(
        back_populates="messages",
        foreign_keys=[sender_id],
        lazy="selectin",
    )
    reactions: Mapped[list[MessageReaction]] = relationship(
        back_populates="message",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        Index("ix_message_topic_created", "topic_id", "created_at"),
        Index("ix_message_sender_created", "sender_id", "created_at"),
        # Read-state rollups seek "messages past my watermark" per topic —
        # the (topic_id, id) composite turns that into a tight range scan
        # (UUIDv7 ids are time-ordered). Created for real databases by the
        # matching migration.
        Index("ix_message_topic_id_id", "topic_id", "id"),
        # Participants rollup (2026-12): the per-stream
        # GROUP BY topic_id, sender_id (+ count(id), max(created_at),
        # WHERE is_deleted IS FALSE) runs index-only from this covering
        # partial index — key order matches the grouping (no sort),
        # INCLUDE supplies the aggregates so the heap is never touched.
        # Created for real databases by migration c9d0e1f2a3b5.
        Index(
            "ix_message_topic_sender_covering",
            "topic_id",
            "sender_id",
            postgresql_include=["id", "created_at"],
            postgresql_where=text("is_deleted IS FALSE"),
        ),
        # Call-start reply anchors are resolved per join — this partial
        # expression index keeps "newest call_started message for room" a
        # seek instead of a scan of the (millions-row) message table.
        Index(
            "ix_message_call_started_room",
            text("(meta->>'room')"),
            text("id DESC"),
            postgresql_where=text("meta->>'kind' = 'call_started'"),
        ),
    )
