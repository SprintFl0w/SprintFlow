"""docs: topic_type + doc_topic_ref (F5)

Revision ID: e2f4a5b6c7d8
Revises: d1e3f4a5b6c7
Create Date: 2026-09-16 13:00:00.000000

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

revision = "e2f4a5b6c7d8"
down_revision = "d1e3f4a5b6c7"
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
        "doc_topic_ref",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("doc_id", sa.GUID(length=16), nullable=False),
        sa.Column("referenced_topic_id", sa.GUID(length=16), nullable=False),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["doc_id"], ["topic.id"], name=op.f("fk_doc_topic_ref_doc_id_topic"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["referenced_topic_id"], ["topic.id"], name=op.f("fk_doc_topic_ref_referenced_topic_id_topic"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_doc_topic_ref")),
        sa.UniqueConstraint("doc_id", "referenced_topic_id", name="uq_doc_topic_ref_pair"),
    )
    with op.batch_alter_table("doc_topic_ref", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_doc_topic_ref_doc_id"), ["doc_id"], unique=False)
        batch_op.create_index("ix_doc_topic_ref_doc_ref", ["doc_id", "referenced_topic_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_doc_topic_ref_referenced_topic_id"), ["referenced_topic_id"], unique=False)

    with op.batch_alter_table("topic", schema=None) as batch_op:
        batch_op.add_column(sa.Column("topic_type", sa.String(length=20), nullable=False, server_default="task"))


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    with op.batch_alter_table("topic", schema=None) as batch_op:
        batch_op.drop_column("topic_type")

    with op.batch_alter_table("doc_topic_ref", schema=None) as batch_op:
        batch_op.drop_index("ix_doc_topic_ref_doc_ref")
        batch_op.drop_index(batch_op.f("ix_doc_topic_ref_referenced_topic_id"))
        batch_op.drop_index(batch_op.f("ix_doc_topic_ref_doc_id"))

    op.drop_table("doc_topic_ref")


def data_upgrades() -> None:
    """Add any optional data upgrade migrations here!"""


def data_downgrades() -> None:
    """Add any optional data downgrade migrations here!"""
