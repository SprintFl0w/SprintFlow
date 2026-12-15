"""Payroll slice: payroll_employee + bank account + monthly_payroll + payslip

Smallest end-to-end payroll (EnterpriseFlow):

- ``payroll_employee`` — links a SprintFlow user to the payroll: base
  salary in the employee's currency (MMK | THB | USD — no FX in MVP).
  Detach is SOFT (``active=false``): payslip history stays anchored.
- ``payroll_bank_account`` — one live bank-transfer identity per employee
  (bank name, account number, holder name). REQUIRED before a monthly
  run includes the employee.
- ``monthly_payroll`` — one run per month (unique ``period``, stored as
  the month's first day). Idempotent: re-running a month fills in
  missing payslips and never touches paid ones.
- ``payslip`` — one employee's month: earnings/deductions line items
  (JSONB, admin-editable while unpaid), service-maintained net, pending →
  paid with transfer reference.
- Seeds ``system_setting['feature_flags']`` (empty = every Enterprise
  feature on) so the superuser toggle has a visible row to edit.

Revision ID: b1c2d3e4f5a6
Revises: f8a9b0c1d2e3
Create Date: 2026-10-06 09:00:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, ORA_JSONB, DateTimeUTC, PasswordHash, StoredObject
from alembic import op
from sqlalchemy import Text  # pyright: ignore  # noqa: F401
from sqlalchemy.dialects.postgresql import JSONB  # pyright: ignore  # noqa: F401

__all__ = ("downgrade", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore
sa.StoredObject = StoredObject  # pyright: ignore
sa.PasswordHash = PasswordHash  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "b1c2d3e4f5a6"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.create_table(
            "payroll_employee",
            sa.Column("user_id", sa.GUID(), nullable=False),
            sa.Column("currency", sa.String(length=3), nullable=False, server_default="MMK"),
            sa.Column("base_salary", sa.Numeric(18, 2), nullable=False, server_default="0"),
            sa.Column("active", sa.Boolean(), nullable=False, server_default="true"),
            sa.Column("attached_on", sa.Date(), nullable=True),
            sa.Column("id", sa.GUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
            # Advanced Alchemy's SentinelMixin: every table in this schema
            # carries it (insert_sentinel for ORM bulk inserts), so a new
            # table without it breaks every SELECT on the model.
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.ForeignKeyConstraint(
                ["user_id"],
                ["user_account.id"],
                name="fk_payroll_employee_user",
                ondelete="CASCADE",
            ),
            sa.CheckConstraint(
                "currency IN ('MMK', 'THB', 'USD')",
                name="ck_payroll_employee_currency",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_payroll_employee"),
            sa.UniqueConstraint("user_id", name="ux_payroll_employee_user"),
        )

        op.create_table(
            "payroll_bank_account",
            sa.Column("payroll_employee_id", sa.GUID(), nullable=False),
            sa.Column("bank_name", sa.String(length=120), nullable=False),
            sa.Column("account_number", sa.String(length=60), nullable=False),
            sa.Column("holder_name", sa.String(length=120), nullable=False),
            sa.Column("note", sa.String(length=200), nullable=True),
            sa.Column("id", sa.GUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.ForeignKeyConstraint(
                ["payroll_employee_id"],
                ["payroll_employee.id"],
                name="fk_payroll_bank_account_employee",
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_payroll_bank_account"),
        )
        op.create_index(
            "ux_payroll_bank_account_employee",
            "payroll_bank_account",
            ["payroll_employee_id"],
            unique=True,
        )

        op.create_table(
            "monthly_payroll",
            sa.Column("period", sa.Date(), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="open"),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("created_by_id", sa.GUID(), nullable=True),
            sa.Column("id", sa.GUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.ForeignKeyConstraint(
                ["created_by_id"],
                ["user_account.id"],
                name="fk_monthly_payroll_created_by",
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_monthly_payroll"),
        )
        op.create_index(
            "ux_monthly_payroll_period",
            "monthly_payroll",
            ["period"],
            unique=True,
        )

        op.create_table(
            "payslip",
            sa.Column("monthly_payroll_id", sa.GUID(), nullable=False),
            sa.Column("payroll_employee_id", sa.GUID(), nullable=False),
            sa.Column("user_id", sa.GUID(), nullable=True),
            sa.Column("period", sa.Date(), nullable=False),
            sa.Column("currency", sa.String(length=3), nullable=False),
            sa.Column("base_amount", sa.Numeric(18, 2), nullable=False, server_default="0"),
            sa.Column("earnings", JSONB(), nullable=False),
            sa.Column("deductions", JSONB(), nullable=False),
            sa.Column("net_amount", sa.Numeric(18, 2), nullable=False, server_default="0"),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("paid_at", sa.DateTimeUTC(timezone=True), nullable=True),
            sa.Column("paid_by_id", sa.GUID(), nullable=True),
            sa.Column("payment_ref", sa.String(length=120), nullable=True),
            sa.Column("note", sa.Text(), nullable=True),
            sa.Column("id", sa.GUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.ForeignKeyConstraint(
                ["monthly_payroll_id"],
                ["monthly_payroll.id"],
                name="fk_payslip_monthly_payroll",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["payroll_employee_id"],
                ["payroll_employee.id"],
                name="fk_payslip_employee",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["user_id"],
                ["user_account.id"],
                name="fk_payslip_user",
                ondelete="SET NULL",
            ),
            sa.ForeignKeyConstraint(
                ["paid_by_id"],
                ["user_account.id"],
                name="fk_payslip_paid_by",
                ondelete="SET NULL",
            ),
            sa.CheckConstraint("currency IN ('MMK', 'THB', 'USD')", name="ck_payslip_currency"),
            sa.PrimaryKeyConstraint("id", name="pk_payslip"),
        )
        op.create_index(
            "ux_payslip_employee_period",
            "payslip",
            ["payroll_employee_id", "period"],
            unique=True,
        )
        op.create_index("ix_payslip_user_period", "payslip", ["user_id", "period"])
        op.create_index("ix_payslip_status", "payslip", ["status"])

        # Seed the (empty) feature-flags org override so the superuser
        # toggle has a row to flip — empty payload = every feature on.
        op.execute(
            """
            INSERT INTO system_setting (id, created_at, updated_at, key, value, description)
            SELECT gen_random_uuid(), NOW(), NOW(), 'feature_flags', '{}'::jsonb,
                   'Enterprise feature flags (superuser managed).'
            WHERE NOT EXISTS (SELECT 1 FROM system_setting WHERE key = 'feature_flags')
            """
        )


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.drop_index("ix_payslip_status", table_name="payslip")
        op.drop_index("ix_payslip_user_period", table_name="payslip")
        op.drop_index("ux_payslip_employee_period", table_name="payslip")
        op.drop_table("payslip")
        op.drop_index("ux_monthly_payroll_period", table_name="monthly_payroll")
        op.drop_table("monthly_payroll")
        op.drop_index("ux_payroll_bank_account_employee", table_name="payroll_bank_account")
        op.drop_table("payroll_bank_account")
        op.drop_table("payroll_employee")
