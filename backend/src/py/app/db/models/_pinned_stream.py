"""PinnedStream model — a user's pinned (bookmarked) stream in the sidebar.

Per-user wayfinding: pinned streams float to the top of the sidebar STREAMS
list no matter which sort is active. Visibility stays per-user; pinning is
purely cosmetic ordering and never grants access.
"""

from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class PinnedStream(UUIDv7AuditBase):
    """One user's pinned stream. Ordered by pin time (oldest pin first)."""

    __tablename__ = "pinned_stream"
    __table_args__ = (UniqueConstraint("user_id", "stream_id", name="uq_pinned_stream_user_stream"),)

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
