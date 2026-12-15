"""Backfill: sprint hub docs are PART of their sprint — tag them.

Revision ID: c3d4e5f6a7b8
Revises: f4a5b6c7d8e9
Create Date: 2026-12-07 13:30:00.000000

Data-only migration (2026-12-07 user mandate): every existing sprint's
hub doc (``sprint.doc_topic_id``) gets ``topic.sprint_id`` = its sprint,
so it files UNDER the sprint everywhere instead of rendering as Backlog
(sprint_id NULL next to real unassigned work). No schema change — the
``topic.sprint_id`` FK already exists. Downgrade re-nulls the docs.
"""

import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op

if TYPE_CHECKING:
    from collections.abc import Sequence  # noqa: F401

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

# revision identifiers, used by Alembic.
revision = "c3d4e5f6a7b8"
down_revision = "f4a5b6c7d8e9"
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
    """Backfill: tag every hub doc with its sprint id."""
    op.execute("""
        UPDATE topic t
        SET sprint_id = s.id, updated_at = now()
        FROM sprint s
        WHERE t.id = s.doc_topic_id AND t.sprint_id IS NULL
    """)


def data_downgrades() -> None:
    """Downgrade: un-tag hub docs (restore pre-backfill shape)."""
    op.execute("""
        UPDATE topic t
        SET sprint_id = NULL
        FROM sprint s
        WHERE t.id = s.doc_topic_id
    """)
