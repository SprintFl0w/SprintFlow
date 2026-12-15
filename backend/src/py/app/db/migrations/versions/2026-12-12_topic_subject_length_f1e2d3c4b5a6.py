"""Topic subject length 255 → 1024 (lobby ask 2026-12-12).

Revision ID: f1e2d3c4b5a6
Revises: b7d8e9f0a1c2
Create Date: 2026-12-12 20:10:00.000000

Raises ``topic.subject`` from varchar(255) to varchar(1024). Long subjects
arrive from webhook-spun tasks (PR/issue titles) and lobby flows — the old
255 cap truncated them at creation. A plain ALTER TYPE (no table rewrite,
no index rebuild needed — the btree index follows the column type).
"""

import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence  # noqa: F401

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

# revision identifiers, used by Alembic.
revision = "f1e2d3c4b5a6"
down_revision = "b7d8e9f0a1c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        with op.get_context().autocommit_block():
            schema_upgrades()
            data_upgrades()


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        with op.get_context().autocommit_block():
            data_downgrades()
            schema_downgrades()


def schema_upgrades() -> None:
    """schema upgrade migrations go here."""
    with op.batch_alter_table("topic") as batch_op:
        batch_op.alter_column(
            "subject",
            existing_type=sa.String(length=255),
            type_=sa.String(length=1024),
            existing_nullable=False,
        )


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    with op.batch_alter_table("topic") as batch_op:
        batch_op.alter_column(
            "subject",
            existing_type=sa.String(length=1024),
            type_=sa.String(length=255),
            existing_nullable=False,
        )


def data_upgrades() -> None:
    """Data upgrade migrations go here."""


def data_downgrades() -> None:
    """Data downgrade migrations go here."""
