"""Sprinty query tools: slash-command execution, RAG search, topic context, sprint overview."""

from __future__ import annotations

import structlog

from app.db import models as m
from app.domain.bots.agent.tools._context import (
    READONLY_COMMANDS,
    AgentContext,
    _accessible_topic_condition,
    _as_pk,
    _clip,
    _visible_stream_ids,
)
from app.domain.bots.agent.tools._doc_tools import _attachment_line
from app.domain.bots.agent.tools._shared import _first_message_map, _resolve_topic, _stream_name_map, _user_name_map

logger = structlog.get_logger()


# ── tool: run_slash_command ────────────────────────────────────────────


async def tool_run_slash_command(ctx: AgentContext, command: str, topic_id: str | None = None) -> str:
    """Execute a SprintFlow slash command as the requesting user.

    ``topic_id`` targets the command at a specific topic — REQUIRED for
    one-shot state commands (/status, /priority, /assign, /due, …) when the
    target task is not the topic the user is chatting in. Without it,
    context commands apply to the current topic.
    """
    from app.domain.messages.services import MessageService
    from app.lib.utils.slash_commands import parse_slash_command

    raw = (command or "").strip()
    if not raw.startswith("/"):
        raw = f"/{raw}"

    parsed = parse_slash_command(raw)
    if parsed is None:
        return (
            f"Unknown or unparseable command: `{raw}`. Valid commands include "
            "/task, /status, /progress, /priority, /assign, /unassign, /due, "
            "/title, /desc, /sprint, /move, /tasks, /my, /project, /projects."
        )

    if not ctx.is_admin and parsed.command_type not in READONLY_COMMANDS:
        return (
            f"🐾 `{parsed.command_type}` changes project data, which I only "
            "run for admins. For everyone else I can answer questions with "
            "/tasks, /my, /project, /projects — or search: just ask me."
        )

    # Resolve the command target: explicit topic_id wins, else the topic
    # the user is chatting in; stream context comes from either. Short
    # task ids (S6-1) and exact subjects resolve too — same contract as
    # the CRUD tools.
    topic: m.Topic | None = None
    stream_id = ctx.stream_id
    target_topic_id = str(topic_id or ctx.topic_id or "").strip()
    if target_topic_id:
        topic = await _resolve_topic(ctx.session, target_topic_id)
        if topic is None:
            return f"Topic `{target_topic_id}` not found."
        stream_id = str(topic.stream_id)

    # One-shot state commands may name their target task in the command
    # text itself ("/progress S6-1 50%") — the documented syntax. The
    # command executor applies one-shot state only to the chat topic and
    # rejects any other task_id ("Cross-topic updates are not supported"),
    # which made every targeted progress/status toolcall fail. Resolve the
    # token here: a resolvable task becomes the target and the token is
    # blanked so the executor treats it as the current topic. Unresolvable
    # tokens keep flowing so the executor reports the mismatch.
    if parsed.command_type in ("status_update", "progress_update", "priority_update"):
        task_token = str(parsed.args.get("task_id") or "").strip()
        if task_token:
            named = await _resolve_topic(ctx.session, task_token)
            if named is not None:
                topic = named
                stream_id = str(topic.stream_id)
                parsed.args["task_id"] = ""

    message_service = MessageService(session=ctx.session)
    try:
        result = await message_service.execute_command(
            parsed,
            sender_id=ctx.requester_id,
            channels=ctx.channels,
            topic=topic,
            stream_id=stream_id,
            post_result=False,  # the agent composes the final reply itself
        )
        await ctx.session.commit()
    except Exception as exc:  # noqa: BLE001 - surface errors to the model
        logger.warning("sprinty.tool.slash_failed", command=raw, error=str(exc))
        await ctx.session.rollback()
        return f"Command `{raw}` failed: {exc}"

    return result or f"Done — `{raw}` executed successfully."


# ── tool: search_topics (RAG over tasks/docs) ──────────────────────────


