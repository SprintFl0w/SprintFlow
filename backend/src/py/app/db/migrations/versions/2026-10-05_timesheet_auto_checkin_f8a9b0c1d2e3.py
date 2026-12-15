"""Timesheet auto check-in: time_entry.task link + checkin_prompt

Timesheet & Checking overhaul:

- ``time_entry.topic_id`` — the task a work period is for: set by a
  "check in at task" action, by the automatic check-in fallback, or
  stamped onto an open entry the first time the user works that task.
- ``checkin_prompt`` — one live Sprinty "you're working on X — check in?"
  suggestion per user. When a user changes a task's progress but is not
  checked in, Sprinty prompts them; if they forget, the sweep opens the
  entry for them after the org's grace window (``auto_checkin`` policy).
  A dismissed prompt ("Not now") never auto-checks-in.
- The seeded ``system_setting['timesheet']`` payload gains the two new
  knobs (``auto_checkin``, ``auto_checkin_minutes``) — merged, so tuned
  org values survive the upgrade.

Revision ID: f8a9b0c1d2e3
Revises: e5a6b7c8d9e0
Create Date: 2026-10-05 09:00:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, ORA_JSONB, DateTimeUTC, PasswordHash, StoredObject
from alembic import op
from sqlalchemy import Text  # pyright: ignore  # noqa: F401
from sqlalchemy.dialects.postgresql import JSONB  # pyright: ignore  # noqa: F401

__all__ = ("downgrade", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore
sa.StoredObject = StoredObject  # pyright: ignore
sa.PasswordHash = PasswordHash  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "f8a9b0c1d2e3"
down_revision = "e5a6b7c8d9e0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.add_column(
            "time_entry",
            sa.Column("topic_id", sa.GUID(), nullable=True),
        )
        op.create_foreign_key(
            "fk_time_entry_topic",
            "time_entry",
            "topic",
            ["topic_id"],
            ["id"],
            ondelete="SET NULL",
        )
        op.create_index("ix_time_entry_topic_id", "time_entry", ["topic_id"])

        op.create_table(
            "checkin_prompt",
            sa.Column("user_id", sa.GUID(), nullable=False),
            sa.Column("topic_id", sa.GUID(), nullable=True),
            sa.Column("state", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("trigger", sa.String(length=20), nullable=False, server_default="progress"),
            sa.Column("prompted_at", sa.DateTimeUTC(timezone=True), nullable=False),
            sa.Column("resolved_at", sa.DateTimeUTC(timezone=True), nullable=True),
            sa.Column("resolved_entry_id", sa.GUID(), nullable=True),
            sa.Column("id", sa.GUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
            # Advanced Alchemy's SentinelMixin: every table in this schema
            # carries it (insert_sentinel for ORM bulk inserts), so a new
            # table without it breaks every SELECT on the model.
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.ForeignKeyConstraint(
                ["user_id"],
                ["user_account.id"],
                name="fk_checkin_prompt_user",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["topic_id"],
                ["topic.id"],
                name="fk_checkin_prompt_topic",
                ondelete="SET NULL",
            ),
            sa.ForeignKeyConstraint(
                ["resolved_entry_id"],
                ["time_entry.id"],
                name="fk_checkin_prompt_resolved_entry",
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_checkin_prompt"),
        )
        op.create_index("ix_checkin_prompt_user_id", "checkin_prompt", ["user_id"])
        op.create_index("ix_checkin_prompt_topic_id", "checkin_prompt", ["topic_id"])
        op.create_index("ix_checkin_prompt_state", "checkin_prompt", ["state"])
        op.create_index(
            "ix_checkin_prompt_user_created",
            "checkin_prompt",
            ["user_id", "created_at"],
        )
        # At most ONE pending prompt per user — a new work signal re-points
        # the live prompt instead of stacking toasts.
        op.create_index(
            "ux_checkin_prompt_pending",
            "checkin_prompt",
            ["user_id"],
            unique=True,
            postgresql_where=sa.text("state = 'pending'"),
        )

        # Merge the new knobs into the existing seeded policy — tuned org
        # values survive; missing keys default identically in code, but the
        # admin settings UI reads the stored payload.
        op.execute(
            """
            UPDATE system_setting
               SET value = value || '{"auto_checkin": true, "auto_checkin_minutes": 15}'::jsonb,
                   updated_at = NOW()
             WHERE key = 'timesheet'
            """
        )


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.drop_index("ux_checkin_prompt_pending", table_name="checkin_prompt")
        op.drop_index("ix_checkin_prompt_user_created", table_name="checkin_prompt")
        op.drop_index("ix_checkin_prompt_state", table_name="checkin_prompt")
        op.drop_index("ix_checkin_prompt_topic_id", table_name="checkin_prompt")
        op.drop_index("ix_checkin_prompt_user_id", table_name="checkin_prompt")
        op.drop_table("checkin_prompt")
        op.drop_index("ix_time_entry_topic_id", table_name="time_entry")
        op.drop_constraint("fk_time_entry_topic", "time_entry", type_="foreignkey")
        op.drop_column("time_entry", "topic_id")
