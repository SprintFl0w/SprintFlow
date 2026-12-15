"""per-user stream mute (personal sidebar hide)

A muted stream disappears from THAT user's sidebar (expanded tree, rail
chips, flyout) but stays searchable and can be un-muted straight from the
search result. Personal preference only — never global, never an access
change. Mirrors the ``pinned_stream`` per-user table shape (same FK /
CASCADE / unique contract).

Revision ID: e8f9a0b1c2d3
Revises: d5e6f7a8b9c0
Create Date: 2026-10-10 12:00:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, DateTimeUTC
from alembic import op
from sqlalchemy import Text  # pyright: ignore  # noqa: F401

__all__ = ("downgrade", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "e8f9a0b1c2d3"
down_revision = "d5e6f7a8b9c0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.create_table(
            "muted_stream",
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
                name="fk_muted_stream_user",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["stream_id"],
                ["stream.id"],
                name="fk_muted_stream_stream",
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_muted_stream"),
            sa.UniqueConstraint("user_id", "stream_id", name="uq_muted_stream_user_stream"),
        )
        op.create_index(
            "ix_muted_stream_user_id",
            "muted_stream",
            ["user_id"],
            unique=False,
        )
        op.create_index(
            "ix_muted_stream_stream_id",
            "muted_stream",
            ["stream_id"],
            unique=False,
        )


def downgrade() -> None:
    op.drop_index("ix_muted_stream_stream_id", table_name="muted_stream")
    op.drop_index("ix_muted_stream_user_id", table_name="muted_stream")
    op.drop_table("muted_stream")
