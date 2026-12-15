"""Classroom edition — class_session, classroom_attendance, classroom_quiz,
classroom_quiz_question, classroom_quiz_attempt, classroom_score_ledger.

Revision ID: a8b9c0d1e2f3
Revises: c9d0e1f2a3b5
Create Date: 2026-12-05 13:00:00.000000

Additive schema only (Edition Module Contract): FKs point AT core tables
(stream, user_account); no core table is altered. Every table carries
sa_orm_sentinel.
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
revision = "a8b9c0d1e2f3"
down_revision = "c9d0e1f2a3b5"
branch_labels = None
depends_on = None

_TS = lambda **kw: sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True)  # noqa: E731 — appended per table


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
        "class_session",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("stream_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=True),
        sa.Column("starts_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("recurrence", sa.String(length=20), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="scheduled"),
        sa.Column("opened_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("recorded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("recording_attachment_id", sa.String(length=36), nullable=True),
        sa.Column("summary_message_id", sa.String(length=36), nullable=True),
        sa.Column("host_id", sa.UUID(), nullable=True),
        sa.Column("meta", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["stream_id"], ["stream.id"], name=op.f("fk_class_session_stream_id_stream"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["host_id"], ["user_account.id"], name=op.f("fk_class_session_host_id_user_account"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_class_session")),
    )
    op.create_index("ix_class_session_stream_starts", "class_session", ["stream_id", "starts_at"], unique=False)

    op.create_table(
        "classroom_attendance",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("joined_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("left_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("source", sa.String(length=10), nullable=False, server_default="calls"),
        sa.Column("late", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("attended", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("meta", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["class_session.id"], name=op.f("fk_classroom_attendance_session_id_class_session"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["user_account.id"], name=op.f("fk_classroom_attendance_user_id_user_account"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_classroom_attendance")),
    )
    op.create_index("ix_classroom_attendance_session_user", "classroom_attendance", ["session_id", "user_id"], unique=True)

    op.create_table(
        "classroom_quiz",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="draft"),
        sa.Column("opened_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("auto_close_seconds", sa.Integer(), nullable=True),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["class_session.id"], name=op.f("fk_classroom_quiz_session_id_class_session"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["created_by"], ["user_account.id"], name=op.f("fk_classroom_quiz_created_by_user_account"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_classroom_quiz")),
    )
    op.create_index("ix_classroom_quiz_session", "classroom_quiz", ["session_id"], unique=False)

    op.create_table(
        "classroom_quiz_question",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("quiz_id", sa.UUID(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt", Text(), nullable=False),
        sa.Column("options", JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("correct_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("points", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["quiz_id"], ["classroom_quiz.id"], name=op.f("fk_classroom_quiz_question_quiz_id_classroom_quiz"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_classroom_quiz_question")),
    )
    op.create_index("ix_classroom_quiz_question_quiz", "classroom_quiz_question", ["quiz_id"], unique=False)

    op.create_table(
        "classroom_quiz_attempt",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("question_id", sa.UUID(), nullable=False),
        sa.Column("student_id", sa.UUID(), nullable=False),
        sa.Column("answer_index", sa.Integer(), nullable=False, server_default="-1"),
        sa.Column("correct", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("answered_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["question_id"], ["classroom_quiz_question.id"], name=op.f("fk_classroom_quiz_attempt_question_id_classroom_quiz_question"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["user_account.id"], name=op.f("fk_classroom_quiz_attempt_student_id_user_account"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_classroom_quiz_attempt")),
    )
    op.create_index("ix_classroom_quiz_attempt_q_student", "classroom_quiz_attempt", ["question_id", "student_id"], unique=True)

    op.create_table(
        "classroom_score_ledger",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("session_id", sa.UUID(), nullable=False),
        sa.Column("student_id", sa.UUID(), nullable=False),
        sa.Column("question_id", sa.UUID(), nullable=True),
        sa.Column("points", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("max_points", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("reason", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("graded_by", sa.UUID(), nullable=True),
        sa.Column("supersedes_id", sa.UUID(), nullable=True),
        sa.Column("meta", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["session_id"], ["class_session.id"], name=op.f("fk_classroom_score_ledger_session_id_class_session"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["student_id"], ["user_account.id"], name=op.f("fk_classroom_score_ledger_student_id_user_account"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["graded_by"], ["user_account.id"], name=op.f("fk_classroom_score_ledger_graded_by_user_account"), ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_classroom_score_ledger")),
    )
    op.create_index("ix_classroom_score_ledger_session_student", "classroom_score_ledger", ["session_id", "student_id"], unique=False)


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    op.drop_table("classroom_score_ledger")
    op.drop_table("classroom_quiz_attempt")
    op.drop_table("classroom_quiz_question")
    op.drop_table("classroom_quiz")
    op.drop_table("classroom_attendance")
    op.drop_table("class_session")


def data_upgrades() -> None:
    """Data upgrades go here."""


def data_downgrades() -> None:
    """Data downgrades go here."""
