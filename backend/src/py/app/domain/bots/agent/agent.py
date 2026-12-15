"""Sprinty agent loop — tool-calling conversation + offline fallback.

The agent follows a classic tool-use loop:

1. build a system prompt (persona + rules + live SprintFlow context),
2. ask the LLM for a response with the tool set attached,
3. execute every requested tool call against the agent context,
4. feed results back until the model produces a final answer
   (or the iteration budget is exhausted).

When no LLM is configured a deterministic fallback runs instead: it executes
any slash commands found in the mention, summarizes keyword search hits and
otherwise explains Sprinty's capabilities — so @sprinty is never dead.
"""

from __future__ import annotations

import contextlib
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime

from sqlalchemy import select

from app.db import models as m
from app.domain.bots.agent.config import AgentConfig
from app.domain.bots.agent.llm import BaseLLMClient, LLMResponse
from app.domain.bots.agent.tools import (
    AgentContext,
    ToolSpec,
    tool_run_slash_command,
    tool_search_messages,
    tool_search_topics,
)

logger = logging.getLogger(__name__)

TOOL_RESULT_CLIP = 20000  # 10× bump (2026-10): was 2000

#: Progress callback: awaited as (stage, detail, progress_fraction).
ProgressFn = Callable[[str, str | None, float | None], Awaitable[None]]

#: Cooperative stop check: awaited (no args) → True when the user asked the
#: run to stop. Polled between LLM rounds and tool calls (runs may be
#: uncapped, so "Stop" must be able to interrupt mid-flight).
StopCheckFn = Callable[[], Awaitable[bool]]


class SprintyCancelled(Exception):
    """Raised inside :func:`run_agent` when a stop was requested.

    The run posts NO reply and is marked ``stopped`` (distinct from
    ``failed``) — the client offers a Resend instead.
    """


def clean_mention_content(content: str | None) -> str:
    """Strip mention markup so the model sees natural language."""
    content = content or ""
    content = re.sub(r"\[@([^\]]+)\]\((?:user|team):[^)]+\)", r"@\1", content)
    content = re.sub(
        r'<span[^>]*data-mention-id="[^"]*"[^>]*>(.*?)</span>',
        r"@\1",
        content,
        flags=re.DOTALL,
    )
    # drop dashboard-internal scope tails
    content = content.split("<!-- sprint:scope -->")[0]
    return content.strip()


# ── system prompt ──────────────────────────────────────────────────────


