"""Payslip model — one employee's monthly pay document.

Earnings and deductions are label/amount line items (JSONB): the base
salary is seeded at run time and the admin can adjust both lists until
the slip is marked paid — ``net_amount`` is recomputed on every write by
the service, never trusted from the wire.

Amounts live in the EMPLOYEE's currency (MMK | THB | USD) — the MVP has
no FX conversion; a run may contain mixed currencies.
"""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.types import DateTimeUTC
from sqlalchemy import CheckConstraint, Date, ForeignKey, Index, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._monthly_payroll import MonthlyPayroll
    from app.db.models._payroll_employee import PayrollEmployee
    from app.db.models._user import User


class Payslip(UUIDv7AuditBase):
    """One employee's pay for one month (unique per employee + period)."""

    __tablename__ = "payslip"
    __table_args__ = (
        CheckConstraint(
            "currency IN ('MMK', 'THB', 'USD')",
            name="ck_payslip_currency",
        ),
        # bank | cash | qr — snapshotted from the employee at run time.
        CheckConstraint(
            "payment_method IN ('bank', 'cash', 'qr')",
            name="ck_payslip_payment_method",
        ),
        Index("ux_payslip_employee_period", "payroll_employee_id", "period", unique=True),
        Index("ix_payslip_user_period", "user_id", "period"),
        Index("ix_payslip_status", "status"),
        {"comment": "Monthly payslips"},
    )

    monthly_payroll_id: Mapped[str] = mapped_column(
        ForeignKey("monthly_payroll.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    payroll_employee_id: Mapped[str] = mapped_column(
        ForeignKey("payroll_employee.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: Denormalized for the employee's "My payslips" queries — SET NULL so
    #: a user deletion keeps the (employee-anchored) history readable.
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    period: Mapped[date] = mapped_column(Date, nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    #: How this slip is paid — snapshot of the employee's EFFECTIVE method
    #: at run creation (cash when nothing else is configured).
    payment_method: Mapped[str] = mapped_column(String(10), nullable=False, default="cash", server_default="cash")

    #: The base salary at run time (mirrored for quick display; the
    #: authoritative earnings list lives in ``earnings``).
    base_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal(0))
    #: [{label, amount}] — base salary first; admin-editable while unpaid.
    earnings: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: [{label, amount}] — admin-editable while unpaid.
    deductions: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    #: sum(earnings) - sum(deductions) — maintained by the service.
    net_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal(0))

    #: pending | paid
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", server_default="pending")
    paid_at: Mapped[datetime | None] = mapped_column(DateTimeUTC(timezone=True), nullable=True)
    paid_by_id: Mapped[str | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: Bank transfer reference / slip number the admin attaches when paying.
    payment_ref: Mapped[str | None] = mapped_column(String(120), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Relationships — never eagerly loaded (perf rule).
    payroll: Mapped[MonthlyPayroll] = relationship(foreign_keys=[monthly_payroll_id], lazy="raise")
    employee: Mapped[PayrollEmployee] = relationship(foreign_keys=[payroll_employee_id], lazy="raise")
    paid_by: Mapped[User | None] = relationship(foreign_keys=[paid_by_id], lazy="raise")
