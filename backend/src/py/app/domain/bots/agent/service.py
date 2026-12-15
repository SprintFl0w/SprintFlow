"""Sprinty mention dispatch — the entry point for agentic replies.

``dispatch_sprinty_mention`` is called from the message-creation flow when a
message @mentions Sprinty (or every message in a Sprinty DM). It:

1. no-ops when the agent is disabled,
2. **enqueues an SAQ job** on the ``background-tasks`` queue so the HTTP
   request returns immediately and the agent — which may now run for a LONG
   time (LLM calls have no timeout by default) — executes in the background
   worker process, never in the web request. ALWAYS the worker path
   (2026-12-07 mandate — there is no in-process option); only if the queue
   itself is unreachable at dispatch time does the run degrade to the
   legacy in-process task so a redis blip cannot silently kill replies,
3. reports progress into redis run-state (``agent/runs.py``) at every stage
   so ``GET /api/bots/sprinty/runs`` can poll live status, and publishes
   ``sprinty.progress`` + bot ``typing`` events over the channels bridge
   (``agent/realtime.py``) for clients watching the topic,
4. runs the agent on a **fresh DB session** (the request session is closing),
5. posts the reply into the topic via :class:`BotService` — which persists it
   as a bot message and broadcasts ``message.created`` so every client sees
   Sprinty answer live, rendered as markdown.

Capability tiers (2026-09, extended 2026-10): EVERYONE gets the agent. Admins
keep the full toolset (write slash commands + structured CRUD + read-only SQL
+ org settings/announcements); normal users get read-only tools scoped to
their visible streams and own DMs PLUS careful automations they could do in
the UI themselves — task linking (blocks/blocked_by/relates_to/duplicates),
status/progress on their own tasks, and the stream pinned bar — see
``tools.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid as _uuid_mod
from collections.abc import Coroutine
from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.db import models as m
from app.domain.bots.agent.agent import (
    ProgressFn,
    SprintyCancelled,
    StopCheckFn,
    clean_mention_content,
    fallback_reply_for_error,
    run_agent,
    run_offline_agent,
)
from app.domain.bots.agent.config import AgentConfig, load_agent_config
from app.domain.bots.agent.llm import LLMError, build_llm_client
from app.domain.bots.agent.realtime import build_channels_bridge
from app.domain.bots.agent.runs import QUEUE_NAME, TASK_NAME, create_run, get_run, is_stop_requested, update_run
from app.domain.bots.agent.tools import AgentContext, build_tools

logger = logging.getLogger(__name__)

#: Keep references to in-flight tasks so they are never garbage-collected.
_background_tasks: set[asyncio.Task] = set()

#: Cached SAQ queue handle (a fresh Queue per dispatch would open a new pool).
_saq_queue: Any | None = None

#: ≥ 1 MB attachment sizes render as megabytes.
_BYTES_PER_MB = 1_000_000

# Stable identity for Sprinty's typing signals (see _emit_bot_typing).
BOT_TYPING_IDENTITY = {
    "user_id": "bot:sprinty",
    "user_name": "Sprinty",
    "sender_type": "bot",
}


def _typing_fanout_target(
    topic_type: str | None,
    stream_slug: str | None,
    stream_id: str | None,
) -> str | None:
    """The stream channel a typing signal may ALSO reach, or None (pure).

    Lobby viewers subscribe the stream channel ONLY (no topic route is open
    in the lobby view) and the lobby renders the typing pill for the
    composer's target topic — without this fan-out "Sprinty is typing"
    never announces there. DM topics and anything living in the hidden DM
    host container (slug ``direct-messages``) stay topic-scoped: private
    threads pool in that one stream, and their typing must never surface on
    a stream channel a stream subscriber could observe.
    """
    if not stream_id:
        return None
    from app.domain.dms.services import DM_TOPIC_TYPE

    if topic_type == DM_TOPIC_TYPE:
        return None
    if stream_slug == "direct-messages":
        return None
    return f"stream:{stream_id}"


async def _typing_channels(topic_id: str) -> list[str]:
    """Channels for ``topic_id``: the topic channel + the fan-out target.

    Unknown topics or lookup failures degrade to the topic channel alone —
    typing must never break the run.
    """
    targets = [f"topic:{topic_id}"]
    try:
        from sqlalchemy import select

        engine = _engine()
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session:
            row = (
                await session.execute(
                    select(
                        m.Topic.stream_id,
                        m.Topic.topic_type,
                        m.Stream.slug,
                    )
                    .join(m.Stream, m.Stream.id == m.Topic.stream_id)
                    .where(m.Topic.id == str(topic_id))
                )
            ).first()
        if row is not None:
            extra = _typing_fanout_target(
                row.topic_type,
                row.slug,
                str(row.stream_id) if row.stream_id else None,
            )
            if extra:
                targets.append(extra)
    except Exception as exc:  # noqa: BLE001 - typing must never break the run
        logger.debug("sprinty.typing.stream_lookup_failed: %s — %r", topic_id, exc)
    return targets


async def emit_typing(channels: Any, topic_id: str, is_typing: bool) -> None:
    """Broadcast Sprinty's typing state on the topic + owning stream channels.

    Reuses the existing user `typing` event shape (relayed by the omni
    listener) so clients need no new event type — plus bot identity fields
    so the UI can render "Sprinty is typing…". The stream-channel copy is
    what the lobby hears (its omni socket subscribes ``stream:{id}`` only).
    Works with the in-process ChannelsPlugin AND the worker redis bridge
    (same method name).
    """
    if channels is None:
        logger.info("sprinty.typing.skip_no_channels: %s", topic_id)
        return
    logger.info("sprinty.typing.emit_start: %s is_typing=%s", topic_id, is_typing)
    try:
        event = {
            "type": "typing",
            "is_typing": is_typing,
            "topic_id": topic_id,
            **BOT_TYPING_IDENTITY,
        }
        targets = await _typing_channels(topic_id)
        if len(targets) > 1:
            event["stream_id"] = targets[-1].split(":", 1)[1]
        for channel in targets:
            await channels.wait_published(event, channel)
    except Exception as exc:  # noqa: BLE001 - typing signal must never break the run
        logger.warning("sprinty.typing_signal_failed: %s — %r", topic_id, exc)
    else:
        logger.info("sprinty.typing.emit_done: %s is_typing=%s", topic_id, is_typing)


# Kept as an alias — tests / external callers may import the old name.
_emit_bot_typing = emit_typing


def _get_queue() -> Any | None:
    """The SAQ ``background-tasks`` queue (``None`` when unavailable)."""
    global _saq_queue  # noqa: PLW0603 — module-level lazy cache; a fresh Queue would open a new pool
    if _saq_queue is not None:
        return _saq_queue
    try:
        from app.server.plugins import get_saq_plugin

        _saq_queue = get_saq_plugin().get_queue(QUEUE_NAME)
    except Exception as exc:  # noqa: BLE001 — fall back to in-process
        logger.warning("sprinty.dispatch.queue_unavailable: %r", exc)
        return None
    else:
        return _saq_queue


def _require_queue() -> Any:
    """The SAQ queue or a RuntimeError (caught by the enqueue fallback)."""
    queue = _get_queue()
    if queue is None:
        msg = "SAQ queue unavailable"
        raise RuntimeError(msg)
    return queue


def dispatch_custom_bot_mention(
    *,
    custom_bot_id: str,
    topic_id: str,
    requester_id: str,
    requester_name: str,
    requester_is_admin: bool,
    content: str | None,
    channels: Any | None = None,
    message_id: str | None = None,
    context_stream_id: str | None = None,
) -> None:
    """Fire-and-forget agent run for a CUSTOM bot mention/DM (2026-10).

    ALWAYS the SAQ job path (2026-12-07 mandate — same as Sprinty);
    only an unreachable queue degrades to the in-process fallback.
    The bot row itself gates enablement (checked inside the run — the
    row also carries the model config, so nothing env-based applies).
    """
    config = load_agent_config()  # runtime knobs only (timeouts)

    job_id = f"bot-{_uuid_mod.uuid4().hex[:12]}"
    task = asyncio.create_task(
        _enqueue_agent_job(
            job_id=job_id,
            topic_id=topic_id,
            requester_id=requester_id,
            requester_name=requester_name,
            requester_is_admin=requester_is_admin,
            content=content,
            channels=channels,
            config=config,
            message_id=message_id,
            context_stream_id=context_stream_id,
            custom_bot_id=custom_bot_id,
        )
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def dispatch_sprinty_mention(
    *,
    topic_id: str,
    requester_id: str,
    requester_name: str,
    requester_is_admin: bool,
    content: str | None,
    channels: Any | None = None,
    message_id: str | None = None,
    context_stream_id: str | None = None,
) -> None:
    """Fire-and-forget Sprinty agent run for a fresh @mention.

    THE path: SAQ background job (``sprinty_agent_task``) — the run
    happens in the worker process, is visible to ``GET /api/bots/sprinty/runs``
    and to the SAQ web UI, and is never time-capped. ALWAYS the worker
    (2026-12-07 mandate — no in-process option); only when the queue
    itself is unreachable does the run degrade to the legacy in-process
    asyncio task, so a redis blip cannot silently kill replies.

    ``message_id`` is the triggering message — it anchors the Sprinty
    **session** (``agent/sessions.py``) so the run gets multi-turn memory
    and the DM chat can group the exchange into the right session.

    ``context_stream_id`` scopes the run to the place the question was
    asked FROM (2026-10): the quick-add capture bar's Sprinty mode sends
    the stream id it sits on, so the agent's stream-scoped tools (tasks,
    sprints, docs, members) default to that project instead of the hidden
    DM host stream the DM itself lives in.
    """
    config = load_agent_config()
    if not config.enabled:
        return

    job_id = f"sprinty-{_uuid_mod.uuid4().hex[:12]}"
    task = asyncio.create_task(
        _enqueue_agent_job(
            job_id=job_id,
            topic_id=topic_id,
            requester_id=requester_id,
            requester_name=requester_name,
            requester_is_admin=requester_is_admin,
            content=content,
            channels=channels,
            config=config,
            message_id=message_id,
            context_stream_id=context_stream_id,
        )
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def _enqueue_agent_job(
    *,
    job_id: str,
    topic_id: str,
    requester_id: str,
    requester_name: str,
    requester_is_admin: bool,
    content: str | None,
    channels: Any | None,
    config: AgentConfig,
    message_id: str | None = None,
    context_stream_id: str | None = None,
    custom_bot_id: str | None = None,
) -> None:
    """Enqueue the agent run on SAQ; fall back in-process on any failure."""
    try:
        await create_run(
            job_id,
            topic_id=topic_id,
            requester_id=requester_id,
            requester_name=requester_name,
            content=content,
            message_id=message_id,
            context_stream_id=context_stream_id,
            custom_bot_id=custom_bot_id,
        )
        job = await _require_queue().enqueue(
            TASK_NAME,
            topic_id=topic_id,
            requester_id=requester_id,
            requester_name=requester_name,
            requester_is_admin=requester_is_admin,
            content=content,
            job_id=job_id,
            message_id=message_id,
            context_stream_id=context_stream_id,
            custom_bot_id=custom_bot_id,
            # NO TIME LIMIT: timeout=0 disables SAQ's stuck-job sweep for
            # this job (default is 10s!). ttl keeps the result pollable for
            # a day; retries=0 — agent runs post their own fallback replies.
            timeout=0,
            ttl=86400,
            retries=0,
        )
        logger.info(
            "sprinty.dispatch.enqueued: job=%s saq_job=%s topic=%s",
            job_id,
            getattr(job, "id", "?"),
            topic_id,
        )
    except Exception as exc:  # noqa: BLE001 — worker path is best-effort
        logger.warning("sprinty.dispatch.enqueue_failed: %r — falling back in-process", exc)
        _spawn_in_process_run(
            topic_id=topic_id,
            requester_id=requester_id,
            requester_name=requester_name,
            requester_is_admin=requester_is_admin,
            content=content,
            channels=channels,
            config=config,
            job_id=job_id,
            message_id=message_id,
            context_stream_id=context_stream_id,
            custom_bot_id=custom_bot_id,
        )


def _spawn_in_process_run(
    *,
    topic_id: str,
    requester_id: str,
    requester_name: str,
    requester_is_admin: bool,
    content: str | None,
    channels: Any | None,
    config: AgentConfig,
    job_id: str | None = None,
    message_id: str | None = None,
    context_stream_id: str | None = None,
    custom_bot_id: str | None = None,
) -> None:
    """Legacy path: run the agent on an asyncio task in THIS process."""
    task = asyncio.create_task(
        _run_mention_job(
            topic_id=topic_id,
            requester_id=requester_id,
            requester_name=requester_name,
            requester_is_admin=requester_is_admin,
            content=content,
            channels=channels,
            config=config,
            job_id=job_id,
            message_id=message_id,
            context_stream_id=context_stream_id,
            custom_bot_id=custom_bot_id,
        )
    )
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def _run_mention_job(
    *,
    topic_id: str,
    requester_id: str,
    requester_name: str,
    requester_is_admin: bool,
    content: str | None,
    channels: Any | None,
    config: AgentConfig,
    job_id: str | None = None,
    message_id: str | None = None,
    context_stream_id: str | None = None,
    custom_bot_id: str | None = None,
) -> None:
    """Body of the in-process background agent run — never raises."""
    bridge = build_channels_bridge(channels)
    progress = _progress_recorder(bridge, job_id, topic_id)
    if job_id:
        # Seed-if-missing: the fallback path runs when the ENQUEUE itself
        # failed (queue/redis unreachable) — without this the run
        # hash/topic pointer never exist, so status polling AND
        # stop/resend are blind to the whole fallback family. Idempotent:
        # an existing seed (enqueue path) is left untouched.
        existing = await get_run(job_id=job_id)
        if existing is None:
            await create_run(
                job_id,
                topic_id=topic_id,
                requester_id=requester_id,
                requester_name=requester_name,
                content=content,
                message_id=message_id,
                context_stream_id=context_stream_id,
                custom_bot_id=custom_bot_id,
            )
    try:
        await emit_typing(bridge, topic_id, True)
        await _run_with_cap(
            _execute_agent_run(
                topic_id=topic_id,
                requester_id=requester_id,
                requester_name=requester_name,
                requester_is_admin=requester_is_admin,
                content=content,
                channels=bridge,
                config=config,
                progress=progress,
                job_id=job_id,
                message_id=message_id,
                context_stream_id=context_stream_id,
                custom_bot_id=custom_bot_id,
            ),
            config,
            topic_id,
            bridge,
            progress,
        )
    except SprintyCancelled:
        # Flow control (2026-12): the user stopped this run — no fallback
        # reply, no failure state. Typing still clears in ``finally``.
        logger.info("sprinty.agent.stopped_by_user: %s", topic_id)
        if job_id:
            await update_run(
                job_id,
                status="stopped",
                stage="stopped",
                detail="stopped by user",
                progress=1.0,
            )
    except Exception:
        logger.exception("sprinty.agent.failed: %s", topic_id)
        if job_id:
            await update_run(job_id, status="failed", error="agent crashed")
    finally:
        await emit_typing(bridge, topic_id, False)


async def _run_with_cap(
    run_coro: Coroutine[Any, Any, None],
    config: AgentConfig,
    topic_id: str,
    bridge: Any,
    progress: ProgressFn,
) -> None:
    """Run the agent, honoring ``SPRINTY_AGENT_TIMEOUT_S`` when set > 0.

    Default (0) is NO CAP — runs may take as long as they need.
    """
    if config.has_run_cap:
        try:
            await asyncio.wait_for(run_coro, timeout=config.timeout_s + 10.0)
        except TimeoutError:
            logger.exception("sprinty.agent.timeout: %s", topic_id)
            await progress("timeout", "run exceeded the configured cap", 1.0)
            await _post_reply(
                topic_id,
                "🐾 I took too long working on that one and had to stop. Try narrowing the request.",
                bridge,
            )
        return
    await run_coro


async def _execute_agent_run(
    *,
    topic_id: str,
    requester_id: str,
    requester_name: str,
    requester_is_admin: bool,
    content: str | None,
    channels: Any | None,
    config: AgentConfig,
    progress: ProgressFn | None = None,
    job_id: str | None = None,
    message_id: str | None = None,
    context_stream_id: str | None = None,
    custom_bot_id: str | None = None,
) -> None:
    """One full agent run on a fresh DB session. Never raises (posts a
    fallback reply instead). Shared by the SAQ job and the in-process path.

    ``custom_bot_id`` (2026-10): a CUSTOM GenAI bot's run — config, persona
    and tool governance come from its own row, replies post as its user.
    """
    if progress is None:
        progress = _noop_progress

    engine = _engine()
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as session:
        ctx = AgentContext(
            session=session,
            requester_id=requester_id,
            requester_name=requester_name,
            topic_id=topic_id,
            channels=channels,
            is_admin=requester_is_admin,
        )

        # ── custom bot (2026-10): its own config/persona/tools/identity ──
        persona: dict[str, str] | None = None
        bot_user_id: str | None = None
        if custom_bot_id:
            from app.domain.bots.custom_bots import config_from_bot, get_custom_bot

            bot = await get_custom_bot(session, custom_bot_id)
            if bot is None or not bot.enabled:
                logger.info("custom_bot.unavailable: %s", custom_bot_id)
                if job_id:
                    await update_run(job_id, status="failed", error="bot missing or disabled")
                return
            config = config_from_bot(bot, env_defaults=config)
            if bot.system_prompt.strip():
                persona = {"name": bot.name, "prompt": bot.system_prompt}
            bot_user_id = str(bot.user_id)
            ctx.bot_user_id = bot_user_id
            ctx.bot_name = bot.name

        # topic must exist; stream context derived from it
        topic = await session.get(m.Topic, topic_id)
        if topic is None:
            logger.warning("sprinty.agent.no_topic: %s", topic_id)
            if job_id:
                await update_run(job_id, status="failed", error="topic missing")
            return
        ctx.stream_id = str(topic.stream_id) if topic.stream_id else None
        # DM scope (2026-11): the run's topic decides whether DM threads are
        # in tool scope at all — only a DM run (the Sprinty DM thread, a
        # /ask session, or a DM where Sprinty was mentioned) may read DM
        # content. Stream/lobby runs get DM-free search context (see
        # tools/_context.py::_accessible_topic_condition).
        ctx.dm_scope = getattr(topic, "topic_type", "task") == "dm"

        # ── asked-from context (2026-10) ─────────────────────────────
        # The quick-add capture bar (and any surface that asks Sprinty
        # from a specific place) passes the stream it sits on. The DM
        # itself lives on the hidden "Direct messages" host stream, so
        # without this override every stream-scoped tool (list tasks,
        # sprint ops, docs, members) would default to the WRONG stream.
        # Validate existence + visibility, then override and tell the
        # model in the prompt (the tools read ctx.stream_id).
        context_note = ""
        requested_stream = (context_stream_id or "").strip()
        if requested_stream and requested_stream != ctx.stream_id:
            stream = await session.get(m.Stream, requested_stream)
            if stream is not None:
                from app.domain.bots.agent.tools._context import _can_see_stream

                if await _can_see_stream(ctx, stream):
                    ctx.stream_id = str(stream.id)
                    ctx.context_stream_id = str(stream.id)
                    context_note = (
                        f"\n\nContext: {ctx.requester_name} is asking from the "
                        f"**{stream.name}** project/task board (stream_id: "
                        f"{stream.id}) — treat it as the working context. "
                        "Stream-scoped tools default to it unless the question "
                        "clearly means another stream."
                    )
                else:
                    logger.info(
                        "sprinty.context_stream.denied: requester=%s stream=%s",
                        requester_id,
                        requested_stream,
                    )

        user_message = clean_mention_content(content) or "Hi!"

        # ── attachments on the triggering message ─────────────────────
        # The user's message may carry documents (chat/lobby/DM or a DM
        # straight to Sprinty). Surface them right in the prompt so the
        # agent knows they exist and reads them with `read_attachment`
        # (xberg) instead of guessing.
        attachment_note = await _trigger_attachment_note(session, message_id)
        if attachment_note:
            user_message = f"{user_message}\n\n{attachment_note}"
        if context_note:
            user_message = f"{user_message}{context_note}"

        # ── conversation session ─────────────────────────────────────
        # Every run belongs to a session: continuous within the gap
        # window for (topic, requester), fresh after an idle break. The
        # session's prior user/assistant turns give the agent real
        # multi-turn memory.
        sprinty_session = None
        history: list[dict] = []
        try:
            from app.domain.bots.agent.sessions import resolve_session, session_history
            from app.domain.bots.services import BotService as _BotService

            if bot_user_id is not None:
                sprinty_user = await session.get(m.User, bot_user_id)
            else:
                sprinty_user = await _BotService(session=session).sprinty()
            sprinty_session = await resolve_session(
                session,
                topic_id=topic_id,
                requester_id=requester_id,
                trigger_message_id=message_id,
                content=user_message,
            )
            history = await session_history(
                session,
                sprinty_session,
                requester_id=requester_id,
                sprinty_id=str(sprinty_user.id),
                exclude_message_id=message_id,
            )
            if sprinty_session.id and job_id:
                await update_run(job_id, session_id=str(sprinty_session.id))
        except Exception:
            logger.exception("sprinty.session.hook_failed")
            history = []

        # Runtime model configuration (2026-10): the superuser's DB-backed
        # Sprinty settings override the env (OpenAI-compatible endpoint +
        # tool allow/deny). Resolved on the open session; falls back to the
        # env untouched when nothing is stored. Custom bots carry their own
        # config — the sprinty overlay never applies to them.
        tool_governance = None
        if custom_bot_id:
            from app.domain.bots.custom_bots import get_custom_bot as _get_bot_cfg

            bot_cfg = await _get_bot_cfg(session, custom_bot_id)
            if bot_cfg is None or not bot_cfg.enabled:
                if job_id:
                    await update_run(job_id, status="failed", error="bot missing or disabled")
                return
        else:
            try:
                from app.domain.bots.agent.settings import resolve_sprinty_config

                config, tool_governance = await resolve_sprinty_config(session, base_config=config)
            except Exception:
                logger.exception("sprinty.settings.resolve_failed")
                tool_governance = None

        # Danger zone (2026-11): external web / browser / scheduling
        # switches — DB setting overlaid on env. Gates which tools get
        # registered AND which skill packs enter the system prompt.
        try:
            from app.domain.bots.agent.danger import resolve_danger_config

            danger = await resolve_danger_config(session)
        except Exception:
            logger.exception("sprinty.danger.resolve_failed")
            from app.domain.bots.agent.danger import load_danger_config

            danger = load_danger_config()
        ctx.danger = danger

        # A superuser disabled the agent at runtime → no reply at all.
        if not config.enabled:
            logger.info("sprinty.agent.disabled_by_settings: %s", topic_id)
            if job_id:
                await update_run(job_id, status="failed", error="agent disabled in settings")
            return

        # Everyone gets the agent now; tools are scoped by is_admin
        # (query_database admin-only, slash commands read-only for
        # non-admins, all searches filtered to visible streams) plus the
        # superuser's allow/deny governance and the danger-zone switches.
        tools = build_tools(
            is_admin=requester_is_admin,
            allowed_tools=tool_governance.allowed_tools if tool_governance else None,
            denied_tools=tool_governance.denied_tools if tool_governance else None,
            danger=danger,
        )
        client = build_llm_client(config)
        # Flow control (2026-12): poll the run's stop flag between LLM
        # rounds and tool calls — runs are uncapped, so "Stop" must be
        # able to interrupt a long agent loop (works from the worker
        # process too, the flag lives in redis).
        if job_id:

            async def _stop_check() -> bool:
                return await is_stop_requested(job_id)

            stop_check: StopCheckFn | None = _stop_check
        else:
            stop_check = None
        try:
            if client is not None:
                reply = await run_agent(
                    ctx,
                    config,
                    client,
                    tools,
                    user_message,
                    progress=progress,
                    history=history,
                    persona=persona,
                    should_stop=stop_check,
                )
            elif bot_user_id is not None:
                # custom bots have no offline persona — say so plainly
                reply = (
                    f"⚠️ I couldn't reach my language-model backend "
                    f"(`{config.base_url}`). Your request was **not** lost — "
                    "try again in a moment."
                )
            else:
                reply = await run_offline_agent(ctx, user_message)
        except SprintyCancelled:
            if job_id:
                await update_run(
                    job_id,
                    status="stopped",
                    stage="stopped",
                    detail="stopped by user",
                    progress=1.0,
                )
            raise
        except LLMError as exc:
            logger.exception("sprinty.agent.llm_error")
            reply = (
                f"🐾 My language-model backend is unreachable right now "
                f"(`{str(exc)[:200]}`). Your request was **not** lost — "
                "try again in a moment."
            )
        except Exception as exc:
            logger.exception("sprinty.agent.run_failed")
            reply = fallback_reply_for_error(exc)

        # A final gate before the reply posts: a stop landing during the
        # last LLM round must not still deliver the answer.
        if stop_check is not None and await stop_check():
            if job_id:
                await update_run(
                    job_id,
                    status="stopped",
                    stage="stopped",
                    detail="stopped by user",
                    progress=1.0,
                )
            raise SprintyCancelled

        await progress("replying", "posting the answer", 0.95)
        message = await _post_reply(
            topic_id,
            reply,
            channels,
            session=session,
            bot_user_id=bot_user_id,
            # Files the agent staged for this reply with `attach_files`
            # (target='reply'). POP — a retried run must not double-claim.
            attachment_ids=ctx.notes.pop("reply_attachment_ids", None),
        )
        # Bot-drawn doodles (draw_doodle, 2026-11): the staged SOURCE rows
        # are detached drafts this run created, and the zero-copy claim
        # above has copied them onto the reply — the drafts are redundant
        # now. purge_drafts only deletes still-unclaimed rows the requester
        # uploaded and keeps bytes any shared row references, so a raced
        # claim can never destroy a delivered file (ATT-015 contract).
        doodle_draft_ids = ctx.notes.pop("doodle_draft_ids", None)
        if doodle_draft_ids:
            try:
                from uuid import UUID as _UUID

                from app.domain.files.services import AttachmentService

                await AttachmentService(session=session).purge_drafts(
                    doodle_draft_ids, _UUID(str(requester_id))
                )
                await session.commit()
            except Exception:
                logger.exception("sprinty.agent.doodle_draft_purge_failed")
        if job_id:
            await update_run(
                job_id,
                status="completed",
                stage="done",
                detail=None,
                progress=1.0,
                reply_message_id=str(message.id) if message is not None else None,
            )


async def _post_reply(
    topic_id: str,
    reply: str,
    channels: Any | None,
    session: AsyncSession | None = None,
    *,
    bot_user_id: str | None = None,
    attachment_ids: list[str] | None = None,
) -> m.Message | None:
    """Post the bot's markdown answer into the topic (returns the message).

    ``bot_user_id`` posts as a CUSTOM bot's identity; the default posts as
    Sprinty. ``attachment_ids`` are pre-validated attachment ids the agent
    staged with ``attach_files`` — they ride the reply via a zero-copy
    share (BotService.post_message).
    """
    from app.domain.bots.services import BotService

    if session is not None:
        bot_service = BotService(session=session)
        return await bot_service.post_message(
            topic_id, reply, channels=channels, bot_user_id=bot_user_id, attachment_ids=attachment_ids
        )

    # error/timeout path: fresh session
    engine = _engine()
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    async with session_factory() as fresh:
        bot_service = BotService(session=fresh)
        return await bot_service.post_message(
            topic_id, reply, channels=channels, bot_user_id=bot_user_id, attachment_ids=attachment_ids
        )


def _engine() -> AsyncEngine:
    from app.lib.settings import get_settings

    return get_settings().db.get_engine()


async def _trigger_attachment_note(session: AsyncSession, message_id: str | None) -> str:
    """Describe the triggering message's attachments for the agent prompt.

    Returns "" when there is no message or nothing is attached. The note
    names each attachment's id/filename/type so the agent can call
    ``read_attachment`` (xberg) instead of guessing at the contents.
    """
    if not message_id:
        return ""
    from sqlalchemy import select

    from app.db import models as m

    try:
        rows = (
            (
                await session.execute(
                    select(m.Attachment)
                    .where(m.Attachment.message_id == str(message_id))
                    .order_by(m.Attachment.created_at)
                )
            )
            .scalars()
            .all()
        )
    except Exception:  # noqa: BLE001 — notes are best-effort
        return ""
    if not rows:
        return ""

    def _size(n: int) -> str:
        return f"{n / _BYTES_PER_MB:.1f} MB" if n >= _BYTES_PER_MB else f"{max(n / 1e3, 0.1):.0f} KB"

    lines = [
        "[Attachments on this message — read them with the read_attachment tool before answering questions about them:]"
    ]
    lines.extend(
        f"- attachment_id `{att.id}` — {att.filename} ({att.mime_type}, {_size(att.size_bytes)})" for att in rows
    )
    lines.append(
        "You can re-attach any of these files to your reply with the attach_files tool."
    )
    return "\n".join(lines)


async def _noop_progress(stage: str, detail: str | None = None, fraction: float | None = None) -> None:
    return None


def _progress_recorder(
    bridge: Any,
    job_id: str | None,
    topic_id: str,
) -> ProgressFn:
    """Progress sink for one run: redis run-state + live channel event."""

    async def report(stage: str, detail: str | None = None, fraction: float | None = None) -> None:
        if job_id:
            await update_run(job_id, status="running", stage=stage, detail=detail, progress=fraction)
        with contextlib.suppress(Exception):  # progress events are best-effort
            await bridge.wait_published(
                {
                    "type": "sprinty.progress",
                    "topic_id": topic_id,
                    "job_id": job_id,
                    "status": "running",
                    "stage": stage,
                    "detail": detail,
                    "progress": fraction,
                },
                f"topic:{topic_id}",
            )

    return report