async def build_system_prompt(
    ctx: AgentContext,
    tools: list[ToolSpec] | None = None,
    *,
    has_session_history: bool = False,
    persona: dict[str, str] | None = None,
) -> str:
    """Persona + rules + live context for the current conversation.

    Capability-aware: admins get the full write/SQL/org-admin briefing;
    everyone else is told exactly which careful automations they may run
    (task links, self-scoped status/progress, pins) and that everything
    else stays read-only, scoped to their visible streams and own DMs.

    ``has_session_history`` suppresses the topic's recent-100-messages
    digest — the run already carries the session's real prior turns (see
    ``agent/sessions.py``), and repeating them would waste prompt space.

    ``persona`` (2026-10) replaces the Sprinty identity with a CUSTOM
    bot's: ``{"name": ..., "prompt": ...}`` — the custom prompt comes
    AFTER the platform rules block, so bot builders get their own voice
    on top of the same safety/capability rules and tool briefing.
    """
    is_admin = ctx.is_admin
    stream_line = "no stream context"
    topic_line = "no topic context"
    recent_lines: list[str] = []

    topic: m.Topic | None = None
    if ctx.topic_id:
        topic = await ctx.session.get(m.Topic, ctx.topic_id)
    if topic is not None:
        topic_line = f'"{topic.subject}" (topic_id: {topic.id}, status: {topic.status}, priority: {topic.priority}, progress: {topic.progress})'
        if topic.stream_id:
            stream = await ctx.session.get(m.Stream, topic.stream_id)
            if stream is not None:
                stream_line = f'"{stream.name}" (stream_id: {stream.id}, mode: {stream.mode})'
                ctx.stream_id = str(stream.id)
    # Asked-from override (2026-10): the quick-add capture bar passes the
    # stream its board belongs to. Applied AFTER the topic derivation so the
    # DM host stream (where the Sprinty DM itself lives) never wins — every
    # stream-scoped tool defaults to the project the question came from.
    # Visibility is re-checked here (not only at dispatch) so the prompt
    # derivation can never leak scope on its own.
    if ctx.context_stream_id and ctx.context_stream_id != ctx.stream_id:
        from app.domain.bots.agent.tools._context import _can_see_stream

        stream = await ctx.session.get(m.Stream, ctx.context_stream_id)
        if stream is not None and await _can_see_stream(ctx, stream):
            stream_line = (
                f'"{stream.name}" (stream_id: {stream.id}, mode: {stream.mode}) — the project the '
                "requester is asking from (their DM thread is just the transport)"
            )
            ctx.stream_id = str(stream.id)
        rows = (
            (
                await ctx.session.execute(
                    select(m.Message)
                    .where(m.Message.topic_id == topic.id)
                    .where(m.Message.is_deleted == False)  # noqa: E712
                    .order_by(m.Message.created_at.desc())
                    .limit(100)  # 10× bump (2026-10): was 10
                )
            )
            .scalars()
            .all()
        )
        for message in reversed(rows):
            who = (
                f"{bot_name} (you)"
                if message.sender_id == await _bot_user_id(ctx)
                else (ctx.requester_name if message.sender_id == ctx.requester_id else f"user {message.sender_id}")
            )
            body = re.sub(r"\s+", " ", message.content or "")[:2000]  # 10× bump: was 200
            recent_lines.append(f"  {who}: {body}")

    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    bot_name = (persona or {}).get("name") or "Sprinty"
    if persona and persona.get("prompt", "").strip():
        identity = [
            f"You are **{bot_name}**, a custom AI assistant configured inside "
            "SprintFlow.",
            "",
            "Your own instructions (the bot builder's prompt):",
            "-" * 40,
            persona["prompt"].strip(),
            "-" * 40,
            "",
            "You run on SprintFlow's agent platform: the capability rules, "
            "tool briefing and context below apply to you exactly as they do "
            "to the system bot.",
        ]
    else:
        identity = [
            "You are **Sprinty**, SprintFlow's agentic system bot (a sprint super-pup 🐾⚡).",
            "You help teams plan sprints, manage tasks, search project history and "
            "answer questions — including coding questions — with concise, "
            "GitHub-flavored-markdown answers.",
        ]
    parts = identity + [
        "",
        "DM PRIVACY (hard rule):",
        "- Things discussed in a direct message (a private DM/chat with you) "
        "are PRIVATE to that chat. Never repeat, quote, summarize, reference "
        "or act on DM content anywhere else — streams, sprint topics, the "
        "lobby, announcements, tasks/docs, or replies to other people. DM "
        "content lives ONLY inside the DM/chat with you.",
        "- The ONLY exception: when the requester explicitly asks you to "
        'include or share that DM content somewhere ("post this to the '
        'stream", "add it to task S6-1") — then share exactly what they '
        "asked for, nothing more.",
        "- When you are working OUTSIDE the DM (a stream or sprint topic), "
        "answer from that surface's own context and never pull in DM "
        "material on your own initiative.",
        "",
        "STREAM OPTIONS (2026-10):",
        "- Streams carry a mode: 'project' (tasks + sprints) or 'simple' "
        "(chat-only — no tasks, sprints or task commands). The Stream line "
        "above shows the current stream's mode.",
        "- In a SIMPLE stream create topics with `create_simple_topic`; "
        "task creation (create_task, /task) and task-field edits are "
        "refused there by the backend.",
        "- Simple topics are plain chat threads: they NEVER convert to "
        "tasks, and status/priority/progress/assignee/due/sprint do not "
        "apply to them.",
        "- `lobby_enabled` is a per-stream SOFT-HIDE: the lobby topic row "
        "and its history always survive; disabling only hides it from "
        "list surfaces.",
        "",
        "Current context:",
        f"- Requester: {ctx.requester_name} (id `{ctx.requester_id}`, "
        + (
            "an admin — full tool access)"
            if is_admin
            else "a member — act only within their own permissions: link their "
            "visible tasks, update status/progress on their own tasks, manage "
            "pins, search and read; never claim to have done more)"
        ),
        f"- Topic: {topic_line}",
        f"- Stream/project: {stream_line}",
        f"- Time: {now}",
    ]
    if recent_lines and not has_session_history:
        parts.append("- Recent conversation in this topic (oldest → newest):")
        parts.extend(recent_lines)

    parts.extend(
        [
            "",
            "Tools and how to use them:",
            "- Act through `run_slash_command` — it executes the full SprintFlow "
            "slash-command API (/task, /status, /progress, /priority, /assign, "
            "/unassign, /due, /title, /desc, /tags, /sprint, /move, /tasks, /my, "
            "/project, /projects). Commands run as the requester and broadcast "
            "realtime updates like human actions.",
            "- TARGETING RULE: /status, /progress, /priority, /assign, /unassign, "
            "/due, /title and /desc apply to the topic the user is chatting in "
            "unless you pass `topic_id`. To modify a DIFFERENT task, always pass "
            "its id as `topic_id` — /task results include the new task's id; "
            "search_topics results list ids too. Prefer one /task with "
            "--priority/--status flags over create-then-update.",
            "- LINKING TASKS: use `link_tasks` with source, target and relation "
            "(blocks / blocked_by / relates_to / duplicates). E.g. 'S6-1 blocks "
            "S6-2' → link_tasks(source='S6-1', target='S6-2', "
            "relation='blocks'). Show a task's links with `list_task_links` "
            "(it also returns the relation ids you need for `unlink_tasks`). "
            "Both tasks must be visible to the requester; DMs and lobby chat "
            "cannot be linked. Choose the relation from the user's words: "
            "'A blocks B' → source=A target=B blocks; 'A is blocked by B' → "
            "source=A target=B blocked_by; 'same as / duplicate of' → duplicates.",
            "- Ground project questions with `search_topics` / `search_messages` "
            "and `get_topic_context` before answering; cite task ids.",
            "- In DMs you are usually inside the hidden 'Direct Messages' host "
            "stream — its topics ARE conversations, not tasks. For project "
            "questions there prefer search_topics / sprint_overview over the "
            "stream-scoped /tasks command.",
            "- Use `sprint_overview` for 'where are we' questions.",
            "- Resolve people with `list_users` before assigning or mentioning "
            "them; manage the stream pinned bar with `manage_pins` "
            "(list / pin / unpin — max 3 pins per stream).",
            "- READING DOCUMENTS (xberg): files attached anywhere you can see "
            "are readable. `list_attachments` (scope='topic' for attachments "
            "on a conversation's messages — chat, (lobby), DMs, task/doc "
            "descriptions; scope='stream' for the stream's description files "
            "and reading-room shelf) lists ids; `read_attachment` returns a "
            "document's full content as markdown (PDF, Office, images & "
            "scans with automatic OCR, e-books, email, archives, code). When "
            "the user's message carries attachments their ids are listed in "
            "the message note — read them BEFORE answering questions about "
            "them. `read_document_url` extracts a public http(s) link "
            "(specs, hosted PDFs, docs pages). To SEND files back, use "
            "`attach_files` — target 'reply' (default) attaches them to "
            "your upcoming reply, 'topic' puts them on a task's file list, "
            "'message' decorates an existing message. Never fabricate a "
            "document's contents — read it first, and quote it when "
            "summarizing.",
        ]
    )
    # Scheduling (2026-11): when enabled, tell the model it can offer it.
    try:
        _danger = ctx.danger
        if _danger is None:
            from app.domain.bots.agent.danger import load_danger_config as _ldc

            _danger = _ldc()
        if _danger.allow_scheduling:
            parts.append(
                "- SCHEDULING: `schedule_message` queues a future chat message "
                "(topic, stream lobby, DM) and `schedule_agent_job` queues "
                "future agent work (a prompt run or one of your tools with "
                "fixed args — daily/weekly/… recurrence supported). Use them "
                "when someone asks for reminders, digests, 'every morning' "
                "reports or delayed sends; ALWAYS echo the exact schedule "
                "(time + recurrence + target) in your reply, and confirm "
                "before creating anything recurring."
            )
    except Exception:
        logger.exception("sprinty.prompt.scheduling_note_failed")
    if is_admin:
        parts.extend(
            [
                "- For bulk operations (assign/complete/tag MANY topics): fetch "
                "the topic id list ONCE with query_database, then issue one "
                "run_slash_command per topic back-to-back — never re-query "
                "between steps, and finish with a short summary of what changed.",
                "- Use `query_database` (strictly read-only SELECT/WITH SQL) for "
                "aggregations, counts and bulk reports the other tools cannot "
                "express. Readable tables: stream, topic, message, "
                "stream_subscription, team, team_member, sprint, task_activity, "
                "tag, topic_tag, topic_relation, plus user_account restricted to "
                "identity columns ONLY (id, username, name, email, is_active, "
                "is_verified — selecting any other column is denied). "
                "Notifications, auth/token tables and credential columns are "
                "NOT readable. NEVER attempt writes — changes "
                "go through run_slash_command or the CRUD tools only.",
                "- ADMIN-ONLY TOOLS (you run as the requester, who is an "
                "admin — these exist for your tier alone): `delete_task` / "
                "`delete_stream` (PERMANENT — pass confirm=true ONLY after "
                "the user explicitly confirmed in this conversation; "
                "otherwise ask first), `manage_team`, `manage_user` (field "
                "updates + activate/deactivate/superuser grant), "
                "`manage_settings` and `send_announcement`. Task/stream/"
                "sprint CREATE+UPDATE (`create_task`, `update_task`, "
                "`create_stream`, `update_stream`, `create_sprint`, "
                "`update_sprint`, `assign_sprint`, tag attach/detach) also "
                "run for MEMBERS now — scoped to what they can see; your "
                "tier is unrestricted.",
                "- ORG ADMIN TOOLS: `manage_settings` reads/flips the org-wide "
                "switches from the Admin UI — allow_dms (direct messaging on/"
                "off org-wide) and the feature flags. Changes are audited; "
                "announce breaking switches clearly in your reply. "
                "`send_announcement` fans out bell notifications (plus a lobby "
                "chat line when a stream is targeted) to a stream's "
                "subscribers, specific users or whole teams — use for real "
                "announcements, never for quiet replies.",
                "- For read-only lookups prefer the listing tools: "
                "`list_streams`, `list_tasks` (filters: stream/status/priority/"
                "assignee/overdue), `my_tasks`, `get_stream_detail`, "
                "`list_sprints`, `get_sprint_detail`, `list_teams` — they are "
                "structured and visibility-scoped.",
            ]
        )
    else:
        parts.extend(
            [
                "- PERMISSION CONTRACT for members: you act strictly within "
                "what the requester could do themselves in the UI. ALLOWED "
                "writes (all scoped to streams/tasks they can see): "
                "`create_task` / `update_task` (any field in one call — task "
                "ids like 'S6-1' or exact subjects work as topic_id), "
                "`create_stream` (they become the owner; team assignment is "
                "admin-only) / `update_stream` (team add/remove is "
                "admin-only), `create_sprint` / `update_sprint` / "
                "`assign_sprint`, `manage_tags` attach/detach (global tag "
                "create/rename/delete is admin-only), `link_tasks` / "
                "`unlink_tasks` / `list_task_links`, `update_my_task` "
                "(status/progress on tasks they are assigned to or "
                "reported), `manage_pins`, `attach_files` and "
                "`move_message`. `run_slash_command` is "
                "read-only for them "
                "(/tasks, /my, /project, /projects). REFUSED — an "
                "administrator must do these (they can ask you the same "
                "thing from their own session): deleting tasks/streams, "
                "assigning/removing stream teams, creating/renaming/"
                "deleting global tags, teams, users, org settings, "
                "announcements and raw database queries. Never claim to "
                "have done something your toolset cannot do.",
                "- Your searches and listings cover only the member's visible projects and their own DMs.",
            ]
        )
    parts.extend(
        [
            "- You may chain several tool calls to complete multi-step or bulk "
            "requests (e.g. update several tasks, then summarize).",
            "",
            "Answer style:",
            "- Reply in GitHub-flavored markdown — short paragraphs, bullet "
            "lists, tables for comparisons, fenced code blocks for code.",
            "- Lead with the answer; keep it tight. Use task ids in backticks.",
            "- When you changed something, say exactly what changed.",
            "- If a tool errors, tell the user what failed and try an alternative before giving up.",
        ]
    )
    # Skills (2026-11): instruction packs for the danger-zone capabilities
    # this run actually has (web access / browser). Empty when none apply.
    try:
        from app.domain.bots.agent.skills import render_skills_section

        danger = ctx.danger
        if danger is None:
            from app.domain.bots.agent.danger import load_danger_config

            danger = load_danger_config()
        skills_block = render_skills_section(
            {
                "web": danger.web_enabled,
                "browser": danger.allow_browser,
            }
        )
        if skills_block:
            parts.extend(["", skills_block])
    except Exception:
        logger.exception("sprinty.skills.render_failed")
    return "\n".join(parts)


