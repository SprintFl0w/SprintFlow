"""StreamLibraryItem model — the stream's reading-room shelf.

One row per item a stream keeps for review/browsing:

- ``kind="file"``  → an uploaded ``Attachment`` (PDF, image, text, …)
- ``kind="link"``  → an external URL (repo, design, spec, …)

Documents (``topic_type="doc"`` topics) and the caller's saved messages are
NOT rows here — the reading room assembles them live from their own tables
(docs stay owned by the topics domain; saves stay per-user). This table is
the shared shelf for everything explicitly added to a stream.

``review_status`` is the light-weight review loop: ``pending`` →
``approved`` / ``changes_requested``, settable by any member with stream
access.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models._attachment import Attachment


class StreamLibraryItem(UUIDv7AuditBase):
    """A file or link shelved in a stream's reading room."""

    __tablename__ = "stream_library_item"

    stream_id: Mapped[UUID] = mapped_column(
        ForeignKey("stream.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    uploader_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
    )
    # file | link
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="file")
    attachment_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("attachment.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    url: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # pending | approved | changes_requested
    review_status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    reviewed_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    # to-one, batch-loaded (one selectin per item list — never a per-row N+1)
    attachment: Mapped[Attachment | None] = relationship(lazy="selectin")

    __table_args__ = (
        CheckConstraint(
            "(kind = 'file' AND attachment_id IS NOT NULL AND url IS NULL)"
            " OR (kind = 'link' AND url IS NOT NULL AND attachment_id IS NULL)",
            name="ck_stream_library_item_kind_target",
        ),
        CheckConstraint(
            "review_status IN ('pending', 'approved', 'changes_requested')",
            name="ck_stream_library_item_review_status",
        ),
        Index("ix_stream_library_item_stream_position", "stream_id", "position"),
    )
