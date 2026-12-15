"""Stream lobby read-state model for SprintFlow (F7 v2 — lobby unread tracking)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class StreamLobbyReadState(UUIDv7AuditBase):
    """Per-user high-water mark for the Stream Lobby feed (F7 v2).

    Powers the "new since your last visit" divider and cross-device unread
    counts for the bird's-eye feed. ``last_seen_at`` is compared against the
    merged feed items' ``created_at`` (messages and TaskActivity rows alike).
    """

    __tablename__ = "stream_lobby_read_state"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stream_id: Mapped[UUID] = mapped_column(
        ForeignKey("stream.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    last_seen_at: Mapped[datetime] = mapped_column(nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "stream_id", name="uq_stream_lobby_read_state_user_stream"),
        Index("ix_stream_lobby_read_state_user_stream", "user_id", "stream_id"),
    )
