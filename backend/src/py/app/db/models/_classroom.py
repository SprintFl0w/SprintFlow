"""Classroom edition models (2026-12 consolidation).

A CLASS IS A LESSON TOPIC — no parallel session entity. The core Topic
stays the single source of truth (materials, chat, homework, assignees);
this module only adds what the core genuinely lacks:

- ``ClassroomLesson``: the 1:1 extension row on a lesson topic carrying
  the MEETING TIME. Attendance + quizzes anchor here.
- ``Attendance``: per-student presence span derived from the lesson's
  OWN call room (``sf-topic-{id}``) joins/leaves.
- ``Quiz``/``QuizQuestion``/``QuizAttempt``: the live quiz runner keyed
  to the lesson.
- ``ScoreLedger``: the append-only gradebook.

Additive schema only (Edition Module Contract): FKs point AT core
entities — nothing here is referenced BY core tables. Every table carries
the ``sa_orm_sentinel`` column (the mapper always SELECTs it; missing =
500 on first read). UUID columns are native ``sa.UUID()`` — asyncpg
returns ``uuid.UUID`` objects; key dicts by ``str(...)``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from advanced_alchemy.types import DateTimeUTC
from sqlalchemy import Boolean, Float, ForeignKey, Index, Integer, Numeric, String, Text, UUID as SA_UUID
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from advanced_alchemy.base import UUIDAuditBase


class ClassroomLesson(UUIDAuditBase):
    """The meeting schedule of ONE lesson topic (1:1 via unique FK).

    The lesson topic owns everything else (title via ``subject``,
    materials via attachments, homework via subtasks); this row exists
    only so the board can show/sort "10:00 AM" and attendance has a time
    anchor. ``ends_at`` is the planned meeting end (default +1h).
    """

    __tablename__ = "classroom_lesson"
    __table_args__ = (
        Index("ix_classroom_lesson_starts", "starts_at"),
        Index("uq_classroom_lesson_topic", "topic_id", unique=True),
        {"comment": "Classroom edition: lesson meeting time (topic extension)"},
    )

    topic_id: Mapped[str] = mapped_column(
        SA_UUID, ForeignKey("topic.id", ondelete="CASCADE"), nullable=False, index=True
    )
    starts_at: Mapped[datetime] = mapped_column(DateTimeUTC(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTimeUTC(timezone=True), nullable=True)


class Attendance(UUIDAuditBase):
    """One student's presence span within ONE LESSON.

    Derived from joins/leaves in the lesson's own call room
    (``sf-topic-{id}``); lecturers may add manual rows (``source``
    distinguishes them). Duration is computed, never stored —
    ``left_at − joined_at``. Unique per (lesson, student) — re-joins
    update the span (earliest join wins, latest leave wins).
    """

    __tablename__ = "classroom_attendance"
    __table_args__ = (
        Index("ix_classroom_attendance_topic_user", "topic_id", "user_id", unique=True),
        {"comment": "Classroom edition: per-student presence span"},
    )

    topic_id: Mapped[str] = mapped_column(
        SA_UUID, ForeignKey("topic.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[str] = mapped_column(
        SA_UUID, ForeignKey("user_account.id", ondelete="CASCADE"), nullable=False, index=True
    )
    joined_at: Mapped[datetime] = mapped_column(DateTimeUTC(timezone=True), nullable=False)
    left_at: Mapped[datetime | None] = mapped_column(DateTimeUTC(timezone=True), nullable=True)
    source: Mapped[str] = mapped_column(String(10), nullable=False, default="calls")
    """calls | manual"""
    late: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    """Joined after the late-grace window past the lesson's starts_at."""
    attended: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    """Duration ≥ min_attendance_ratio of the lesson window (evaluated at room end)."""
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


