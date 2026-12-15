"""Topic model for SprintFlow (topics ARE tasks)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import Column, ForeignKey, Index, String, Table, Text
from sqlalchemy.ext.associationproxy import association_proxy
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._message import Message
    from app.db.models._stream import Stream
    from app.db.models._tag import Tag
    from app.db.models._task_activity import TaskActivity
    from app.db.models._user import User

# Association table for topic-tag many-to-many relationship
topic_tags = Table(
    "topic_tag",
    UUIDv7AuditBase.metadata,
    Column("topic_id", ForeignKey("topic.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tag.id", ondelete="CASCADE"), primary_key=True),
)


class Topic(UUIDv7AuditBase):
    """Conversation thread that IS a task (Zulip-style topics with task metadata)."""

    __tablename__ = "topic"

    stream_id: Mapped[UUID] = mapped_column(
        ForeignKey("stream.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    subject: Mapped[str] = mapped_column(
        String(1024),
        nullable=False,
        index=True,
        comment="Topic name with emoji task label: ⬜🟡 S6-4_3: Implement confirmation dialog",
    )

    # Task metadata (extracted from subject and first message)
    task_id: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        index=True,
        comment="Task identifier: S6-4_3, BUG-001, etc.",
    )
    task_type: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        index=True,
        comment="Task type: FE, BE, BUG, DOCS, etc.",
    )
    status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="not_started",
        index=True,
        comment="Status: not_started, in_progress, completed, blocked, cancelled, review, deployed",
    )
    priority: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="normal",
        index=True,
        comment="Priority: urgent, high, normal, low, trivial",
    )
    progress: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="empty",
        comment="Progress: empty, started, progressing, mostly_done, complete",
    )

    # Full-text search vector (for PostgreSQL tsvector)
    search_vector: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Full-text search vector for topic search",
    )

    # Foreign keys with proper ForeignKey constraints
    assignee_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reporter_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    due_date: Mapped[datetime | None] = mapped_column(nullable=True)
    # F1: denormalized chat activity timestamp — maintained on message create
    # and topic updates; default sort for room-list views.
    last_activity_at: Mapped[datetime | None] = mapped_column(nullable=True, index=True)
    # F5: 'task' (default) or 'doc' — docs are topics: threads, tags, presence,
    # pins and WS events all work for free. 'transcript' marks a live meeting
    # transcript doc; 'lobby' / 'dm' / 'poll' are the other special types.
    topic_type: Mapped[str] = mapped_column(String(20), nullable=False, default="task", server_default="task")
    # Voice transcription opt-in (2026-09): transcription is OFF by default —
    # the caller turns it on from the call dock (CC button). When True the
    # join token embeds the sf-transcriber agent dispatch and the ingestion
    # endpoint files batches into the meeting's transcript doc.
    transcription_enabled: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        server_default="false",
    )
    # Voice transcription LANGUAGE (2026-10): Whisper code for this meeting
    # place. Empty = the general-purpose whisper-large-v3 with English
    # (audio.cpp's crisperwhisper family has no auto-detect). 'my' flips the
    # STT to the BuzzASR/burmese fine-tune (deploy/audiocpp/). Set from the
    # dock's language dialog; read by the join response, the worker's state
    # check and the recording pipeline.
    transcription_language: Mapped[str] = mapped_column(
        String(12),
        nullable=False,
        default="",
        server_default="",
    )
    # F6: sprint membership — the hub doc queries topics by this column
    sprint_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("sprint.id", ondelete="SET NULL", name="fk_topic_sprint_id_sprint"),
        nullable=True,
        index=True,
    )
    parent_topic_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("topic.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="Parent topic ID for subtasks",
    )
    first_message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("message.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        comment="First message ID (task description)",
    )

    # Relationships - using lazy="selectin" to avoid eager loading issues
    stream: Mapped[Stream] = relationship(
        foreign_keys=[stream_id],
        lazy="selectin",
    )
    assignee: Mapped[User | None] = relationship(
        foreign_keys=[assignee_id],
        lazy="selectin",
    )
    reporter: Mapped[User] = relationship(
        foreign_keys=[reporter_id],
        lazy="selectin",
    )
    parent_topic: Mapped[Topic | None] = relationship(
        back_populates="subtasks",
        remote_side="Topic.id",
        foreign_keys=[parent_topic_id],
        lazy="selectin",
    )
    subtasks: Mapped[list[Topic]] = relationship(
        back_populates="parent_topic",
        # perf(2026-09): never accessed; recursive eager tree per topic load.
        lazy="raise",
        passive_deletes=True,
    )
    messages: Mapped[list[Message]] = relationship(
        back_populates="topic",
        cascade="all, delete-orphan",
        # perf(2026-09): every topic entity load (message POST, guards,
        # chat boot) dragged the topic's ENTIRE message history via this
        # selectin. Access sites use explicit queries instead — raise if
        # that changes. DB FK ondelete=CASCADE handles deletes.
        lazy="raise",
        passive_deletes=True,
        foreign_keys="Message.topic_id",
    )
    activities: Mapped[list[TaskActivity]] = relationship(
        back_populates="topic",
        cascade="all, delete-orphan",
        # perf(2026-09): same history-drag as messages — never accessed.
        lazy="raise",
        passive_deletes=True,
    )
    # Tag membership. ⚠ Named `tag_objs` (2026-10): the wire field on
    # TopicResponse is `tags` (list[str] of NAMES) — a relationship named
    # `tags` would hand msgspec's from_attributes conversion a list[Tag]
    # and 500 every topic response. `tag_names` below is the read side.
    tag_objs: Mapped[list[Tag]] = relationship(
        secondary=topic_tags,
        back_populates="topics",
        lazy="selectin",
    )

    #: Tag NAMES for the loaded relationship (wire shape of the `tags`
    #: field on TopicResponse). Assign Tag ROWS through `tag_objs`.
    tag_names: Mapped[list[str]] = association_proxy("tag_objs", "name")

    __table_args__ = (
        Index("ix_topic_stream_subject", "stream_id", "subject"),
        Index("ix_topic_status_priority", "status", "priority"),
        Index("ix_topic_due_date", "due_date"),
    )
