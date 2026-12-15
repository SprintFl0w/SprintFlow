"""Classroom read models — the student home + the lecturer's gradebook.

Pure SELECTs over core topics + the kept attendance/quiz tables. No new
tables, no writes. The wire shape is snake_case (core domain payloads).
A lesson is a TOPIC now — lessons join through ``classroom_lesson``.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select

from app.db import models as m

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class ClassroomReadService:
    """Read-model queries (no writes, no state)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ── student home ─────────────────────────────────────────────────────

    async def my_work(self, student_id: UUID) -> dict[str, Any]:
        """Everything a student needs on one screen: their assignments
        (subtasks they're assigned to), grades, upcoming lessons and the
        attendance ratio per course stream."""
        now = datetime.now(UTC)

        # 1. my assignments (subtasks assigned to me) + their lesson parent
        assignments = (
            await self.session.execute(
                select(m.Topic)
                .where(
                    m.Topic.assignee_id == str(student_id),
                    m.Topic.parent_topic_id.is_not(None),
                )
                .order_by(m.Topic.due_date.asc().nulls_last())
                .limit(100)
            )
        ).scalars().all()
        parent_ids = {str(t.parent_topic_id) for t in assignments if t.parent_topic_id}
        parents: dict[str, m.Topic] = {}
        if parent_ids:
            parents = {
                str(t.id): t
                for t in (
                    await self.session.execute(select(m.Topic).where(m.Topic.id.in_(parent_ids)))
                ).scalars().all()
            }

        # 2. my grades (resolve supersede chains: newest row per question)
        ledger_rows = (
            await self.session.execute(
                select(m.ScoreLedger)
                .where(m.ScoreLedger.student_id == str(student_id))
                .order_by(m.ScoreLedger.created_at)
            )
        ).scalars().all()
        superseded: set[str] = set()
        for r in ledger_rows:
            if r.supersedes_id:
                superseded.add(str(r.supersedes_id))
        grades_by_topic: dict[str, dict[str, float]] = {}
        for r in ledger_rows:
            if str(r.id) in superseded:
                continue
            slot = grades_by_topic.setdefault(str(r.topic_id), {"points": 0.0, "max": 0.0})
            slot["points"] += float(r.points)
            slot["max"] += float(r.max_points)

        # 3. upcoming lessons (future meeting times in classroom lessons I
        #    can see — topics of the streams my attendance implies; the
        #    lesson row carries the time, the topic carries the identity)
        upcoming = (
            await self.session.execute(
                select(m.ClassroomLesson, m.Topic)
                .join(m.Topic, m.Topic.id == m.ClassroomLesson.topic_id)
                .where(m.ClassroomLesson.starts_at >= now)
                .order_by(m.ClassroomLesson.starts_at)
                .limit(20)
            )
        ).all()

        # 4. attendance per course (attended / total lessons I appear in)
        att_rows = (
            await self.session.execute(
                select(m.Attendance).where(m.Attendance.user_id == str(student_id))
            )
        ).scalars().all()
        att_by_stream: dict[str, dict[str, int]] = {}
        if att_rows:
            topic_ids = {str(a.topic_id) for a in att_rows}
            topic_rows = (
                await self.session.execute(
                    select(m.Topic.id, m.Topic.stream_id).where(m.Topic.id.in_(topic_ids))
                )
            ).all()
            stream_of = {str(row[0]): str(row[1]) for row in topic_rows}
            for a in att_rows:
                sid = stream_of.get(str(a.topic_id))
                if not sid:
                    continue
                slot = att_by_stream.setdefault(sid, {"total": 0, "attended": 0, "late": 0})
                slot["total"] += 1
                if a.attended:
                    slot["attended"] += 1
                if a.late:
                    slot["late"] += 1

        return {
            "assignments": [
                {
                    "id": str(t.id),
                    "subject": t.subject,
                    "status": t.status,
                    "progress": t.progress,
                    "due_date": t.due_date.isoformat() if t.due_date else None,
                    "lesson_id": str(t.parent_topic_id) if t.parent_topic_id else None,
                    "lesson_title": parents.get(str(t.parent_topic_id)).subject if t.parent_topic_id and parents.get(str(t.parent_topic_id)) else None,
                    "stream_id": str(t.stream_id),
                }
                for t in assignments
            ],
            "grades": [
                {"topic_id": tid, **slots} for tid, slots in grades_by_topic.items()
            ],
            "upcoming": [
                {
                    "topic_id": str(lesson.topic_id),
                    "stream_id": str(topic.stream_id),
                    "title": topic.subject,
                    "starts_at": lesson.starts_at.isoformat(),
                }
                for lesson, topic in upcoming
            ],
            "attendance": att_by_stream,
        }

    # ── lecturer gradebook ───────────────────────────────────────────────

    async def gradebook(self, stream_id: UUID) -> dict[str, Any]:
        """Ledger rows for one course, corrections resolved (newest row per
        question wins), grouped per student with names."""
        rows = (
            await self.session.execute(
                select(m.ScoreLedger)
                .join(m.Topic, m.Topic.id == m.ScoreLedger.topic_id)
                .where(m.Topic.stream_id == str(stream_id))
                .order_by(m.ScoreLedger.created_at)
            )
        ).scalars().all()
        superseded = {str(r.supersedes_id) for r in rows if r.supersedes_id}
        live = [r for r in rows if str(r.id) not in superseded]
        student_ids = {str(r.student_id) for r in live}
        names: dict[str, str] = {}
        if student_ids:
            for u in (
                await self.session.execute(select(m.User).where(m.User.id.in_(student_ids)))
            ).scalars().all():
                names[str(u.id)] = u.name or u.email
        by_student: dict[str, dict[str, Any]] = {}
        for r in live:
            slot = by_student.setdefault(
                str(r.student_id),
                {"name": names.get(str(r.student_id), ""), "points": 0.0, "max": 0.0, "entries": []},
            )
            slot["points"] += float(r.points)
            slot["max"] += float(r.max_points)
            slot["entries"].append(
                {
                    "topic_id": str(r.topic_id),
                    "points": float(r.points),
                    "max_points": float(r.max_points),
                    "reason": r.reason,
                }
            )
        return {"stream_id": str(stream_id), "students": by_student}
