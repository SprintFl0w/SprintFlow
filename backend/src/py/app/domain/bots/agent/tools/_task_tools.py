"""Sprinty task CRUD tools (create/update) + admin-only delete.

Since 2026-11 create/update run for EVERY tier with the requester's
authority — the target stream/topic must be visible to a non-admin
(``_ensure_visible_*``); deletes stay admin-only (irreversible).
"""

from __future__ import annotations

from typing import cast
from uuid import UUID

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _as_pk
from app.domain.bots.agent.tools._shared import (
    _activity_row,
    _attach_tags,
    _detach_tags,
    _ensure_visible_stream,
    _ensure_visible_topic,
    _is_clear_value,
    _notify_assignment,
    _parse_datetime_value,
    _publish_event,
    _resolve_stream,
    _resolve_topic,
    _resolve_user,
)
from app.domain.topics.services.field_links import apply_status_progress_links

# ── tool: create_task (every tier, visibility-scoped) ──────────────────


async def tool_create_task(
    ctx: AgentContext,
    subject: str,
    stream_id: str | None = None,
    description: str | None = None,
    priority: str | None = None,
    status: str | None = None,
    progress: str | None = None,
    assignee: str | None = None,
    due_date: str | None = None,
    tags: list[str] | None = None,
    sprint_id: str | None = None,
    topic_type: str | None = None,
) -> str:
    """Create a task (topic) with full metadata — every tier, scoped.

    Runs with the requester's authority: the target stream must be
    visible to them (admins unrestricted); simple-mode streams refuse
    task creation downstream.
    """
    from app.domain.topics.schemas import TopicCreate
    from app.domain.topics.services import TopicService

    resolved_stream = await _resolve_stream(ctx.session, stream_id or ctx.stream_id)
    # Visibility gate BEFORE any write: a member may not create tasks in
    # a stream they cannot see (refusal is a plain "not found" — never
    # confirm an invisible stream's existence).
    gate = await _ensure_visible_stream(ctx, resolved_stream)
    if gate is not None:
        return gate

    assignee_user = await _resolve_user(ctx.session, assignee) if assignee else None
    if assignee and assignee_user is None and not _is_clear_value(assignee):
        return f"Assignee `{assignee}` not found (use a username, email or user id)."

    try:
        due = _parse_datetime_value(due_date) if due_date and not _is_clear_value(due_date) else None
    except ValueError:
        return f"Invalid due_date {due_date!r} — use YYYY-MM-DD or an RFC3339 datetime."

    data = TopicCreate(
        stream_id=_as_pk(resolved_stream.id),
        subject=subject.strip()[:1024],
        content=description or None,
        priority=priority,
        status=status,
        progress=progress,
        assignee_id=assignee_user.id if assignee_user else None,
        due_date=due.isoformat() if due else None,
        tags=tags,
        topic_type=topic_type if topic_type in ("task", "doc") else None,
    )
    topic_service = TopicService(session=ctx.session)
    try:
        # cast: requester ids are server-issued UUID strings (see _sprint_tools)
        topic = await topic_service.create(data, cast("UUID", _as_pk(ctx.requester_id)))
    except ValueError as exc:
        # Simple-mode streams refuse task/doc creation (2026-10) — point
        # the model at the right tool; other ValueErrors return verbatim.
        rejection = f"Task rejected: {exc}"
        if "Simple stream" in str(exc):
            rejection += " — use create_simple_topic for this stream (chat-only)."
        return rejection
    except Exception as exc:  # noqa: BLE001 — surface errors to the model
        await ctx.session.rollback()
        return f"Task creation failed: {exc}"

    attached = await _attach_tags(ctx.session, topic, tags or []) if tags else []
    sprint_note = ""
    if sprint_id:
        sprint = await ctx.session.get(m.Sprint, _as_pk(sprint_id))
        if sprint is None:
            await ctx.session.rollback()
            return f"Sprint `{sprint_id}` not found — task {topic.task_id or topic.id} was created but NOT added to a sprint."
        if str(sprint.stream_id) != str(topic.stream_id):
            await ctx.session.rollback()
            return f"Sprint `{sprint.name}` belongs to a different stream — task created but NOT added to it."
        topic.sprint_id = sprint.id
        sprint_note = f", added to sprint `{sprint.name}`"
    await ctx.session.commit()

    event = {
        "type": "topic.created",
        "topic_id": str(topic.id),
        "stream_id": str(topic.stream_id),
        "subject": topic.subject,
        "status": topic.status,
        "priority": topic.priority,
        "progress": topic.progress,
        "task_id": topic.task_id,
        "task_type": topic.task_type,
        "reporter_id": str(ctx.requester_id),
    }
    await _publish_event(ctx.channels, event, f"stream:{topic.stream_id}")
    if assignee_user:
        await _notify_assignment(ctx, topic, str(assignee_user.id))

    tag_note = f", tags: {', '.join(attached)}" if attached else ""
    return (
        f"Task created: **{topic.subject}** — id `{topic.id}`, task id "
        f"`{topic.task_id or '—'}` in stream `{resolved_stream.name}`, status "
        f"`{topic.status}`, priority `{topic.priority}`{sprint_note}{tag_note}."
    )


