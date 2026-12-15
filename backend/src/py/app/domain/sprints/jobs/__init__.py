"""SAQ background job (F6 + 2026-11 closing flow): end-of-sprint sweep.

Hourly cron. Two passes over ACTIVE sprints:

1. ANNOUNCE — within 1 day of ``ends_at`` (one-shot per sprint via
   ``closing_announced_at``): participants learn the sprint closes and the
   stream owner is prompted to close it (completion points pay at close).
2. AUTO-CLOSE — still open 1 day PAST ``ends_at``: closes automatically
   (points pay, unfinished topics carry over) and starts the next sprint —
   the stream's earliest planned sprint, or a fresh one with the same
   interval when nothing is planned.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy import select

from app.db import models as m
from app.domain.sprints.deps import provide_sprint_service
from app.domain.sprints.services import AUTO_CLOSE_GRACE, CLOSE_ANNOUNCE_LEAD
from app.lib.deps import provide_services

logger = structlog.get_logger()


async def close_due_sprints(ctx: dict[str, Any]) -> dict[str, Any]:
    """Announce closings, then auto-close sprints past their grace window."""
    now = datetime.now(UTC)
    announced: list[dict[str, str]] = []
    closed: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []

    async with provide_services(provide_sprint_service) as (sprint_service,):
        session = sprint_service.repository.session

        # ── 1. closing announcements (T-1 day, one-shot per sprint) ─────
        due_announce = (
            (
                await session.execute(
                    select(m.Sprint).where(
                        m.Sprint.status == "active",
                        m.Sprint.ends_at <= now + CLOSE_ANNOUNCE_LEAD,
                        m.Sprint.closing_announced_at.is_(None),
                    )
                )
            )
            .scalars()
            .all()
        )
        for sprint in due_announce:
            # capture scalars before the service commits (expiry = sync IO)
            sprint_id = str(sprint.id)
            name = sprint.name
            try:
                if await sprint_service.announce_closing(sprint, now=now):
                    announced.append({"sprint_id": sprint_id, "name": name})
            except Exception as e:  # noqa: BLE001 - one bad sprint must not stop the sweep
                logger.warning("sprint_announce_failed", sprint_id=sprint_id, error=str(e))
                skipped.append({"sprint_id": sprint_id, "reason": str(e)})

        # ── 2. auto-close (ends_at + grace) and roll the next sprint ────
        due_close = (
            (
                await session.execute(
                    select(m.Sprint).where(
                        m.Sprint.status == "active",
                        m.Sprint.ends_at <= now - AUTO_CLOSE_GRACE,
                    )
                )
            )
            .scalars()
            .all()
        )
        for sprint in due_close:
            # capture scalars before the service commits (expiry = sync IO)
            sprint_id = str(sprint.id)
            actor_id = sprint.stream.owner_id if sprint.stream else None
            if actor_id is None:
                skipped.append({"sprint_id": sprint_id, "reason": "stream has no owner to attribute"})
                continue
            try:
                summary = await sprint_service.auto_close(sprint, actor_id=actor_id)
                closed.append(summary)
            except Exception as e:  # noqa: BLE001 - one bad sprint must not stop the sweep
                logger.warning("sprint_auto_close_failed", sprint_id=sprint_id, error=str(e))
                skipped.append({"sprint_id": sprint_id, "reason": str(e)})

    return {
        "announced_count": len(announced),
        "announced": announced,
        "closed_count": len(closed),
        "closed": closed,
        "skipped": skipped,
    }
