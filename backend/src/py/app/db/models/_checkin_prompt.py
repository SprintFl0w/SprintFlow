"""CheckinPrompt model (EnterpriseFlow) — one live "check in?" suggestion.

When a user starts working on a task (a progress/status change onto a
working bucket) but has no open time entry, Sprinty prompts them to check
in AT that task. The prompt is persisted so:

- the forget-fallback works across workers and restarts: the periodic
  sweep resolves every pending prompt — auto-checking the user in after
  the grace window (``auto_checkin`` policy), or marking the prompt stale
  when the org disabled the fallback;
- "Not now" is respected: a dismissed prompt never auto-checks-in;
- the bell notification and the live toast share one record.

A user has at most ONE pending prompt (partial unique index) — a burst of
progress changes simply re-points the live prompt at the latest task.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.types import DateTimeUTC
from sqlalchemy import ForeignKey, Index, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._time_entry import TimeEntry
    from app.db.models._topic import Topic
    from app.db.models._user import User


class CheckinPrompt(UUIDv7AuditBase):
    """One Sprinty "you're working on X — check in?" suggestion."""

    __tablename__ = "checkin_prompt"
    __table_args__ = (
        # At most ONE pending prompt per user — a new work signal re-points
        # the existing one instead of stacking toasts.
        Index(
            "ux_checkin_prompt_pending",
            "user_id",
            unique=True,
            postgresql_where=text("state = 'pending'"),
        ),
        Index("ix_checkin_prompt_user_created", "user_id", "created_at"),
        Index("ix_checkin_prompt_state", "state"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    topic_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("topic.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    #: pending | accepted | dismissed | auto | stale
    state: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    #: What started the work: ``progress`` | ``status`` (prompt copy).
    trigger: Mapped[str] = mapped_column(String(20), nullable=False, default="progress")
    #: When the prompt was (re)issued — the auto-check-in grace counts from
    #: here.
    prompted_at: Mapped[datetime] = mapped_column(DateTimeUTC(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTimeUTC(timezone=True), nullable=True)
    #: The entry the resolution opened (auto check-in) or that answered it.
    resolved_entry_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("time_entry.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Relationships — never eagerly loaded (perf rule).
    user: Mapped[User] = relationship(foreign_keys=[user_id], lazy="raise")
    topic: Mapped[Topic] = relationship(foreign_keys=[topic_id], lazy="raise")
    resolved_entry: Mapped[TimeEntry | None] = relationship(foreign_keys=[resolved_entry_id], lazy="raise")
