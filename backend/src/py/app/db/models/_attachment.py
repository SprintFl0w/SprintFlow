"""Attachment model (F4) — files on messages, topics, docs, streams, teams.

Chat-first symmetry: a task's description and a doc's body are messages, so
attachments attach to ``message_id`` for tasks/docs/chat. Stream
descriptions need ``stream_id``, team descriptions ``team_id``. Topics may
also carry files DIRECTLY (``topic_id`` — the task's own file list in the
detail panel), independent of any message in its thread.
"""

from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import Boolean, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column


class Attachment(UUIDv7AuditBase):
    """An uploaded file attached to a message, topic, stream, or team description."""

    __tablename__ = "attachment"

    message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("message.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    stream_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("stream.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Task-level file list (detail panel) — independent of the thread.
    topic_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    # Team-description files — readable by the team's members.
    team_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("team.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    uploader_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False, default="application/octet-stream")
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    thumb_key: Mapped[str | None] = mapped_column(String(512), nullable=True)
    # image | pdf | video | audio | text | other
    preview_kind: Mapped[str] = mapped_column(String(20), nullable=False, default="other")
    # Animated-media metadata (2026-10): is_animated=True for multi-frame
    # GIF/WebP and every video; duration_ms is the image's total loop length
    # (summed frame delays). NULL on legacy rows — the frontend falls back to
    # a mime heuristic (GIF ⇒ animated) for those.
    is_animated: Mapped[bool | None] = mapped_column(Boolean(), nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # What the attachment belongs to: "message" (claimed by a message body),
    # "topic" (the task's own file list), "stream" (stream-description file),
    # "team" (team-description file) or "library" (stream reading-room
    # file). Stream-bound rows with kind="library" are excluded from the
    # stream-description attachment list.
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default="message")

    # note: a detached state (all owner ids NULL) is legal only between upload
    # and claim (or when re-attaching); service layer enforces ownership.
    __table_args__ = (Index("ix_attachment_message_stream", "message_id", "stream_id"),)
