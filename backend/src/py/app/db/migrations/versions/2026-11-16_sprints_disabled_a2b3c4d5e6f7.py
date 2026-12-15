"""Stream-level sprint disable (2026-11-16).

Adds `stream.sprints_disabled` — a per-stream kill switch for the whole
sprint surface. When True:

- `start_sprint` / `plan_sprint` refuse (REST + Sprinty tools both ride
  them, so the tools are gated for free);
- the hourly auto-close sweep still CLOSES a running sprint past its
  window (points pay, unfinished carry) but does NOT plan/activate the
  next one — unfinished tasks go to the backlog;
- the sprint UI hides on the stream page.

Revision ID: a2b3c4d5e6f7
Revises: c8d9e0f1a2b3
Create Date: 2026-11-16
"""

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a2b3c4d5e6f7"
down_revision: str | None = "c8d9e0f1a2b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "stream",
        sa.Column("sprints_disabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("stream", "sprints_disabled")
