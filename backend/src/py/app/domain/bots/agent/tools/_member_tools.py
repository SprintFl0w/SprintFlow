"""Sprinty member automation tools (update_my_task, list_users, manage_pins)."""

from __future__ import annotations

from typing import cast
from uuid import UUID

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _as_pk, _can_see_stream
from app.domain.bots.agent.tools._link_tools import _is_untouchable_topic
from app.domain.bots.agent.tools._shared import _activity_row, _publish_event, _resolve_stream, _resolve_topic
from app.domain.topics.services.field_links import apply_status_progress_links

# ════════════════════════════════════════════════════════════════════════
# Careful member automations (2026-10) — write operations a NORMAL user can
# already do in the UI, exposed to Sprinty with the same guardrails:
#
# - ``update_my_task``  — status/progress ONLY on tasks the requester is
#   assigned to or reported (the board lets every member move their own
#   work; everything else stays admin-only).
# - ``manage_pins``     — the stream pinned bar; the HTTP pin endpoints
#   already allow any member who can see the stream, so the tool enforces
#   the same visibility scope.
# - ``list_users``      — the public directory (name/username/email), used
#   to resolve people before assigning or mentioning them.
# ════════════════════════════════════════════════════════════════════════


async def tool_update_my_task(
    ctx: AgentContext,
    topic_id: str,
    status: str | None = None,
    progress: str | None = None,
) -> str:
    """Update status/progress on a task the requester owns (assignee/reporter).

    Self-scoped member automation: ONLY these two fields, ONLY on the
    requester's own tasks. Admins keep the unrestricted ``update_task``.
    """
    from app.lib.utils.emoji_parser import normalize_progress
    from app.lib.utils.stream_statuses import resolve_status_input

    if status is None and progress is None:
        return "Nothing to change — pass status and/or progress."

    topic = await _resolve_topic(ctx.session, topic_id)
    if topic is None:
        return f"Task `{topic_id}` not found."
    blocked = _is_untouchable_topic(topic)
    if blocked:
        return blocked
    # ⭐ Simple topics (2026-10) are chat threads — status/progress are
    # task fields and never apply (they never convert either).
    if getattr(topic, "topic_type", "task") == "simple":
        from app.domain.topics.services import SIMPLE_NOT_A_TASK_MESSAGE

        return f"{SIMPLE_NOT_A_TASK_MESSAGE} Simple topics never convert to tasks and task fields do not apply."

    me = str(ctx.requester_id)
    is_assignee = topic.assignee_id is not None and str(topic.assignee_id) == me
    is_reporter = topic.reporter_id is not None and str(topic.reporter_id) == me
    if not (ctx.is_admin or is_assignee or is_reporter):
        return (
            "You can only update the status/progress of tasks you are "
            "assigned to or reported — **"
            f"{topic.subject}** is not yours. An administrator can change it."
        )

    changes: list[dict] = []
    if status is not None:
        try:
            new_status = await resolve_status_input(ctx.session, topic.stream_id, status)
        except ValueError as exc:
            return f"Invalid status: {exc}"
        if new_status != topic.status:
            changes.append({"field": "status", "old": topic.status, "new": new_status})
            topic.status = new_status
    if progress is not None:
        new_progress = normalize_progress(progress)
        if new_progress != topic.progress:
            changes.append({"field": "progress", "old": topic.progress, "new": new_progress})
            topic.progress = new_progress
    # Linked transitions (2026-10): same matrix as every surface
    # (one authority — field_links.py); subsumes the completed-only rule.
    linked = await apply_status_progress_links(
        topic,
        session=ctx.session,
        stream_id=topic.stream_id,
        explicit_status=status is not None,
        explicit_progress=progress is not None,
    )
    for field, old_value, new_value in linked:
        changes.append({"field": field, "old": old_value, "new": new_value})

    if not changes:
        return "Nothing to change — every provided field already has that value."

    for change in changes:
        ctx.session.add(
            _activity_row(
                str(topic.id), ctx.requester_id, "field_update", change["field"], change["old"], change["new"]
            )
        )
    try:
        await ctx.session.commit()
    except Exception as exc:  # noqa: BLE001
        await ctx.session.rollback()
        return f"Update failed: {exc}"

    for change in changes:
        event = {
            "type": "topic.updated",
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
            "field": change["field"],
            "old_value": str(change["old"]) if change["old"] is not None else None,
            "new_value": str(change["new"]) if change["new"] is not None else None,
            "updated_by": str(ctx.requester_id),
        }
        await _publish_event(ctx.channels, event, f"topic:{topic.id}", f"stream:{topic.stream_id}")

    summary = ", ".join(f"{c['field']} → {c['new']}" for c in changes)
    return f"Updated **{topic.subject}** (`{topic.task_id or topic.id}`): {summary}."


