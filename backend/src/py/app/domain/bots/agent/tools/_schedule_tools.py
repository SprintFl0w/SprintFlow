"""Sprinty scheduling tools — future sends + queued agent work.

Two tools, both gated by the ``allow_scheduling`` danger-zone switch:

- ``schedule_message`` — queue a chat message for a future moment into a
  topic, a stream lobby, a DM (``dm:@username``) or the current
  conversation. Posts AS Sprinty by default (``author="me"`` posts as
  the requester, subject to the same DM policy as a manual send).
- ``schedule_agent_job`` — queue WORK: run a prompt through the agent
  later (the reply posts into the chosen topic) or execute one of the
  agent's own tools with fixed arguments (a "skill/cron" — e.g. a daily
  web check posted into a topic). Jobs run with the requester's own
  authority and the governance in force at run time.

Times accept natural language (``in 2h``, ``tomorrow 09:00``, ``14:30``,
ISO dates) — see ``scheduling.services.parse_when``. Recurrence options:
``daily`` / ``weekly`` / ``weekdays`` / ``monthly``.
"""

from __future__ import annotations

import structlog

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _can_see_topic
from app.domain.bots.agent.tools._shared import _resolve_stream, _resolve_topic, _resolve_user
from app.domain.scheduling.services import (
    RECURRENCES,
    STATUS_PENDING,
    parse_when,
)

logger = structlog.get_logger()

_MESSAGE_LIMIT = 20
_JOB_LIMIT = 20


# ── target resolution ──────────────────────────────────────────────────


async def _lobby_topic(session, stream: m.Stream) -> m.Topic | None:
    from sqlalchemy import select

    return (
        (
            await session.execute(
                select(m.Topic)
                .where(m.Topic.stream_id == stream.id)
                .where(m.Topic.topic_type == "lobby")
                .limit(1)
            )
        )
        .scalars()
        .first()
    )


async def _dm_topic(ctx: AgentContext, other: m.User) -> m.Topic | None:
    """The requester's DM thread with ``other`` — created when allowed."""
    from app.domain.dms.policy import decide_dm_by_id
    from app.domain.dms.services import DirectMessageService

    requester = await ctx.session.get(m.User, str(ctx.requester_id))
    if requester is None:
        return None
    decision = await decide_dm_by_id(ctx.session, requester, other.id)
    if not decision.allowed:
        logger.info("schedule.dm_denied: %s — %s", other.id, decision.source)
        return None
    dm_service = DirectMessageService(session=ctx.session)
    topic, _created = await dm_service.find_or_create(ctx.requester_id, other.id, channels=ctx.channels)
    return topic


async def _resolve_target(ctx: AgentContext, target: str | None) -> tuple[m.Topic | None, str]:
    """Resolve ``target`` to a topic. Returns (topic, error)."""
    raw = (target or "").strip()
    if not raw or raw.lower() in ("here", "this topic", "current"):
        if not ctx.topic_id:
            return None, "No current conversation to schedule into — pass a target."
        topic = await ctx.session.get(m.Topic, str(ctx.topic_id))
        if topic is None:
            return None, "The current topic could not be found."
        return topic, ""

    lowered = raw.lower()
    if lowered.startswith("stream:"):
        stream = await _resolve_stream(ctx.session, raw.split(":", 1)[1])
        if stream is None:
            return None, f"Stream `{raw.split(':', 1)[1]}` not found."
        lobby = await _lobby_topic(ctx.session, stream)
        if lobby is None:
            return None, f"Stream `{stream.name}` has no lobby topic."
        return lobby, ""

    if lowered.startswith("dm:"):
        handle = raw.split(":", 1)[1].strip().lstrip("@")
        other = await _resolve_user(ctx.session, handle)
        if other is None:
            return None, f"User `{handle}` not found."
        if str(other.id) == str(ctx.requester_id):
            return None, "That's you — schedule into this conversation instead."
        topic = await _dm_topic(ctx, other)
        if topic is None:
            return None, (
                f"Direct messages with {other.name or handle} are not allowed "
                "(DM policy) — the schedule was not created."
            )
        return topic, ""

    # task id / short id / subject
    topic = await _resolve_topic(ctx.session, raw)
    if topic is None:
        return None, f"Topic `{raw}` not found."
    if not await _can_see_topic(ctx, topic):
        return None, f"Topic `{raw}` exists but you can't see it — refusing."
    return topic, ""


def _fmt_when(when_iso: str | None, recurrence: str | None) -> str:
    base = (when_iso or "").replace("T", " ").replace("+00:00", " UTC")
    return f"{base} ({recurrence})" if recurrence else base


