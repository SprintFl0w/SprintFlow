"""Scope docs are NOT sprint members — detach them from sprint membership.

Revision ID: e9f0a1b2c3d4
Revises: c3d4e5f6a7b8
Create Date: 2026-12-08 13:40:00.000000

Data-only migration (2026-12-08 user mandate): the scope doc is a sprint
ATTACHMENT (``sprint.doc_topic_id``), never a sprint member item. The
2026-12-07 backfill tagged docs with ``topic.sprint_id`` — which made them
render as droppable cards inside their sprint's board group and hijack
task grouping ("a task moved into the scope doc lands under the wrong
sprint"). This re-nulls ``topic.sprint_id`` for every hub doc so docs
appear on NO board/list surface; the sprint row link, ⋯ menu and pinned
bar remain the only routes to it. Downgrade re-tags the docs.
"""

import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence  # noqa: F401

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

# revision identifiers, used by Alembic.
revision = "e9f0a1b2c3d4"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        with op.get_context().autocommit_block():
            schema_upgrades()
            data_upgrades()


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        with op.get_context().autocommit_block():
            data_downgrades()
            schema_downgrades()


def schema_upgrades() -> None:
    """schema upgrade migrations go here."""


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""


def data_upgrades() -> None:
    """Detach every hub doc from sprint membership (sprint_id → NULL)."""
    op.execute("""
        UPDATE topic t
        SET sprint_id = NULL, updated_at = now()
        FROM sprint s
        WHERE t.id = s.doc_topic_id AND t.sprint_id IS NOT NULL
    """)


def data_downgrades() -> None:
    """Restore the 2026-12-07 shape (docs tagged with their sprint)."""
    op.execute("""
        UPDATE topic t
        SET sprint_id = s.id, updated_at = now()
        FROM sprint s
        WHERE t.id = s.doc_topic_id AND t.sprint_id IS NULL
    """)
