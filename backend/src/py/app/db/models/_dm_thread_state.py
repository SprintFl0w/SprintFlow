"""Per-user direct-message thread state (close / delete-for-me tombstones)."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class DmThreadState(UUIDv7AuditBase):
    """One row per (user, DM thread) that carries that user's view state.

    A DM is ONE shared topic between two people, but "close" is a PER-USER
    action (Slack-style: hide the thread from MY sidebar until someone
    posts again). Two independent timestamps:

    - ``closed_at`` — the user closed the conversation. AUTO-CLEARED for
      both participants the next time a message lands in the thread
      (``DirectMessageService.reopen_on_message`` — the chokepoint is
      ``publish_dm_message``), so a new message always reopens the thread.
    - ``deleted_at`` — the user deleted the conversation "for me". NEVER
      auto-cleared: the thread stays out of that user's list until they
      explicitly open it again (``POST /api/dms/{other_user_id}`` on the
      existing pair clears it — an explicit open is an explicit unhide).

    Deleting for EVERYONE is a hard delete of the topic row itself (FK
    cascades take the messages), so no tombstone survives it.
    """

    __tablename__ = "dm_thread_state"

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    closed_at: Mapped[datetime | None] = mapped_column(nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(nullable=True)

    __table_args__ = (
        UniqueConstraint("user_id", "topic_id", name="uq_dm_thread_state_user_topic"),
        Index("ix_dm_thread_state_user_topic", "user_id", "topic_id"),
    )
