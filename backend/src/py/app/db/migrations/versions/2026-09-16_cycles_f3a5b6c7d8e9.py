"""cycles: cycle table + topics.cycle_id (F6)

Revision ID: f3a5b6c7d8e9
Revises: e2f4a5b6c7d8
Create Date: 2026-09-16 13:30:00.000000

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

revision = "f3a5b6c7d8e9"
down_revision = "e2f4a5b6c7d8"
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
        "cycle",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("stream_id", sa.GUID(length=16), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("doc_topic_id", sa.GUID(length=16), nullable=False),
        sa.Column("starts_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["doc_topic_id"], ["topic.id"], name=op.f("fk_cycle_doc_topic_id_topic"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["stream_id"], ["stream.id"], name=op.f("fk_cycle_stream_id_stream"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cycle")),
    )
    with op.batch_alter_table("cycle", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_cycle_stream_id"), ["stream_id"], unique=False)
        batch_op.create_index("ix_cycle_stream_status", ["stream_id", "status"], unique=False)

    with op.batch_alter_table("topic", schema=None) as batch_op:
        batch_op.add_column(sa.Column("cycle_id", sa.GUID(length=16), nullable=True))
        batch_op.create_index(batch_op.f("ix_topic_cycle_id"), ["cycle_id"], unique=False)
        batch_op.create_foreign_key(
            op.f("fk_topic_cycle_id_cycle"),
            "cycle",
            ["cycle_id"],
            ["id"],
            ondelete="SET NULL",
        )


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    with op.batch_alter_table("topic", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_topic_cycle_id"))
        batch_op.drop_column("cycle_id")

    with op.batch_alter_table("cycle", schema=None) as batch_op:
        batch_op.drop_index("ix_cycle_stream_status")
        batch_op.drop_index(batch_op.f("ix_cycle_stream_id"))

    op.drop_table("cycle")


def data_upgrades() -> None:
    """Add any optional data upgrade migrations here!"""


def data_downgrades() -> None:
    """Add any optional data downgrade migrations here!"""
