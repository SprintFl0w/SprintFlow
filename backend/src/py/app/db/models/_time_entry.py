"""TimeEntry model (EnterpriseFlow) — one timesheet work period.

A time entry is one continuous work period: it OPENS at check-in and CLOSES
at check-out. Checkout can be:

- ``manual``   — the user pressed check-out (close_reason ``user``);
- ``auto``     — the server closed it because the entry ran over
  ``max_hours`` AND the user had been inactive for ``idle_minutes``
  (close_reason ``auto_idle``). The recorded end is the DETECTION moment
  (the sweep runs every 5 minutes) — no capping.

COUNTING MODEL (2026-10-29): the timesheet counts pure spans — the whole
check-in → check-out period, nothing else:

- ``elapsed_seconds`` — check-out − check-in (or now − check-in while
  open); THE duration everywhere.
- ``active_seconds`` — mirrors the span (kept so raw column readers and
  older clients never see a stale value).
- ``idle_seconds`` — always 0; the active/idle split is retired.

``last_activity_at`` + ``pulses`` are PRESENCE telemetry (client
heartbeats, ``POST /api/timesheet/heartbeat``): they drive the auto-close
trigger and live "away" badges and never change any duration.

The entry may carry the TASK it was opened for (``topic_id``): set by a
"check in at task" action (the Sprinty check-in prompt), or stamped
onto an already-open entry the first time the user works that task.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.types import DateTimeUTC
from sqlalchemy import ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._topic import Topic
    from app.db.models._user import User


class TimeEntry(UUIDv7AuditBase):
    """One timesheet work period for one user."""

    __tablename__ = "time_entry"
    __table_args__ = (
        # A user has at most ONE open entry — enforced in the DB, not just
        # the service, so a double-submit or a race between tabs cannot
        # produce two concurrent work periods.
        Index(
            "ux_time_entry_open",
            "user_id",
            unique=True,
            postgresql_where=text("check_out_at IS NULL"),
        ),
        Index("ix_time_entry_user_check_in", "user_id", "check_in_at"),
        Index("ix_time_entry_last_activity", "last_activity_at"),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    check_in_at: Mapped[datetime] = mapped_column(
        DateTimeUTC(timezone=True),
        nullable=False,
    )
    check_out_at: Mapped[datetime | None] = mapped_column(
        DateTimeUTC(timezone=True),
        nullable=True,
    )
    #: ``manual`` (user pressed the button) | ``auto`` (server closed it).
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    #: ``user`` | ``auto_idle`` — why the entry closed.
    close_reason: Mapped[str | None] = mapped_column(String(30), nullable=True)
    #: Activity stamp refreshed by heartbeats — the idle test reads this
    #: column (falls back to ``check_in_at`` when never heartbeated).
    last_activity_at: Mapped[datetime | None] = mapped_column(
        DateTimeUTC(timezone=True),
        nullable=True,
    )
    #: Accumulated ACTIVE seconds (idle gaps beyond the threshold excluded).
    active_seconds: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Heartbeat count for the entry — raw activity events ("pedometer").
    pulses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: Free-form note (self or admin annotation shown in reviews).
    note: Mapped[str | None] = mapped_column(String(280), nullable=True)
    #: The task this work period is for (check-in-at-task / auto check-in),
    #: or the first task the user worked while the entry was open.
    topic_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("topic.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    # Relationships — never eagerly loaded (perf rule: no model-level
    # selectin cascades); access sites use explicit queries.
    user: Mapped[User] = relationship(foreign_keys=[user_id], lazy="raise")
    topic: Mapped[Topic] = relationship(foreign_keys=[topic_id], lazy="raise")
