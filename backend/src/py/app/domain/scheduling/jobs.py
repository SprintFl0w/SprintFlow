"""Scheduling SAQ sweep — delivers due scheduled messages and agent jobs.

Registered on the ``background-tasks`` queue and run by a cron every
minute (``app/lib/settings.py``). Each pass:

1. re-queues rows stuck in ``running`` past the stall window (a crashed
   sweep must not strand a schedule forever),
2. CLAIMS due rows (``FOR UPDATE SKIP LOCKED`` + an immediate status
   flip to ``running``) so overlapping sweeps never double-deliver,
3. delivers each claimed row in its own transaction:
   - scheduled messages through the live-send path (broadcast +
     notifications),
   - prompt jobs via the Sprinty dispatch (SAQ job or in-process run),
   - tool jobs by executing the tool handler inside this sweep and
     posting the result as a Sprinty status line,
4. re-arms recurring rows from their ORIGINAL schedule time (a late
   delivery never shifts the next wall-clock occurrence).

Realtime rides the same bridge the agent uses (redis streams in prod
channels mode; the dev memory backend is per-process, so dev clients
follow along on refresh/poll — identical trade-off to every other
worker job).
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from structlog import get_logger
from sqlalchemy import select

from app.db import models as m
from app.db.models._agent_scheduled_job import (
    MAX_JOB_RUNS,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
    AgentScheduledJob,
)
from app.db.models._scheduled_message import STATUS_SENT, ScheduledMessage
from app.domain.scheduling.services import (
    RUNNING_STALL_S,
    next_occurrence,
)

logger = get_logger()

if TYPE_CHECKING:
    from saq.types import Context


def _engine() -> Any:
    from app.domain.bots.agent.service import _engine as agent_engine

    return agent_engine()


def _session_factory() -> Any:
    from sqlalchemy.ext.asyncio import async_sessionmaker

    return async_sessionmaker(_engine(), expire_on_commit=False)


async def deliver_due_schedule(ctx: dict[str, Any] | None = None) -> dict[str, int]:
    """SAQ entrypoint: deliver everything due right now."""
    now = datetime.now(UTC)
    summary = {"messages": 0, "jobs": 0, "failed": 0, "requeued": 0}

    session_factory = _session_factory()
    async with session_factory() as session:
        summary["requeued"] = await _recover_stalled(session, now=now)
        due_messages = await _claim_due_messages(session, now=now)
        due_jobs = await _claim_due_jobs(session, now=now)
        await session.commit()  # the claim flip persists before delivery

        for row in due_messages:
            try:
                await _deliver_one_message(session, row, now=now)
                summary["messages"] += 1
            except Exception as exc:  # noqa: BLE001 — one bad row must not stop the sweep
                logger.exception("schedule.message_failed: %s", row.id)
                await _fail_message(session, row, exc)
                summary["failed"] += 1

        for row in due_jobs:
            try:
                ok = await _run_one_job(session, row, now=now)
                summary["jobs"] += 1
                if not ok:
                    summary["failed"] += 1
            except Exception as exc:  # noqa: BLE001 — one bad row must not stop the sweep
                logger.exception("schedule.job_failed: %s", row.id)
                await _fail_job(session, row, exc, now=now)
                summary["failed"] += 1

    if summary["messages"] or summary["jobs"] or summary["requeued"]:
        logger.info("schedule.sweep_done: %s", summary)
    return summary


# ── claiming ───────────────────────────────────────────────────────────


async def _recover_stalled(session: Any, *, now: datetime) -> int:
    """Re-queue rows stuck in ``running`` (crashed sweep recovery)."""
    threshold = now - timedelta(seconds=RUNNING_STALL_S)
    recovered = 0
    for model in (ScheduledMessage, AgentScheduledJob):
        rows = (
            (
                await session.execute(
                    select(model).where(model.status == STATUS_RUNNING, model.updated_at < threshold)
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            row.status = STATUS_PENDING
            recovered += 1
    if recovered:
        await session.commit()
        logger.warning("schedule.stall_recovered: %s rows re-queued", recovered)
    return recovered


async def _claim_due_messages(session: Any, *, now: datetime) -> list[ScheduledMessage]:
    rows = (
        (
            await session.execute(
                select(ScheduledMessage)
                .where(ScheduledMessage.status == STATUS_PENDING, ScheduledMessage.scheduled_at <= now)
                .order_by(ScheduledMessage.scheduled_at.asc())
                .limit(50)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.status = STATUS_RUNNING
    return list(rows)


async def _claim_due_jobs(session: Any, *, now: datetime) -> list[AgentScheduledJob]:
    rows = (
        (
            await session.execute(
                select(AgentScheduledJob)
                .where(AgentScheduledJob.status == STATUS_PENDING, AgentScheduledJob.scheduled_at <= now)
                .order_by(AgentScheduledJob.scheduled_at.asc())
                .limit(50)
                .with_for_update(skip_locked=True)
            )
        )
        .scalars()
        .all()
    )
    for row in rows:
        row.status = STATUS_RUNNING
    return list(rows)


# ── scheduled message delivery ─────────────────────────────────────────


async def _deliver_one_message(session: Any, row: ScheduledMessage, *, now: datetime) -> None:
    from app.domain.bots.agent.realtime import build_channels_bridge

    topic = await session.get(m.Topic, str(row.topic_id))
    author = await session.get(m.User, str(row.author_id))
    if topic is None or author is None:
        row.status = STATUS_FAILED
        row.error = "topic or author missing"
        await session.commit()
        return

    # Read-only lobby (2026-10-26): a send scheduled into a lobby that has
    # since gone read-only is FAILED with a readable reason (the author
    # sees why it never landed) — bots are exempt, same as the live path.
    if getattr(topic, "topic_type", "task") == "lobby":
        from app.domain.streams.policy import can_post_in_lobby

        if not await can_post_in_lobby(session, author, topic):
            row.status = STATUS_FAILED
            row.error = "This lobby is read-only — only the stream owner and team admins can post here."
            await session.commit()
            return

    # bot-authored schedules post as bots (Sprinty scheduling its own sends)
    sender_type = "bot" if author.is_bot else "user"
    message = m.Message(
        topic_id=str(topic.id),
        sender_id=author.id,
        sender_type=sender_type,
        content=row.content,
    )
    session.add(message)
    await session.flush([message])
    topic.last_activity_at = now
    await session.flush()

    row.status = STATUS_SENT
    row.sent_message_id = message.id
    row.sent_at = now
    row.error = None
    row.run_count += 1

    bridge = build_channels_bridge(None)
    stream_id = str(topic.stream_id) if topic.stream_id else None
    is_dm = getattr(topic, "topic_type", "task") == "dm"
    event = {
        "type": "message.created",
        "message_id": str(message.id),
        "topic_id": str(topic.id),
        "stream_id": None if is_dm else stream_id,
        "is_dm": is_dm,
        "sender_id": str(author.id),
        "sender_type": sender_type,
        "sender_name": author.name or author.email,
        "content": row.content,
        "is_first_message": False,
    }
    with contextlib.suppress(Exception):
        await bridge.wait_published(event, f"topic:{topic.id}")
        if stream_id and not is_dm:
            await bridge.wait_published(event, f"stream:{stream_id}")
    if is_dm:
        with contextlib.suppress(Exception):
            from app.domain.dms.services import publish_dm_message

            await publish_dm_message(bridge, topic, message, sender_name=author.name, session=session)

    await session.commit()  # message + row state durable before notifications

    await _send_delivery_notifications(session, bridge, topic, message, author, is_dm=is_dm)
    await _rearm(session, row, delivered_for=row.scheduled_at, now=now)


async def _send_delivery_notifications(
    session: Any,
    bridge: Any,
    topic: m.Topic,
    message: m.Message,
    author: m.User,
    *,
    is_dm: bool,
) -> None:
    """Participant + mention notifications (the create_message tail)."""
    with contextlib.suppress(Exception):
        from app.domain.notifications.services import NotificationService

        notification_service = NotificationService(session=session)
        stream_id = str(topic.stream_id) if topic.stream_id else None
        if is_dm:
            title = f"New message from {author.name or author.email}"
        else:
            title = f"New message in {topic.subject}"
        await notification_service.notify(
            bridge,
            recipient_ids=[topic.reporter_id, topic.assignee_id],
            actor_id=author.id,
            type="message_new",
            title=title,
            body=(message.content or "")[:200] or None,
            resource_type="topic",
            resource_id=str(topic.id),
            topic_id=str(topic.id),
            stream_id=stream_id,
        )

        from app.lib.mentions import parse_mentions, resolve_mention_user_ids

        mentions = parse_mentions(message.content or "")
        if mentions:
            resolved = await resolve_mention_user_ids(session, mentions)
            if resolved.user_ids:
                mention_title = (
                    f"{author.name or author.email} mentioned you in a direct message"
                    if is_dm
                    else f"{author.name or author.email} mentioned you in {topic.subject}"
                )
                await notification_service.notify(
                    bridge,
                    recipient_ids=list(resolved.user_ids),
                    actor_id=author.id,
                    type="mention",
                    title=mention_title,
                    body=(message.content or "")[:200] or None,
                    resource_type="topic",
                    resource_id=str(topic.id),
                    topic_id=str(topic.id),
                    stream_id=stream_id,
                    actor_name=author.name or author.email,
                )
        # Reply notifications (2026-11): a scheduled send that >>refs a
        # message rings the referenced message's owner, same as live sends.
        from app.domain.notifications.replies import notify_reply_owners

        await notify_reply_owners(
            session,
            bridge,
            topic=topic,
            reply_message=message,
            actor=author,
            stream_id=stream_id,
            is_dm=is_dm,
        )
        await session.commit()


async def _fail_message(session: Any, row: ScheduledMessage, exc: Exception) -> None:
    row.status = STATUS_FAILED
    row.error = f"{type(exc).__name__}: {exc}"[:500]
    with contextlib.suppress(Exception):
        await session.commit()


# ── scheduled agent jobs ───────────────────────────────────────────────


async def _run_one_job(session: Any, row: AgentScheduledJob, *, now: datetime) -> bool:
    """Execute one due agent job. Returns False when it failed."""
    from app.domain.bots.agent.danger import resolve_danger_config

    topic = await session.get(m.Topic, str(row.topic_id))
    requester = await session.get(m.User, str(row.requester_id))
    if topic is None or requester is None:
        row.status = STATUS_FAILED
        row.error = "topic or requester missing"
        await session.commit()
        return False

    # Defense in depth: a schedule created while scheduling was allowed is
    # refused the moment the switch is off.
    danger = await resolve_danger_config(session)
    if not danger.allow_scheduling:
        row.status = STATUS_FAILED
        row.error = "Scheduling is disabled in the Sprinty danger zone"
        await session.commit()
        return False

    if row.kind == "prompt":
        await _dispatch_prompt_job(session, row, topic, requester)
        row.status = STATUS_COMPLETED
        row.result = f"prompt dispatched: {(row.prompt or '')[:200]}"
        row.last_run_at = now
        row.run_count += 1
        await session.commit()
        await _rearm(session, row, delivered_for=row.scheduled_at, now=now)
        return True

    # kind == "tool" — execute the handler inside this sweep
    return await _execute_tool_job(session, row, topic, requester, now=now)


async def _dispatch_prompt_job(session: Any, row: AgentScheduledJob, topic: m.Topic, requester: m.User) -> None:
    """Hand a prompt job to the agent dispatch (SAQ job or in-process run)."""
    from app.domain.bots.agent.service import dispatch_sprinty_mention

    dispatch_sprinty_mention(
        topic_id=str(topic.id),
        requester_id=str(requester.id),
        requester_name=requester.name or requester.email or "there",
        requester_is_admin=bool(requester.is_superuser),
        content=row.prompt or "",
        channels=None,  # the bridge is built inside the run
        context_stream_id=str(topic.stream_id) if topic.stream_id else None,
    )


async def _execute_tool_job(
    session: Any,
    row: AgentScheduledJob,
    topic: m.Topic,
    requester: m.User,
    *,
    now: datetime,
) -> bool:
    """Run the stored tool with the stored requester's authority."""
    from app.domain.bots.agent.agent import execute_tool
    from app.domain.bots.agent.realtime import build_channels_bridge
    from app.domain.bots.agent.settings import resolve_sprinty_config
    from app.domain.bots.agent.tools import AgentContext, build_tools

    config, tool_governance = await resolve_sprinty_config(session)
    tools = build_tools(
        is_admin=bool(requester.is_superuser),
        allowed_tools=tool_governance.allowed_tools if tool_governance else None,
        denied_tools=tool_governance.denied_tools if tool_governance else None,
    )
    spec = next((t for t in tools if t.name == (row.tool_name or "")), None)
    if spec is None:
        row.status = STATUS_FAILED
        row.error = f"Tool `{row.tool_name}` is not available (unknown, denied by governance, or admin-only for this requester)."
        await session.commit()
        return False

    ctx = AgentContext(
        session=session,
        requester_id=str(requester.id),
        requester_name=requester.name or requester.email or "there",
        topic_id=str(topic.id),
        stream_id=str(topic.stream_id) if topic.stream_id else None,
        channels=build_channels_bridge(None),
        is_admin=bool(requester.is_superuser),
        dm_scope=getattr(topic, "topic_type", "task") == "dm",
    )
    result = await execute_tool(ctx, tools, spec.name, dict(row.tool_args or {}))

    row.status = STATUS_COMPLETED
    row.result = result[:2000]
    row.error = None
    row.last_run_at = now
    row.run_count += 1
    await session.commit()

    # Visible proof in the conversation: a short Sprinty status line.
    with contextlib.suppress(Exception):
        from app.domain.bots.services import BotService

        clip = result if len(result) <= 800 else result[:799] + "…"
        await BotService(session=session).post_message(
            str(topic.id),
            f"⏰ **Scheduled run** — tool `{spec.name}`:\n\n{clip}",
            channels=ctx.channels,
        )
    await _rearm(session, row, delivered_for=row.scheduled_at, now=now)
    return True


async def _fail_job(session: Any, row: AgentScheduledJob, exc: Exception, *, now: datetime) -> None:
    row.status = STATUS_FAILED
    row.error = f"{type(exc).__name__}: {exc}"[:500]
    row.last_run_at = now
    with contextlib.suppress(Exception):
        await session.commit()


# ── recurrence ─────────────────────────────────────────────────────────


async def _rearm(session: Any, row: Any, *, delivered_for: datetime, now: datetime) -> None:
    """Re-arm a recurring row from the slot THIS delivery was for.

    A late delivery never shifts the next wall-clock occurrence. The row
    returns to ``pending``; ``run_count`` already counted this delivery.
    One-shot rows keep their terminal status.
    """
    next_at = next_occurrence(delivered_for, row.recurrence)
    if next_at is None:
        return
    if row.run_count >= MAX_JOB_RUNS:
        row.status = STATUS_COMPLETED if hasattr(row, "kind") else STATUS_SENT
        row.error = "recurring schedule reached its run cap"
        await session.commit()
        return
    row.scheduled_at = next_at
    row.status = STATUS_PENDING
    await session.commit()
