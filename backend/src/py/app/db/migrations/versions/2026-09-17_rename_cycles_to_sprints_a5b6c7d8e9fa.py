"""rename cycles to sprints (F6 naming)

Revision ID: a5b6c7d8e9fa
Revises: f3a5b6c7d8e9
Create Date: 2026-09-17 09:00:00.000000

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

revision = "a5b6c7d8e9fa"
down_revision = "f3a5b6c7d8e9"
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
    op.rename_table("cycle", "sprint")
    op.execute("ALTER TABLE sprint RENAME CONSTRAINT pk_cycle TO pk_sprint")
    op.execute("ALTER INDEX ix_cycle_stream_id RENAME TO ix_sprint_stream_id")
    op.execute("ALTER INDEX ix_cycle_stream_status RENAME TO ix_sprint_stream_status")
    op.execute("ALTER TABLE sprint RENAME CONSTRAINT fk_cycle_stream_id_stream TO fk_sprint_stream_id_stream")
    op.execute(
        "ALTER TABLE sprint RENAME CONSTRAINT fk_cycle_doc_topic_id_topic TO fk_sprint_doc_topic_id_topic"
    )

    op.alter_column("topic", "cycle_id", new_column_name="sprint_id")
    op.execute("ALTER INDEX ix_topic_cycle_id RENAME TO ix_topic_sprint_id")
    op.execute("ALTER TABLE topic RENAME CONSTRAINT fk_topic_cycle_id_cycle TO fk_topic_sprint_id_sprint")


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    op.execute("ALTER TABLE topic RENAME CONSTRAINT fk_topic_sprint_id_sprint TO fk_topic_cycle_id_cycle")
    op.execute("ALTER INDEX ix_topic_sprint_id RENAME TO ix_topic_cycle_id")
    op.alter_column("topic", "sprint_id", new_column_name="cycle_id")

    op.execute(
        "ALTER TABLE sprint RENAME CONSTRAINT fk_sprint_doc_topic_id_topic TO fk_cycle_doc_topic_id_topic"
    )
    op.execute("ALTER TABLE sprint RENAME CONSTRAINT fk_sprint_stream_id_stream TO fk_cycle_stream_id_stream")
    op.execute("ALTER INDEX ix_sprint_stream_status RENAME TO ix_cycle_stream_status")
    op.execute("ALTER INDEX ix_sprint_stream_id RENAME TO ix_cycle_stream_id")
    op.execute("ALTER TABLE sprint RENAME CONSTRAINT pk_sprint TO pk_cycle")
    op.rename_table("sprint", "cycle")


def data_upgrades() -> None:
    """Add any optional data upgrade migrations here!"""


def data_downgrades() -> None:
    """Add any optional data downgrade migrations here!"""
