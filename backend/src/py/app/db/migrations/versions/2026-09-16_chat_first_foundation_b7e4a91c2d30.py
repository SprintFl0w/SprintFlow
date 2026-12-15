"""chat-first foundation: topic_read_state + topics.last_activity_at

Revision ID: b7e4a91c2d30
Revises: d0da36aaa284
Create Date: 2026-09-16 12:00:00.000000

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
revision = "b7e4a91c2d30"
down_revision = "d0da36aaa284"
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
        "topic_read_state",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("user_id", sa.GUID(length=16), nullable=False),
        sa.Column("topic_id", sa.GUID(length=16), nullable=False),
        sa.Column("last_read_message_id", sa.GUID(length=16), nullable=True),
        sa.Column("last_read_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["last_read_message_id"], ["message.id"], name=op.f("fk_topic_read_state_last_read_message_id_message"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["topic_id"], ["topic.id"], name=op.f("fk_topic_read_state_topic_id_topic"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["user_account.id"], name=op.f("fk_topic_read_state_user_id_user_account"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_topic_read_state")),
        sa.UniqueConstraint("user_id", "topic_id", name="uq_topic_read_state_user_topic"),
    )
    with op.batch_alter_table("topic_read_state", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_topic_read_state_topic_id"), ["topic_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_topic_read_state_user_id"), ["user_id"], unique=False)
        batch_op.create_index("ix_topic_read_state_user_topic", ["user_id", "topic_id"], unique=False)

    with op.batch_alter_table("topic", schema=None) as batch_op:
        batch_op.add_column(sa.Column("last_activity_at", sa.DateTimeUTC(timezone=True), nullable=True))
        batch_op.create_index(batch_op.f("ix_topic_last_activity_at"), ["last_activity_at"], unique=False)


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    with op.batch_alter_table("topic", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_topic_last_activity_at"))
        batch_op.drop_column("last_activity_at")

    with op.batch_alter_table("topic_read_state", schema=None) as batch_op:
        batch_op.drop_index("ix_topic_read_state_user_topic")
        batch_op.drop_index(batch_op.f("ix_topic_read_state_user_id"))
        batch_op.drop_index(batch_op.f("ix_topic_read_state_topic_id"))

    op.drop_table("topic_read_state")


def data_upgrades() -> None:
    """Backfill last_activity_at from latest message, falling back to updated_at."""
    op.execute(
        """
        UPDATE topic t
        SET last_activity_at = COALESCE(mx.last_msg_at, t.updated_at)
        FROM (
            SELECT topic_id, MAX(created_at) AS last_msg_at
            FROM message
            WHERE is_deleted = false
            GROUP BY topic_id
        ) mx
        WHERE mx.topic_id = t.id
        """
    )
    op.execute(
        """
        UPDATE topic SET last_activity_at = updated_at WHERE last_activity_at IS NULL
        """
    )


def data_downgrades() -> None:
    """Add any optional data downgrade migrations here!"""
