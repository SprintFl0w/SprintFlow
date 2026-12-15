"""stream (lobby) topics — F7 v3 stream-global chat

Revision ID: e1f2a3b4c5d6
Revises: d0e1f2a3b4c5
Create Date: 2026-09-18 20:00:00.000000

"""
import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from advanced_alchemy.types import GUID, DateTimeUTC
from sqlalchemy import Text  # pyright: ignore  # noqa: F401

if TYPE_CHECKING:
    from collections.abc import Sequence  # pyright: ignore

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "e1f2a3b4c5d6"
down_revision = "d0e1f2a3b4c5"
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
    pass


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    pass


def data_upgrades() -> None:
    """Backfill: every existing stream gets its (lobby) topic if missing."""
    op.execute(
        """
        INSERT INTO topic (
            id, stream_id, subject, topic_type, status, priority, progress,
            reporter_id, last_activity_at, created_at, updated_at
        )
        SELECT
            gen_random_uuid(),
            s.id,
            'lobby',
            'lobby',
            'not_started',
            'normal',
            'empty',
            s.owner_id,
            now(),
            now(),
            now()
        FROM stream s
        WHERE NOT EXISTS (
            SELECT 1 FROM topic t
            WHERE t.stream_id = s.id AND t.topic_type = 'lobby'
        )
        """
    )


def data_downgrades() -> None:
    """data downgrade migrations go here."""
    op.execute("DELETE FROM message WHERE topic_id IN (SELECT id FROM topic WHERE topic_type = 'lobby')")
    op.execute("DELETE FROM task_activity WHERE topic_id IN (SELECT CAST(id AS TEXT) FROM topic WHERE topic_type = 'lobby')")
    op.execute("DELETE FROM topic WHERE topic_type = 'lobby'")