# ── tool: update_task (every tier, visibility-scoped) ──────────────────


async def tool_update_task(
    ctx: AgentContext,
    topic_id: str,
    subject: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    progress: str | None = None,
    assignee: str | None = None,
    due_date: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    add_tags: list[str] | None = None,
    remove_tags: list[str] | None = None,
    sprint_id: str | None = None,
    remove_sprint: bool = False,
    stream_id: str | None = None,
) -> str:
    """Update any field(s) of one task — every tier, visibility-scoped.
    Unset fields stay unchanged; pass ``"none"`` for assignee/due_date to
    clear them. The task AND a move target stream must be visible to a
    non-admin requester (admins unrestricted).
    """
    from app.lib.utils.emoji_parser import normalize_priority, normalize_progress
    from app.lib.utils.stream_statuses import resolve_status_input

    topic = await _resolve_topic(ctx.session, topic_id)
    # Visibility gate BEFORE any read-through: an invisible task is a
    # plain "not found" (DM house style — existence is a leak).
    gate = await _ensure_visible_topic(ctx, topic)
    if gate is not None:
        return gate
    if getattr(topic, "topic_type", "task") == "lobby":
        return "The (lobby) topic is stream chat — status/priority/assignment do not apply."
    if getattr(topic, "topic_type", "task") == "dm":
        return "DM threads are private conversations — they cannot be edited as tasks."
    # ⭐ Simple topics (2026-10) are chat threads — task fields do not
    # apply and they NEVER convert. Subject/description/tags/stream moves
    # stay allowed (chat metadata); any task-field edit is refused with
    # the verbatim refusal + a convert hint.
    if getattr(topic, "topic_type", "task") == "simple" and (
        status is not None
        or priority is not None
        or progress is not None
        or assignee is not None
        or due_date is not None
        or sprint_id is not None
        or remove_sprint
    ):
        from app.domain.topics.services import SIMPLE_NOT_A_TASK_MESSAGE

        return f"{SIMPLE_NOT_A_TASK_MESSAGE} Simple topics never convert to tasks and task fields do not apply."

    changes: list[dict] = []

    if subject is not None and subject.strip() and subject.strip() != topic.subject:
        changes.append({"field": "subject", "old": topic.subject, "new": subject.strip()})
        topic.subject = subject.strip()

    if status is not None:
        try:
            new_status = await resolve_status_input(ctx.session, topic.stream_id, status)
        except ValueError as exc:
            invalid = f"Invalid status: {exc}"
            # Defensive: if a simple-topic refusal ever routes through
            # status resolution, keep the verbatim refusal + the hint.
            if "Simple topics are chat threads" in str(exc):
                invalid += " Simple topics never convert to tasks and task fields do not apply."
            return invalid
        if new_status != topic.status:
            changes.append({"field": "status", "old": topic.status, "new": new_status})
            topic.status = new_status

    if priority is not None:
        new_priority = normalize_priority(priority)
        if new_priority != topic.priority:
            changes.append({"field": "priority", "old": topic.priority, "new": new_priority})
            topic.priority = new_priority

    if progress is not None:
        new_progress = normalize_progress(progress)
        if new_progress != topic.progress:
            changes.append({"field": "progress", "old": topic.progress, "new": new_progress})
            topic.progress = new_progress

    # Linked transitions (2026-10): Sprinty's task edits obey the same
    # status ⇄ progress matrix as every other surface (one authority —
    # field_links.py). The legacy completed-only rule is subsumed.
    linked = await apply_status_progress_links(
        topic,
        session=ctx.session,
        stream_id=topic.stream_id,
        explicit_status=status is not None,
        explicit_progress=progress is not None,
    )
    for field, old_value, new_value in linked:
        changes.append({"field": field, "old": old_value, "new": new_value})

    assignee_user: m.User | None = None
    if assignee is not None:
        if _is_clear_value(assignee):
            new_assignee = None
        else:
            assignee_user = await _resolve_user(ctx.session, assignee)
            if assignee_user is None:
                return f"Assignee `{assignee}` not found (use a username, email or user id). Nothing was changed."
            new_assignee = assignee_user.id
        if (str(topic.assignee_id) if topic.assignee_id else None) != (str(new_assignee) if new_assignee else None):
            changes.append(
                {
                    "field": "assignee_id",
                    "old": str(topic.assignee_id) if topic.assignee_id else None,
                    "new": str(new_assignee) if new_assignee else None,
                }
            )
            topic.assignee_id = new_assignee

    if due_date is not None:
        if _is_clear_value(due_date):
            new_due = None
        else:
            try:
                new_due = _parse_datetime_value(due_date)
            except ValueError:
                return f"Invalid due_date {due_date!r} — use YYYY-MM-DD or an RFC3339 datetime. Nothing was changed."
        old_due_str = topic.due_date.isoformat() if topic.due_date else None
        new_due_str = new_due.isoformat() if new_due else None
        if old_due_str != new_due_str:
            changes.append({"field": "due_date", "old": old_due_str, "new": new_due_str})
            topic.due_date = new_due

    # description = rewrite of the first message (the task body, F7)
    description_changed = False
    if description is not None and description.strip():
        first_message = None
        if topic.first_message_id:
            first_message = await ctx.session.get(m.Message, topic.first_message_id)
        if first_message is not None:
            if first_message.content != description:
                changes.append(
                    {"field": "description", "old": (first_message.content or "")[:80], "new": description[:80]}
                )
                first_message.content = description
                description_changed = True
        else:
            message = m.Message(
                topic_id=str(topic.id),
                sender_id=str(ctx.requester_id),
                content=description,
                is_first_message=True,
            )
            ctx.session.add(message)
            await ctx.session.flush()
            # str pk on a UUID column: SQLAlchemy coerces on flush (house
            # str-id convention; same assignment lives in TopicService.create)
            topic.first_message_id = str(message.id)  # type: ignore[assignment]
            changes.append({"field": "description", "old": None, "new": description[:80]})
            description_changed = True

    tag_notes: list[str] = []
    if tags is not None:
        for tag in list(topic.tag_objs):
            topic.tag_objs.remove(tag)
        attached = await _attach_tags(ctx.session, topic, tags)
        if attached or topic.tags:
            changes.append({"field": "tags", "old": None, "new": ", ".join(t.name for t in topic.tag_objs)})
            tag_notes.append(f"tags set to: {', '.join(t.name for t in topic.tag_objs) or '(none)'}")
    if add_tags:
        attached = await _attach_tags(ctx.session, topic, add_tags)
        if attached:
            changes.append({"field": "tags", "old": None, "new": ", ".join(attached)})
            tag_notes.append(f"added tags: {', '.join(attached)}")
    if remove_tags:
        detached = await _detach_tags(ctx.session, topic, remove_tags)
        if detached:
            changes.append({"field": "tags", "old": ", ".join(detached), "new": None})
            tag_notes.append(f"removed tags: {', '.join(detached)}")

    sprint_note = ""
    if remove_sprint or (sprint_id and _is_clear_value(sprint_id)):
        if topic.sprint_id:
            old_name = await ctx.session.get(m.Sprint, topic.sprint_id)
            changes.append(
                {"field": "sprint_id", "old": str(old_name.name) if old_name else str(topic.sprint_id), "new": None}
            )
            topic.sprint_id = None
            sprint_note = "removed from its sprint"
    elif sprint_id is not None:
        sprint = await ctx.session.get(m.Sprint, _as_pk(sprint_id))
        if sprint is None:
            await ctx.session.rollback()
            return f"Sprint `{sprint_id}` not found. Nothing was changed."
        if str(sprint.stream_id) != str(topic.stream_id):
            await ctx.session.rollback()
            return f"Sprint `{sprint.name}` belongs to a different stream. Nothing was changed."
        if sprint.status != "active":
            await ctx.session.rollback()
            return f"Sprint `{sprint.name}` is not active. Nothing was changed."
        if topic.sprint_id != sprint.id:
            changes.append(
                {"field": "sprint_id", "old": str(topic.sprint_id) if topic.sprint_id else None, "new": sprint.name}
            )
            topic.sprint_id = sprint.id
            sprint_note = f"added to sprint `{sprint.name}`"

    moved_note = ""
    if stream_id is not None:
        target_stream = await _resolve_stream(ctx.session, stream_id)
        # Moving across streams: the TARGET must be visible to a non-admin
        # too (the source was already gated above).
        move_gate = await _ensure_visible_stream(ctx, target_stream)
        if move_gate is not None:
            return f"{move_gate} Nothing was changed."
        if str(target_stream.id) != str(topic.stream_id):
            changes.append({"field": "stream_id", "old": str(topic.stream_id), "new": target_stream.name})
            topic.stream_id = target_stream.id
            moved_note = f"moved to stream `{target_stream.name}`"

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
    except Exception as exc:  # noqa: BLE001 — surface errors to the model
        await ctx.session.rollback()
        return f"Update failed: {exc}"

    for change in changes:
        event_single = {
            "type": "topic.updated",
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
            "field": change["field"],
            "old_value": str(change["old"]) if change["old"] is not None else None,
            "new_value": str(change["new"]) if change["new"] is not None else None,
            "updated_by": str(ctx.requester_id),
        }
        await _publish_event(ctx.channels, event_single, f"topic:{topic.id}", f"stream:{topic.stream_id}")

    if assignee_user:
        await _notify_assignment(ctx, topic, str(assignee_user.id))

    summary = ", ".join(c["field"] for c in changes)
    notes = " · ".join(
        n for n in [sprint_note, moved_note, *tag_notes, "description updated" if description_changed else ""] if n
    )
    return f"Updated **{topic.subject}** (`{topic.id}`): {summary}" + (f" — {notes}" if notes else "") + "."


