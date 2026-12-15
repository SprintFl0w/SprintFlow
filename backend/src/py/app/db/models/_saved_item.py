"""SavedItem model — a user's bookmarked message (Slack-style saved items)."""

from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class SavedItem(UUIDv7AuditBase):
    """One user's saved message. Visibility is per-user; no sharing."""

    __tablename__ = "saved_item"
    __table_args__ = (UniqueConstraint("user_id", "message_id"),)

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("message.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Stream context stamped at save time (derived from the message's topic).
    # Nullable only for rows saved before this column existed; the migration
    # backfills those from message → topic → stream. NULL rows still resolve
    # via the join, so nothing is lost.
    stream_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("stream.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
