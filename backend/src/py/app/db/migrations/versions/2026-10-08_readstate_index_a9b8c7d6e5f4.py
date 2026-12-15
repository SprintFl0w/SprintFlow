"""Read-status rollup perf: composite (topic_id, id) index on message

The unread-summary / stream-badge rollups count "messages past my read
watermark" per topic. That predicate is now a per-topic index range scan
(UUIDv7 ids are time-ordered, so ``message.id > last_read_message_id`` is a
seek on ``(topic_id, id)``), but without this composite index the planner
fell back to bitmap scans of every topic's full message list — or, with the
previous query shape, a whole-table sequential scan of ``message`` on EVERY
sidebar refresh (verified on a 400k-message fixture).

Revision ID: a9b8c7d6e5f4
Revises: c7d8e9f0a1b2
Create Date: 2026-10-08 12:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "a9b8c7d6e5f4"
down_revision = "c7d8e9f0a1b2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_message_topic_id_id",
        "message",
        ["topic_id", "id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_message_topic_id_id", table_name="message")
