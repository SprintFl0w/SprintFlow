"""MonthlyPayroll model — one payroll run for one month.

A run snapshots who was included: every ACTIVE payroll employee WITH a
bank account on file gets (or keeps) a payslip for the period. The run is
idempotent per period (unique ``period``): re-running a month fills in
missing payslips and never touches paid ones.
"""

from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import Date, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._user import User


class MonthlyPayroll(UUIDv7AuditBase):
    """One monthly payroll run (``period`` = first day of the month)."""

    __tablename__ = "monthly_payroll"
    __table_args__ = (
        Index("ux_monthly_payroll_period", "period", unique=True),
        {"comment": "Monthly payroll runs"},
    )

    #: First day of the covered month (UTC) — "2026-10-01" = October 2026.
    period: Mapped[date] = mapped_column(Date, nullable=False)
    #: open | completed (open while payslips are still unpaid).
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="open", server_default="open")
    #: Free-form run note (context for the review).
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Relationships — never eagerly loaded (perf rule).
    created_by: Mapped[User | None] = relationship(foreign_keys=[created_by_id], lazy="raise")
