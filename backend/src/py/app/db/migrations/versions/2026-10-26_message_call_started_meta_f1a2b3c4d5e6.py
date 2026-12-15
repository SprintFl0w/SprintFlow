"""message.meta — structured side-channel metadata (call-started anchors)

One nullable JSONB column on `message`. The "📞 Meeting call started"
announcement that Sprinty posts when a join flips an empty room live
stores its reply-anchor facts here —
``{"kind": "call_started", "room": ..., "mode": ..., "actor_id": ...}`` —
so every joiner can resolve the newest anchor per room (``meta->>'kind'
== 'call_started' AND meta->>'room' == room``, newest UUIDv7 id first)
and reply in-thread. Plain chat messages keep the column NULL.

A COLUMN (not a table) — no ``sa_orm_sentinel`` needed.

Revision ID: f1a2b3c4d5e6
Revises: d9e0f1a2b3c4
Create Date: 2026-10-26 13:55:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, DateTimeUTC
from alembic import op
from sqlalchemy import Text  # pyright: ignore  # noqa: F401
from sqlalchemy.dialects.postgresql import JSONB  # pyright: ignore

__all__ = ("data_downgrades", "data_upgrades", "downgrade", "schema_downgrades", "schema_upgrades", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "f1a2b3c4d5e6"
down_revision = "d9e0f1a2b3c4"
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
    """Schema upgrade migrations go here."""
    with op.batch_alter_table("message", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "meta",
                JSONB(),
                nullable=True,
                comment=(
                    "Structured side-channel metadata; 'call_started' announcements "
                    "carry {kind, room, mode, actor_id} for the join reply anchor"
                ),
            )
        )
    # The anchor resolver runs on EVERY call join — `meta->>'kind'` is
    # unindexed and `message` grows unbounded, so without this partial
    # index every join seq-scans the table (the exact class of bug the
    # 2026-10-08 read-state rollup index fixed). Partial: only
    # call-started rows (a handful per room) pay the index cost; the
    # (room, id DESC) shape turns "newest anchor for room" into a seek.
    op.create_index(
        "ix_message_call_started_room",
        "message",
        [sa.text("(meta->>'room')"), sa.text("id DESC")],
        unique=False,
        postgresql_where=sa.text("meta->>'kind' = 'call_started'"),
    )


def schema_downgrades() -> None:
    """Schema downgrade migrations go here."""
    op.drop_index("ix_message_call_started_room", table_name="message")
    with op.batch_alter_table("message", schema=None) as batch_op:
        batch_op.drop_column("meta")


def data_upgrades() -> None:
    """Data upgrade migrations go here."""


def data_downgrades() -> None:
    """Data downgrade migrations go here."""
