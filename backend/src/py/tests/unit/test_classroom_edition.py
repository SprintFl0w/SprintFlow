"""Classroom edition — policy, lessons, attendance, quiz + score ledger.

Edition Module Contract checks (docs/EDITIONS.md §1):
- the module is INERT while disabled (default): settings default False.
- a class IS a lesson topic: the schedule lives on the classroom_lesson
  extension row (1:1, keyed by topic_id).
- attendance spans derive lateness/attended from policy knobs, keyed to
  the lesson topic.
- the score ledger is append-only: grading inserts once (idempotent),
  corrections supersede, gamification points are never touched.
- quiz privacy: correct_index never appears in the student view.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db import models as m
from app.domain.classroom.policy import (
    classroom_enabled,
    get_classroom_settings,
    set_classroom_settings,
)
from app.domain.classroom.services.attendance import AttendanceService
from app.domain.classroom.services.quizzes import QuizError, QuizService

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.anyio


async def _stream(session: AsyncSession) -> m.Stream:
    stream = m.Stream(
        id=str(uuid4()),
        name=f"class-{uuid4().hex[:8]}",
        slug=f"class-{uuid4().hex[:8]}",
        mode="project",
    )
    session.add(stream)
    await session.commit()
    return stream


async def _user(session: AsyncSession, **kw) -> m.User:
    now = datetime.now(UTC)
    user = m.User(
        id=str(uuid4()),
        email=f"u{uuid4().hex[:8]}@example.com",
        name="Classroom Tester",
        username=f"u{uuid4().hex[:8]}",
        hashed_password="x",
        is_active=True,
        is_verified=True,
        verified_at=now.date(),
        joined_at=now.date(),
        last_seen_at=now,
        **kw,
    )
    session.add(user)
    await session.commit()
    return user


async def _lesson(session: AsyncSession, stream: m.Stream, *, starts_at: datetime | None = None) -> m.Topic:
    """A lesson topic + its classroom_lesson schedule row (the class)."""
    now = datetime.now(UTC)
    host = await _user(session)
    topic = m.Topic(
        id=str(uuid4()),
        stream_id=stream.id,
        subject=f"⬜ Lesson {uuid4().hex[:6]}",
        topic_type="task",
        reporter_id=host.id,
    )
    session.add(topic)
    await session.flush()
    session.add(
        m.ClassroomLesson(
            topic_id=str(topic.id),
            starts_at=starts_at or now,
            ends_at=(starts_at or now) + timedelta(hours=1),
        )
    )
    await session.commit()
    return topic


# ── policy: inert by default ─────────────────────────────────────────────


async def test_module_inert_by_default(session: AsyncSession) -> None:
    assert await classroom_enabled(session) is False
    settings = await get_classroom_settings(session)
    assert settings.enabled is False
    assert settings.for_stream(str(uuid4())).enabled is False


async def test_policy_patch_and_stream_override(session: AsyncSession) -> None:
    stream = await _stream(session)
    await set_classroom_settings(
        session,
        {"enabled": True, "late_grace_minutes": 15, "stream_overrides": {stream.id: {"late_grace_minutes": 2}}},
    )
    settings = await get_classroom_settings(session)
    assert settings.enabled is True
    assert settings.late_grace_minutes == 15
    # stream override wins field-by-field
    scoped = settings.for_stream(stream.id)
    assert scoped.late_grace_minutes == 2
    other = settings.for_stream(str(uuid4()))
    assert scoped.enabled is True
    assert other.late_grace_minutes == 15


# ── attendance (keyed to the lesson topic) ───────────────────────────────


async def test_attendance_late_and_ratio(session: AsyncSession) -> None:
    stream = await _stream(session)
    await set_classroom_settings(session, {"enabled": True, "late_grace_minutes": 5, "min_attendance_ratio": 0.5})
    now = datetime.now(UTC)
    lesson = await _lesson(session, stream, starts_at=now)

    svc_a = AttendanceService(session=session)
    punctual = await _user(session)
    late_user = await _user(session)

    # punctual: joins at start, leaves at end → attended
    await svc_a.record_join(str(lesson.id), punctual.id, when=now)
    await svc_a.record_leave(str(lesson.id), punctual.id, when=now + timedelta(hours=1))
    # late: joins 20 min late, leaves at end → attended but late
    await svc_a.record_join(str(lesson.id), late_user.id, when=now + timedelta(minutes=20))
    await svc_a.record_leave(str(lesson.id), late_user.id, when=now + timedelta(hours=1))
    # skimmer: 1-minute span → NOT attended
    skimmer = await _user(session)
    await svc_a.record_join(str(lesson.id), skimmer.id, when=now + timedelta(minutes=1))
    await svc_a.record_leave(str(lesson.id), skimmer.id, when=now + timedelta(minutes=2))

    stats = await svc_a.finalize_lesson(str(lesson.id), ended_at=now + timedelta(hours=1))
    assert stats["students"] == 3

    rows = {
        str(r.user_id): r
        for r in (await session.execute(select(m.Attendance).where(m.Attendance.topic_id == str(lesson.id)))).scalars().all()
    }
    assert rows[str(punctual.id)].attended is True
    assert rows[str(punctual.id)].late is False
    assert rows[str(late_user.id)].attended is True
    assert rows[str(late_user.id)].late is True
    assert rows[str(skimmer.id)].attended is False


async def test_attendance_upsert_earliest_join_wins(session: AsyncSession) -> None:
    stream = await _stream(session)
    await set_classroom_settings(session, {"enabled": True, "late_grace_minutes": 5})
    now = datetime.now(UTC)
    lesson = await _lesson(session, stream, starts_at=now)
    svc = AttendanceService(session=session)
    student = await _user(session)

    # a re-join never moves the earliest join (late flag is computed once)
    await svc.record_join(str(lesson.id), student.id, when=now)
    await svc.record_join(str(lesson.id), student.id, when=now + timedelta(minutes=30))
    rows = (await session.execute(select(m.Attendance).where(m.Attendance.topic_id == str(lesson.id)))).scalars().all()
    assert len(rows) == 1
    assert rows[0].late is False
    assert rows[0].joined_at == now


# ── quiz + ledger (anchored to the lesson) ───────────────────────────────


async def _quiz_ready(session: AsyncSession):
    stream = await _stream(session)
    await set_classroom_settings(session, {"enabled": True})
    now = datetime.now(UTC)
    lesson = await _lesson(session, stream, starts_at=now)
    svc_q = QuizService(session=session)
    lecturer = await _user(session)
    students = [await _user(session) for _ in range(2)]
    quiz = await svc_q.create_quiz(
        topic_id=lesson.id,
        title="Chapter 1",
        questions=[
            {"prompt": "2+2?", "options": ["3", "4"], "correct_index": 1, "points": 10},
            {"prompt": "Sky?", "options": ["blue", "red"], "correct_index": 0, "points": 5},
        ],
        created_by=lecturer.id,
    )
    return lesson, quiz, lecturer, students, svc_q


async def test_quiz_lifecycle_and_ledger_append_only(session: AsyncSession) -> None:
    lesson, quiz, lecturer, students, svc_q = await _quiz_ready(session)

    # answer while live
    await svc_q.open_quiz(quiz.id, actor_id=lecturer.id)
    qs = (
        await session.execute(
            select(m.QuizQuestion).where(m.QuizQuestion.quiz_id == quiz.id).order_by(m.QuizQuestion.position)
        )
    ).scalars().all()
    q1, q2 = qs[0], qs[1]
    await svc_q.submit_answer(question_id=q1.id, student_id=students[0].id, answer_index=1)  # correct
    await svc_q.submit_answer(question_id=q2.id, student_id=students[0].id, answer_index=1)  # wrong
    await svc_q.submit_answer(question_id=q1.id, student_id=students[1].id, answer_index=0)  # wrong

    result = await svc_q.close_quiz(quiz.id, actor_id=lecturer.id)
    assert result["graded"] == 3

    ledger = (await session.execute(select(m.ScoreLedger).where(m.ScoreLedger.topic_id == str(lesson.id)))).scalars().all()
    assert len(ledger) == 3  # one row per attempt — appended, never updated

    # re-close is a no-op (idempotent, no duplicate rows)
    result2 = await svc_q.close_quiz(quiz.id, actor_id=lecturer.id)
    assert result2["graded"] == 0
    ledger2 = (await session.execute(select(m.ScoreLedger).where(m.ScoreLedger.topic_id == str(lesson.id)))).scalars().all()
    assert len(ledger2) == 3

    # the correct answer earned full points; wrong ones zero
    by_student: dict[str, float] = {}
    for r in ledger2:
        by_student.setdefault(str(r.student_id), 0.0)
        by_student[str(r.student_id)] += float(r.points)
    assert by_student[str(students[0].id)] == 10.0  # q1 correct + q2 wrong
    assert by_student[str(students[1].id)] == 0.0

    # gamification points untouched
    from sqlalchemy import func as fn

    count = (await session.execute(select(fn.count()).select_from(m.PointsAward))).scalar()
    assert count == 0


async def test_student_view_hides_correct_index(session: AsyncSession) -> None:
    lesson, quiz, lecturer, students, svc_q = await _quiz_ready(session)
    await svc_q.open_quiz(quiz.id, actor_id=lecturer.id)
    view = await svc_q.student_view(quiz.id, students[0].id)
    import json

    blob = json.dumps(view)
    assert "correct_index" not in blob
    assert "correct" not in blob  # verdicts hidden while live
    assert all(q["options"] for q in view["questions"])

    # lecturer view HAS the answers + tally
    lview = await svc_q.lecturer_view(quiz.id)
    assert lview["questions"][0]["correct_index"] == 1


async def test_quiz_rejects_bad_questions(session: AsyncSession) -> None:
    stream = await _stream(session)
    now = datetime.now(UTC)
    lesson = await _lesson(session, stream, starts_at=now)
    svc = QuizService(session=session)
    author = await _user(session)
    with pytest.raises(QuizError, match="at least one"):
        await svc.create_quiz(
            topic_id=lesson.id,
            title="empty",
            questions=[],
            created_by=author.id,
        )
    with pytest.raises(QuizError, match="correct index"):
        await svc.create_quiz(
            topic_id=lesson.id,
            title="bad",
            questions=[{"prompt": "x", "options": ["a", "b"], "correct_index": 9}],
            created_by=author.id,
        )


async def test_quiz_list_for_lesson(session: AsyncSession) -> None:
    lesson, quiz, lecturer, students, svc_q = await _quiz_ready(session)
    rows = await svc_q.list_for_lesson(lesson.id)
    assert len(rows) == 1
    assert rows[0]["id"] == str(quiz.id)
    assert rows[0]["status"] == "draft"
    assert "questions" not in rows[0]  # index only — no question data