class Quiz(UUIDAuditBase):
    """A quiz launched within a LESSON (one live at a time per lesson)."""

    __tablename__ = "classroom_quiz"
    __table_args__ = (
        Index("ix_classroom_quiz_topic", "topic_id"),
        {"comment": "Classroom edition: quiz launched in a lesson"},
    )

    topic_id: Mapped[str] = mapped_column(
        SA_UUID, ForeignKey("topic.id", ondelete="CASCADE"), nullable=False, index=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    created_by: Mapped[str | None] = mapped_column(
        SA_UUID, ForeignKey("user_account.id", ondelete="SET NULL"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(12), nullable=False, default="draft")
    """draft | live | closed"""
    opened_at: Mapped[datetime | None] = mapped_column(DateTimeUTC(timezone=True), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTimeUTC(timezone=True), nullable=True)
    auto_close_seconds: Mapped[int | None] = mapped_column(Integer, nullable=True)
    """When set, the close job closes the quiz this many seconds after open."""


class QuizQuestion(UUIDAuditBase):
    """One question of a quiz. ``correct_index`` is lecturer-only data —
    it must NEVER ride a payload delivered to students."""

    __tablename__ = "classroom_quiz_question"
    __table_args__ = (
        Index("ix_classroom_quiz_question_quiz", "quiz_id"),
        {"comment": "Classroom edition: quiz question"},
    )

    quiz_id: Mapped[str] = mapped_column(
        SA_UUID, ForeignKey("classroom_quiz.id", ondelete="CASCADE"), nullable=False, index=True
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    options: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, default=list)
    """Ordered list of strings — the student-visible choices."""
    correct_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    points: Mapped[int] = mapped_column(Integer, nullable=False, default=10)


class QuizAttempt(UUIDAuditBase):
    """A student's answer to one question. Unique per (question, student)
    — a re-answer UPDATES this row before grading closes (last attempt
    wins), but never after the quiz closes."""

    __tablename__ = "classroom_quiz_attempt"
    __table_args__ = (
        Index("ix_classroom_quiz_attempt_q_student", "question_id", "student_id", unique=True),
        {"comment": "Classroom edition: student answer to one question"},
    )

    question_id: Mapped[str] = mapped_column(
        SA_UUID, ForeignKey("classroom_quiz_question.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        SA_UUID, ForeignKey("user_account.id", ondelete="CASCADE"), nullable=False, index=True
    )
    answer_index: Mapped[int] = mapped_column(Integer, nullable=False, default=-1)
    correct: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    answered_at: Mapped[datetime] = mapped_column(DateTimeUTC(timezone=True), nullable=False)


class ScoreLedger(UUIDAuditBase):
    """The classroom GRADEBOOK — append-only by contract.

    NEVER the gamification ``points`` (participation currency): grades are
    academic records with different immutability. Corrections/grading
    changes INSERT a new row superseding the earlier one (``supersedes``);
    nothing here is ever updated or deleted. Reads resolve the latest row
    per (lesson, student, question) chain.
    """

    __tablename__ = "classroom_score_ledger"
    __table_args__ = (
        Index("ix_classroom_score_ledger_topic_student", "topic_id", "student_id"),
        {"comment": "Classroom edition: append-only gradebook"},
    )

    topic_id: Mapped[str] = mapped_column(
        SA_UUID, ForeignKey("topic.id", ondelete="CASCADE"), nullable=False, index=True
    )
    student_id: Mapped[str] = mapped_column(
        SA_UUID, ForeignKey("user_account.id", ondelete="CASCADE"), nullable=False, index=True
    )
    question_id: Mapped[str | None] = mapped_column(SA_UUID, nullable=True)
    """None for attendance/participation rows."""
    points: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False, default=0)
    max_points: Mapped[float] = mapped_column(Numeric(8, 2), nullable=False, default=0)
    reason: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    """quiz_correct | quiz_incorrect | attendance | manual_grade | correction"""
    graded_by: Mapped[str | None] = mapped_column(
        SA_UUID, ForeignKey("user_account.id", ondelete="SET NULL"), nullable=True
    )
    supersedes_id: Mapped[str | None] = mapped_column(SA_UUID, nullable=True)
    """The ledger row this row replaces (None for first gradings)."""
    meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


__all__ = [
    "Attendance",
    "ClassroomLesson",
    "Quiz",
    "QuizAttempt",
    "QuizQuestion",
    "ScoreLedger",
]
