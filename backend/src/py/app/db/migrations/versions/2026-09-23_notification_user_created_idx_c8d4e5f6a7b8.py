"""notification (user_id, created_at) composite index

The bell dropdown (`GET /api/notifications`) orders by created_at per user
and counts per user — both degrade from table scans as history grows.

Revision ID: c8d4e5f6a7b8
Revises: b7c3d9e2a4f6
Create Date: 2026-09-23 17:30:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, ORA_JSONB, DateTimeUTC, PasswordHash, StoredObject
from alembic import op
from sqlalchemy import Text  # pyright: ignore  # noqa: F401

__all__ = ("data_downgrades", "data_upgrades", "downgrade", "schema_downgrades", "schema_upgrades", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore
sa.StoredObject = StoredObject  # pyright: ignore
sa.PasswordHash = PasswordHash  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "c8d4e5f6a7b8"
down_revision = "b7c3d9e2a4f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.create_index(
            "ix_notification_user_created",
            "notification",
            ["user_id", sa.text("created_at DESC")],
            unique=False,
        )


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.drop_index("ix_notification_user_created", table_name="notification")
