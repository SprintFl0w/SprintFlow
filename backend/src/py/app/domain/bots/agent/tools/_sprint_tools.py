"""Sprinty sprint tools (create/update/assign) — every tier, scoped.

Since 2026-11 these run for EVERY tier with the requester's authority:
the target stream (and each moved task) must be visible to a non-admin.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import cast
from uuid import UUID

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _as_pk
from app.domain.bots.agent.tools._shared import (
    _ensure_visible_stream,
    _ensure_visible_topic,
    _parse_datetime_value,
    _publish_event,
    _resolve_stream,
    _resolve_topic,
)

# Tool ids arrive as LLM-supplied strings: _as_pk parses them to UUID when
# possible and passes anything else through unchanged (the session layers
# coerce). cast() only satisfies the strict UUID service signatures — the
# runtime receives exactly the same value as before. ctx.requester_id is a
# server-issued UUID string by construction.

# ── tool: create_sprint / update_sprint / assign_sprint (every tier) ───


async def tool_create_sprint(
    ctx: AgentContext,
    name: str,
    stream_id: str | None = None,
    starts_at: str | None = None,
    ends_at: str | None = None,
) -> str:
    """Start a sprint (hub doc auto-created — never auto-pinned,
    participants notified) — every tier; the target stream must be visible
    to a non-admin. Refused when the stream has sprints disabled.
    """
    from app.domain.sprints.services import SprintError, SprintService

    resolved_stream = await _resolve_stream(ctx.session, stream_id or ctx.stream_id)
    gate = await _ensure_visible_stream(ctx, resolved_stream)
    if gate is not None:
        return gate

    today = datetime.now(UTC).date()
    try:
        start = (
            _parse_datetime_value(starts_at)
            if starts_at
            else datetime(today.year, today.month, today.day, 9, 0, tzinfo=UTC)
        )
        end = (
            _parse_datetime_value(ends_at)
            if ends_at
            else datetime.fromordinal(start.date().toordinal() + 14).replace(hour=18, tzinfo=UTC)
        )
    except ValueError:
        return "Invalid dates — use YYYY-MM-DD or RFC3339 datetimes."
    if end <= start:
        return "ends_at must be after starts_at."

    sprint_service = SprintService(session=ctx.session)
    try:
        sprint = await sprint_service.start_sprint(
            stream_id=_as_pk(resolved_stream.id),
            name=name.strip()[:80],
            starts_at=start,
            ends_at=end,
            creator_id=cast("UUID", _as_pk(ctx.requester_id)),
        )
    except SprintError as exc:
        return f"Sprint not started: {exc}"
    except Exception as exc:  # noqa: BLE001
        await ctx.session.rollback()
        return f"Sprint start failed: {exc}"

    event = {
        "type": "sprint.started",
        "stream_id": str(resolved_stream.id),
        "sprint_id": str(sprint.id),
        "name": sprint.name,
    }
    await _publish_event(ctx.channels, event, f"stream:{resolved_stream.id}")
    await sprint_service.notify_participants_of_start(
        sprint, actor_id=cast("UUID", _as_pk(ctx.requester_id)), channels=ctx.channels
    )

    return (
        f"Sprint started: **{sprint.name}** (`{sprint.id}`) in `{resolved_stream.name}`, "
        f"{start:%Y-%m-%d} → {end:%Y-%m-%d}. Hub doc `{sprint.doc_topic_id}` created and pinned."
    )


async def tool_update_sprint(
    ctx: AgentContext,
    sprint_id: str,
    ends_at: str | None = None,
    close: bool = False,
    next_sprint_id: str | None = None,
) -> str:
    """Extend a sprint's end date or close it (with carryover) — every
    tier; the sprint's stream must be visible to a non-admin.
    """
    from app.domain.sprints.services import SprintError, SprintService

    sprint = await ctx.session.get(m.Sprint, _as_pk(sprint_id))
    if sprint is None:
        return f"Sprint `{sprint_id}` not found."
    if not ctx.is_admin:
        sprint_stream = await ctx.session.get(m.Stream, _as_pk(sprint.stream_id))
        stream_gate = await _ensure_visible_stream(ctx, sprint_stream)
        if stream_gate is not None:
            return f"Sprint `{sprint_id}` not found."

    sprint_service = SprintService(session=ctx.session)
    notes: list[str] = []
    if ends_at is not None:
        try:
            new_end = _parse_datetime_value(ends_at)
        except ValueError:
            return f"Invalid ends_at {ends_at!r} — use YYYY-MM-DD or an RFC3339 datetime."
        if new_end <= sprint.starts_at:
            return "ends_at must be after the sprint's start."
        sprint.ends_at = new_end
        await ctx.session.commit()
        notes.append(f"ends_at → {new_end:%Y-%m-%d}")
        event = {
            "type": "sprint.updated",
            "stream_id": str(sprint.stream_id),
            "sprint_id": str(sprint.id),
            "name": sprint.name,
            "status": sprint.status,
            "starts_at": sprint.starts_at.isoformat(),
            "ends_at": sprint.ends_at.isoformat(),
            "updated_by": str(ctx.requester_id),
        }
        await _publish_event(ctx.channels, event, f"stream:{sprint.stream_id}")

    if close:
        try:
            result = await sprint_service.close_sprint(
                sprint.id,
                actor_id=cast("UUID", _as_pk(ctx.requester_id)),
                next_sprint_id=cast("UUID", _as_pk(next_sprint_id)) if next_sprint_id else None,
                channels=ctx.channels,
            )
        except SprintError as exc:
            return f"Sprint not closed: {exc}"
        except Exception as exc:  # noqa: BLE001
            await ctx.session.rollback()
            return f"Sprint close failed: {exc}"
        notes.append("closed (carryover applied, review posted)")
        summary = result.get("summary") if isinstance(result, dict) else None
        if summary:
            notes.append(str(summary)[:200])

    if not notes:
        return "Nothing to change — pass ends_at and/or close=true."
    return f"Sprint **{sprint.name}** (`{sprint.id}`): {'; '.join(notes)}."


async def tool_assign_sprint(
    ctx: AgentContext,
    topic_id: str,
    sprint_id: str | None = None,
    remove: bool = False,
) -> str:
    """Move a task in/out of a sprint (or bulk-assign many tasks) — every
    tier; each task (and the target sprint's stream) must be visible to a
    non-admin.

    Pass ``topic_ids`` in ``topic_id`` as a comma-separated list for bulk moves.
    """
    from app.domain.sprints.services import SprintError, SprintService

    ids = [part.strip() for part in str(topic_id).split(",") if part.strip()]
    if not ids:
        return "No topic id given."
    if len(ids) == 1:
        found = [await _resolve_topic(ctx.session, ids[0])]
    else:
        found = [await _resolve_topic(ctx.session, tid) for tid in ids]
    missing = [tid for tid, t in zip(ids, found, strict=False) if t is None]
    if missing:
        return f"Topic(s) not found: {', '.join(missing)}."
    # every id resolved above (the missing check returns early otherwise)
    topics = [t for t in found if t is not None]
    # Visibility gate: a member may only move tasks they can see — an
    # invisible id is refused like a missing one (existence is a leak).
    if not ctx.is_admin:
        for idx, t in enumerate(topics):
            topic_gate = await _ensure_visible_topic(ctx, t)
            if topic_gate is not None:
                return f"Topic(s) not found: {ids[idx]}."
    if any(getattr(t, "topic_type", "task") == "doc" for t in topics):
        return "Docs cannot join sprints."

    sprint = None
    target_sprint_id = None
    if not remove:
        if not sprint_id:
            return "Pass sprint_id, or remove=true to take tasks out of their sprint."
        sprint = await ctx.session.get(m.Sprint, _as_pk(sprint_id))
        if sprint is None:
            return f"Sprint `{sprint_id}` not found."
        if sprint.status != "active":
            return f"Sprint `{sprint.name}` is not active."
        target_sprint_id = sprint.id

    sprint_service = SprintService(session=ctx.session)
    moved: list[str] = []
    errors: list[str] = []
    for topic in topics:
        if sprint is not None and str(sprint.stream_id) != str(topic.stream_id):
            errors.append(f"`{topic.subject}` is in a different stream")
            continue
        try:
            await sprint_service.assign_topic(
                topic_id=_as_pk(topic.id),
                sprint_id=_as_pk(target_sprint_id) if target_sprint_id else None,
                actor_id=cast("UUID", _as_pk(ctx.requester_id)),
                channels=ctx.channels,
            )
            moved.append(f"`{topic.task_id or topic.id}` {topic.subject}")
        except SprintError as exc:
            errors.append(f"`{topic.subject}`: {exc}")
    if not moved:
        return "No tasks moved. " + ("; ".join(errors) if errors else "")
    if remove:
        label = "removed from sprint"
    else:
        # sprint is loaded whenever remove is false (the lookup returns early otherwise)
        assert sprint is not None  # noqa: S101 — mypy narrowing only, cannot fire
        label = f"added to sprint `{sprint.name}`"
    out = f"{len(moved)} task(s) {label}: " + ", ".join(moved) + "."
    if errors:
        out += " Errors: " + "; ".join(errors)
    return out