# ── schedule_message ───────────────────────────────────────────────────


async def tool_schedule_message(
    ctx: AgentContext,
    action: str = "schedule",
    target: str = "",
    content: str = "",
    when: str = "",
    recurrence: str | None = None,
    author: str = "sprinty",
    schedule_id: str = "",
) -> str:
    """Queue / list / cancel scheduled chat messages for the requester."""
    from datetime import UTC

    from app.domain.scheduling.services import (
        cancel_scheduled_message,
        create_scheduled_message,
    )

    action = (action or "schedule").strip().lower()
    requester = await ctx.session.get(m.User, ctx.requester_id)
    if requester is None:
        return "Requester account missing — cannot schedule."

    if action == "list":
        from sqlalchemy import select

        from app.db.models._scheduled_message import ScheduledMessage
        from app.domain.bots.agent.tools._shared import _first_message_map

        rows = (
            (
                await ctx.session.execute(
                    select(ScheduledMessage)
                    .where(ScheduledMessage.created_by_id == str(ctx.requester_id))
                    .where(ScheduledMessage.status == STATUS_PENDING)
                    .order_by(ScheduledMessage.scheduled_at.asc())
                    .limit(_MESSAGE_LIMIT)
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return "No pending scheduled messages."
        lines = ["Pending scheduled messages:"]
        for row in rows:
            topic = await ctx.session.get(m.Topic, str(row.topic_id))
            subject = topic.subject if topic is not None else "?"
            marker = "🤖 " if row.sender_type == "bot" else ""
            lines.append(
                f"- `{row.id}` → {subject} at {_fmt_when(row.scheduled_at.isoformat() if row.scheduled_at else None, row.recurrence)} {marker}“{row.content[:80]}”"
            )
        return "\n".join(lines)

    if action == "cancel":
        from app.db.models._scheduled_message import ScheduledMessage

        row = await ctx.session.get(ScheduledMessage, str(schedule_id or "").strip())
        if row is None:
            return f"No scheduled message `{schedule_id}`."
        if str(row.created_by_id or row.author_id) != str(ctx.requester_id) and not ctx.is_admin:
            return "That schedule belongs to someone else."
        try:
            row = await cancel_scheduled_message(ctx.session, row)
        except ValueError as exc:
            return str(exc)
        return f"Scheduled message `{row.id}` cancelled."

    if action != "schedule":
        return f"Unknown action `{action}` — use schedule, list or cancel."

    # ── create ────────────────────────────────────────────────────────
    topic, error = await _resolve_target(ctx, target)
    if topic is None:
        return error
    text = (content or "").strip()
    if not text:
        return "Give me the message content to schedule."
    try:
        run_at = parse_when(when)
    except ValueError as exc:
        return str(exc)

    is_dm = getattr(topic, "topic_type", "task") == "dm"
    post_as_bot = (author or "sprinty").strip().lower() != "me"
    if is_dm and not post_as_bot:
        # A member's own scheduled DM write goes through the same policy
        # as typing it live.
        from app.domain.dms.policy import enforce_dm_post_allowed
        from litestar.exceptions import PermissionDeniedException

        try:
            await enforce_dm_post_allowed(ctx.session, requester, topic)
        except PermissionDeniedException as exc:
            return f"Not allowed: {exc.detail or 'DM policy blocks this send.'}"

    from app.domain.bots.agent.danger import resolve_danger_config

    danger = await resolve_danger_config(ctx.session)
    if not danger.allow_scheduling:
        return "Scheduling is disabled in the Sprinty danger zone."

    if post_as_bot:
        from app.domain.bots.services import BotService

        bot_user = await BotService(session=ctx.session).sprinty()
        author_id = str(bot_user.id)
        sender_type = "bot"
    else:
        author_id = str(requester.id)
        sender_type = "user"

    try:
        row = await create_scheduled_message(
            ctx.session,
            topic=topic,
            author_id=author_id,
            created_by_id=str(ctx.requester_id),
            content=text,
            when=run_at,
            recurrence=recurrence,
            sender_type=sender_type,
            channels=ctx.channels,
        )
    except ValueError as exc:
        return f"Could not schedule: {exc}"

    who = "as you" if not post_as_bot else "as me (Sprinty)"
    where = "this conversation" if str(topic.id) == str(ctx.topic_id) else f"“{topic.subject}”"
    recurrence_note = (
        f" — repeating {row.recurrence}" if row.recurrence else ""
    )
    return (
        f"Scheduled ✅ message `{row.id}` will post {who} in {where} at "
        f"{run_at.astimezone(UTC).strftime('%Y-%m-%d %H:%M UTC')}{recurrence_note}:\n\n> {text[:200]}"
    )


# ── schedule_agent_job ─────────────────────────────────────────────────


async def tool_schedule_agent_job(
    ctx: AgentContext,
    action: str = "schedule",
    kind: str = "prompt",
    prompt: str = "",
    tool_name: str = "",
    tool_args: dict | None = None,
    when: str = "",
    recurrence: str | None = None,
    topic_id: str = "",
    job_id: str = "",
) -> str:
    """Queue / list / cancel future agent work (prompts or tool runs)."""
    from datetime import UTC

    from app.domain.bots.agent.danger import resolve_danger_config
    from app.domain.scheduling.services import cancel_agent_job, create_agent_job

    danger = await resolve_danger_config(ctx.session)
    action = (action or "schedule").strip().lower()

    if action == "list":
        from sqlalchemy import select

        from app.db.models._agent_scheduled_job import AgentScheduledJob

        rows = (
            (
                await ctx.session.execute(
                    select(AgentScheduledJob)
                    .where(AgentScheduledJob.requester_id == str(ctx.requester_id))
                    .where(AgentScheduledJob.status == STATUS_PENDING)
                    .order_by(AgentScheduledJob.scheduled_at.asc())
                    .limit(_JOB_LIMIT)
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return "No pending scheduled jobs."
        lines = ["Pending scheduled agent jobs:"]
        for row in rows:
            what = (
                f"prompt “{(row.prompt or '')[:60]}”"
                if row.kind == "prompt"
                else f"tool `{row.tool_name}`({row.tool_args or {}})"
            )
            lines.append(
                f"- `{row.id}` [{row.kind}] {what} → at {_fmt_when(row.scheduled_at.isoformat() if row.scheduled_at else None, row.recurrence)}"
            )
        return "\n".join(lines)

    if action == "cancel":
        from app.db.models._agent_scheduled_job import AgentScheduledJob

        row = await ctx.session.get(AgentScheduledJob, str(job_id or "").strip())
        if row is None:
            return f"No scheduled job `{job_id}`."
        if str(row.requester_id) != str(ctx.requester_id) and not ctx.is_admin:
            return "That job belongs to someone else."
        try:
            row = await cancel_agent_job(ctx.session, row)
        except ValueError as exc:
            return str(exc)
        return f"Scheduled job `{row.id}` cancelled."

    if action != "schedule":
        return f"Unknown action `{action}` — use schedule, list or cancel."

    if not danger.allow_scheduling:
        return "Scheduling is disabled in the Sprinty danger zone (an admin must enable it in Admin → Settings → Sprinty danger zone)."

    where = (topic_id or "").strip()
    if where:
        topic, error = await _resolve_target(ctx, where)
        if topic is None:
            return error
    elif ctx.topic_id:
        topic = await ctx.session.get(m.Topic, str(ctx.topic_id))
        if topic is None:
            return "The current topic could not be found."
    else:
        return "No topic to run the job in — pass topic_id."

    try:
        run_at = parse_when(when)
    except ValueError as exc:
        return str(exc)

    kind = (kind or "prompt").strip().lower()
    if kind not in ("prompt", "tool"):
        return "kind must be 'prompt' (run an instruction through me later) or 'tool' (execute one of my tools with fixed arguments)."
    if kind == "prompt" and not (prompt or "").strip():
        return "Give me the prompt to run."
    if kind == "tool" and not (tool_name or "").strip():
        return "Give me tool_name (one of my tools, e.g. search_messages, query_database, web_request…)."

    try:
        row = await create_agent_job(
            ctx.session,
            topic=topic,
            requester_id=str(ctx.requester_id),
            created_by_id=str(ctx.requester_id),
            kind=kind,
            when=run_at,
            recurrence=recurrence,
            prompt=prompt or None,
            tool_name=tool_name or None,
            tool_args=dict(tool_args or {}),
        )
    except ValueError as exc:
        return f"Could not schedule: {exc}"

    where_label = "this conversation" if str(topic.id) == str(ctx.topic_id) else f"“{topic.subject}”"
    recurrence_note = f" — repeating {row.recurrence}" if row.recurrence else ""
    if kind == "prompt":
        what = f"run the prompt “{(prompt or '')[:120]}”"
    else:
        what = f"run tool `{tool_name}` with args {tool_args or {}}"
    return (
        f"Scheduled ✅ job `{row.id}` — I will {what} in {where_label} at "
        f"{run_at.astimezone(UTC).strftime('%Y-%m-%d %H:%M UTC')}{recurrence_note} "
        "(results post into that conversation)."
    )
