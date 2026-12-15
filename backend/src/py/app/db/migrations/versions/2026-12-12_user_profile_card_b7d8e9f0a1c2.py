"""User profile cards — custom profile fields on user_account.

Revision ID: b7d8e9f0a1c2
Revises: e9f0a1b2c3d4
Create Date: 2026-12-12 13:20:00.000000

Adds a single JSONB column ``user_account.profile_fields`` holding the
user's CUSTOM profile entries (``[{"label": ..., "value": ...}, ...]`` —
free-form key/value rows the user curates themselves). No new table, no
FKs — the nudge endpoint (direct raid ring) persists nothing.
"""

import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

if TYPE_CHECKING:
    from collections.abc import Sequence  # noqa: F401

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

# revision identifiers, used by Alembic.
revision = "b7d8e9f0a1c2"
down_revision = "e9f0a1b2c3d4"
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
    # JSONB, NOT sa.JSON(): the engine factory registers a custom asyncpg
    # codec that expects the JSONB binary wire format (version byte
    # stripped before decode) — a plain `json` column round-trips through
    # the text codec and lands in the JSONB decoder as "trailing
    # characters". The model column is JSONB too — they must agree.
    op.add_column("user_account", sa.Column("profile_fields", JSONB(), nullable=True))


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    op.drop_column("user_account", "profile_fields")


def data_upgrades() -> None:
    """Data upgrade migrations go here."""


def data_downgrades() -> None:
    """Data downgrade migrations go here."""
