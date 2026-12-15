"""scheduled_message + agent_scheduled_job — Sprinty & chat scheduling

Revision ID: b7c8d9e0f1a2
Revises: a1b2c3d4e5f6
Create Date: 2026-11-16 10:00:00.000000

"""
import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from advanced_alchemy.types import GUID, DateTimeUTC
from sqlalchemy import Text  # pyright: ignore  # noqa: F401
from sqlalchemy.dialects.postgresql import JSONB

if TYPE_CHECKING:
    from collections.abc import Sequence  # pyright: ignore

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "b7c8d9e0f1a2"
down_revision = "a1b2c3d4e5f6"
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
        "scheduled_message",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("topic_id", sa.GUID(length=16), nullable=False),
        sa.Column("author_id", sa.GUID(length=16), nullable=False),
        sa.Column("created_by_id", sa.GUID(length=16), nullable=True),
        sa.Column("sender_type", sa.String(length=20), nullable=False),
        sa.Column("content", Text(), nullable=False),
        sa.Column("scheduled_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("recurrence", sa.String(length=20), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("sent_message_id", sa.GUID(length=16), nullable=True),
        sa.Column("sent_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("error", Text(), nullable=True),
        sa.Column("run_count", sa.Integer(), nullable=False),
        # Advanced Alchemy sentinel — the mapper always SELECTs it.
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["author_id"], ["user_account.id"], name=op.f("fk_scheduled_message_author_id_user_account"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by_id"], ["user_account.id"], name=op.f("fk_scheduled_message_created_by_id_user_account"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["sent_message_id"], ["message.id"], name=op.f("fk_scheduled_message_sent_message_id_message"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["topic_id"], ["topic.id"], name=op.f("fk_scheduled_message_topic_id_topic"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_scheduled_message")),
    )
    with op.batch_alter_table("scheduled_message", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_scheduled_message_topic_id"), ["topic_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_scheduled_message_author_id"), ["author_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_scheduled_message_status"), ["status"], unique=False)
        batch_op.create_index("ix_scheduled_message_due", ["status", "scheduled_at"], unique=False)

    op.create_table(
        "agent_scheduled_job",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("topic_id", sa.GUID(length=16), nullable=False),
        sa.Column("requester_id", sa.GUID(length=16), nullable=False),
        sa.Column("created_by_id", sa.GUID(length=16), nullable=True),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("prompt", Text(), nullable=True),
        sa.Column("tool_name", sa.String(length=100), nullable=True),
        sa.Column("tool_args", JSONB(), nullable=False),
        sa.Column("scheduled_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("recurrence", sa.String(length=20), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("result", Text(), nullable=True),
        sa.Column("error", Text(), nullable=True),
        sa.Column("last_run_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("run_count", sa.Integer(), nullable=False),
        # Advanced Alchemy sentinel — the mapper always SELECTs it.
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["created_by_id"], ["user_account.id"], name=op.f("fk_agent_scheduled_job_created_by_id_user_account"), ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["requester_id"], ["user_account.id"], name=op.f("fk_agent_scheduled_job_requester_id_user_account"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["topic_id"], ["topic.id"], name=op.f("fk_agent_scheduled_job_topic_id_topic"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_scheduled_job")),
    )
    with op.batch_alter_table("agent_scheduled_job", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_agent_scheduled_job_topic_id"), ["topic_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_scheduled_job_requester_id"), ["requester_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_agent_scheduled_job_status"), ["status"], unique=False)
        batch_op.create_index("ix_agent_scheduled_job_due", ["status", "scheduled_at"], unique=False)


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    with op.batch_alter_table("agent_scheduled_job", schema=None) as batch_op:
        batch_op.drop_index("ix_agent_scheduled_job_due")
        batch_op.drop_index(batch_op.f("ix_agent_scheduled_job_status"))
        batch_op.drop_index(batch_op.f("ix_agent_scheduled_job_requester_id"))
        batch_op.drop_index(batch_op.f("ix_agent_scheduled_job_topic_id"))
    op.drop_table("agent_scheduled_job")

    with op.batch_alter_table("scheduled_message", schema=None) as batch_op:
        batch_op.drop_index("ix_scheduled_message_due")
        batch_op.drop_index(batch_op.f("ix_scheduled_message_status"))
        batch_op.drop_index(batch_op.f("ix_scheduled_message_author_id"))
        batch_op.drop_index(batch_op.f("ix_scheduled_message_topic_id"))
    op.drop_table("scheduled_message")


def data_upgrades() -> None:
    """data upgrade migrations go here."""
    pass


def data_downgrades() -> None:
    """data downgrade migrations go here."""
    pass
