"""Scheduled message — a chat message queued for future delivery.

One row per message waiting to be posted into a topic (chat topic, DM
thread or a stream's lobby) at ``scheduled_at``. The hourly-style SAQ
sweep (``app/domain/scheduling/jobs.py``, every minute) delivers due rows
through the SAME publish path as a live send (message.created broadcast,
DM side-channel, mention notifications), so a scheduled send is
indistinguishable from one typed at that moment.

``author_id`` is the identity the message posts AS (a real user when a
member scheduled it, Sprinty when the agent did); ``created_by_id`` is
who asked for the schedule (the same user, or the Sprinty requester).

Recurrence (``daily`` / ``weekly`` / ``weekdays`` / ``monthly``) re-arms
the row after each successful delivery by rolling ``scheduled_at``
forward — one row per schedule, not one per occurrence.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

#: Lifecycle of one scheduled message.
STATUS_PENDING = "pending"
STATUS_SENT = "sent"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

#: Supported recurrences (``None`` = one-shot).
RECURRENCES = ("daily", "weekly", "weekdays", "monthly")

#: Schedules may not target further than one year out.
MAX_HORIZON_DAYS = 365


class ScheduledMessage(UUIDv7AuditBase):
    """A message queued for future delivery into one topic."""

    __tablename__ = "scheduled_message"
    __table_args__ = (
        Index("ix_scheduled_message_due", "status", "scheduled_at"),
        {"comment": "Messages queued for future delivery (SAQ sweep)"},
    )

    topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    """Identity the message posts AS."""
    created_by_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    """Who asked for the schedule (may differ when Sprinty schedules)."""
    sender_type: Mapped[str] = mapped_column(String(20), nullable=False, default="user")
    content: Mapped[str] = mapped_column(Text, nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(nullable=False)
    recurrence: Mapped[str | None] = mapped_column(String(20), nullable=True, default=None)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=STATUS_PENDING, index=True)
    sent_message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("message.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    sent_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
    error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    run_count: Mapped[int] = mapped_column(nullable=False, default=0)
