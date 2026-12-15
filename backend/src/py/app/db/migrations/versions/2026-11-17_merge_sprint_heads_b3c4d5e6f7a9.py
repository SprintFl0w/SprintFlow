"""Merge the sprint-automation and stream-overhaul migration branches.

`e2f3a4b5c6d7` (2026-11-09 sprint WIP limit, child of the 2026-11-09
sprint-automation migration) was never linked into the main chain — the
2026-11-14+ migrations chained onto `d6e7f8a9b0c1` instead, leaving TWO
heads (`e2f3a4b5c6d7` and everything after `c8d9e0f1a2b3`). Both branches
are already applied in every deployed environment; this merge revision is
an empty stamp that makes the graph single-headed again so plain
`app database upgrade` resolves cleanly.

Revision ID: b3c4d5e6f7a9
Revises: e2f3a4b5c6d7, a2b3c4d5e6f7
Create Date: 2026-11-17
"""

from alembic import op  # noqa: F401 — merge revisions carry no operations

# revision identifiers, used by Alembic.
revision: str = "b3c4d5e6f7a9"
down_revision: tuple[str, str] | None = ("e2f3a4b5c6d7", "a2b3c4d5e6f7")
branch_labels = None
depends_on = None


def upgrade() -> None:
    """No-op: both branch tips are already applied everywhere."""


def downgrade() -> None:
    """No-op: unstamps the merge only, both branches stay."""
