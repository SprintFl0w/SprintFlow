"""dm_thread_state — per-user DM close / delete-for-me tombstones

Revision ID: a1b2c3d4e5f6
Revises: f9a8b7c6d5e4
Create Date: 2026-11-15 10:00:00.000000

"""
import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from advanced_alchemy.types import GUID, DateTimeUTC
from sqlalchemy import Text  # pyright: ignore  # noqa: F401

if TYPE_CHECKING:
    from collections.abc import Sequence  # pyright: ignore

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "a1b2c3d4e5f6"
down_revision = "f9a8b7c6d5e4"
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
    op.create_table(
        "dm_thread_state",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("user_id", sa.GUID(length=16), nullable=False),
        sa.Column("topic_id", sa.GUID(length=16), nullable=False),
        sa.Column("closed_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTimeUTC(timezone=True), nullable=True),
        # Advanced Alchemy sentinel — the mapper always SELECTs it.
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["topic_id"], ["topic.id"], name=op.f("fk_dm_thread_state_topic_id_topic"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["user_account.id"], name=op.f("fk_dm_thread_state_user_id_user_account"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dm_thread_state")),
        sa.UniqueConstraint("user_id", "topic_id", name="uq_dm_thread_state_user_topic"),
    )
    with op.batch_alter_table("dm_thread_state", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_dm_thread_state_topic_id"), ["topic_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_dm_thread_state_user_id"), ["user_id"], unique=False)
        batch_op.create_index("ix_dm_thread_state_user_topic", ["user_id", "topic_id"], unique=False)


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    with op.batch_alter_table("dm_thread_state", schema=None) as batch_op:
        batch_op.drop_index("ix_dm_thread_state_user_topic")
        batch_op.drop_index(batch_op.f("ix_dm_thread_state_user_id"))
        batch_op.drop_index(batch_op.f("ix_dm_thread_state_topic_id"))

    op.drop_table("dm_thread_state")


def data_upgrades() -> None:
    """data upgrade migrations go here."""
    pass


def data_downgrades() -> None:
    """data downgrade migrations go here."""
    pass