# ── tool: delete_task (superuser CRUD, confirm-guarded) ────────────────


async def tool_delete_task(ctx: AgentContext, topic_id: str, confirm: bool = False) -> str:
    """Delete a task/topic permanently. Superuser only.

    Destructive: ``confirm`` must be true, and the model must only pass it
    after the requester explicitly confirmed in the conversation.
    """
    topic = await _resolve_topic(ctx.session, topic_id)
    if topic is None:
        return f"Topic `{topic_id}` not found."
    if getattr(topic, "topic_type", "task") == "lobby":
        return "The (lobby) topic is the stream's global chat — it cannot be deleted."
    if getattr(topic, "topic_type", "task") == "dm":
        return "DM threads cannot be deleted as tasks."
    if not confirm:
        return (
            f"CONFIRMATION REQUIRED — deleting **{topic.subject}** (`{topic.id}`, "
            f"stream `{topic.stream_id}`) removes the task, its chat thread and "
            "its activity history PERMANENTLY. Ask the requester to confirm "
            "(e.g. reply 'yes, delete it'), then call again with confirm=true."
        )

    stream_id = str(topic.stream_id) if topic.stream_id else None
    subject = topic.subject
    from app.domain.topics.services import TopicService

    topic_service = TopicService(session=ctx.session)
    await topic_service.delete(topic.id)
    await ctx.session.commit()

    event = {
        "type": "topic.deleted",
        "topic_id": str(topic.id),
        "stream_id": stream_id,
        "subject": subject,
    }
    await _publish_event(ctx.channels, event, f"topic:{topic.id}", *([f"stream:{stream_id}"] if stream_id else []))
    return f"Deleted task **{subject}** (`{topic.id}`)."