async def tool_list_users(ctx: AgentContext, query: str | None = None, limit: int = 20) -> str:
    """User directory (same basic fields the public users endpoint returns)."""
    from sqlalchemy import func, or_, select

    limit = max(1, min(int(limit or 20), 50))
    stmt = select(m.User).order_by(m.User.name.asc().nullslast())
    if query and query.strip():
        term = f"%{query.strip().lstrip('@')}%"
        stmt = stmt.where(
            or_(
                m.User.name.ilike(term),
                m.User.username.ilike(term),
                m.User.email.ilike(term),
            )
        )
    total = (await ctx.session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await ctx.session.execute(stmt.limit(limit))).scalars().all()
    if not rows:
        return "No matching users."

    lines = [f"Users ({total} match(es), showing {len(rows)}):"]
    for user in rows:
        flags = []
        if not user.is_active:
            flags.append("inactive")
        if ctx.is_admin and user.is_superuser:
            flags.append("admin")
        flag_note = f" ({', '.join(flags)})" if flags else ""
        lines.append(f"- **{user.name or user.email}** (@{user.username}, {user.email}) — id `{user.id}`{flag_note}")
    return "\n".join(lines)


async def tool_manage_pins(
    ctx: AgentContext,
    action: str,
    stream_id: str | None = None,
    topic_id: str | None = None,
    message_id: str | None = None,
    pin_id: str | None = None,
    label: str | None = None,
) -> str:
    """Stream pinned bar: list / pin / unpin (visibility-scoped, max 3 pins).

    Mirrors the HTTP pin endpoints: any member who can see the stream may
    pin or unpin. Admins are unrestricted.
    """
    from app.domain.streams.services.pins import StreamPinError, StreamPinService

    action = (action or "").strip().lower()
    pin_service = StreamPinService(session=ctx.session)

    if action == "list":
        stream = await _resolve_stream(ctx.session, stream_id or ctx.stream_id)
        if stream is None:
            return "Stream not found — pass a stream_id (or stream name), or ask from within a project."
        if not await _can_see_stream(ctx, stream):
            return "That project is not visible to you (team-restricted)."
        pins = await pin_service.list_for_stream(stream.id)
        if not pins:
            return f"**{stream.name}** has no pins yet — pin one with action=pin."
        lines = [f"Pins in **{stream.name}** ({len(pins)}/{pin_service.MAX_PINS_PER_STREAM}):"]
        for item in pins:
            target = item.get("topic_id") or item.get("message_id") or "?"
            lines.append(
                f"- [{item.get('kind') or 'item'}] {item.get('label') or target} — "
                f"pin `{item['id']}`, position {item.get('position')}"
            )
        return "\n".join(lines)

    if action == "pin":
        stream = await _resolve_stream(ctx.session, stream_id or ctx.stream_id)
        if stream is None:
            return "Stream not found — pass a stream_id (or stream name), or ask from within a project."
        if not await _can_see_stream(ctx, stream):
            return "That project is not visible to you (team-restricted)."
        if bool(topic_id) == bool(message_id):
            return "Pass exactly one of topic_id (task/doc) or message_id to pin."
        try:
            # casts: ids are LLM-supplied strings — _as_pk parses them when
            # possible and passes anything else through unchanged (see
            # _sprint_tools); ctx.requester_id is a server-issued UUID string
            pin = await pin_service.pin(
                stream_id=stream.id,
                pinned_by=cast("UUID", _as_pk(ctx.requester_id)),
                message_id=cast("UUID", _as_pk(message_id)) if message_id else None,
                topic_id=cast("UUID", _as_pk(topic_id)) if topic_id else None,
                label=(label or None),
            )
        except StreamPinError as exc:
            return f"Pin failed: {exc}"
        except Exception as exc:  # noqa: BLE001 — surface errors to the model
            await ctx.session.rollback()
            return f"Pin failed: {exc}"
        await ctx.session.commit()
        await _publish_event(
            ctx.channels,
            {"type": "pin.created", "stream_id": str(stream.id), "pin_id": str(pin.id)},
            f"stream:{stream.id}",
        )
        return (
            f"Pinned to **{stream.name}**: “{(pin.label or '')[:120]}” — pin `{pin.id}` "
            f"({len(await pin_service.list_for_stream(stream.id))}/{pin_service.MAX_PINS_PER_STREAM} used)."
        )

    if action == "unpin":
        if not pin_id:
            return "Pass the pin_id to remove (list shows the ids)."
        row = await ctx.session.get(m.StreamPin, _as_pk(pin_id))
        if row is None:
            return f"Pin `{pin_id}` not found."
        stream = await ctx.session.get(m.Stream, row.stream_id)
        if stream is None or not await _can_see_stream(ctx, stream):
            return "That pin's project is not visible to you (team-restricted)."
        stream_id_str = str(stream.id)
        pin_label = (row.label or "")[:120]
        try:
            await pin_service.unpin(row.id)
        except Exception as exc:  # noqa: BLE001
            await ctx.session.rollback()
            return f"Unpin failed: {exc}"
        await _publish_event(
            ctx.channels,
            {"type": "pin.removed", "stream_id": stream_id_str, "pin_id": str(row.id)},
            f"stream:{stream_id_str}",
        )
        return f"Unpinned “{pin_label}” from **{stream.name}**."

    return f"Unknown action `{action}` — use list, pin or unpin."
