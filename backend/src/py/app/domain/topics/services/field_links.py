"""Linked status ⇄ progress transitions (2026-10) — the ONE authority.

Every mutation surface (topic PATCH, /status endpoint, slash commands)
runs its changed topic through :func:`apply_status_progress_links` so the
card trio can never contradict itself, no matter which surface moved.

The approved matrix (user rulings):
- progress → started/progressing/mostly_done while New
  ⇒ status In Progress (work began)
- progress → complete while New/In Progress/Checked In/Blocked
  ⇒ status Completed (100% = done)
- progress drops out of complete on a Completed task
  ⇒ status In Progress (reopen; checked-in would snap back to 100%)
- status → New ⇒ progress Empty (reopened-as-new resets)
- status → Checked In ⇒ progress 100% (session submitted)
- status → In Progress with 0% ⇒ progress at least Started
- Blocked/Cancelled keep progress (half-done work is history)
- Priority stays an independent axis.

Precedence: an explicitly-set status wins over an explicitly-set
progress in the same request (keeps the house "completed = 100%" rule).

Custom per-stream workflows gate every STATUS link: a target the
vocabulary rejects is skipped (or the fallback taken) — the progress
side of a link never fires for a status the stream doesn't define.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.lib.utils.emoji_parser import normalize_progress
from app.lib.utils.stream_statuses import resolve_status_input

_LINK_OPEN_STATUSES = {"not_started", "in_progress", "blocked"}
_PROGRESS_WORKING = ("started", "progressing", "mostly_done")


async def _linked_status(
    session: AsyncSession,
    stream_id: str | uuid.UUID | None,
    *candidates: str,
) -> str | None:
    """First candidate the stream's workflow actually allows (canonical)."""
    for cand in candidates:
        try:
            resolved = await resolve_status_input(session, stream_id, cand)
        except ValueError:
            continue  # custom vocabulary rejects it — try the fallback
        if resolved == cand:
            return resolved
    return None


async def apply_status_progress_links(
    topic: m.Topic,
    *,
    session: AsyncSession,
    stream_id: str | uuid.UUID | None,
    explicit_status: bool,
    explicit_progress: bool,
) -> list[tuple[str, str, str]]:
    """Converge ``topic.status``/``topic.progress`` onto the approved matrix.

    Mutates the topic in place and returns every applied transition as
    ``(field, old_value, new_value)`` — callers turn those into activity
    rows and realtime events with their own house shapes.
    """
    applied: list[tuple[str, str, str]] = []
    for _ in range(3):  # the rules converge in ≤2 passes
        linked: list[tuple[str, str]] = []

        if (
            normalize_progress(topic.progress) == "complete"
            and topic.status in _LINK_OPEN_STATUSES
            and not explicit_status
        ):
            # 100% done ⇒ completed (unless this request set the status itself)
            resolved = await _linked_status(session, stream_id, "completed")
            if resolved:
                linked.append(("status", resolved))
        elif topic.status == "completed" and normalize_progress(topic.progress) != "complete":
            if explicit_progress and not explicit_status:
                # Explicit progress drop on a completed task = reopen.
                # in_progress, NOT checked-in: checked-in now forces 100%
                # itself, so reopening into it would snap straight back.
                resolved = await _linked_status(session, stream_id, "in_progress")
                if resolved:
                    linked.append(("status", resolved))
            else:
                # Status is the driver: a completed task is always 100% done
                linked.append(("progress", "complete"))

        if topic.status == "checked-in" and normalize_progress(topic.progress) != "complete":
            # Checked In = the work session is submitted ⇒ 100%
            linked.append(("progress", "complete"))

        if topic.status == "in_progress" and normalize_progress(topic.progress) == "empty":
            # In Progress with 0% is a contradiction ⇒ at least Started
            linked.append(("progress", "started"))

        if topic.status == "not_started" and explicit_status and normalize_progress(topic.progress) != "empty":
            # Reopened as New: progress resets
            linked.append(("progress", "empty"))
        elif (
            topic.status == "not_started"
            and not explicit_status
            and normalize_progress(topic.progress) in _PROGRESS_WORKING
        ):
            # Work began ⇒ it can't stay New
            resolved = await _linked_status(session, stream_id, "in_progress")
            if resolved:
                linked.append(("status", resolved))

        if not linked:
            break
        for field, new_value in linked:
            old_value = str(getattr(topic, field))
            if new_value == old_value:
                continue
            applied.append((field, old_value, new_value))
            setattr(topic, field, new_value)
    return applied
