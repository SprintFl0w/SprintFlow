"""Sprint planning — `goal` column on sprint

Sprint planning support (2026-10): planned ("next") sprints can now be
created ahead of time, edited (name / window / goal), activated and
deleted. The one-line objective rides a nullable `sprint.goal` column so
the planner and the board's sprint headers can show WHAT the sprint is
for, not just its name and window.

Revision ID: c5d6e7f8a9b0
Revises: b4c5d6e7f8a9
Create Date: 2026-10-14 09:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "c5d6e7f8a9b0"
down_revision = "b4c5d6e7f8a9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("sprint", sa.Column("goal", sa.String(length=280), nullable=True))


def downgrade() -> None:
    op.drop_column("sprint", "goal")
