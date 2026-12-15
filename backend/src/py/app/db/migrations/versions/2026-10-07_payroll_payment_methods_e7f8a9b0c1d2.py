"""Payroll payment methods: cash / bank / uploaded QR pay

- ``payroll_employee.payment_method`` — how the employee is paid
  (``bank`` | ``cash`` | ``qr``). CASH is the default: an employee with
  no bank details is paid in cash and is NO LONGER SKIPPED by a run.
- ``payslip.payment_method`` — the EFFECTIVE method snapshotted at run
  creation so the payslip PDF always shows how this month is paid.
- ``payroll_bank_account`` — becomes a generic PAYMENT DESTINATION:
  bank fields are now nullable (a QR-only destination has no bank
  triple) and ``qr_image_url`` holds the uploaded payment QR image.

Data fix: employees who already carry a complete bank triple keep being
paid by bank transfer (their slips snapshot ``bank``); everyone else
degrades to the cash default.

Revision ID: e7f8a9b0c1d2
Revises: b1c2d3e4f5a6
Create Date: 2026-10-07 09:00:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, ORA_JSONB, DateTimeUTC, PasswordHash, StoredObject
from alembic import op

__all__ = ("downgrade", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore
sa.StoredObject = StoredObject  # pyright: ignore
sa.PasswordHash = PasswordHash  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "e7f8a9b0c1d2"
down_revision = "b1c2d3e4f5a6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)

        # 1 ── how each employee is paid (cash default, backfilled to bank
        #      below for everyone who already has a full bank triple).
        op.add_column(
            "payroll_employee",
            sa.Column("payment_method", sa.String(length=10), nullable=False, server_default="cash"),
        )
        op.create_check_constraint(
            "ck_payroll_employee_payment_method",
            "payroll_employee",
            "payment_method IN ('bank', 'cash', 'qr')",
        )

        # 2 ── the slip-level snapshot (what the PDF prints for that month).
        op.add_column(
            "payslip",
            sa.Column("payment_method", sa.String(length=10), nullable=False, server_default="cash"),
        )
        op.create_check_constraint(
            "ck_payslip_payment_method",
            "payslip",
            "payment_method IN ('bank', 'cash', 'qr')",
        )

        # 3 ── payment destination: bank triple becomes optional (QR-only
        #      destinations exist) and gains the uploaded QR image.
        op.add_column(
            "payroll_bank_account",
            sa.Column("qr_image_url", sa.String(length=500), nullable=True),
        )
        op.alter_column("payroll_bank_account", "bank_name", existing_type=sa.String(length=120), nullable=True)
        op.alter_column("payroll_bank_account", "account_number", existing_type=sa.String(length=60), nullable=True)
        op.alter_column("payroll_bank_account", "holder_name", existing_type=sa.String(length=120), nullable=True)

        # 4 ── data backfill: existing bank-configured employees stay on
        #      bank transfer; their existing payslips snapshot it too.
        op.execute(
            """
            UPDATE payroll_employee e
            SET payment_method = 'bank'
            FROM payroll_bank_account b
            WHERE b.payroll_employee_id = e.id
              AND b.bank_name IS NOT NULL
              AND b.account_number IS NOT NULL
              AND b.holder_name IS NOT NULL
            """
        )
        op.execute(
            """
            UPDATE payslip p
            SET payment_method = e.payment_method
            FROM payroll_employee e
            WHERE e.id = p.payroll_employee_id
            """
        )


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.drop_constraint("ck_payslip_payment_method", "payslip", type_="check")
        op.drop_column("payslip", "payment_method")
        op.drop_constraint("ck_payroll_employee_payment_method", "payroll_employee", type_="check")
        op.drop_column("payroll_employee", "payment_method")
        op.drop_column("payroll_bank_account", "qr_image_url")
        # a downgrade needs a bank triple on every row again — drop rows
        # that cannot satisfy the old NOT NULL contract first
        op.execute(
            """
            DELETE FROM payroll_bank_account
            WHERE bank_name IS NULL OR account_number IS NULL OR holder_name IS NULL
            """
        )
        op.alter_column("payroll_bank_account", "bank_name", existing_type=sa.String(length=120), nullable=False)
        op.alter_column("payroll_bank_account", "account_number", existing_type=sa.String(length=60), nullable=False)
        op.alter_column("payroll_bank_account", "holder_name", existing_type=sa.String(length=120), nullable=False)
