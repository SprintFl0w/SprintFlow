"""saved_item, pinned_message, topic_relation — Tier 1 PM surfaces

Saved items (per-user message bookmarks), pinned messages within a topic,
and directed topic relations (blocks / blocked_by / relates_to / duplicates).

Revision ID: d4e5f6a7b8c1
Revises: c3d4e5f6a7b9
Create Date: 2026-09-24 08:00:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, ORA_JSONB, DateTimeUTC, PasswordHash, StoredObject
from alembic import op

__all__ = ("data_downgrades", "data_upgrades", "downgrade", "schema_downgrades", "schema_upgrades", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore
sa.StoredObject = StoredObject  # pyright: ignore
sa.PasswordHash = PasswordHash  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "d4e5f6a7b8c1"
down_revision = "c3d4e5f6a7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.create_table(
            "saved_item",
            sa.Column("id", sa.GUID(), nullable=False),
            sa.Column("user_id", sa.GUID(), nullable=False),
            sa.Column("message_id", sa.GUID(), nullable=False),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["message_id"], ["message.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["user_account.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "message_id"),
        )
        op.create_index(op.f("ix_saved_item_user_id"), "saved_item", ["user_id"])
        op.create_index(op.f("ix_saved_item_message_id"), "saved_item", ["message_id"])

        op.create_table(
            "pinned_message",
            sa.Column("id", sa.GUID(), nullable=False),
            sa.Column("topic_id", sa.GUID(), nullable=False),
            sa.Column("message_id", sa.GUID(), nullable=False),
            sa.Column("pinned_by", sa.GUID(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["message_id"], ["message.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["pinned_by"], ["user_account.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["topic_id"], ["topic.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("topic_id", "message_id"),
        )
        op.create_index(op.f("ix_pinned_message_topic_id"), "pinned_message", ["topic_id"])
        op.create_index(op.f("ix_pinned_message_message_id"), "pinned_message", ["message_id"])

        op.create_table(
            "topic_relation",
            sa.Column("id", sa.GUID(), nullable=False),
            sa.Column("source_topic_id", sa.GUID(), nullable=False),
            sa.Column("target_topic_id", sa.GUID(), nullable=False),
            sa.Column("relation", sa.String(length=20), nullable=False),
            sa.Column("created_by", sa.GUID(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.ForeignKeyConstraint(["created_by"], ["user_account.id"], ondelete="SET NULL"),
            sa.ForeignKeyConstraint(["source_topic_id"], ["topic.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["target_topic_id"], ["topic.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("source_topic_id", "target_topic_id", "relation"),
        )
        op.create_index(op.f("ix_topic_relation_source_topic_id"), "topic_relation", ["source_topic_id"])
        op.create_index(op.f("ix_topic_relation_target_topic_id"), "topic_relation", ["target_topic_id"])


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.drop_index(op.f("ix_topic_relation_target_topic_id"), table_name="topic_relation")
        op.drop_index(op.f("ix_topic_relation_source_topic_id"), table_name="topic_relation")
        op.drop_table("topic_relation")
        op.drop_index(op.f("ix_pinned_message_message_id"), table_name="pinned_message")
        op.drop_index(op.f("ix_pinned_message_topic_id"), table_name="pinned_message")
        op.drop_table("pinned_message")
        op.drop_index(op.f("ix_saved_item_message_id"), table_name="saved_item")
        op.drop_index(op.f("ix_saved_item_user_id"), table_name="saved_item")
        op.drop_table("saved_item")
