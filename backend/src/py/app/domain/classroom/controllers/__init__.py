"""Classroom controllers — lesson schedule, attendance, quizzes.

A CLASS IS A LESSON TOPIC (2026-12 consolidation): there is no parallel
session entity. Every route anchors to a ``topic_id`` — the lesson topic
owns identity/materials/homework; the ``classroom_lesson`` extension row
carries the meeting time. All routes carry
``guards = [classroom_feature_gate()]`` and check stream-scoped
enablement inside handlers where a stream id is resolvable. Access
model: stream participants are the audience; lecturers are the stream
owner / superusers; everyone else is a student.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated
from uuid import UUID

import msgspec
from litestar import Controller, get, patch, post, put
from litestar.exceptions import HTTPException, PermissionDeniedException
from litestar.params import Parameter

from app.db import models as m
from app.domain.classroom.deps import (
    provide_attendance_service,
    provide_quiz_service,
)
from app.domain.classroom.guards import classroom_feature_gate
from app.domain.classroom.services.quizzes import QuizError

if TYPE_CHECKING:
    from litestar.security.jwt import Token

    from app.domain.classroom.services.attendance import AttendanceService
    from app.domain.classroom.services.quizzes import QuizService
    from app.lib.deps import Paginated


# ── schemas (snake_case on the wire — the msgspec structs are the truth) ─


class LessonSchedule(msgspec.Struct):
    """Meeting time for a lesson topic. ``ends_at`` defaults to +1h."""

    starts_at: datetime
    ends_at: datetime | None = None


class QuizCreate(msgspec.Struct):
    title: str
    questions: list[dict[str, object]]
    auto_close_seconds: int | None = None


class QuizAnswer(msgspec.Struct):
    answers: list[dict[str, object]]  # [{question_id, answer_index}]


async def _lesson_topic_for_write(
    db_session, current_user: m.User, topic_id: UUID
) -> m.Topic:
    """Resolve the lesson topic + enforce the LECTURER rule (stream owner
    or superuser). Raises 404/403. Shared by every write route."""
    topic = await db_session.get(m.Topic, topic_id)
    if topic is None:
        raise HTTPException(status_code=404, detail="Topic not found")
    stream = await db_session.get(m.Stream, topic.stream_id)
    if stream is None:
        raise HTTPException(status_code=404, detail="Stream not found")
    is_host = bool(
        current_user.is_superuser
        or (stream.owner_id is not None and str(stream.owner_id) == str(current_user.id))
    )
    if not is_host:
        raise PermissionDeniedException(detail="Only the lecturer can do that.")
    return topic


def _is_stream_host(stream: m.Stream, user: m.User) -> bool:
    return bool(user.is_superuser or (stream.owner_id is not None and str(stream.owner_id) == str(user.id)))


def _as_utc(dt: datetime) -> datetime:
    """A query-param datetime without an offset is treated as UTC (the
    house tz rule) — the wire must always carry a real offset."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class LessonScheduleController(Controller):
    """The lesson's meeting time (the timetable) + its attendance."""

    tags = ["Classroom"]
    path = "/api/classroom/topics/{topic_id:uuid}"
    guards = [classroom_feature_gate()]
    dependencies = {
        "attendance_service": provide_attendance_service,
    }

    @put(operation_id="ClassroomScheduleLesson", path="/schedule")
    async def schedule(
        self,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        data: LessonSchedule,
    ) -> dict:
        """Set/update the lesson's meeting time (lecturer-only). The
        topic must live in a classroom-enabled stream."""
        from app.domain.classroom.policy import classroom_enabled_for_stream

        topic = await _lesson_topic_for_write(db_session, current_user, topic_id)
        if not await classroom_enabled_for_stream(db_session, topic.stream_id):
            raise PermissionDeniedException(detail="Classroom is not enabled for this stream.")
        ends = data.ends_at or (data.starts_at + timedelta(hours=1))
        from sqlalchemy import select as _sel

        lesson = (
            await db_session.execute(_sel(m.ClassroomLesson).where(m.ClassroomLesson.topic_id == str(topic_id)))
        ).scalar_one_or_none()
        if lesson is None:
            lesson = m.ClassroomLesson(topic_id=str(topic_id), starts_at=data.starts_at, ends_at=ends)
            db_session.add(lesson)
        else:
            lesson.starts_at = data.starts_at
            lesson.ends_at = ends
        await db_session.commit()
        return {
            "topic_id": str(topic_id),
            "starts_at": lesson.starts_at.isoformat(),
            "ends_at": lesson.ends_at.isoformat() if lesson.ends_at else None,
        }

    @get(operation_id="ClassroomLessonSchedule", path="/schedule")
    async def get_schedule(
        self,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> dict:
        """The lesson's meeting time (any stream participant may read)."""
        from app.domain.classroom.policy import classroom_enabled_for_stream

        topic = await db_session.get(m.Topic, topic_id)
        if topic is None:
            raise HTTPException(status_code=404, detail="Topic not found")
        if not await classroom_enabled_for_stream(db_session, topic.stream_id):
            raise HTTPException(status_code=404, detail="Not found")  # existence-hiding house style
        from sqlalchemy import select as _sel

        lesson = (
            await db_session.execute(_sel(m.ClassroomLesson).where(m.ClassroomLesson.topic_id == str(topic_id)))
        ).scalar_one_or_none()
        if lesson is None:
            return {"topic_id": str(topic_id), "starts_at": None, "ends_at": None}
        return {
            "topic_id": str(topic_id),
            "starts_at": lesson.starts_at.isoformat(),
            "ends_at": lesson.ends_at.isoformat() if lesson.ends_at else None,
        }

    @get(operation_id="ClassroomLessonAttendance", path="/attendance")
    async def attendance(
        self,
        attendance_service: AttendanceService,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> dict:
        topic = await db_session.get(m.Topic, topic_id)
        if topic is None:
            raise HTTPException(status_code=404, detail="Topic not found")
        stream = await db_session.get(m.Stream, topic.stream_id)
        if stream is None or not _is_stream_host(stream, current_user):
            raise PermissionDeniedException(detail="Attendance is lecturer-only.")
        rows = (
            await db_session.execute(
                select(m.Attendance).where(m.Attendance.topic_id == str(topic_id))
            )
        ).scalars().all()
        return {
            "topic_id": str(topic_id),
            "students": [
                {
                    "user_id": r.user_id,
                    "joined_at": r.joined_at.isoformat(),
                    "left_at": r.left_at.isoformat() if r.left_at else None,
                    "late": r.late,
                    "attended": r.attended,
                    "source": r.source,
                }
                for r in rows
            ],
        }


from sqlalchemy import select  # noqa: E402 — used by the reads above


class QuizController(Controller):
    """Quiz lifecycle: lecturer authors/opens/closes; students answer.
    Anchored to the LESSON TOPIC (no session hop)."""

    tags = ["Classroom"]
    path = "/api/classroom/topics/{topic_id:uuid}/quiz"
    guards = [classroom_feature_gate()]
    dependencies = {"quiz_service": provide_quiz_service}

    @post(operation_id="ClassroomCreateQuiz", status_code=201)
    async def create(
        self,
        quiz_service: QuizService,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        data: QuizCreate,
    ) -> dict:
        from app.domain.classroom.policy import classroom_enabled_for_stream

        topic = await _lesson_topic_for_write(db_session, current_user, topic_id)
        if not await classroom_enabled_for_stream(db_session, topic.stream_id):
            raise PermissionDeniedException(detail="Classroom is not enabled for this stream.")
        try:
            quiz = await quiz_service.create_quiz(
                topic_id=topic_id,
                title=data.title,
                questions=data.questions,  # type: ignore[arg-type]
                created_by=current_user.id,
                auto_close_seconds=data.auto_close_seconds,
            )
        except QuizError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"id": str(quiz.id), "status": quiz.status}

    @get(operation_id="ClassroomListQuizzes", path="/list")
    async def list_quizzes(
        self,
        quiz_service: QuizService,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> list[dict]:
        """Quiz index for a lesson (id/title/status only) — every stream
        participant may read it. No question/answer data rides this."""
        from app.domain.classroom.policy import classroom_enabled_for_stream

        topic = await db_session.get(m.Topic, topic_id)
        if topic is None:
            raise HTTPException(status_code=404, detail="Topic not found")
        if not await classroom_enabled_for_stream(db_session, topic.stream_id):
            raise HTTPException(status_code=404, detail="Not found")
        return await quiz_service.list_for_lesson(topic_id)

    @post(operation_id="ClassroomOpenQuiz", path="/open")
    async def open(
        self,
        quiz_service: QuizService,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        data: dict,
    ) -> dict:
        raw_qid = data.get("quiz_id", "")
        try:
            quiz = await db_session.get(m.Quiz, UUID(str(raw_qid)) if raw_qid else None)
        except (ValueError, TypeError):
            quiz = None
        if quiz is None or str(quiz.topic_id) != str(topic_id):
            raise HTTPException(status_code=404, detail="Quiz not found")
        await _lesson_topic_for_write(db_session, current_user, topic_id)
        try:
            quiz = await quiz_service.open_quiz(quiz.id, actor_id=current_user.id)
        except QuizError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"id": str(quiz.id), "status": quiz.status}

    @post(operation_id="ClassroomCloseQuiz", path="/close")
    async def close(
        self,
        quiz_service: QuizService,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        data: dict,
    ) -> dict:
        raw_qid = data.get("quiz_id", "")
        try:
            quiz = await db_session.get(m.Quiz, UUID(str(raw_qid)) if raw_qid else None)
        except (ValueError, TypeError):
            quiz = None
        if quiz is None or str(quiz.topic_id) != str(topic_id):
            raise HTTPException(status_code=404, detail="Quiz not found")
        await _lesson_topic_for_write(db_session, current_user, topic_id)
        try:
            result = await quiz_service.close_quiz(quiz.id, actor_id=current_user.id)
        except QuizError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return result

    @post(operation_id="ClassroomAnswerQuiz", path="/answer")
    async def answer(
        self,
        quiz_service: QuizService,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        data: QuizAnswer,
    ) -> dict:
        """Students submit answers while live. Verdicts are never included."""
        try:
            for item in data.answers:
                await quiz_service.submit_answer(
                    question_id=UUID(str(item["question_id"])),
                    student_id=current_user.id,
                    answer_index=int(item["answer_index"]),
                )
        except (QuizError, KeyError, ValueError) as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"accepted": len(data.answers)}

    @get(operation_id="ClassroomQuizStudent")
    async def student_view(
        self,
        quiz_service: QuizService,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        quiz_id: Annotated[UUID, Parameter(title="Quiz ID")],
    ) -> dict:
        return await quiz_service.student_view(quiz_id, current_user.id)

    @get(operation_id="ClassroomQuizLecturer", path="/lecturer")
    async def lecturer_view(
        self,
        quiz_service: QuizService,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        quiz_id: Annotated[UUID, Parameter(title="Quiz ID")],
    ) -> dict:
        await _lesson_topic_for_write(db_session, current_user, topic_id)
        return await quiz_service.lecturer_view(quiz_id)

    @get(operation_id="ClassroomQuizScores", path="/scores")
    async def scores(
        self,
        quiz_service: QuizService,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> dict:
        await _lesson_topic_for_write(db_session, current_user, topic_id)
        return await quiz_service.score_summary(topic_id)


class ClassroomReadController(Controller):
    """Read models — the student home and the lecturer's gradebook."""

    tags = ["Classroom"]
    path = "/api/classroom"
    guards = [classroom_feature_gate()]

    @get(operation_id="ClassroomMyWork", path="/me")
    async def my_work(
        self,
        db_session: object,
        current_user: m.User,
    ) -> dict:
        from app.domain.classroom.services.reads import ClassroomReadService

        return await ClassroomReadService(db_session).my_work(current_user.id)

    @get(operation_id="ClassroomGradebook", path="/streams/{stream_id:uuid}/gradebook")
    async def gradebook(
        self,
        db_session: object,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        stream = await db_session.get(m.Stream, stream_id)
        if stream is None or not _is_stream_host(stream, current_user):
            raise PermissionDeniedException(detail="Gradebook is lecturer-only.")
        from app.domain.classroom.services.reads import ClassroomReadService

        return await ClassroomReadService(db_session).gradebook(stream_id)

    @get(operation_id="ClassroomStreamDashboard", path="/streams/{stream_id:uuid}/dashboard")
    async def dashboard(
        self,
        db_session: object,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """Lecturer rollup for one course: today's lessons, the
        falling-behind radar (attended < 2 of the last 3 held lessons)
        and the known student count. Owner/superuser only (the gradebook
        rule) + per-stream classroom enablement. The ledger has no
        "ungraded" concept, so no ungraded counter rides this."""
        from app.domain.classroom.policy import classroom_enabled_for_stream

        stream = await db_session.get(m.Stream, stream_id)
        if stream is None or not _is_stream_host(stream, current_user):
            raise PermissionDeniedException(detail="Lecturer dashboard is lecturer-only.")
        if not await classroom_enabled_for_stream(db_session, stream_id):
            raise PermissionDeniedException(detail="Classroom is not enabled for this stream.")
        from app.domain.classroom.services.reads import ClassroomReadService

        return await ClassroomReadService(db_session).stream_dashboard(stream_id)

    @get(operation_id="ClassroomLessonReplay", path="/topics/{topic_id:uuid}/replay")
    async def replay(
        self,
        db_session: object,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> dict:
        """Transcript lines for the lesson's replay player. Seekable rows
        carry an explicit ``[mm:ss]`` stamp; the rest render plain. Any
        viewer who can see the lesson topic may read it — existence is
        hidden (404) otherwise."""
        from app.domain.classroom.policy import classroom_enabled_for_stream
        from app.domain.messages.controllers._shared import topic_visible_for_user

        topic = await db_session.get(m.Topic, topic_id)
        if topic is None or not await classroom_enabled_for_stream(db_session, topic.stream_id):
            raise HTTPException(status_code=404, detail="Not found")
        if not await topic_visible_for_user(db_session, topic, current_user):
            raise HTTPException(status_code=404, detail="Not found")  # existence-hiding house style
        from app.domain.classroom.services.reads import ClassroomReadService

        return await ClassroomReadService(db_session).replay_segments(topic_id)

    @get(operation_id="ClassroomCalendar", path="/calendar")
    async def calendar(
        self,
        db_session: object,
        current_user: m.User,
        from_param: Annotated[
            datetime | None,
            Parameter(query="from", title="Window start (ISO-8601)", required=False),
        ] = None,
        to_param: Annotated[
            datetime | None,
            Parameter(query="to", title="Window end (ISO-8601)", required=False),
        ] = None,
    ) -> list[dict]:
        """Lessons in a window (default: now → now+30d) across the
        classroom-enabled streams the caller can access. Snake_case wire;
        datetimes carry a UTC offset so the client renders local time.
        A 403 (feature off) rides the controller guard."""
        now = datetime.now(UTC)
        window_from = _as_utc(from_param) if from_param else now
        window_to = _as_utc(to_param) if to_param else now + timedelta(days=30)
        if window_to <= window_from:
            raise HTTPException(status_code=400, detail="'to' must be after 'from'.")
        from app.domain.classroom.services.reads import ClassroomReadService

        return await ClassroomReadService(db_session).calendar(
            current_user.id, window_from, window_to
        )