async def tool_search_topics(
    ctx: AgentContext,
    query: str,
    stream_id: str | None = None,
    status: str | None = None,
    limit: int = 100,
) -> str:
    """Keyword search over topics (tasks & docs) in SprintFlow."""
    from sqlalchemy import exists, or_, select

    limit = max(1, min(int(limit or 100), 250))
    term = f"%{query.strip()}%"

    # The task description IS the first message (F7) — search it too.
    first_message_matches = exists(
        select(m.Message.id).where(
            m.Message.topic_id == m.Topic.id,
            m.Message.is_first_message == True,  # noqa: E712
            m.Message.is_deleted == False,  # noqa: E712
            m.Message.content.ilike(term),
        )
    )

    visible = await _visible_stream_ids(ctx)
    stmt = select(m.Topic)
    if query.strip():
        stmt = stmt.where(
            or_(
                m.Topic.subject.ilike(term),
                first_message_matches,
            )
        )
    if stream_id:
        if visible is not None and str(stream_id) not in visible:
            return "That project is not visible to you (team-restricted)."
        stmt = stmt.where(m.Topic.stream_id == str(stream_id))
    elif visible is not None:
        stmt = stmt.where(m.Topic.stream_id.in_(visible))
    if status:
        stmt = stmt.where(m.Topic.status == status)
    if not ctx.dm_scope:
        # DM threads are searchable only from a DM run (2026-11). Members
        # never see them here anyway (the hidden host stream is not in
        # their visible set) — this closes the ADMIN global-search hole,
        # where a stream-topic run could match DM first-messages/subjects.
        stmt = stmt.where(m.Topic.topic_type != "dm")
    stmt = stmt.order_by(m.Topic.last_activity_at.desc().nullslast()).limit(limit)

    rows = (await ctx.session.execute(stmt)).scalars().all()
    if not rows:
        return "No matching topics found."

    stream_names = await _stream_name_map(ctx.session, [r.stream_id for r in rows])
    first_messages = await _first_message_map(ctx.session, [t.id for t in rows])
    lines = [
        f"- **{t.subject}** — id `{t.id}`, stream `{stream_names.get(str(t.stream_id), str(t.stream_id))}`, "
        f"status `{t.status}`, priority `{t.priority}`, progress `{t.progress}`"
        + (f", assignee `{t.assignee_id}`" if t.assignee_id else "")
        + (f" — {_clip(first_messages.get(t.id, ''), 1400)}" if first_messages.get(t.id) else "")
        for t in rows
    ]
    return "\n".join(lines)


# ── tool: search_messages (RAG over chat history) ──────────────────────


async def tool_search_messages(
    ctx: AgentContext,
    query: str,
    topic_id: str | None = None,
    stream_id: str | None = None,
    limit: int = 150,
) -> str:
    """Keyword search over chat messages, newest matches first."""
    from sqlalchemy import select

    limit = max(1, min(int(limit or 150), 300))
    term = f"%{query.strip()}%"

    scope = await _accessible_topic_condition(ctx)
    stmt = (
        select(m.Message, m.Topic)
        .join(m.Topic, m.Topic.id == m.Message.topic_id)
        .where(m.Message.is_deleted == False)  # noqa: E712
        .order_by(m.Message.created_at.desc())
        .limit(limit * 3)
    )
    if scope is not None:
        stmt = stmt.where(scope)
    if query.strip():
        stmt = stmt.where(m.Message.content.ilike(term))
    if topic_id:
        stmt = stmt.where(m.Message.topic_id == str(topic_id))
    if stream_id:
        stmt = stmt.where(m.Topic.stream_id == str(stream_id))

    rows = (await ctx.session.execute(stmt)).all()
    if not rows:
        return "No matching messages found."

    sender_names = await _user_name_map(ctx.session, {r[0].sender_id for r in rows})
    lines = []
    for message, topic in rows[:limit]:
        sender = sender_names.get(str(message.sender_id), str(message.sender_id))
        kind = "bot" if message.sender_type == "bot" else "user"
        lines.append(
            f"- `[{message.created_at:%Y-%m-%d %H:%M}]` **{topic.subject}** "
            f"(topic `{topic.id}`, stream `{topic.stream_id}`), {kind} *{sender}*: "
            f"{_clip(message.content, 3000)}"
        )
    return "\n".join(lines)


# ── tool: get_topic_context ────────────────────────────────────────────


