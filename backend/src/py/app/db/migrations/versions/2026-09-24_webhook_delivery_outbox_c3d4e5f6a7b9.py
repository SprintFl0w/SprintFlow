"""webhook_delivery — outbox + audit table for webhook deliveries

External webhook receipt now persists a ``received`` delivery row and
enqueues an SAQ job; the job posts messages with retries. Replaces the
synchronous all-or-nothing delivery (vendor timeouts used to abort the
whole request transaction).

Revision ID: c3d4e5f6a7b9
Revises: b2c3d4e5f6a8
Create Date: 2026-09-24 07:00:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, ORA_JSONB, DateTimeUTC, PasswordHash, StoredObject
from alembic import op
from sqlalchemy import Text  # pyright: ignore  # noqa: F401
from sqlalchemy.dialects.postgresql import JSONB  # pyright: ignore  # noqa: F401

__all__ = ("data_downgrades", "data_upgrades", "downgrade", "schema_downgrades", "schema_upgrades", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore
sa.StoredObject = StoredObject  # pyright: ignore
sa.PasswordHash = PasswordHash  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "c3d4e5f6a7b9"
down_revision = "b2c3d4e5f6a8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.create_table(
            "webhook_delivery",
            sa.Column("id", sa.GUID(), nullable=False),
            sa.Column("bot_id", sa.GUID(), nullable=False),
            sa.Column("service", sa.String(length=40), nullable=False),
            sa.Column("event_type", sa.String(length=80), nullable=True),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="received"),
            sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error", sa.Text(), nullable=True),
            sa.Column("summary", sa.String(length=200), nullable=True),
            sa.Column("payload", JSONB(), nullable=True),
            sa.Column("delivered_at", sa.DateTimeUTC(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["bot_id"], ["bot.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
        )
        op.create_index(op.f("ix_webhook_delivery_bot_id"), "webhook_delivery", ["bot_id"])
        op.create_index(op.f("ix_webhook_delivery_service"), "webhook_delivery", ["service"])
        op.create_index(op.f("ix_webhook_delivery_status"), "webhook_delivery", ["status"])


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.drop_index(op.f("ix_webhook_delivery_status"), table_name="webhook_delivery")
        op.drop_index(op.f("ix_webhook_delivery_service"), table_name="webhook_delivery")
        op.drop_index(op.f("ix_webhook_delivery_bot_id"), table_name="webhook_delivery")
        op.drop_table("webhook_delivery")
