"""Classroom SAQ sweep — quiz auto-close only (2026-12 consolidation).

The session lifecycle (open/end/archive) DIED with ``class_session``:
a lesson's room is live when people are in it and over when the
``room_finished`` webhook lands — the call machinery owns that, and the
attendance hooks (``_webhooks._classroom_attendance``) ride the same
events. Nothing to sweep there anymore.

What still needs a timer: LIVE quizzes with an ``auto_close_seconds``
window — closed here (grading runs inside ``close_quiz``;
system-graded, no actor).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import select

from app.db import models as m
from app.domain.classroom.deps import provide_quiz_service
from app.lib.deps import provide_services

logger = structlog.get_logger()


async def classroom_quiz_sweep(ctx: dict[str, Any]) -> dict[str, Any]:
    """Close live quizzes past their auto_close window (idempotent)."""
    now = datetime.now(UTC)
    quizzes_closed: list[str] = []

    async with provide_services(provide_quiz_service) as (quiz_service,):
        q_session = quiz_service.repository.session
        live_quizzes = (
            (
                await q_session.execute(
                    select(m.Quiz).where(
                        m.Quiz.status == "live",
                        m.Quiz.auto_close_seconds.is_not(None),
                        m.Quiz.opened_at.is_not(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        for q in live_quizzes:
            qid = str(q.id)
            opened_at = q.opened_at
            seconds = int(q.auto_close_seconds or 0)
            try:
                if opened_at is not None and opened_at + timedelta(seconds=seconds) <= now:
                    await quiz_service.close_quiz(q.id, actor_id=None)
                    quizzes_closed.append(qid)
            except Exception as e:  # noqa: BLE001
                logger.warning("classroom_quiz_autoclose_failed", quiz_id=qid, error=str(e))

    return {"quizzes_closed": quizzes_closed}
