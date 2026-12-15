"""Attendance — per-student presence spans from the LESSON's own call room.

A class is a lesson topic; its meeting room is ``sf-topic-{id}``. The
call stack already knows who joins/leaves every room (``_join.py`` +
LiveKit webhooks) — those facts land here as Attendance rows (upsert on
lesson+user), lateness evaluates against the lesson's ``starts_at``
(plus the policy grace window), and ``attended`` finalizes when the
room finishes, against ``min_attendance_ratio``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import structlog
from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import select

from app.db import models as m

if TYPE_CHECKING:
    from uuid import UUID

logger = structlog.get_logger()


class AttendanceService(service.SQLAlchemyAsyncRepositoryService[m.Attendance]):
    """Record + finalize attendance spans for lessons."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.Attendance]):
        model_type = m.Attendance

    repository_type = Repo

    async def record_join(self, topic_id: str, user_id: UUID, *, when: datetime | None = None) -> m.Attendance:
        """Upsert the student's presence row on call join (earliest wins)."""
        now = when or datetime.now(UTC)
        lesson = await self._lesson_for(str(topic_id))
        stream_id = await self._stream_of(topic_id)
        settings = await self._policy_for(str(stream_id or ""))
        row = (
            await self.repository.session.execute(
                select(m.Attendance).where(
                    m.Attendance.topic_id == str(topic_id),
                    m.Attendance.user_id == str(user_id),
                )
            )
        ).scalar_one_or_none()
        if row is None:
            starts_at = lesson.starts_at if lesson else now
            grace = starts_at + timedelta(minutes=settings.late_grace_minutes)
            row = m.Attendance(
                topic_id=str(topic_id),
                user_id=str(user_id),
                joined_at=now,
                late=now > grace,
                source="calls",
            )
            self.repository.session.add(row)
            await self.repository.session.commit()
        return row

    async def record_leave(self, topic_id: str, user_id: UUID, *, when: datetime | None = None) -> m.Attendance | None:
        """Close the student's open span on call leave (latest wins)."""
        now = when or datetime.now(UTC)
        row = (
            await self.repository.session.execute(
                select(m.Attendance).where(
                    m.Attendance.topic_id == str(topic_id),
                    m.Attendance.user_id == str(user_id),
                )
            )
        ).scalar_one_or_none()
        if row is None or row.left_at is not None:
            return row
        row.left_at = now
        await self.repository.session.commit()
        return row

    async def finalize_lesson(self, topic_id: str, *, ended_at: datetime | None = None) -> dict[str, Any]:
        """When the lesson's room finishes: close open spans, evaluate the
        attended flag.

        A student "attended" when their total present time covers
        ``min_attendance_ratio`` of the effective window (lesson start →
        actual room end). Idempotent — safe to run twice.
        """
        lesson = await self._lesson_for(str(topic_id))
        settings = await self._policy_for(str(await self._stream_of(topic_id)))
        now = ended_at or datetime.now(UTC)
        start = lesson.starts_at if lesson else now
        window_s = max(1.0, (now - start).total_seconds())
        rows = (
            await self.repository.session.execute(
                select(m.Attendance).where(m.Attendance.topic_id == str(topic_id))
            )
        ).scalars().all()
        attended_count = 0
        for row in rows:
            left = row.left_at or now
            span = max(0.0, (left - row.joined_at).total_seconds())
            if not row.attended:
                row.attended = (span / window_s) >= settings.min_attendance_ratio
                attended_count += int(row.attended)
        await self.repository.session.commit()
        return {"students": len(rows), "attended": attended_count}

    async def mark_manual(self, topic_id: str, student_id: UUID, *, present: bool, actor_id: UUID) -> m.Attendance:
        """Lecturer manually marks present/absent (source=manual)."""
        now = datetime.now(UTC)
        lesson = await self._lesson_for(str(topic_id))
        row = (
            await self.repository.session.execute(
                select(m.Attendance).where(
                    m.Attendance.topic_id == str(topic_id),
                    m.Attendance.user_id == str(student_id),
                )
            )
        ).scalar_one_or_none()
        if row is None:
            row = m.Attendance(
                topic_id=str(topic_id),
                user_id=str(student_id),
                joined_at=now if present else (lesson.starts_at if lesson else now),
                left_at=None,
                source="manual",
            )
            self.repository.session.add(row)
        row.attended = present
        row.meta = {**row.meta, "marked_by": str(actor_id)}
        await self.repository.session.commit()
        return row

    async def _lesson_for(self, topic_id: str) -> m.ClassroomLesson | None:
        return (
            await self.repository.session.execute(
                select(m.ClassroomLesson).where(m.ClassroomLesson.topic_id == topic_id)
            )
        ).scalar_one_or_none()

    async def _stream_of(self, topic_id: str) -> str | None:
        row = (
            await self.repository.session.execute(
                select(m.Topic.stream_id).where(m.Topic.id == topic_id)
            )
        ).first()
        return str(row[0]) if row and row[0] else None

    async def _policy_for(self, stream_id: str):
        """Stream-scoped classroom policy (per-stream override aware)."""
        from app.domain.classroom.policy import get_classroom_settings

        settings = await get_classroom_settings(self.repository.session)
        return settings.for_stream(stream_id)
