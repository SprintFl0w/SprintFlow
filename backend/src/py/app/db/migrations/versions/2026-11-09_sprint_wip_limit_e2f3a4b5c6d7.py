"""WIP limit + closed-sprint summary

2026-11 batch:
- `stream.sprint_wip_limit` — per-person WIP limit for the ACTIVE sprint
  (nullable = off). The task board warns when someone holds more
  working-semantic sprint tasks than this; the sprint bar's ⚙ menu sets
  it via the automation endpoint.
- `sprint.closed_summary` — the close's result (completed/carried/
  carried_topic_ids/next/velocity) persisted so the sprint REPORT can
  list what carried even after those topics moved to the next sprint.

Revision ID: e2f3a4b5c6d7
Revises: d1e2f3a4b5c6
Create Date: 2026-11-09 12:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "e2f3a4b5c6d7"
down_revision = "d1e2f3a4b5c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("stream", sa.Column("sprint_wip_limit", sa.Integer(), nullable=True))
    op.add_column("sprint", sa.Column("closed_summary", JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("sprint", "closed_summary")
    op.drop_column("stream", "sprint_wip_limit")
