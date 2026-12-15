"""Stream overhaul: pinned streams + reading-room library + stream-scoped saves

- ``pinned_stream`` — per-user sidebar pins (unique user+stream).
- ``stream_library_item`` — the stream reading-room shelf: uploaded files
  (``kind='file'`` → attachment) and external links (``kind='link'`` → url),
  with a light review loop (``review_status``).
- ``attachment.kind`` — message | stream | library; library uploads must not
  pollute the stream-description attachment list. Backfilled from which
  owner column is set.
- ``saved_item.stream_id`` — the stream context stamped at save time so
  saved messages are stream-scoped by default and reviewable in the
  stream's reading room. Backfilled for existing rows via message → topic.

Revision ID: c7d8e9f0a1b2
Revises: e7f8a9b0c1d2
Create Date: 2026-10-08 09:00:00.000000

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
revision = "c7d8e9f0a1b2"
# re-parented during the stream-overhaul × payroll-payment-methods merge:
# both branches chained from b1c2d3e4f5a6 (two heads) — the payroll
# payment-methods migration goes first, this one stacks on top of it.
down_revision = "e7f8a9b0c1d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.create_table(
            "pinned_stream",
            sa.Column("user_id", sa.GUID(), nullable=False),
            sa.Column("stream_id", sa.GUID(), nullable=False),
            sa.Column("id", sa.GUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
            # Advanced Alchemy's SentinelMixin: every table in this schema
            # carries it (insert_sentinel for ORM bulk inserts), so a new
            # table without it breaks every SELECT on the model.
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.ForeignKeyConstraint(
                ["user_id"],
                ["user_account.id"],
                name="fk_pinned_stream_user",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["stream_id"],
                ["stream.id"],
                name="fk_pinned_stream_stream",
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_pinned_stream"),
            sa.UniqueConstraint("user_id", "stream_id", name="uq_pinned_stream_user_stream"),
        )
        op.create_index(
            "ix_pinned_stream_user_id",
            "pinned_stream",
            ["user_id"],
            unique=False,
        )
        op.create_index(
            "ix_pinned_stream_stream_id",
            "pinned_stream",
            ["stream_id"],
            unique=False,
        )

        op.create_table(
            "stream_library_item",
            sa.Column("stream_id", sa.GUID(), nullable=False),
            sa.Column("uploader_id", sa.GUID(), nullable=False),
            sa.Column("kind", sa.String(length=10), nullable=False, server_default="file"),
            sa.Column("attachment_id", sa.GUID(), nullable=True),
            sa.Column("url", sa.String(length=2048), nullable=True),
            sa.Column("title", sa.String(length=255), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("review_status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("reviewed_by", sa.GUID(), nullable=True),
            sa.Column("reviewed_at", sa.DateTimeUTC(), nullable=True),
            sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("id", sa.GUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.ForeignKeyConstraint(
                ["stream_id"],
                ["stream.id"],
                name="fk_stream_library_item_stream",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["uploader_id"],
                ["user_account.id"],
                name="fk_stream_library_item_uploader",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["attachment_id"],
                ["attachment.id"],
                name="fk_stream_library_item_attachment",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["reviewed_by"],
                ["user_account.id"],
                name="fk_stream_library_item_reviewed_by",
                ondelete="SET NULL",
            ),
            sa.CheckConstraint(
                "(kind = 'file' AND attachment_id IS NOT NULL AND url IS NULL)"
                " OR (kind = 'link' AND url IS NOT NULL AND attachment_id IS NULL)",
                name="ck_stream_library_item_kind_target",
            ),
            sa.CheckConstraint(
                "review_status IN ('pending', 'approved', 'changes_requested')",
                name="ck_stream_library_item_review_status",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_stream_library_item"),
        )
        op.create_index(
            "ix_stream_library_item_stream_id",
            "stream_library_item",
            ["stream_id"],
            unique=False,
        )
        op.create_index(
            "ix_stream_library_item_attachment_id",
            "stream_library_item",
            ["attachment_id"],
            unique=False,
        )
        op.create_index(
            "ix_stream_library_item_stream_position",
            "stream_library_item",
            ["stream_id", "position"],
            unique=False,
        )

        # attachment.kind — which owner the row belongs to. Existing rows:
        # claimed by a message → "message", else stream-bound → "stream".
        op.add_column(
            "attachment",
            sa.Column(
                "kind",
                sa.String(length=20),
                nullable=False,
                server_default="message",
            ),
        )
        op.execute(
            "UPDATE attachment SET kind = 'stream'"
            " WHERE message_id IS NULL AND stream_id IS NOT NULL"
        )
        # Mark pre-existing detached rows (neither owner) as message-kind;
        # they will be claimed onto a message or deleted by the old rules.
        op.alter_column("attachment", "kind", server_default=None)

        # saved_item.stream_id — stream context stamped at save time.
        op.add_column(
            "saved_item",
            sa.Column("stream_id", sa.GUID(), nullable=True),
        )
        op.create_index(
            "ix_saved_item_stream_id",
            "saved_item",
            ["stream_id"],
            unique=False,
        )
        op.create_foreign_key(
            "fk_saved_item_stream",
            "saved_item",
            "stream",
            ["stream_id"],
            ["id"],
            ondelete="CASCADE",
        )
        # Backfill: derive the stream from the saved message's topic.
        op.execute(
            "UPDATE saved_item SET stream_id = topic.stream_id"
            " FROM message, topic"
            " WHERE saved_item.message_id = message.id"
            " AND message.topic_id = topic.id"
            " AND saved_item.stream_id IS NULL"
        )


def downgrade() -> None:
    op.drop_constraint("fk_saved_item_stream", "saved_item", type_="foreignkey")
    op.drop_index("ix_saved_item_stream_id", table_name="saved_item")
    op.drop_column("saved_item", "stream_id")
    op.drop_column("attachment", "kind")
    op.drop_index("ix_stream_library_item_stream_position", table_name="stream_library_item")
    op.drop_index("ix_stream_library_item_attachment_id", table_name="stream_library_item")
    op.drop_index("ix_stream_library_item_stream_id", table_name="stream_library_item")
    op.drop_table("stream_library_item")
    op.drop_index("ix_pinned_stream_stream_id", table_name="pinned_stream")
    op.drop_index("ix_pinned_stream_user_id", table_name="pinned_stream")
    op.drop_table("pinned_stream")
