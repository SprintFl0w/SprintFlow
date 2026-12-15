"""Sprint automation — stream-level auto-add / auto-done switches

Sprint automation overhaul (2026-11), both flags LIVE ON THE STREAM so
they survive sprint rollovers (automatic CONTINUATION — a flipped-on
switch keeps applying to the next sprint and the one after):

- `stream.sprint_auto_add_tasks` — every NEW task created in the stream
  lands in the ACTIVE sprint automatically (the sprint bar's
  "Auto-add" toggle).
- `stream.sprint_auto_done_checked_in` — at close (manual or the hourly
  sweep), topics whose status semantic is `checked-in` are marked done
  automatically; everything NOT checked in carries over exactly as
  before. The T-1d closing announcement also asks each assigned person
  (Sprinty) to check in and reports the remaining unchecked-in items to
  the team lead + superusers.

Revision ID: d1e2f3a4b5c6
Revises: b3e7f9a1c5d6
Create Date: 2026-11-09 09:30:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "d1e2f3a4b5c6"
down_revision = "b3e7f9a1c5d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "stream",
        sa.Column("sprint_auto_add_tasks", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "stream",
        sa.Column("sprint_auto_done_checked_in", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )


def downgrade() -> None:
    op.drop_column("stream", "sprint_auto_done_checked_in")
    op.drop_column("stream", "sprint_auto_add_tasks")
