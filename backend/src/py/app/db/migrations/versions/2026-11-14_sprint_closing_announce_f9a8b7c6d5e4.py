"""Sprint closing sweep — `closing_announced_at` column on sprint

End-of-sprint flow (2026-11): the hourly sweep ANNOUNCES an active
sprint's closing one day before its end (bell announce to the stream +
an actionable close prompt to the stream owner) and AUTO-CLOSES it one
day past its end, starting the next sprint — the stream's earliest
planned sprint, or a fresh one with the same interval when nothing is
planned. The nullable `sprint.closing_announced_at` stamp makes the
closing announcement one-shot per sprint.

Revision ID: f9a8b7c6d5e4
Revises: d6e7f8a9b0c1
Create Date: 2026-11-14 09:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "f9a8b7c6d5e4"
down_revision = "d6e7f8a9b0c1"  # NOT e7f8a9b0c1d2 — that id is a dangling parent reference in stream_overhaul (pre-existing); reusing it closes a revision cycle
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sprint", sa.Column("closing_announced_at", sa.DateTimeUTC(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("sprint", "closing_announced_at")