async def tool_get_topic_context(ctx: AgentContext, topic_id: str | None = None) -> str:
    """Full context for a topic: metadata, description and recent messages."""
    resolved = str(topic_id or ctx.topic_id or "")
    if not resolved:
        return "No topic id available — pass topic_id or ask in a topic."
    topic = await ctx.session.get(m.Topic, _as_pk(resolved))
    if topic is None:
        return f"Topic `{resolved}` not found."
    from sqlalchemy import select

    scope = await _accessible_topic_condition(ctx)
    if scope is not None:
        allowed = (await ctx.session.execute(select(m.Topic.id).where(m.Topic.id == topic.id).where(scope))).first()
        if allowed is None:
            return "That conversation or task is outside your access (team-restricted or someone else's DM)."

    stream_name = (await _stream_name_map(ctx.session, [topic.stream_id])).get(
        str(topic.stream_id), str(topic.stream_id)
    )
    user_names = await _user_name_map(ctx.session, {topic.reporter_id, topic.assignee_id})

    rows = (
        (
            await ctx.session.execute(
                select(m.Message)
                .where(m.Message.topic_id == topic.id)
                .where(m.Message.is_deleted == False)  # noqa: E712
                .order_by(m.Message.created_at.desc())
                .limit(250)  # 10× bump (2026-10): was 25
            )
        )
        .scalars()
        .all()
    )
    sender_names = await _user_name_map(ctx.session, {msg.sender_id for msg in rows})

    lines = [
        f"Topic: **{topic.subject}** (id `{topic.id}`)",
        f"Stream: {stream_name} (`{topic.stream_id}`)",
        f"Status: `{topic.status}` · Priority: `{topic.priority}` · Progress: `{topic.progress}`",
        f"Reporter: {user_names.get(str(topic.reporter_id), '—')} · "
        f"Assignee: {user_names.get(str(topic.assignee_id), '—')}",
    ]
    first_messages = await _first_message_map(ctx.session, [topic.id])
    if first_messages.get(topic.id):
        lines.append(f"Description: {_clip(first_messages[topic.id], 6000)}")
    if topic.tag_objs:
        lines.append(f"Tags: {', '.join(tag.name for tag in topic.tag_objs)}")

    # document inventory (xberg): every attachment on the topic's messages
    attachments = (
        await ctx.session.execute(
            select(m.Attachment, m.Message)
            .join(m.Message, m.Message.id == m.Attachment.message_id)
            .where(m.Message.topic_id == topic.id)
            .order_by(m.Message.created_at, m.Attachment.created_at)
            .limit(20)
        )
    ).all()
    if attachments:
        lines.append("Attached documents (read with `read_attachment`):")
        for att, message in attachments:
            context = "description" if message.is_first_message else f"message `{str(message.id)[:8]}…`"
            lines.append(_attachment_line(att, context=context))

    lines.append("Recent messages (oldest → newest):")
    if not rows:
        lines.append("  (no messages)")
    for message in reversed(rows):
        who = sender_names.get(str(message.sender_id), str(message.sender_id))
        if message.sender_type == "bot":
            who += " [bot]"
        lines.append(f"  {who}: {_clip(message.content, 2800)}")
    return "\n".join(lines)


# ── tool: sprint_overview ──────────────────────────────────────────────


async def tool_sprint_overview(ctx: AgentContext, stream_id: str | None = None) -> str:
    """Active sprint and task-status rollup for a stream."""
    from sqlalchemy import func, select

    resolved = str(stream_id or ctx.stream_id or "")
    if not resolved:
        return "No stream context — pass stream_id or ask from within a project."

    visible = await _visible_stream_ids(ctx)
    if visible is not None and resolved not in visible:
        return "That project is not visible to you (team-restricted)."

    stream = await ctx.session.get(m.Stream, _as_pk(resolved))
    if stream is None:
        return f"Stream `{resolved}` not found."

    lines = [f"Stream: **{stream.name}** (`{stream.id}`)"]

    sprint = (
        (
            await ctx.session.execute(
                select(m.Sprint)
                .where(m.Sprint.stream_id == stream.id)
                .where(m.Sprint.status == "active")
                .order_by(m.Sprint.starts_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if sprint is not None:
        lines.append(
            f"Active sprint: **{sprint.name}** (`{sprint.id}`), {sprint.starts_at:%Y-%m-%d} → {sprint.ends_at:%Y-%m-%d}"
        )
    else:
        lines.append("Active sprint: none")

    counts = (
        await ctx.session.execute(
            select(m.Topic.status, func.count()).where(m.Topic.stream_id == stream.id).group_by(m.Topic.status)
        )
    ).all()
    if counts:
        lines.append("Tasks by status: " + ", ".join(f"{status}={n}" for status, n in counts))
    total = sum(n for _, n in counts)
    lines.append(f"Total tasks: {total}")

    if sprint is not None:
        recent = (
            (
                await ctx.session.execute(
                    select(m.Topic)
                    .where(m.Topic.stream_id == stream.id)
                    .order_by(m.Topic.last_activity_at.desc().nullslast())
                    .limit(8)
                )
            )
            .scalars()
            .all()
        )
        if recent:
            lines.append("Recently active tasks:")
            lines.extend(
                f"  - **{t.subject}** (`{t.id}`) — status `{t.status}`, progress `{t.progress}`" for t in recent
            )
    return "\n".join(lines)
