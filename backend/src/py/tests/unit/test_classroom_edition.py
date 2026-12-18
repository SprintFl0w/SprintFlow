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
from app.domain.classroom.services.reads import ClassroomReadService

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
        name=kw.pop("name", "Classroom Tester"),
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


# ── calendar (Phase 4) ─────────────────────────────────────────────


async def test_calendar_window_access_and_tz(session: AsyncSession) -> None:
    """Rows ride the window, carry the stream name, and emit tz-aware
    ISO (offset always present) for client-local rendering."""
    stream = await _stream(session)
    await set_classroom_settings(session, {"enabled": True})
    host = await _user(session)
    stream.owner_id = str(host.id)  # visible via the owner role
    await session.commit()

    now = datetime.now(UTC)
    in_window = await _lesson(session, stream, starts_at=now + timedelta(days=2))
    # outside the window → never returned
    await _lesson(session, stream, starts_at=now + timedelta(days=90))

    svc = ClassroomReadService(session)
    rows = await svc.calendar(host.id, now, now + timedelta(days=30))
    assert [r["topic_id"] for r in rows] == [str(in_window.id)]
    row = rows[0]
    assert row["stream_id"] == str(stream.id)
    assert row["title"] == in_window.subject
    assert row["stream_name"] == stream.name
    assert "starts_at" in row and "ends_at" in row
    assert row["starts_at"].endswith("+00:00") or row["starts_at"].endswith("Z")


async def test_calendar_excludes_invisible_and_disabled_streams(session: AsyncSession) -> None:
    """A private stream the viewer cannot see, and a stream without
    classroom enablement, contribute nothing — even with lessons in-window."""
    now = datetime.now(UTC)

    hidden = await _stream(session)
    hidden.is_private = True
    await session.commit()
    stranger = await _user(session)  # no access to `hidden`
    await set_classroom_settings(session, {"enabled": True})
    await _lesson(session, hidden, starts_at=now + timedelta(days=1))

    plain = await _stream(session)  # classroom NOT enabled for this one…
    # …via a per-stream override that turns it OFF while org-wide is on.
    await set_classroom_settings(
        session,
        {"stream_overrides": {str(plain.id): {"enabled": False}}},
    )
    viewer = await _user(session)
    plain.owner_id = str(viewer.id)
    await session.commit()
    await _lesson(session, plain, starts_at=now + timedelta(days=1))

    svc = ClassroomReadService(session)
    rows = await svc.calendar(viewer.id, now, now + timedelta(days=30))
    assert rows == []


# ── Phase 5: dashboards + replay ─────────────────────────────────────


async def _assign(
    session: AsyncSession, stream: m.Stream, *, assignee, subject: str, reporter
) -> m.Topic:
    topic = m.Topic(
        id=str(uuid4()),
        stream_id=stream.id,
        subject=subject,
        topic_type="task",
        assignee_id=str(assignee.id),
        reporter_id=str(reporter.id),
    )
    session.add(topic)
    await session.commit()
    return topic


async def _attend(
    session: AsyncSession, lesson_topic: m.Topic, user, *, attended: bool, late: bool = False
) -> None:
    now = datetime.now(UTC)
    session.add(
        m.Attendance(
            topic_id=str(lesson_topic.id),
            user_id=str(user.id),
            joined_at=now,
            left_at=now,
            late=late,
            attended=attended,
        )
    )
    await session.commit()


async def test_my_work_role_homework_and_courses(session: AsyncSession) -> None:
    """Phase 5 additions ride my_work additively: role by ownership,
    homework = open assigned topics in classroom-enabled streams, courses
    carry held/attended/ratio + the last-3 radar detail."""
    now = datetime.now(UTC)
    await set_classroom_settings(session, {"enabled": True})

    lecturer = await _user(session, name="Lecturer One")
    student = await _user(session, name="Student One")
    stream = await _stream(session)
    stream.owner_id = str(lecturer.id)
    await session.commit()

    # 3 held lessons (past) + 1 upcoming; student attended 2 of 3
    l1 = await _lesson(session, stream, starts_at=now - timedelta(days=3))
    l2 = await _lesson(session, stream, starts_at=now - timedelta(days=2))
    l3 = await _lesson(session, stream, starts_at=now - timedelta(days=1))
    future = await _lesson(session, stream, starts_at=now + timedelta(days=2))
    await _attend(session, l1, student, attended=True)
    await _attend(session, l2, student, attended=False)
    await _attend(session, l3, student, attended=True)

    hw = await _assign(session, stream, assignee=student, subject="Worksheet 1", reporter=lecturer)

    # an assigned topic in a stream with classroom OVERRIDDEN OFF never
    # rides homework (org-wide on means every other stream is enabled)
    plain = await _stream(session)
    await set_classroom_settings(
        session,
        {"stream_overrides": {str(plain.id): {"enabled": False}}},
    )
    await _assign(session, plain, assignee=student, subject="Office chore", reporter=lecturer)

    svc = ClassroomReadService(session)

    lecturer_view = await svc.my_work(lecturer.id)
    assert lecturer_view["role"] == "lecturer"
    assert any(s["id"] == str(stream.id) for s in lecturer_view["lecturer_streams"])

    student_view = await svc.my_work(student.id)
    assert student_view["role"] == "student"
    assert student_view["lecturer_streams"] == []

    # homework: the classroom assignment rides; the plain-stream one doesn't
    hw_ids = [h["topic_id"] for h in student_view["homework"]]
    assert str(hw.id) in hw_ids
    assert all(row["stream_id"] == str(stream.id) for row in student_view["homework"])

    # courses: 3 held, 2 attended, ratio, last-3 detail (newest first)
    courses = student_view["courses"]
    assert len(courses) == 1
    course = courses[0]
    assert course["stream_id"] == str(stream.id)
    assert course["lessons_held"] == 3
    assert course["attended"] == 2
    assert abs(course["ratio"] - 2 / 3) < 1e-3  # wire ratio is 4-dp rounded
    assert [row["topic_id"] for row in course["last_lessons"]] == [
        str(l3.id),
        str(l2.id),
        str(l1.id),
    ]
    assert [row["attended"] for row in course["last_lessons"]] == [True, False, True]

    # upcoming is scoped to classroom-enabled streams and carries ids
    assert any(row["topic_id"] == str(future.id) for row in student_view["upcoming"])


