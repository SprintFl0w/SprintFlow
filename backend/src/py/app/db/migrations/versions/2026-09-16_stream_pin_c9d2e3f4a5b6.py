"""stream_pin table (F3)

Revision ID: c9d2e3f4a5b6
Revises: b7e4a91c2d30
Create Date: 2026-09-16 12:30:00.000000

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

revision = "c9d2e3f4a5b6"
down_revision = "b7e4a91c2d30"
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
        "stream_pin",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("stream_id", sa.GUID(length=16), nullable=False),
        sa.Column("message_id", sa.GUID(length=16), nullable=True),
        sa.Column("topic_id", sa.GUID(length=16), nullable=True),
        sa.Column("pinned_by", sa.GUID(length=16), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=120), nullable=True),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.CheckConstraint(
            "(message_id IS NOT NULL AND topic_id IS NULL) OR (message_id IS NULL AND topic_id IS NOT NULL)",
            name=op.f("ck_stream_pin_exactly_one_target"),
        ),
        sa.ForeignKeyConstraint(["message_id"], ["message.id"], name=op.f("fk_stream_pin_message_id_message"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["pinned_by"], ["user_account.id"], name=op.f("fk_stream_pin_pinned_by_user_account"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stream_id"], ["stream.id"], name=op.f("fk_stream_pin_stream_id_stream"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["topic_id"], ["topic.id"], name=op.f("fk_stream_pin_topic_id_topic"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stream_pin")),
    )
    with op.batch_alter_table("stream_pin", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_stream_pin_message_id"), ["message_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_stream_pin_stream_id"), ["stream_id"], unique=False)
        batch_op.create_index("ix_stream_pin_stream_position", ["stream_id", "position"], unique=False)
        batch_op.create_index(batch_op.f("ix_stream_pin_topic_id"), ["topic_id"], unique=False)


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    with op.batch_alter_table("stream_pin", schema=None) as batch_op:
        batch_op.drop_index("ix_stream_pin_stream_position")
        batch_op.drop_index(batch_op.f("ix_stream_pin_topic_id"))
        batch_op.drop_index(batch_op.f("ix_stream_pin_stream_id"))
        batch_op.drop_index(batch_op.f("ix_stream_pin_message_id"))

    op.drop_table("stream_pin")


def data_upgrades() -> None:
    """Add any optional data upgrade migrations here!"""


def data_downgrades() -> None:
    """Add any optional data downgrade migrations here!"""
