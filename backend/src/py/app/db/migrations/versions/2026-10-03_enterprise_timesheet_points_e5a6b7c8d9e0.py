"""EnterpriseFlow: time_entry + points_award + timesheet setting

Timesheet & mild gamification:

- ``time_entry`` — one work period per user: opens at check-in, closes at
  check-out (manual, or automatic when the entry runs over ``max_hours``
  AND the user has been inactive for ``idle_minutes``). Carries the
  activity telemetry (``active_seconds`` / ``pulses``) accumulated via
  client heartbeats.
- ``points_award`` — the gamification ledger. Sprint completions award
  ``completed_tasks * points_per_task`` per assignee, idempotent per
  (sprint, user) via ``idempotency_key``.
- Seeds ``system_setting['timesheet']`` with the defaults so an upgrade
  changes nothing until a superuser tunes the knobs.

Revision ID: e5a6b7c8d9e0
Revises: d7e8f9a0b1c2
Create Date: 2026-10-03 09:00:00.000000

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
revision = "e5a6b7c8d9e0"
down_revision = "d7e8f9a0b1c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.create_table(
            "time_entry",
            sa.Column("user_id", sa.GUID(), nullable=False),
            sa.Column("check_in_at", sa.DateTimeUTC(timezone=True), nullable=False),
            sa.Column("check_out_at", sa.DateTimeUTC(timezone=True), nullable=True),
            sa.Column("source", sa.String(length=20), nullable=False),
            sa.Column("close_reason", sa.String(length=30), nullable=True),
            sa.Column("last_activity_at", sa.DateTimeUTC(timezone=True), nullable=True),
            sa.Column("active_seconds", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("pulses", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("note", sa.String(length=280), nullable=True),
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
                name="fk_time_entry_user",
                ondelete="CASCADE",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_time_entry"),
        )
        op.create_index("ix_time_entry_user_id", "time_entry", ["user_id"])
        op.create_index(
            "ix_time_entry_user_check_in", "time_entry", ["user_id", "check_in_at"]
        )
        op.create_index("ix_time_entry_last_activity", "time_entry", ["last_activity_at"])
        # At most ONE open entry per user (double-submit / two-tab races).
        op.create_index(
            "ux_time_entry_open",
            "time_entry",
            ["user_id"],
            unique=True,
            postgresql_where=sa.text("check_out_at IS NULL"),
        )

        op.create_table(
            "points_award",
            sa.Column("user_id", sa.GUID(), nullable=False),
            sa.Column("points", sa.Integer(), nullable=False),
            sa.Column("reason", sa.String(length=50), nullable=False),
            sa.Column("sprint_id", sa.GUID(), nullable=True),
            sa.Column("topic_count", sa.Integer(), nullable=True),
            sa.Column("idempotency_key", sa.String(length=140), nullable=True),
            sa.Column("awarded_by_id", sa.GUID(), nullable=True),
            sa.Column("id", sa.GUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
            sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
            sa.Column("created_at", sa.DateTimeUTC(), nullable=False),
            sa.Column("updated_at", sa.DateTimeUTC(), nullable=False),
            sa.ForeignKeyConstraint(
                ["user_id"],
                ["user_account.id"],
                name="fk_points_award_user",
                ondelete="CASCADE",
            ),
            sa.ForeignKeyConstraint(
                ["sprint_id"],
                ["sprint.id"],
                name="fk_points_award_sprint",
                ondelete="SET NULL",
            ),
            sa.ForeignKeyConstraint(
                ["awarded_by_id"],
                ["user_account.id"],
                name="fk_points_award_awarded_by",
                ondelete="SET NULL",
            ),
            sa.PrimaryKeyConstraint("id", name="pk_points_award"),
        )
        op.create_index("ix_points_award_user_id", "points_award", ["user_id"])
        op.create_index(
            "ix_points_award_user_created", "points_award", ["user_id", "created_at"]
        )
        op.create_index("ix_points_award_reason", "points_award", ["reason"])
        op.create_index(
            "ux_points_award_idempotency",
            "points_award",
            ["idempotency_key"],
            unique=True,
            postgresql_where=sa.text("idempotency_key IS NOT NULL"),
        )

        # Seed the timesheet policy so an upgrade is a no-op behaviourally.
        op.execute(
            """
            INSERT INTO system_setting (id, created_at, updated_at, key, value, description)
            VALUES (gen_random_uuid(), NOW(), NOW(), 'timesheet',
                    '{"auto_checkout": true, "max_hours": 8, "idle_minutes": 30,
                      "count_idle_time": false, "points_per_task": 10}'::jsonb,
                    'Timesheet + gamification policy (superuser managed).')
            """
        )


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.drop_index("ux_points_award_idempotency", table_name="points_award")
        op.drop_index("ix_points_award_reason", table_name="points_award")
        op.drop_index("ix_points_award_user_created", table_name="points_award")
        op.drop_index("ix_points_award_user_id", table_name="points_award")
        op.drop_table("points_award")
        op.drop_index("ux_time_entry_open", table_name="time_entry")
        op.drop_index("ix_time_entry_last_activity", table_name="time_entry")
        op.drop_index("ix_time_entry_user_check_in", table_name="time_entry")
        op.drop_index("ix_time_entry_user_id", table_name="time_entry")
        op.drop_table("time_entry")
