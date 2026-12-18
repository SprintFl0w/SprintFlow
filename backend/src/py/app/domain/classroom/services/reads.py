"""Classroom read models — the student home + the lecturer's gradebook.

Pure SELECTs over core topics + the kept attendance/quiz tables. No new
tables, no writes. The wire shape is snake_case (core domain payloads).
A lesson is a TOPIC now — lessons join through ``classroom_lesson``.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import noload, selectinload

from app.db import models as m

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

#: ``[mm:ss]`` / ``[h:mm:ss]`` stamps inside transcript lines — the ONLY
#: timestamp form the transcript pipeline can carry into the replay player
#: (segments are filed as ``**Speaker:** text`` chat pages with a WALL-CLOCK
#: ``HH:MM`` stamp, which can never map onto the recording timeline).
_STAMP_RE = re.compile(r"\[(\d{1,2}):(\d{2})(?::(\d{2}))?\]")

#: Topic statuses that mean "done" for the homework card (the dashboard
#: home's own DONE_STATUSES set, mirrored server-side so the card only
#: ever receives open work).
_DONE_STATUSES = frozenset({"completed", "cancelled", "deployed"})


def _parse_stamp_seconds(line: str) -> int | None:
    """``[mm:ss]`` -> seconds (two parts) or ``[h:mm:ss]`` (three parts)."""
    match = _STAMP_RE.search(line)
    if match is None:
        return None
    a, b = int(match.group(1)), int(match.group(2))
    c = match.group(3)
    if c is not None:
        return a * 3600 + b * 60 + int(c)
    return a * 60 + b


def _clean_line(line: str) -> str:
    """Transcript line -> display text: drop the stamp, markdown bold and
    backticks (the ingestion files ``**Speaker:** text``)."""
    cleaned = _STAMP_RE.sub("", line)
    for token in ("**", "`"):
        cleaned = cleaned.replace(token, "")
    return cleaned.strip()


class ClassroomReadService:
    """Read-model queries (no writes, no state)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ── student home ─────────────────────────────────────────────────────

    async def my_work(self, student_id: UUID) -> dict[str, Any]:
        """Everything a student needs on one screen: their assignments
        (subtasks they're assigned to), grades, upcoming lessons and the
        attendance ratio per course stream.

        Phase 5 additions (additive — the original keys keep their exact
        shape): ``role`` (lecturer when the caller owns a classroom-enabled
        stream, or is a superuser), ``lecturer_streams`` (the rollup picker),
        ``homework`` (every open assigned topic in a classroom-enabled
        stream — the ``assignments`` list only covers lesson SUBTASKS) and
        ``courses`` (per-stream attendance summary with the last-3-lessons
        radar detail).
        """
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
        # grade rows carry topic_id only — resolve titles for the card in
        # ONE batched pass (never per-row session.get).
        grade_titles: dict[str, str] = {}
        if grades_by_topic:
            for row in (
                await self.session.execute(
                    select(m.Topic.id, m.Topic.subject).where(
                        m.Topic.id.in_(set(grades_by_topic))
                    )
                )
            ).all():
                grade_titles[str(row[0])] = row[1] or ""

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

        # ── Phase 5: role, homework, per-course attendance summary ─────────
        from app.domain.classroom.policy import get_classroom_settings

        settings = await get_classroom_settings(self.session)
        viewer = (
            await self.session.execute(
                select(m.User)
                .where(m.User.id == str(student_id))
                .options(
                    # filter_visible_streams needs user.teams → team loaded
                    # (same loader shape the calendar uses)
                    noload("*"),
                    selectinload(m.User.teams).options(selectinload(m.TeamMember.team).options(noload("*"))),
                )
            )
        ).scalar_one_or_none()
        is_super = bool(viewer is not None and viewer.is_superuser)

        # 5. role — lecturer when the caller OWNS a classroom-enabled
        #    stream; superusers count as lecturers for oversight.
        owned = list(
            (
                await self.session.execute(
                    select(m.Stream).where(m.Stream.owner_id == str(student_id))
                )
            )
            .scalars()
            .all()
        )
        if is_super:
            # oversight: every classroom-enabled stream, not just owned ones
            owned = list((await self.session.execute(select(m.Stream))).scalars().all())
        lecturer_streams = [
            {"id": str(s.id), "name": s.name or ""}
            for s in owned
            if settings.for_stream(str(s.id)).enabled
        ]
        role = "lecturer" if is_super or lecturer_streams else "student"

        # 6. homework — every open topic assigned to the caller that lives
        #    in a classroom-enabled stream. Enablement is resolved from the
        #    caller's VISIBLE STREAMS (enrollment = subscription ∪ ownership
        #    ∪ assignment — a lecturer assigns homework to participants —
        #    the calendar's visibility pass still applies), NOT from the
        #    assigned-topics stream set alone: a student with no homework
        #    yet must still see their courses' lessons. One visibility
        #    pass, no per-stream queries.
        assigned_rows = (
            await self.session.execute(
                select(m.Topic)
                .where(m.Topic.assignee_id == str(student_id))
                .order_by(m.Topic.due_date.asc().nulls_last())
                .limit(200)
            )
        ).scalars().all()
        candidate_ids: set[str] = {str(s.id) for s in owned}
        candidate_ids.update(str(t.stream_id) for t in assigned_rows)
        candidate_ids.update(
            str(s)
            for s in (
                await self.session.execute(
                    select(m.StreamSubscription.stream_id).where(
                        m.StreamSubscription.user_id == str(student_id)
                    )
                )
            )
            .scalars()
            .all()
        )
        stream_names: dict[str, str] = {}
        enabled_ids: set[str] = set()
        if candidate_ids and viewer is not None:
            from app.domain.streams.guards import filter_visible_streams

            stream_rows = list(
                (
                    await self.session.execute(
                        select(m.Stream)
                        .where(m.Stream.id.in_(candidate_ids))
                        .options(noload("*"), selectinload(m.Stream.teams).options(noload("*")))
                    )
                )
                .scalars()
                .all()
            )
            visible = await filter_visible_streams(viewer, stream_rows, session=self.session)
            for s in visible:
                sid = str(s.id)
                stream_names[sid] = s.name or ""
                if settings.for_stream(sid).enabled:
                    enabled_ids.add(sid)

        # lesson meeting times (for the due/starts_at column) across the
        # caller's classroom-enabled streams — ONE join query.
        lesson_starts: dict[str, str] = {}
        lessons_by_stream: dict[str, list[tuple[datetime, str]]] = {}
        if enabled_ids:
            lesson_rows = (
                await self.session.execute(
                    select(m.ClassroomLesson, m.Topic)
                    .join(m.Topic, m.Topic.id == m.ClassroomLesson.topic_id)
                    .where(m.Topic.stream_id.in_(enabled_ids))
                    .order_by(m.ClassroomLesson.starts_at)
                )
            ).all()
            for lesson, topic in lesson_rows:
                starts = (
                    lesson.starts_at
                    if lesson.starts_at.tzinfo
                    else lesson.starts_at.replace(tzinfo=UTC)
                )
                lesson_starts[str(lesson.topic_id)] = starts.isoformat()
                lessons_by_stream.setdefault(str(topic.stream_id), []).append(
                    (starts, str(lesson.topic_id))
                )

        homework = [
            {
                "topic_id": str(t.id),
                "stream_id": str(t.stream_id),
                "stream_name": stream_names.get(str(t.stream_id), ""),
                "title": t.subject,
                "status": t.status,
                "progress": t.progress,
                "due_date": t.due_date.isoformat() if t.due_date else None,
                "starts_at": lesson_starts.get(str(t.id)),
            }
            for t in assigned_rows
            if str(t.stream_id) in enabled_ids and t.status not in _DONE_STATUSES
        ][:50]

        # 7. per-course attendance summary for the falling-behind radar —
        #    only streams the student actually has attendance rows in, and
        #    only lessons HELD (schedule in the past). Last-3 detail capped
        #    client-side of the noise.
        att_by_topic = {str(a.topic_id): a for a in att_rows}
        courses: list[dict[str, Any]] = []
        for sid in sorted(att_by_stream):
            if sid not in enabled_ids:
                continue
            held = sorted(
                (starts, tid) for starts, tid in lessons_by_stream.get(sid, []) if starts < now
            )
            attended = sum(
                1
                for _, tid in held
                if att_by_topic.get(tid) is not None and att_by_topic[tid].attended
            )
            total = len(held)
            last_lessons = [
                {
                    "topic_id": tid,
                    "starts_at": starts.isoformat(),
                    "attended": bool(
                        att_by_topic.get(tid) is not None and att_by_topic[tid].attended
                    ),
                    "late": bool(
                        att_by_topic.get(tid) is not None and att_by_topic[tid].late
                    ),
                }
                for starts, tid in sorted(held, reverse=True)[:3]
            ]
            courses.append(
                {
                    "stream_id": sid,
                    "stream_name": stream_names.get(sid, ""),
                    "lessons_held": total,
                    "attended": attended,
                    "ratio": round(attended / total, 4) if total else 0.0,
                    "last_lessons": last_lessons,
                }
            )

        enabled_upcoming = [
            (lesson, topic)
            for lesson, topic in upcoming
            if str(topic.stream_id) in enabled_ids
        ]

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
                {"topic_id": tid, "title": grade_titles.get(tid, ""), **slots}
                for tid, slots in grades_by_topic.items()
            ],
            "upcoming": [
                {
                    "topic_id": str(lesson.topic_id),
                    "stream_id": str(topic.stream_id),
                    "title": topic.subject,
                    "starts_at": lesson.starts_at.isoformat(),
                }
                for lesson, topic in enabled_upcoming
            ],
            "attendance": att_by_stream,
            "role": role,
            "lecturer_streams": lecturer_streams,
            "homework": homework,
            "courses": courses,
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

    # ── lecturer dashboard rollup (Phase 5) ──────────────────────────────

    async def stream_dashboard(self, stream_id: UUID) -> dict[str, Any]:
        """Lecturer rollup for ONE course — ONE batched pass (no per-row
        ``session.get``): today's lessons, the falling-behind radar
        (attended fewer than 2 of the last 3 held lessons — a course with
        only ONE held lesson needs 1) and the known student count.

        The score ledger has NO "ungraded" state (every row IS a grade:
        points vs max_points, optionally ``graded_by``) — an ungraded
        counter has no backing concept and is deliberately omitted.
        """
        now = datetime.now(UTC)
        day_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)

        rows = (
            await self.session.execute(
                select(m.ClassroomLesson, m.Topic)
                .join(m.Topic, m.Topic.id == m.ClassroomLesson.topic_id)
                .where(m.Topic.stream_id == str(stream_id))
                .order_by(m.ClassroomLesson.starts_at)
            )
        ).all()

        def _starts(lesson: m.ClassroomLesson) -> datetime:
            return (
                lesson.starts_at
                if lesson.starts_at.tzinfo
                else lesson.starts_at.replace(tzinfo=UTC)
            )

        today_rows = [
            {
                "lesson_id": str(lesson.id),
                "topic_id": str(lesson.topic_id),
                "title": topic.subject,
                "starts_at": _starts(lesson).isoformat(),
                "ends_at": lesson.ends_at.isoformat() if lesson.ends_at else None,
            }
            for lesson, topic in rows
            if day_start <= _starts(lesson) < day_end
        ]

        past = sorted(
            ((_starts(lesson), lesson, topic) for lesson, topic in rows if _starts(lesson) < now),
            key=lambda item: item[0],
        )
        last3 = past[-3:]
        last3_topics = {str(lesson.topic_id) for _, lesson, _ in last3}

        att: dict[str, dict[str, m.Attendance]] = {}
        all_lesson_ids = {str(lesson.topic_id) for lesson, _ in rows}
        if all_lesson_ids:
            for a in (
                await self.session.execute(
                    select(m.Attendance).where(m.Attendance.topic_id.in_(all_lesson_ids))
                )
            ).scalars().all():
                att.setdefault(str(a.user_id), {})[str(a.topic_id)] = a

        threshold = 2 if len(last3) >= 2 else 1
        falling: list[dict[str, Any]] = []
        for user_id in sorted(att):
            per_lesson = att[user_id]
            attended_last3 = sum(
                1 for tid in last3_topics if tid in per_lesson and per_lesson[tid].attended
            )
            if attended_last3 < threshold:
                falling.append(
                    {
                        "user_id": user_id,
                        "attended_last3": attended_last3,
                        "missed_last3": len(last3) - attended_last3,
                    }
                )
        names: dict[str, str] = {}
        if att:
            for u in (
                await self.session.execute(
                    select(m.User).where(m.User.id.in_(list(att)))
                )
            ).scalars().all():
                names[str(u.id)] = u.name or u.email
        for row in falling:
            row["name"] = names.get(row["user_id"], "")

        return {
            "stream_id": str(stream_id),
            "today": today_rows,
            "falling_behind": falling,
            "total_students": len(att),
        }

    # ── replay (Phase 5 — the transcript-jump player's source rows) ──────

    async def replay_segments(self, topic_id: UUID) -> dict[str, Any]:
        """Transcript lines for the replay player of a meeting topic.

        The transcript pipeline files segments as chat pages on a
        ``Meeting transcript — <subject>`` doc topic — there are no
        ``{start_s, text}`` rows anywhere in the schema. Lines carrying an
        explicit ``[mm:ss]`` / ``[h:mm:ss]`` stamp become seekable; the
        rest render plain (the ingestion's wall-clock ``HH:MM`` stamp can
        never map onto the recording timeline, so it is NOT reinterpreted).
        """
        lesson = await self.session.get(m.Topic, str(topic_id))
        if lesson is None:
            return {"topic_id": str(topic_id), "lines": []}
        from app.domain.voice.service import (
            LEGACY_TRANSCRIPT_PREFIX,
            TRANSCRIPT_TOPIC_TYPE,
        )

        doc = (
            await self.session.execute(
                select(m.Topic).where(
                    m.Topic.stream_id == lesson.stream_id,
                    m.Topic.subject == f"{LEGACY_TRANSCRIPT_PREFIX}{lesson.subject}",
                    m.Topic.topic_type.in_([TRANSCRIPT_TOPIC_TYPE, "doc"]),
                )
            )
        ).scalars().first()
        if doc is None:
            return {"topic_id": str(topic_id), "lines": []}
        messages = (
            await self.session.execute(
                select(m.Message)
                .where(
                    m.Message.topic_id == str(doc.id),
                    m.Message.is_deleted.is_(False),
                )
                .order_by(m.Message.created_at.asc())
                .limit(200)
            )
        ).scalars().all()
        lines: list[dict[str, Any]] = []
        for msg in messages:
            for raw in str(msg.content or "").split("\n"):
                text = _clean_line(raw)
                if not text:
                    continue
                lines.append({"start_s": _parse_stamp_seconds(raw), "text": text})
        return {"topic_id": str(topic_id), "lines": lines}

    # ── calendar (Phase 4) ───────────────────────────────────────────────

    async def calendar(
        self,
        viewer: UUID,
        window_from: datetime,
        window_to: datetime,
    ) -> list[dict[str, Any]]:
        """Lessons with meeting times in [window_from, window_to) across the
        classroom-enabled streams the viewer can access — the dashboard
        calendar's source rows. ONE batched lesson→topic query, then a
        single visibility pass over the DISTINCT streams (the search-
        messages pattern: ``filter_visible_streams`` needs ``user.teams``
        + ``stream.teams`` loaded). No per-row ``session.get`` (house
        perf rule).

        ``call_live`` is deliberately NOT computed here — the client
        derives it from its realtime call map (``sf-topic-{id}``).
        """
        rows = (
            await self.session.execute(
                select(m.ClassroomLesson, m.Topic)
                .join(m.Topic, m.Topic.id == m.ClassroomLesson.topic_id)
                .where(
                    m.ClassroomLesson.starts_at >= window_from,
                    m.ClassroomLesson.starts_at < window_to,
                )
                .order_by(m.ClassroomLesson.starts_at)
            )
        ).all()
        stream_ids = {str(topic.stream_id) for _, topic in rows}
        if not stream_ids:
            return []

        # Visibility (guards need user.teams + stream.teams loaded —
        # same loader shape the message-search controller uses).
        from app.domain.streams.guards import filter_visible_streams

        user_row = (
            await self.session.execute(
                select(m.User)
                .where(m.User.id == str(viewer))
                .options(
                    noload("*"),
                    selectinload(m.User.teams).options(selectinload(m.TeamMember.team).options(noload("*"))),
                )
            )
        ).scalar_one()
        streams = list(
            (
                await self.session.execute(
                    select(m.Stream)
                    .where(m.Stream.id.in_(stream_ids))
                    .options(noload("*"), selectinload(m.Stream.teams).options(noload("*")))
                )
            )
            .scalars()
            .all()
        )
        visible = await filter_visible_streams(user_row, streams, session=self.session)
        visible_ids = {str(s.id) for s in visible}

        # Classroom enablement per stream (ONE settings fetch, then the
        # same evaluator the schedule/guards use — per-stream overrides
        # honored; never a second query per row).
        from app.domain.classroom.policy import get_classroom_settings

        settings = await get_classroom_settings(self.session)

        names = {str(s.id): (s.name or "") for s in streams}
        out: list[dict[str, Any]] = []
        for lesson, topic in rows:
            sid = str(topic.stream_id)
            if sid not in visible_ids:
                continue
            if not settings.for_stream(sid).enabled:
                continue
            # DateTimeUTC keeps everything tz-aware UTC, but a naive
            # value (should never happen through this type) is treated
            # as UTC explicitly — the wire ALWAYS carries an offset so
            # client-local rendering stays correct.
            starts = lesson.starts_at if lesson.starts_at.tzinfo else lesson.starts_at.replace(tzinfo=UTC)
            ends = lesson.ends_at
            if ends is not None and not ends.tzinfo:
                ends = ends.replace(tzinfo=UTC)
            out.append(
                {
                    "lesson_id": str(lesson.id),
                    "topic_id": str(topic.id),
                    "stream_id": sid,
                    "stream_name": names.get(sid, ""),
                    "title": topic.subject,
                    "starts_at": starts.isoformat(),
                    "ends_at": ends.isoformat() if ends else None,
                }
            )
        return out