async def test_stream_dashboard_rollup(session: AsyncSession) -> None:
    """One batched pass: today's lessons, falling-behind (<2 of last 3),
    student count. The ledger has no ungraded concept — no such key."""
    now = datetime.now(UTC)
    await set_classroom_settings(session, {"enabled": True})
    stream = await _stream(session)

    diligent = await _user(session, name="Diligent")
    slipping = await _user(session, name="Slipping")

    # FOUR held lessons in the past (a lesson a few minutes ago is still
    # past): last-3 = d2, d3, today_lesson. slipping attended ONLY d1 →
    # 0 of last 3 → falling behind. diligent attended everything → not.
    d1 = await _lesson(session, stream, starts_at=now - timedelta(days=4))
    d2 = await _lesson(session, stream, starts_at=now - timedelta(days=3))
    d3 = await _lesson(session, stream, starts_at=now - timedelta(days=2))
    await _attend(session, d1, slipping, attended=True)
    await _attend(session, d2, slipping, attended=False)
    await _attend(session, d3, slipping, attended=False)
    for lesson in (d1, d2, d3):
        await _attend(session, lesson, diligent, attended=True)

    # one lesson a few minutes ago — rides BOTH the past window and today
    today_lesson = await _lesson(session, stream, starts_at=now - timedelta(minutes=5))
    await _attend(session, today_lesson, diligent, attended=True)

    svc = ClassroomReadService(session)
    rollup = await svc.stream_dashboard(stream.id)

    assert rollup["stream_id"] == str(stream.id)
    assert [row["topic_id"] for row in rollup["today"]] == [str(today_lesson.id)]
    assert rollup["total_students"] == 2

    falling = {row["user_id"]: row for row in rollup["falling_behind"]}
    assert str(diligent.id) not in falling  # attended everything
    assert falling[str(slipping.id)]["attended_last3"] == 0
    assert falling[str(slipping.id)]["missed_last3"] == 3
    assert falling[str(slipping.id)]["name"] == "Slipping"
    # no invented keys — the ledger has no ungraded state
    assert "ungraded" not in rollup


async def test_replay_segments_parse_stamps(session: AsyncSession) -> None:
    """Transcript lines come from the transcript DOC topic's chat pages;
    [mm:ss]/[h:mm:ss] stamps become seekable seconds, wall-clock-only
    lines stay unclickable (start_s=None)."""
    stream = await _stream(session)
    lesson = await _lesson(session, stream)
    host = await _user(session)

    doc = m.Topic(
        id=str(uuid4()),
        stream_id=stream.id,
        subject=f"Meeting transcript — {lesson.subject}",
        topic_type="transcript",
        reporter_id=host.id,
    )
    session.add(doc)
    await session.flush()
    session.add(
        m.Message(
            topic_id=str(doc.id),
            sender_id=host.id,
            sender_type="bot",
            content="🎙️ `14:32` **Recording:** `[00:05]` Welcome to class.  \n**Recording:** `[01:10]` Chapter two.  \n**Recording:** plain line without stamp",
        )
    )
    session.add(
        m.Message(
            topic_id=str(doc.id),
            sender_id=host.id,
            sender_type="bot",
            content="**Recording:** `[1:02:03]` long-haul stamp",
        )
    )
    await session.commit()

    svc = ClassroomReadService(session)
    result = await svc.replay_segments(lesson.id)
    assert result["topic_id"] == str(lesson.id)
    lines = result["lines"]
    assert [row["start_s"] for row in lines] == [5, 70, None, 3723]
    assert lines[0]["text"].endswith("Welcome to class.")
    assert lines[2]["text"] == "Recording: plain line without stamp"

    # a lesson with no transcript doc resolves to an empty list
    other = await _lesson(session, stream)
    empty = await svc.replay_segments(other.id)
    assert empty["lines"] == []