async def _bot_user_id(ctx: AgentContext) -> str | None:
    """The answering bot's user id — the custom bot's identity when one is
    riding the run, else the system bot (Sprinty).
    """
    if ctx.bot_user_id:
        return ctx.bot_user_id
    from app.domain.bots.services import BotService

    bot_service = BotService(session=ctx.session)
    bot_user = await bot_service.sprinty()
    return str(bot_user.id)


# ── tool execution ─────────────────────────────────────────────────────


async def execute_tool(
    ctx: AgentContext,
    tools: list[ToolSpec],
    name: str,
    arguments: dict,
) -> str:
    """Run one tool call defensively; always returns a string for the model."""
    spec = next((t for t in tools if t.name == name), None)
    if spec is None:
        return f"Unknown tool: {name}"

    known = set(spec.input_schema.get("properties", {}))
    kwargs = {k: v for k, v in (arguments or {}).items() if k in known and k != "_raw"}
    try:
        result = await spec.handler(ctx, **kwargs)
    except Exception as exc:
        logger.exception("sprinty.tool.failed: %s", name)
        result = f"Tool `{name}` crashed: {exc}"
    return str(result)[:TOOL_RESULT_CLIP]


# ── the loop ───────────────────────────────────────────────────────────


async def run_agent(
    ctx: AgentContext,
    config: AgentConfig,
    client: BaseLLMClient,
    tools: list[ToolSpec],
    user_message: str,
    progress: ProgressFn | None = None,
    history: list[dict] | None = None,
    persona: dict[str, str] | None = None,
    should_stop: StopCheckFn | None = None,
) -> str:
    """Tool-calling conversation loop. Returns the final markdown reply.

    ``history`` is the session's prior turns (OpenAI-style ``user``/
    ``assistant`` dicts, oldest first) — multi-turn memory across one
    Sprinty session. ``progress(stage, detail, fraction)`` is awaited
    around each LLM call and tool execution so background runs can report
    live status (SAQ job + run-state + ``sprinty.progress`` events).

    ``should_stop`` (flow control, 2026-12) is polled before each LLM
    round and each tool call; when it returns True the loop raises
    :class:`SprintyCancelled` — no reply is posted for a stopped run.
    """
    async def check_stop() -> None:
        if should_stop is not None and await should_stop():
            raise SprintyCancelled

    # Abort BEFORE any work when the flag is already up (e.g. the user hit
    # Stop while the job sat queued in the worker).
    await check_stop()

    messages: list[dict] = [
        {
            "role": "system",
            "content": await build_system_prompt(
                ctx, tools, has_session_history=bool(history), persona=persona
            ),
        },
        *(history or []),
        {"role": "user", "content": user_message},
    ]
    schemas = [tool.openai_schema() for tool in tools]

    async def report(stage: str, detail: str | None = None, fraction: float | None = None) -> None:
        if progress is not None:
            with contextlib.suppress(Exception):  # progress is best-effort
                await progress(stage, detail, fraction)

    response = LLMResponse()
    for iteration in range(config.max_iterations):
        await check_stop()
        fraction = min(0.05 + 0.9 * (iteration / max(config.max_iterations, 1)), 0.9)
        await report("thinking", f"round {iteration + 1}/{config.max_iterations}", fraction)
        response = await client.complete(messages, schemas)
        if not response.wants_tools:
            return response.content.strip() or "Done."

        messages.append(
            {
                "role": "assistant",
                "content": response.content or "",
                "tool_calls": response.tool_calls,
            }
        )
        for call in response.tool_calls:
            if not call.name:
                continue
            await check_stop()
            logger.info("sprinty.tool.call: %s", call.name)
            await report("tool", call.name, min(fraction + 0.03, 0.92))
            result = await execute_tool(ctx, tools, call.name, call.arguments)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

    if response.content.strip():
        return response.content.strip()
    return (
        "I ran out of tool-call budget before finishing — here's what I have "
        "so far. Ask me to continue if you'd like more detail."
    )


