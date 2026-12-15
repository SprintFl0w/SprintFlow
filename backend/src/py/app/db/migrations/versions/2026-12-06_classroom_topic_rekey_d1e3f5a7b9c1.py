"""Classroom consolidation: class = lesson topic (2026-12-06).

Kills the parallel ``class_session`` entity per the user decision — a
class IS a lesson topic now. Everything re-keys to ``topic.id``:

- NEW ``classroom_lesson``: the 1:1 extension row on a lesson topic
  carrying the MEETING TIME (``starts_at``/``ends_at``). The topic
  itself stays the single source of truth (materials, chat, homework);
  this row only holds the schedule + is the attendance anchor.
- ``classroom_attendance``: ``session_id`` → ``topic_id`` (the lesson's
  own call room ``sf-topic-{id}`` is the attendance source).
- ``classroom_quiz``: ``session_id`` → ``topic_id`` (quizzes anchor to
  the lesson they test).
- ``classroom_score_ledger``: ``session_id`` → ``topic_id``.

``class_session`` is dropped. It never shipped to any classroom-enabled
deployment (prod runs default/enterprise; the dev container's rows are
test junk), so the data loss is intentional and zero.

Every table keeps ``sa_orm_sentinel`` (mapper requirement).
"""

revision = "d1e3f5a7b9c1"
down_revision = "a8b9c0d1e2f3"

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB


def _table_exists(conn, name: str) -> bool:
    from sqlalchemy import text

    row = conn.execute(
        text("SELECT to_regclass(:r)"), {"r": f"public.{name}"}
    ).scalar()
    return row is not None


def _audit_columns() -> list[sa.Column]:
    """created_at/updated_at — UUIDAuditBase always SELECTs them."""
    return [
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    ]


def upgrade() -> None:
    conn = op.get_bind()
    # ── 1. drop the parallel entity + its dependents (they are rebuilt
    #       topic-keyed below). Guarded: dev databases may never have run
    #       a8b9c0d1e2f3, so none of these tables may exist. ──────────────
    for table in (
        "classroom_score_ledger",
        "classroom_quiz_attempt",
        "classroom_quiz_question",
        "classroom_quiz",
        "classroom_attendance",
        "class_session",
    ):
        if _table_exists(conn, table):
            op.execute(f'DROP TABLE IF EXISTS "{table}" CASCADE')

    # ── 2. the lesson extension (1:1 with a lesson topic, unique FK) ─────
    op.create_table(
        "classroom_lesson",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("topic_id", sa.UUID(), sa.ForeignKey("topic.id", ondelete="CASCADE"), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
    )
    op.create_index("ix_classroom_lesson_starts", "classroom_lesson", ["starts_at"])
    op.create_index("uq_classroom_lesson_topic", "classroom_lesson", ["topic_id"], unique=True)

    # ── 3. attendance + quiz + ledger re-key to the topic ────────────────
    op.create_table(
        "classroom_attendance",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("topic_id", sa.UUID(), sa.ForeignKey("topic.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("user_id", sa.UUID(), sa.ForeignKey("user_account.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("source", sa.String(10), nullable=False, server_default="calls"),
        sa.Column("late", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("attended", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("meta", JSONB(), nullable=False, server_default="{}"),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        *_audit_columns(),
        sa.UniqueConstraint("topic_id", "user_id", name="uq_classroom_attendance_topic_user"),
    )
    op.create_index("ix_classroom_attendance_topic_user", "classroom_attendance", ["topic_id", "user_id"], unique=True)

    op.create_table(
        "classroom_quiz",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("topic_id", sa.UUID(), sa.ForeignKey("topic.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("user_account.id", ondelete="SET NULL"), nullable=True),
        sa.Column("status", sa.String(12), nullable=False, server_default="draft"),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("auto_close_seconds", sa.Integer(), nullable=True),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        *_audit_columns(),
    )
    op.create_index("ix_classroom_quiz_topic", "classroom_quiz", ["topic_id"])

    # quiz_question / quiz_attempt keep their shape (they hang off the quiz)
    # — recreated untouched below only because their parents were dropped.
    op.create_table(
        "classroom_quiz_question",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("quiz_id", sa.UUID(), sa.ForeignKey("classroom_quiz.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("prompt", sa.Text(), nullable=False),
        sa.Column("options", JSONB(), nullable=False, server_default="[]"),
        sa.Column("correct_index", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("points", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        *_audit_columns(),
    )
    op.create_index("ix_classroom_quiz_question_quiz", "classroom_quiz_question", ["quiz_id"])

    op.create_table(
        "classroom_quiz_attempt",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("question_id", sa.UUID(), sa.ForeignKey("classroom_quiz_question.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("student_id", sa.UUID(), sa.ForeignKey("user_account.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("answer_index", sa.Integer(), nullable=False, server_default="-1"),
        sa.Column("correct", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        *_audit_columns(),
        sa.UniqueConstraint("question_id", "student_id", name="uq_classroom_quiz_attempt_q_student"),
    )
    op.create_index("ix_classroom_quiz_attempt_q_student", "classroom_quiz_attempt", ["question_id", "student_id"], unique=True)

    op.create_table(
        "classroom_score_ledger",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("topic_id", sa.UUID(), sa.ForeignKey("topic.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("student_id", sa.UUID(), sa.ForeignKey("user_account.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("question_id", sa.UUID(), nullable=True),
        sa.Column("points", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("max_points", sa.Numeric(8, 2), nullable=False, server_default="0"),
        sa.Column("reason", sa.String(120), nullable=False, server_default=""),
        sa.Column("graded_by", sa.UUID(), sa.ForeignKey("user_account.id", ondelete="SET NULL"), nullable=True),
        sa.Column("supersedes_id", sa.UUID(), nullable=True),
        sa.Column("meta", JSONB(), nullable=False, server_default="{}"),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        *_audit_columns(),
    )
    op.create_index("ix_classroom_score_ledger_topic_student", "classroom_score_ledger", ["topic_id", "student_id"])


def downgrade() -> None:
    # Best-effort reverse: recreate the session-keyed shape (data lost).
    op.create_table(
        "class_session",
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column("stream_id", sa.UUID(), sa.ForeignKey("stream.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recurrence", sa.String(20), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="scheduled"),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recorded", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("recording_attachment_id", sa.UUID(), nullable=True),
        sa.Column("summary_message_id", sa.UUID(), nullable=True),
        sa.Column("host_id", sa.UUID(), sa.ForeignKey("user_account.id", ondelete="SET NULL"), nullable=True),
        sa.Column("meta", JSONB(), nullable=False, server_default="{}"),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
    )
    op.create_index("ix_class_session_stream_starts", "class_session", ["stream_id", "starts_at"])
    # (attendance/quiz/ledger are not rebuilt here — the downgrade path is
    # for architecture reversions, not data restoration.)
