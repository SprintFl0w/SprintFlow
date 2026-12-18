"""Host-only call start (waiting room) — stream.call_start_policy column.

Revision ID: 9c1d4e7f2a5b
Revises: f1e2d3c4b5a6
Create Date: 2026-12-16 09:30:00.000000

Phase 2 of the Education Edition plan: a per-stream ``call_start_policy``
switch — ``'any'`` (default, today's behavior everywhere) or ``'hosts'``
(only the stream owner + superusers may START a call; everyone else gets a
waiting response until a host's join flips the room live). DMs are exempt
at the service layer, not here — the column is plain data. Existing rows
keep ``'any'`` via the server_default, so nothing changes until a stream
opts in.

A COLUMN (not a table) — no ``sa_orm_sentinel`` needed.
"""

import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence  # noqa: F401

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

# revision identifiers, used by Alembic.
revision = "9c1d4e7f2a5b"
down_revision = "f1e2d3c4b5a6"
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
    with op.batch_alter_table("stream") as batch_op:
        batch_op.add_column(
            sa.Column("call_start_policy", sa.String(length=10), nullable=False, server_default="any")
        )


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    with op.batch_alter_table("stream") as batch_op:
        batch_op.drop_column("call_start_policy")


def data_upgrades() -> None:
    """Data upgrade migrations go here."""


def data_downgrades() -> None:
    """Data downgrade migrations go here."""
