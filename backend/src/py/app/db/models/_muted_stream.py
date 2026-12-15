"""MutedStream model — a user's personal mute (sidebar hide) on a stream.

Per-user, NEVER global: a muted stream disappears from that user's sidebar
(expanded tree, rail chips, flyout) but stays reachable through the sidebar
search/filter and its direct URL, and can be un-muted straight from the
search result. Muting grants no access and revokes none — it is purely a
personal visibility preference (the stream stays fully functional for
everyone else, and its topics keep arriving on the omni socket; the
notification sound layer consults the muted set to stay quiet too).
"""

from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class MutedStream(UUIDv7AuditBase):
    """One user's muted stream. Unique per (user, stream)."""

    __tablename__ = "muted_stream"
    __table_args__ = (UniqueConstraint("user_id", "stream_id", name="uq_muted_stream_user_stream"),)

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