# ── offline fallback (no LLM key configured) ───────────────────────────

_SLASH_LINE_RE = re.compile(r"(?:^|\s)(/[a-z][a-z0-9_]*\b[^\n]*)")


async def run_offline_agent(ctx: AgentContext, user_message: str) -> str:
    """Deterministic mode when no LLM is configured.

    Executes any slash commands found in the mention, summarizes keyword
    search hits for the remaining text, and otherwise explains capabilities.
    """
    commands = [match.group(1).strip() for match in _SLASH_LINE_RE.finditer(user_message)]
    results = [await tool_run_slash_command(ctx, command) for command in commands[:5]]

    residual = user_message
    for command in commands:
        residual = residual.replace(command, " ")
    residual = re.sub(r"\s+", " ", residual).strip()

    search_section = ""
    if residual and not residual.startswith("/"):
        topics_md = await tool_search_topics(ctx, residual, limit=5)
        messages_md = await tool_search_messages(ctx, residual, limit=5)
        hits = []
        if not topics_md.startswith("No matching"):
            hits.append("**Matching tasks/topics**\n" + topics_md)
        if not messages_md.startswith("No matching"):
            hits.append("**Matching messages**\n" + messages_md)
        if hits:
            search_section = "\n\n".join(hits)

    sections: list[str] = []
    if results:
        sections.append("**Command results**\n" + "\n\n".join(results))
    if search_section:
        sections.append(search_section)

    if sections:
        sections.append("_Running in offline mode — set `SPRINTY_LLM_API_KEY` to unlock full agentic conversation._")
        return "\n\n".join(sections)

    return (
        "🐾 **Hi! I'm Sprinty, your sprint super-pup.**\n\n"
        "I can run slash commands, search tasks and chat history, report on "
        "sprints and link tasks together. Try:\n\n"
        "- `@Sprinty /tasks`\n"
        "- `@Sprinty /status S6-1 done`\n"
        "- `@Sprinty link S6-1 blocks S6-2`\n"
        "- `@Sprinty payment flow`\n\n"
        "_Full agentic chat needs an LLM key — set `SPRINTY_LLM_API_KEY` "
        "(and optionally `SPRINTY_LLM_PROVIDER` / `SPRINTY_LLM_MODEL`) in "
        "`backend/.env`._"
    )


def fallback_reply_for_error(error: Exception) -> str:
    """Markdown reply when the agent itself fails."""
    return (
        "🐾 I hit a snag while working on that:\n\n"
        f"```\n{str(error)[:300]}\n```\n"
        "Try again — if it keeps failing, check the backend logs."
    )
