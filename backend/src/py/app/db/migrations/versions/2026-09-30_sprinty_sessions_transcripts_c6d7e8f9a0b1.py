"""sprinty sessions + transcript topics + transcription opt-in

Revision ID: c6d7e8f9a0b1
Revises: b5c6d7e8f9a0
Create Date: 2026-09-30 00:00:00.000000

- ``sprinty_session`` table: one continuous Sprinty conversation per
  (topic, requester) — multi-turn agent memory + DM chat session grouping.
- ``topic.transcription_enabled``: voice transcription is OPT-IN now
  (default false) — the call dock's CC button flips it per meeting place.
- Transcript docs get their own ``topic_type='transcript'`` so they drop out
  of every task surface (taskboard, docs list, sidebar task groups); legacy
  ``doc`` rows created by the voice pipeline are re-typed by the data step.
"""
import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from advanced_alchemy.types import GUID, DateTimeUTC, ORA_JSONB
from sqlalchemy import Text  # pyright: ignore  # noqa: F401

if TYPE_CHECKING:
    from collections.abc import Sequence  # pyright: ignore

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "c6d7e8f9a0b1"
down_revision = "b5c6d7e8f9a0"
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
    op.create_table(
        "sprinty_session",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("topic_id", sa.GUID(length=16), nullable=False),
        sa.Column("requester_id", sa.GUID(length=16), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("start_message_id", sa.GUID(length=16), nullable=True),
        sa.Column("last_message_at", sa.DateTimeUTC(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
        # Advanced Alchemy sentinel — the mapper always SELECTs it; a table
        # without it 500s on the first ORM read.
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["requester_id"], ["user_account.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["start_message_id"], ["message.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["topic_id"], ["topic.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_sprinty_session_topic_requester", "sprinty_session", ["topic_id", "requester_id"], unique=False)
    op.create_index(op.f("ix_sprinty_session_topic_id"), "sprinty_session", ["topic_id"], unique=False)
    op.create_index(op.f("ix_sprinty_session_requester_id"), "sprinty_session", ["requester_id"], unique=False)
    op.create_index(op.f("ix_sprinty_session_last_message_at"), "sprinty_session", ["last_message_at"], unique=False)

    op.add_column(
        "topic",
        sa.Column(
            "transcription_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    op.drop_column("topic", "transcription_enabled")
    op.drop_index(op.f("ix_sprinty_session_last_message_at"), table_name="sprinty_session")
    op.drop_index(op.f("ix_sprinty_session_requester_id"), table_name="sprinty_session")
    op.drop_index(op.f("ix_sprinty_session_topic_id"), table_name="sprinty_session")
    op.drop_index("ix_sprinty_session_topic_requester", table_name="sprinty_session")
    op.drop_table("sprinty_session")


def data_upgrades() -> None:
    """Re-type the voice pipeline's transcript docs.

    They were filed as ``topic_type='doc'``; the dedicated ``transcript``
    type keeps them out of task surfaces (taskboard/docs/sidebar groups).
    The subject prefix is the voice pipeline's naming convention
    (``Meeting transcript — <label>``).
    """
    op.execute(
        "UPDATE topic SET topic_type = 'transcript' "
        "WHERE topic_type = 'doc' AND subject LIKE 'Meeting transcript — %'"
    )


def data_downgrades() -> None:
    """Transcript docs go back to plain docs."""
    op.execute("UPDATE topic SET topic_type = 'doc' WHERE topic_type = 'transcript'")
