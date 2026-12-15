"""Participants rollup perf: covering (topic_id, sender_id) index on message

``GET /api/streams/{id}/participants`` aggregates EVERY message in the
stream as ``GROUP BY topic_id, sender_id`` with ``count(id)`` and
``max(created_at)``. No index led on ``(topic_id, sender_id)``, so each
request bitmap-scanned every topic's message list AND fetched full rows
from the heap — 400-700 ms per request on a busy team (3.8 s cold), re-run
per browser because the client coalescer can't collapse across users.
That stampede starved every other endpoint of pool slots (the uniform
4-10 s slowness across calls/active, bots runs, topics…).

This covering partial index turns the aggregate into ONE pre-ordered
index-only scan: the key columns match the GROUP BY (no sort), and
``INCLUDE (id, created_at)`` supplies ``count(id)``/``max(created_at)``
from the index alone; the ``is_deleted IS FALSE`` predicate matches the
query's filter so the heap is never touched. Paired with the per-worker
single-flight + 5s TTL cache (``app/lib/participants_rollup.py``).

Revision ID: c9d0e1f2a3b5
Revises: b3c4d5e6f7a9
Create Date: 2026-12-03 22:40:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "c9d0e1f2a3b5"
down_revision = "b3c4d5e6f7a9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_message_topic_sender_covering",
        "message",
        ["topic_id", "sender_id"],
        unique=False,
        postgresql_include=["id", "created_at"],
        postgresql_where=sa.text("is_deleted IS FALSE"),
    )


def downgrade() -> None:
    op.drop_index("ix_message_topic_sender_covering", table_name="message")
