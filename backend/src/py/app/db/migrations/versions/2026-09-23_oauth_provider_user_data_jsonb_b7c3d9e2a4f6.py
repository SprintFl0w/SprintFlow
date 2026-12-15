"""oauth account provider_user_data JSON to JSONB

The engine's asyncpg connect-hook installs a msgspec-bytes codec with the
jsonb version-byte prefix (`\\x01`) for both `jsonb` AND `json` — but plain
`json` has no version byte, so inserts into `user_account_oauth.provider_user_data`
failed with `invalid input syntax for type json`. Every other JSON column in
the app is JSONB; align this one.

Revision ID: b7c3d9e2a4f6
Revises: 40f1df6f1bd1
Create Date: 2026-09-23 03:50:00.000000

"""
import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from advanced_alchemy.types import GUID, ORA_JSONB, DateTimeUTC, StoredObject, PasswordHash
from sqlalchemy import Text  # pyright: ignore  # noqa: F401

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore
sa.StoredObject = StoredObject  # pyright: ignore
sa.PasswordHash = PasswordHash  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "b7c3d9e2a4f6"
down_revision = "40f1df6f1bd1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        with op.get_context().autocommit_block():
            op.execute(
                "ALTER TABLE user_account_oauth "
                "ALTER COLUMN provider_user_data TYPE JSONB "
                "USING provider_user_data::jsonb"
            )


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        with op.get_context().autocommit_block():
            op.execute(
                "ALTER TABLE user_account_oauth "
                "ALTER COLUMN provider_user_data TYPE JSON "
                "USING provider_user_data::json"
            )
