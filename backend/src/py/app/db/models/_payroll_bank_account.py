"""PayrollBankAccount model — the payment destination for one employee.

One live row per employee holding whatever the chosen payment method
needs: a full bank triple for ``bank``, an uploaded QR-code image URL for
``qr`` (bank fields optional there), or nothing at all for ``cash`` (the
row simply does not exist). Bank fields are NULLABLE because a QR-only
payment destination has no bank triple — completeness is a SERVICE rule
(``policy.bank_details_complete``), not a schema one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._payroll_employee import PayrollEmployee


class PayrollBankAccount(UUIDv7AuditBase):
    """Where a payslip is paid — upserted per employee (one live row)."""

    __tablename__ = "payroll_bank_account"
    __table_args__ = (
        Index("ux_payroll_bank_account_employee", "payroll_employee_id", unique=True),
        {"comment": "Payment destination per payroll employee (bank triple / QR image)"},
    )

    payroll_employee_id: Mapped[str] = mapped_column(
        ForeignKey("payroll_employee.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: Nullable: a QR-only destination has no bank triple (service rule).
    bank_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    account_number: Mapped[str | None] = mapped_column(String(60), nullable=True)
    holder_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    #: Uploaded payment QR code image (media URL) for the ``qr`` method.
    qr_image_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    #: Optional note shown on the payslip (branch, account type, …).
    note: Mapped[str | None] = mapped_column(String(200), nullable=True)

    # Relationships — never eagerly loaded (perf rule).
    employee: Mapped[PayrollEmployee] = relationship(foreign_keys=[payroll_employee_id], lazy="raise")
