"""Notification unread partial index — the bell's hot count query

`GET /api/notifications/unread-count` and the unread-only list filter run
`WHERE user_id = ? AND is_read = false` on EVERY bell refresh and on every
`notification.created` ping refetch. The existing (user_id, created_at)
index cannot serve the is_read predicate, so each count walks the user's
WHOLE notification history. A partial index on unread rows only keeps the
count a bounded index seek as the history grows (30 concurrent users × a
busy stream accrues thousands of rows per user).

Revision ID: b4c5d6e7f8a9
Revises: a3b4c5d6e7f8
Create Date: 2026-10-13 12:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "b4c5d6e7f8a9"
down_revision = "a3b4c5d6e7f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "ix_notification_user_unread",
        "notification",
        ["user_id"],
        postgresql_where=sa.text("is_read = false"),
        sqlite_where=sa.text("is_read = 0"),
    )


def downgrade() -> None:
    op.drop_index("ix_notification_user_unread", table_name="notification")
