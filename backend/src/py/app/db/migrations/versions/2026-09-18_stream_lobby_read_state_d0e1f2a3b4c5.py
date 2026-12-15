"""stream lobby read-state (F7 v2)

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
Create Date: 2026-09-18 18:00:00.000000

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
revision = "d0e1f2a3b4c5"
down_revision = "c9d0e1f2a3b4"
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
        "stream_lobby_read_state",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("user_id", sa.GUID(length=16), nullable=False),
        sa.Column("stream_id", sa.GUID(length=16), nullable=False),
        sa.Column("last_seen_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["stream_id"], ["stream.id"], name=op.f("fk_stream_lobby_read_state_stream_id_stream"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["user_account.id"], name=op.f("fk_stream_lobby_read_state_user_id_user_account"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stream_lobby_read_state")),
        sa.UniqueConstraint("user_id", "stream_id", name="uq_stream_lobby_read_state_user_stream"),
    )
    with op.batch_alter_table("stream_lobby_read_state", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_stream_lobby_read_state_stream_id"), ["stream_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_stream_lobby_read_state_user_id"), ["user_id"], unique=False)
        batch_op.create_index("ix_stream_lobby_read_state_user_stream", ["user_id", "stream_id"], unique=False)


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    with op.batch_alter_table("stream_lobby_read_state", schema=None) as batch_op:
        batch_op.drop_index("ix_stream_lobby_read_state_user_stream")
        batch_op.drop_index(batch_op.f("ix_stream_lobby_read_state_user_id"))
        batch_op.drop_index(batch_op.f("ix_stream_lobby_read_state_stream_id"))

    op.drop_table("stream_lobby_read_state")


def data_upgrades() -> None:
    """data upgrade migrations go here."""
    pass


def data_downgrades() -> None:
    """data downgrade migrations go here."""
    pass
