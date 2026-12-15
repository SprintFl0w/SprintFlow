"""PayrollEmployee model — a SprintFlow user on the payroll.

The smallest end-to-end slice: an admin attaches a user, sets a base
salary in the employee's currency (MMK | THB | USD — no FX conversion in
MVP), and configures HOW they are paid (``payment_method``: bank
transfer | cash | scanned QR code). CASH is the default — an employee
without bank details is paid in cash, never skipped by a run.

Detach is SOFT (``active=False``): payslip history must keep pointing at
a real employee row, and a re-attach picks the record back up.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import CheckConstraint, Date, ForeignKey, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._user import User


class PayrollEmployee(UUIDv7AuditBase):
    """One user's payroll identity (salary + currency + payment details)."""

    __tablename__ = "payroll_employee"
    __table_args__ = (
        # MMK | THB | USD — the MVP has no FX, the employee's currency is
        # the truth for every stored and displayed amount.
        CheckConstraint(
            "currency IN ('MMK', 'THB', 'USD')",
            name="ck_payroll_employee_currency",
        ),
        # bank | cash | qr — cash is the default (no configuration needed).
        CheckConstraint(
            "payment_method IN ('bank', 'cash', 'qr')",
            name="ck_payroll_employee_payment_method",
        ),
        {"comment": "Payroll employees (EnterpriseFlow payroll slice)"},
    )

    user_id: Mapped[str] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="MMK", server_default="MMK")
    base_salary: Mapped[Decimal] = mapped_column(Numeric(18, 2), nullable=False, default=Decimal(0), server_default="0")
    #: How this employee is paid: bank | cash | qr. ``cash`` by default —
    #: runs include an employee with no bank details as a CASH payment.
    payment_method: Mapped[str] = mapped_column(String(10), nullable=False, default="cash", server_default="cash")
    #: Soft attach/detach — detached employees keep their payslip history
    #: but are skipped by new runs.
    active: Mapped[bool] = mapped_column(nullable=False, default=True, server_default="true")
    #: First month the employee is included from (informational).
    attached_on: Mapped[date | None] = mapped_column(Date, nullable=True)

    # Relationships — never eagerly loaded (perf rule).
    user: Mapped[User] = relationship(foreign_keys=[user_id], lazy="raise")
