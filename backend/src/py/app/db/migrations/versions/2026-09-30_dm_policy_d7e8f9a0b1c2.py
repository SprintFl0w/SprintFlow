"""DM policy: team.allow_dms + system_setting table

Direct messaging gained an org/team policy layer:

- ``team.allow_dms`` — team-admin switch. When False, DMs are OFF for that
  team's members (they cannot open or post in one-to-one threads) and nobody
  else can open a thread with them.
- ``system_setting`` — key/value (JSONB) store for superuser-managed org
  switches. Seeded with ``dm_policy = {"allow_dms": true}`` so existing
  installs keep today's behaviour until a superuser changes it.

Revision ID: d7e8f9a0b1c2
Revises: c6d7e8f9a0b1
Create Date: 2026-09-30 12:00:00.000000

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
revision = "d7e8f9a0b1c2"
down_revision = "c6d7e8f9a0b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.add_column(
            "team",
            sa.Column("allow_dms", sa.Boolean(), nullable=False, server_default="true"),
        )
        op.create_table(
            "system_setting",
            sa.Column("key", sa.String(length=100), nullable=False),
            sa.Column("value", JSONB(), nullable=False),
            sa.Column("description", sa.String(length=255), nullable=True),
            sa.Column("updated_by_id", sa.GUID(), nullable=True),
            sa.Column("id", sa.GUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
            # Advanced Alchemy's SentinelMixin: every table in this schema
            # carries it (insert_sentinel for ORM bulk inserts), so a new
            # table without it breaks every SELECT on the model.
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.ForeignKeyConstraint(
                ["updated_by_id"],
                ["user_account.id"],
                name="fk_system_setting_updated_by",
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_system_setting"),
            sa.UniqueConstraint("key", name="uq_system_setting_key"),
            comment="Superuser-managed org-wide settings",
        )
        op.create_index("ix_system_setting_key", "system_setting", ["key"])
        # Seed the DM policy so an upgrade is a no-op behaviourally.
        op.execute(
            """
            INSERT INTO system_setting (id, created_at, updated_at, key, value, description)
            VALUES (gen_random_uuid(), NOW(), NOW(), 'dm_policy',
                    '{"allow_dms": true}'::jsonb,
                    'Org-wide direct messaging policy (superuser managed).')
            """
        )


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.drop_index("ix_system_setting_key", table_name="system_setting")
        op.drop_table("system_setting")
        op.drop_column("team", "allow_dms")
