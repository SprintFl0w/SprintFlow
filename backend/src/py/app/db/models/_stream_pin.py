"""Stream pin model (F3) — pin messages, topics, or docs to a stream."""

from __future__ import annotations

from uuid import UUID

import sqlalchemy as sa
from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column


class StreamPin(UUIDv7AuditBase):
    """A pinned item in a stream's pinned bar.

    Exactly one of ``message_id`` / ``topic_id`` is set (docs are topics,
    so pinning a doc uses ``topic_id``). Ordered by ``position``.
    """

    __tablename__ = "stream_pin"

    stream_id: Mapped[UUID] = mapped_column(
        ForeignKey("stream.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("message.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    topic_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    pinned_by: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    label: Mapped[str | None] = mapped_column(String(120), nullable=True)

    __table_args__ = (
        CheckConstraint(
            "(message_id IS NOT NULL AND topic_id IS NULL) OR (message_id IS NULL AND topic_id IS NOT NULL)",
            name="ck_stream_pin_exactly_one_target",
        ),
        Index("ix_stream_pin_stream_position", "stream_id", "position"),
        # Idempotency guard: proxy retries must not create duplicate pins
        Index(
            "ux_stream_pin_topic",
            "stream_id",
            "topic_id",
            unique=True,
            postgresql_where=sa.text("topic_id IS NOT NULL"),
        ),
        Index(
            "ux_stream_pin_message",
            "stream_id",
            "message_id",
            unique=True,
            postgresql_where=sa.text("message_id IS NOT NULL"),
        ),
    )
