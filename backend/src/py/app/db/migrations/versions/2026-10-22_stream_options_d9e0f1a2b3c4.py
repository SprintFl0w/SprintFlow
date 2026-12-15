"""per-stream options: mode, lobby toggle, simple-topic opt-in.

Three columns on `stream` backing the "Stream Options" feature:

- `mode`: 'project' (default — sprints, tasks, project management) or
  'simple' (chat-only: no sprints, no PM features; simple topics only).
- `lobby_enabled`: soft-hide switch — the lobby topic ROW and its data are
  always kept (fully reversible); False only removes the lobby from list
  surfaces (sidebar/topic-list payloads), never deletes anything.
- `allow_simple_topics`: gates creating topic_type='simple' chat topics on
  a project stream. Implicitly True when mode='simple' (the service keeps
  the flag honest on create/update).

Revision ID: d9e0f1a2b3c4
Revises: a7b8c9d0e1f2
Create Date: 2026-10-22
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d9e0f1a2b3c4"
down_revision: str | None = "a7b8c9d0e1f2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "stream",
        sa.Column(
            "mode",
            sa.String(length=20),
            nullable=False,
            server_default="project",
            comment="'project' (sprints/tasks/PM) or 'simple' (chat-only stream)",
        ),
    )
    op.add_column(
        "stream",
        sa.Column(
            "lobby_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
            comment="Soft-hide: False removes the lobby from list surfaces; the row and data are kept",
        ),
    )
    op.add_column(
        "stream",
        sa.Column(
            "allow_simple_topics",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
            comment="Gates creating topic_type='simple' topics on a project stream (implicit True when mode='simple')",
        ),
    )


def downgrade() -> None:
    op.drop_column("stream", "allow_simple_topics")
    op.drop_column("stream", "lobby_enabled")
    op.drop_column("stream", "mode")
