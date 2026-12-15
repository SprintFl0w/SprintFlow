"""Sprinty tool registry: assembles the ToolSpec list handed to the LLM clients."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.bots.agent.tools._admin_tools import tool_manage_tags, tool_manage_team, tool_manage_user
from app.domain.bots.agent.tools._context import ToolSpec
from app.domain.bots.agent.tools._doc_tools import tool_list_attachments, tool_read_attachment, tool_read_document_url
from app.domain.bots.agent.tools._doodle_tools import tool_draw_doodle
from app.domain.bots.agent.tools._file_tools import tool_attach_files, tool_move_message
from app.domain.bots.agent.tools._link_tools import tool_link_tasks, tool_list_task_links, tool_unlink_tasks
from app.domain.bots.agent.tools._list_tools import (
    tool_get_sprint_detail,
    tool_get_stream_detail,
    tool_list_sprints,
    tool_list_streams,
    tool_list_tasks,
    tool_list_teams,
    tool_my_tasks,
)
from app.domain.bots.agent.tools._member_tools import tool_list_users, tool_manage_pins, tool_update_my_task
from app.domain.bots.agent.tools._org_tools import tool_manage_settings, tool_send_announcement
from app.domain.bots.agent.tools._query_tools import (
    tool_get_topic_context,
    tool_run_slash_command,
    tool_search_messages,
    tool_search_topics,
    tool_sprint_overview,
)
from app.domain.bots.agent.tools._schedule_tools import tool_schedule_agent_job, tool_schedule_message
from app.domain.bots.agent.tools._simple_topic_tools import tool_create_simple_topic
from app.domain.bots.agent.tools._sprint_tools import tool_assign_sprint, tool_create_sprint, tool_update_sprint
from app.domain.bots.agent.tools._sql_tools import tool_query_database
from app.domain.bots.agent.tools._stream_tools import tool_create_stream, tool_delete_stream, tool_update_stream
from app.domain.bots.agent.tools._task_tools import tool_create_task, tool_delete_task, tool_update_task
from app.domain.bots.agent.tools._web_tools import tool_browser_run, tool_web_request

if TYPE_CHECKING:
    from app.domain.bots.agent.danger import DangerConfig

# ── registry ───────────────────────────────────────────────────────────


def build_tools(
    is_admin: bool = True,
    *,
    allowed_tools: list[str] | None = None,
    denied_tools: list[str] | None = None,
    danger: DangerConfig | None = None,
) -> list[ToolSpec]:
    """The agent's tool set (schema + handler pairs).

    ``query_database`` stays admin-only (raw SQL over everything is a leak
    risk); every other tool is visibility-scoped for normal users.

    Tool governance (2026-10): an optional allow-list narrows the set to
    its intersection; the deny-list then removes tools (deny wins over
    allow). Both are name lists from the superuser's Sprinty settings —
    empty lists mean "no restriction at that layer".

    Danger zone (2026-11): ``web_request`` / ``browser_run`` /
    ``schedule_message`` / ``schedule_agent_job`` are appended ONLY when
    their danger-zone switch is on (``None`` danger = env defaults, which
    keep web/browser OFF).
    """
    return apply_tool_filter(_build_base_tools(is_admin, danger=danger), allowed_tools, denied_tools)


def apply_tool_filter(
    tools: list[ToolSpec],
    allowed_tools: list[str] | None = None,
    denied_tools: list[str] | None = None,
) -> list[ToolSpec]:
    """Allow/deny governance over an already-built tool list."""
    out = tools
    allowed = [t.strip() for t in (allowed_tools or []) if t.strip()]
    denied = [t.strip() for t in (denied_tools or []) if t.strip()]
    if allowed:
        allowed_set = set(allowed)
        out = [t for t in out if t.name in allowed_set]
    if denied:
        denied_set = set(denied)
        out = [t for t in out if t.name not in denied_set]
    return out


def _admin_only_names() -> frozenset[str]:
    """The tool names that exist ONLY for superusers (catalog + prompt).

    Everything else from the CRUD set rides for every tier since 2026-11
    (see ``MEMBER_SAFE_TOOLS``); ``query_database`` is filtered out for
    members separately.
    """
    return frozenset(
        {
            "delete_task",
            "delete_stream",
            "manage_team",
            "manage_user",
            "manage_settings",
            "send_announcement",
        }
    )


def tool_catalog(danger: DangerConfig | None = None) -> list[dict]:
    """Every tool with its description + admin-only flag (settings UI).

    Danger-gated tools appear only when their switch is on — the
    governance checklist matches what runs.
    """
    from app.domain.bots.agent.danger import load_danger_config

    admin_only = _admin_only_names() | {"query_database"}
    return [
        {"name": t.name, "description": t.description, "admin_only": t.name in admin_only}
        for t in _build_base_tools(True, danger=danger or load_danger_config())
    ]


def _danger_tool_specs(danger: DangerConfig | None) -> list[ToolSpec]:
    """Tools gated behind the danger-zone switches (2026-11)."""
    if danger is None:
        from app.domain.bots.agent.danger import load_danger_config

        danger = load_danger_config()
    tools: list[ToolSpec] = []
    if danger.web_enabled:
        method_note = (
            "Any HTTP method is allowed (full access)."
            if danger.web_access == "full"
            else "Read-only mode: GET/HEAD only (write methods are refused by policy)."
        )
        tools.append(
            ToolSpec(
                name="web_request",
                description=(
                    "Curl-style external HTTP request to PUBLIC web hosts: "
                    "any method, custom headers, query params and raw body — "
                    "for REST/JSON APIs, webhooks and page fetches. "
                    f"{method_note} Internal/private addresses are refused; "
                    "admins may restrict domains. For PDFs/Office files prefer "
                    "read_document_url (markdown extraction)."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "url": {"type": "string", "description": "Public http(s) URL"},
                        "method": {
                            "type": "string",
                            "description": "HTTP method (default GET)",
                        },
                        "headers": {
                            "type": "object",
                            "description": 'Request headers, e.g. {"Authorization": "Bearer …", "Accept": "application/json"}',
                            "additionalProperties": {"type": "string"},
                        },
                        "query": {
                            "type": "object",
                            "description": "Query parameters (encoded for you)",
                            "additionalProperties": {"type": "string"},
                        },
                        "body": {
                            "type": "string",
                            "description": "Raw request body (POST/PUT/PATCH)",
                        },
                        "timeout_s": {"type": "number", "description": "Timeout seconds (default 20, max 60)"},
                        "max_chars": {"type": "integer", "description": "Response clip (default server cap)"},
                    },
                    "required": ["url"],
                },
                handler=tool_web_request,
            )
        )
    if danger.allow_browser:
        tools.append(
            ToolSpec(
                name="browser_run",
                description=(
                    "Drive a real headless Chrome via the agent-browser CLI — "
                    "one command per call. Core loop: open <url> → snapshot -i "
                    "(get refs @e1…) → click/fill by ref → get text → close. "
                    "Use for JavaScript-rendered pages, login flows, UI checks "
                    "and screenshots; prefer web_request for plain APIs. Only "
                    "allow-listed subcommands are accepted."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "args": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": 'Command + arguments, e.g. ["open", "https://example.com"] or ["snapshot", "-i"]',
                        },
                        "stdin": {
                            "type": "string",
                            "description": "Optional stdin for the command (e.g. batch --json payloads)",
                        },
                        "timeout_s": {"type": "number", "description": "Timeout seconds (default 90, max 180)"},
                    },
                    "required": ["args"],
                },
                handler=tool_browser_run,
            )
        )
    if danger.allow_scheduling:
        tools.append(
            ToolSpec(
                name="schedule_message",
                description=(
                    "Send a chat message LATER — into this conversation, a task/"
                    'doc topic, a stream lobby ("stream:<name or id>") or a DM '
                    '("dm:@username"). actions: schedule (default), list '
                    "(pending schedules), cancel (needs schedule_id). `when` "
                    "accepts 'in 2h', 'tomorrow 09:00', '14:30', ISO dates; "
                    "`recurrence` (optional): daily | weekly | weekdays | "
                    "monthly. Posts as you (Sprinty) by default; author='me' "
                    "posts as the requester. ALWAYS confirm the time back to "
                    "the user in your reply."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "description": "schedule | list | cancel"},
                        "target": {
                            "type": "string",
                            "description": "here (default) | topic id/short id/subject | stream:<id|name> (lobby) | dm:@username",
                        },
                        "content": {"type": "string", "description": "Message text (markdown) to post"},
                        "when": {
                            "type": "string",
                            "description": "When to send: 'in 2h', 'tomorrow 09:00', '14:30', '2026-12-01T09:00'",
                        },
                        "recurrence": {
                            "type": "string",
                            "description": "daily | weekly | weekdays | monthly (omit for one-shot)",
                        },
                        "author": {
                            "type": "string",
                            "description": "'sprinty' (default — posts as you) or 'me' (posts as the requester)",
                        },
                        "schedule_id": {"type": "string", "description": "Schedule id (action=cancel)"},
                    },
                    "required": [],
                },
                handler=tool_schedule_message,
            )
        )
        tools.append(
            ToolSpec(
                name="schedule_agent_job",
                description=(
                    "Schedule YOUR OWN future work: run a prompt through the "
                    "agent later (kind='prompt' — the reply posts into the "
                    "topic) or execute one of your tools with fixed arguments "
                    "(kind='tool', tool_name + tool_args — e.g. a recurring "
                    "query, a web check, a report). actions: schedule, list, "
                    "cancel (needs job_id). `when` accepts 'in 2h', 'tomorrow "
                    "09:00', ISO dates; `recurrence`: daily | weekly | "
                    "weekdays | monthly. Runs with the requester's authority; "
                    "results post into the chosen topic."
                ),
                input_schema={
                    "type": "object",
                    "properties": {
                        "action": {"type": "string", "description": "schedule | list | cancel"},
                        "kind": {"type": "string", "description": "prompt | tool"},
                        "prompt": {"type": "string", "description": "Instruction to run (kind=prompt)"},
                        "tool_name": {"type": "string", "description": "Tool to execute (kind=tool)"},
                        "tool_args": {
                            "type": "object",
                            "description": "Fixed arguments for the tool (kind=tool)",
                        },
                        "when": {
                            "type": "string",
                            "description": "When to run: 'in 2h', 'tomorrow 09:00', '2026-12-01T09:00'",
                        },
                        "recurrence": {
                            "type": "string",
                            "description": "daily | weekly | weekdays | monthly (omit for one-shot)",
                        },
                        "topic_id": {
                            "type": "string",
                            "description": "Where the run happens/results post (defaults to the current topic)",
                        },
                        "job_id": {"type": "string", "description": "Job id (action=cancel)"},
                    },
                    "required": [],
                },
                handler=tool_schedule_agent_job,
            )
        )
    return tools


def _build_base_tools(is_admin: bool = True, *, danger: DangerConfig | None = None) -> list[ToolSpec]:
    """The unfiltered tool set (schema + handler pairs)."""
    tools: list[ToolSpec] = [
        ToolSpec(
            name="run_slash_command",
            description=(
                "Execute any SprintFlow slash command on behalf of the requesting "
                "user: /task (create), /status, /progress, /priority, /assign, "
                "/unassign, /due, /title, /desc, /sprint [start|remove], "
                "/move, /tasks, /my, /project, /projects. Returns the command's "
                "result text — /task results include the new task's id. "
                "IMPORTANT: /status, /progress, /priority, /assign, /unassign, "
                "/due, /title and /desc apply to the TOPIC THE USER IS CHATTING "
                "IN unless you pass topic_id. To modify a different task (e.g. "
                "one you just created or found via search), ALWAYS pass its id "
                "as topic_id. Prefer a single /task with --priority/--status "
                "flags over create-then-update."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": 'Full command text, e.g. "/task FE: Fix login redirect --priority high" or "/tasks"',
                    },
                    "topic_id": {
                        "type": "string",
                        "description": "Target topic id for task-scoped commands (required when the target task is not the current chat topic)",
                    },
                },
                "required": ["command"],
            },
            handler=tool_run_slash_command,
        ),
        ToolSpec(
            name="search_topics",
            description=(
                "Keyword-search SprintFlow topics (tasks, docs and simple "
                "topics) by subject or description. Use it to ground answers "
                "about tasks/projects."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keywords to look for"},
                    "stream_id": {"type": "string", "description": "Optional stream id filter"},
                    "status": {
                        "type": "string",
                        "description": "Optional status filter: not_started, in_progress, completed, blocked, cancelled",
                    },
                    "limit": {"type": "integer", "description": "Max results (default 10)"},
                },
                "required": ["query"],
            },
            handler=tool_search_topics,
        ),
        ToolSpec(
            name="search_messages",
            description=(
                "Keyword-search chat history across topics/streams. Use it to "
                "find discussions, decisions, code snippets and context (RAG)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Keywords to look for"},
                    "topic_id": {"type": "string", "description": "Optional topic filter"},
                    "stream_id": {"type": "string", "description": "Optional stream filter"},
                    "limit": {"type": "integer", "description": "Max results (default 15)"},
                },
                "required": ["query"],
            },
            handler=tool_search_messages,
        ),
        ToolSpec(
            name="get_topic_context",
            description=(
                "Full context for one topic: metadata, description, tags and the "
                "last ~250 messages. Use topic_id, or call without arguments for "
                "the topic the user is chatting in."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "topic_id": {"type": "string", "description": "Topic id (defaults to current topic)"},
                },
                "required": [],
            },
            handler=tool_get_topic_context,
        ),
        ToolSpec(
            name="sprint_overview",
            description=(
                "Active sprint plus task-status rollup and recently active tasks "
                "for a stream. Great for 'where are we?' questions."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "stream_id": {"type": "string", "description": "Stream id (defaults to current stream)"},
                },
                "required": [],
            },
            handler=tool_sprint_overview,
        ),
        ToolSpec(
            name="query_database",
            description=(
                "Run a READ-ONLY SQL query (single SELECT or WITH … SELECT) "
                "against the SprintFlow PostgreSQL schema. Use for counts, "
                "aggregations, filters and bulk reporting that the other tools "
                "cannot express. A LIMIT clause is enforced. Never any writes — "
                "use run_slash_command for changes. Readable tables: stream, "
                "topic, message, stream_subscription, team, team_member, "
                "sprint, task_activity, tag, topic_tag, topic_relation, plus "
                "user_account restricted to identity columns (id, username, "
                "name, email, is_active, is_verified)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "A single SELECT/WITH statement"},
                },
                "required": ["sql"],
            },
            handler=tool_query_database,
        ),
        # ── user-scoped read-only listings (everyone) ────────────────────
        ToolSpec(
            name="list_streams",
            description=(
                "List the projects (streams) the requesting user can see, with "
                "per-status task counts. Use for 'what projects exist / which "
                "am I on' questions."
            ),
            input_schema={"type": "object", "properties": {}, "required": []},
            handler=tool_list_streams,
        ),
        ToolSpec(
            name="list_tasks",
            description=(
                "Structured task listing with filters (stream, status, priority, "
                "assignee, overdue). Scoped to the requester's visible projects. "
                "Use for 'show me all blocked tasks' style questions."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "stream_id": {"type": "string", "description": "Stream id or name filter"},
                    "status": {
                        "type": "string",
                        "description": "Status filter, e.g. not_started, in_progress, completed, blocked",
                    },
                    "priority": {"type": "string", "description": "Priority filter: low, normal, high, urgent"},
                    "assignee": {"type": "string", "description": "Assignee username/email/id, or 'me'"},
                    "overdue": {"type": "boolean", "description": "Only tasks past their due date"},
                    "limit": {"type": "integer", "description": "Max results (default 15, max 50)"},
                },
                "required": [],
            },
            handler=tool_list_tasks,
        ),
        ToolSpec(
            name="my_tasks",
            description=(
                "The requesting user's own work: tasks assigned to them "
                "(optionally also ones they reported), across their projects."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "include_reported": {"type": "boolean", "description": "Also include tasks they reported"},
                },
                "required": [],
            },
            handler=tool_my_tasks,
        ),
        ToolSpec(
            name="get_stream_detail",
            description=(
                "One project's full picture: description, visibility, teams, "
                "subscriber count, active sprint and task-status rollup."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "stream_id": {"type": "string", "description": "Stream id (defaults to current stream)"},
                },
                "required": [],
            },
            handler=tool_get_stream_detail,
        ),
        ToolSpec(
            name="list_sprints",
            description=("All sprints of a visible project (active first) with dates and hub doc ids."),
            input_schema={
                "type": "object",
                "properties": {
                    "stream_id": {"type": "string", "description": "Stream id (defaults to current stream)"},
                },
                "required": [],
            },
            handler=tool_list_sprints,
        ),
        ToolSpec(
            name="get_sprint_detail",
            description=(
                "One sprint's live stats: scope rollup, completion counts and "
                "velocity. Pass the sprint id from list_sprints."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "sprint_id": {"type": "string", "description": "Sprint id"},
                },
                "required": ["sprint_id"],
            },
            handler=tool_get_sprint_detail,
        ),
        ToolSpec(
            name="list_teams",
            description=(
                "The requesting user's teams and the teams assigned to their visible projects (names, ids, sizes)."
            ),
            input_schema={"type": "object", "properties": {}, "required": []},
            handler=tool_list_teams,
        ),
        # ── task linking (everyone, mirrors the TopicRelations UI) ──────
        ToolSpec(
            name="link_tasks",
            description=(
                "Link two tasks with a PM-style relation — the same links the "
                "UI's Relations panel shows. relation must be one of: "
                "'blocks' (source blocks target), 'blocked_by' (source is "
                "blocked by target), 'relates_to' (general association), "
                "'duplicates'. Both tasks must be visible to the requester; "
                "DM threads and the (lobby) chat cannot be linked. Returns "
                "the relation id."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "source": {
                        "type": "string",
                        "description": "Source task: topic id, short task id (S6-1) or exact subject",
                    },
                    "target": {
                        "type": "string",
                        "description": "Target task: topic id, short task id or exact subject",
                    },
                    "relation": {
                        "type": "string",
                        "description": "blocks | blocked_by | relates_to | duplicates (default blocks)",
                    },
                },
                "required": ["source", "target"],
            },
            handler=tool_link_tasks,
        ),
        ToolSpec(
            name="list_task_links",
            description=(
                "List a task's links in both directions: outgoing (this task "
                "→ others) and incoming (others → this task), with relation "
                "ids (needed for unlinking), subjects and statuses."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "topic_id": {
                        "type": "string",
                        "description": "Task id (defaults to the current topic)",
                    },
                },
                "required": [],
            },
            handler=tool_list_task_links,
        ),
        ToolSpec(
            name="unlink_tasks",
            description=(
                "Remove one link. Pass the task the link starts FROM and the "
                "relation id from list_task_links. Only the requester who can "
                "see the source task may unlink (superusers always can)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "topic_id": {
                        "type": "string",
                        "description": "The SOURCE task of the relation (topic id / short id / subject)",
                    },
                    "relation_id": {"type": "string", "description": "Relation id from list_task_links"},
                },
                "required": ["topic_id", "relation_id"],
            },
            handler=tool_unlink_tasks,
        ),
        # ── careful member automations (everyone, self-scoped) ──────────
        ToolSpec(
            name="update_my_task",
            description=(
                "Update ONLY the status and/or progress of a task the "
                "requester is ASSIGNED TO or REPORTED (self-scoped automation "
                "mirroring what members do from the board). Everything else "
                "(assignee, priority, subject, sprint, deletes) stays "
                "admin-only via update_task."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "topic_id": {
                        "type": "string",
                        "description": "Task id, short task id (S6-1) or exact subject",
                    },
                    "status": {
                        "type": "string",
                        "description": "not_started, in_progress, completed, blocked or cancelled",
                    },
                    "progress": {
                        "type": "string",
                        "description": "Progress bucket: empty, started, progressing, mostly_done, complete (a percentage like 50% is also accepted and bucketed)",
                    },
                },
                "required": ["topic_id"],
            },
            handler=tool_update_my_task,
        ),
        ToolSpec(
            name="list_users",
            description=(
                "User directory: id, name, username and email for people in "
                "the org. Use it to resolve who someone is before assigning "
                "or mentioning them (query filter supported)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Filter by name/username/email substring"},
                    "limit": {"type": "integer", "description": "Max results (default 20, max 50)"},
                },
                "required": [],
            },
            handler=tool_list_users,
        ),
        ToolSpec(
            name="manage_pins",
            description=(
                "The stream's pinned bar (max 3 pins): 'list' shows the pins "
                "in display order, 'pin' pins a task/doc (topic_id) or a "
                "message (message_id) to a stream, 'unpin' removes one by "
                "pin id. Scoped to streams the requester can see — same "
                "rules as the UI's pin button."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "list | pin | unpin"},
                    "stream_id": {
                        "type": "string",
                        "description": "Stream id or name (defaults to the current stream)",
                    },
                    "topic_id": {"type": "string", "description": "Task/doc topic id to pin (action=pin)"},
                    "message_id": {"type": "string", "description": "Message id to pin (action=pin)"},
                    "pin_id": {"type": "string", "description": "Pin id to remove (action=unpin)"},
                    "label": {"type": "string", "description": "Optional custom chip label (action=pin)"},
                },
                "required": ["action"],
            },
            handler=tool_manage_pins,
        ),
        # ── simple topics (2026-10 Stream Options — every tier) ──────────
        ToolSpec(
            name="create_simple_topic",
            description=(
                "Create a SIMPLE topic — a plain chat thread with NO task "
                "semantics: no status/priority/assignee/sprint, no task-id "
                "parsing, and it NEVER converts to a task. Use it in "
                "simple-mode streams (chat-only) instead of create_task or "
                "/task. The backend refuses streams that don't allow simple "
                "topics (mode='simple' implies allowed)."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "subject": {"type": "string", "description": "Chat topic title"},
                    "stream_id": {
                        "type": "string",
                        "description": "Stream id or name (defaults to the current stream)",
                    },
                    "description": {"type": "string", "description": "Optional first message (markdown)"},
                },
                "required": ["subject"],
            },
            handler=tool_create_simple_topic,
        ),
        # ── document reading via xberg (everyone, visibility-scoped) ────
        ToolSpec(
            name="list_attachments",
            description=(
                "List documents Sprinty can read, with their attachment ids. "
                "scope='topic' (default) covers every attachment on the "
                "conversation's messages — chat topics, lobbies, DMs and "
                "task/doc descriptions; scope='stream' covers the stream's "
                "description files and reading-room shelf; scope='message' "
                "lists one message's attachments. All visibility-scoped."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "scope": {"type": "string", "description": "topic (default) | stream | message"},
                    "topic_id": {"type": "string", "description": "Topic id (defaults to the current topic)"},
                    "stream_id": {"type": "string", "description": "Stream id (defaults to the current stream)"},
                    "message_id": {"type": "string", "description": "Message id (scope=message)"},
                },
                "required": [],
            },
            handler=tool_list_attachments,
        ),
        ToolSpec(
            name="read_attachment",
            description=(
                "Read a document's FULL CONTENT as markdown via xberg — PDFs, "
                "Office files, images & scans (auto-OCR), e-books, email, "
                "archives, code and more. Pass the attachment id from "
                "list_attachments (or from the attachment note on the user's "
                "message). Every document attached to a message (topic, "
                "lobby, DM — including ones sent straight to you), a task/"
                "doc description, or a stream can be read this way."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "attachment_id": {
                        "type": "string",
                        "description": "Attachment id (from list_attachments or the message note)",
                    },
                    "max_chars": {
                        "type": "integer",
                        "description": "Max characters of content to return (default 16000)",
                    },
                },
                "required": ["attachment_id"],
            },
            handler=tool_read_attachment,
        ),
        ToolSpec(
            name="read_document_url",
            description=(
                "Fetch a PUBLIC http(s) URL (web page, hosted PDF, docs site) "
                "and extract its content as markdown via xberg. Internal/"
                "private addresses are refused."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Public http(s) URL to read"},
                    "max_chars": {
                        "type": "integer",
                        "description": "Max characters of content to return (default 16000)",
                    },
                },
                "required": ["url"],
            },
            handler=tool_read_document_url,
        ),
        # ── file attaching + message moving (2026-11, everyone, scoped) ──
        ToolSpec(
            name="attach_files",
            description=(
                "Attach files to your reply, a task's file list, or an "
                "existing message. attachment_ids are the ids from "
                "list_attachments (or the '[Attachments on this message…]' "
                "prompt note). target 'reply' (default) attaches them to "
                "YOUR UPCOMING REPLY in this conversation; target 'topic' "
                "puts them on a task's own file list (pass topic_id: topic "
                "id / short task id / exact subject); target 'message' "
                "decorates an existing message (pass message_id: raw UUID — "
                "only the sender, an admin, or a bot's message). Files the "
                "requester cannot read are refused (fail closed) — never "
                "guess ids."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "attachment_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Attachment ids (from list_attachments or the message note)",
                    },
                    "target": {
                        "type": "string",
                        "description": "reply (default) | topic | message",
                    },
                    "topic_id": {
                        "type": "string",
                        "description": "Target task/topic (target='topic'): id, short id (S6-1) or exact subject",
                    },
                    "message_id": {
                        "type": "string",
                        "description": "Target message UUID (target='message')",
                    },
                },
                "required": ["attachment_ids"],
            },
            handler=tool_attach_files,
        ),
        ToolSpec(
            name="move_message",
            description=(
                "Move one chat message into another topic (task/doc/simple/"
                "lobby — across projects allowed). message_id is a raw "
                "message UUID (find one via search_messages); target is the "
                "destination topic id, short task id (S6-1) or exact "
                "subject. Admins may move anyone's messages, members only "
                "their own. Topic descriptions (first messages) and system "
                "anchors cannot be moved; topic pins do not follow and "
                "stream pins are dropped when the move crosses streams."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "message_id": {
                        "type": "string",
                        "description": "Raw message UUID (from search_messages)",
                    },
                    "target": {
                        "type": "string",
                        "description": "Destination topic: id, short task id (S6-1) or exact subject",
                    },
                },
                "required": ["message_id", "target"],
            },
            handler=tool_move_message,
        ),
        # ── doodling (2026-11, everyone): draw an SVG, attach to reply ──
        ToolSpec(
            name="draw_doodle",
            description=(
                "Draw a picture and attach it to your reply as an SVG image — "
                "sketches, flowcharts, diagrams, mind-maps, mockups, quick "
                "visual answers. The canvas is width×height units (default "
                "1000×750); every point is [x, y] on that grid, (0,0) at the "
                "TOP-LEFT. 'strokes' is an ORDERED paint list — later strokes "
                "paint on top (draw highlighters last). Use it whenever a "
                "picture explains better than prose.\n"
                "TOOLS (stroke.tool) — how to drive each:\n"
                "- pen: freehand polyline. 2+ points trace the path; a SINGLE "
                "point paints a dot. Crisp hand-drawn feel.\n"
                "- smooth: freehand like pen but rendered as soft curves — "
                "prefer for organic shapes (faces, clouds, loops).\n"
                "- highlighter: wide translucent band (≈35% alpha, width ≈4×) "
                "— sweep a straight-ish band ACROSS the thing to emphasize, "
                "or under it to underline.\n"
                "- rect / rrect / ellipse: two-point shapes — points[0] and "
                "the LAST point are opposite corners (middle points ignored). "
                "'fill': 'none' (default), 'translucent' or 'solid'.\n"
                "- rect-text: rect whose 'text' is centered in the box — the "
                "workhorse of flowcharts (width 8-10 for readable labels).\n"
                "- arrow: points[0] is the tail, the LAST point the tip "
                "(arrowhead drawn there). arrow-text also centers 'text' at "
                "the midpoint — label an edge with it.\n"
                "- text: free-floating label centered on points[0]. Font "
                "size ≈4×width (min 14) for every label.\n"
                "- connector: straight line shape-to-shape (no head); "
                "connector-elbow: right-angled route — use for flow diagrams; "
                "end the points at the shapes' edges.\n"
                "(eraser / image insert / select don't exist here — attach "
                "real files with attach_files instead.)\n"
                "COLORS: red #ef4444, amber #f59e0b, green #22c55e, sky "
                "#38bdf8, violet #a78bfa, pink #ec4899 — pass the name or any "
                "#rrggbb (default red). width 1-24 (default 3).\n"
                "EXAMPLES —\n"
                '1) Smiley: {"title":"mood","strokes":['
                '{"tool":"smooth","points":[[500,150],[300,170],[220,375],[300,580],[500,600],[700,580],[780,375],[700,170],[500,150]]},'
                '{"tool":"pen","points":[[390,330],[410,365],[430,330]]},'
                '{"tool":"pen","points":[[570,330],[590,365],[610,330]]},'
                '{"tool":"smooth","points":[[400,460],[500,520],[600,460]]}]}\n'
                '2) Two-step flow: {"title":"deploy-flow","strokes":['
                '{"tool":"rect-text","points":[[80,300],[380,450]],"color":"sky","width":9,"fill":"translucent","text":"Build"},'
                '{"tool":"rect-text","points":[[620,300],[920,450]],"color":"green","width":9,"fill":"translucent","text":"Deploy"},'
                '{"tool":"arrow","points":[[390,375],[610,375]],"width":4}]}\n'
                '3) Emphasize a label: {"strokes":['
                '{"tool":"rect-text","points":[[250,300],[750,450]],"width":6,"text":"API rate limit"},'
                '{"tool":"highlighter","points":[[260,365],[740,365]],"color":"amber"},'
                '{"tool":"text","points":[[500,540]],"color":"violet","width":9,"text":"bumping to 10k rpm"}]}'
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "strokes": {
                        "type": "array",
                        "description": "Ordered paint list (later strokes paint on top)",
                        "items": {
                            "type": "object",
                            "properties": {
                                "tool": {
                                    "type": "string",
                                    "description": "pen | smooth | highlighter | rect | rrect | ellipse | arrow | arrow-text | rect-text | text | connector | connector-elbow",
                                },
                                "points": {
                                    "type": "array",
                                    "items": {
                                        "type": "array",
                                        "items": {"type": "number"},
                                    },
                                    "description": "[x, y] pairs on the canvas grid; two-point shapes use points[0] + the LAST point",
                                },
                                "color": {
                                    "type": "string",
                                    "description": "red | amber | green | sky | violet | pink (default) or any #rrggbb",
                                },
                                "width": {
                                    "type": "number",
                                    "description": "1-24 px (default 3; label size ≈ 4×width)",
                                },
                                "fill": {
                                    "type": "string",
                                    "description": "none (default) | translucent | solid — closed shapes only",
                                },
                                "text": {
                                    "type": "string",
                                    "description": "Label for text / rect-text / arrow-text",
                                },
                            },
                            "required": ["tool", "points"],
                        },
                    },
                    "title": {"type": "string", "description": "Filename stem (default 'doodle')"},
                    "width": {"type": "integer", "description": "Canvas width (default 1000, max 2000)"},
                    "height": {"type": "integer", "description": "Canvas height (default 750, max 2000)"},
                    "paper": {
                        "type": "string",
                        "description": "white (default) | cream | slate | black | transparent | #rrggbb",
                    },
                },
                "required": ["strokes"],
            },
            handler=tool_draw_doodle,
        ),
    ]
    tools.extend(_danger_tool_specs(danger))
    tools.extend(_tier_split_crud_tools(is_admin))
    if not is_admin:
        tools = [t for t in tools if t.name != "query_database"]
    return tools


#: Tools from the old admin CRUD set that are SAFE for every tier
#: (2026-11): they mirror what a member can already do through the REST
#: API/UI (create/update tasks, streams, sprints, tag attach/detach) and
#: every handler enforces requester visibility. Everything else in the
#: set — irreversible deletes, org/user/team administration — stays
#: superuser-only, exactly like the REST guards.
MEMBER_SAFE_TOOLS = frozenset(
    {
        "create_task",
        "update_task",
        "create_stream",
        "update_stream",
        "create_sprint",
        "update_sprint",
        "assign_sprint",
        "manage_tags",
    }
)


def _tier_split_crud_tools(is_admin: bool) -> list[ToolSpec]:
    """The old admin CRUD set, partitioned by tier.

    Member-safe specs ride with EVERYONE (authority enforced inside the
    handlers via ``_ensure_visible_*``); the rest — ``delete_task`` /
    ``delete_stream`` / ``manage_team`` / ``manage_user`` /
    ``manage_settings`` / ``send_announcement`` — append only for admins.
    """
    specs = _admin_crud_tools()
    if is_admin:
        return specs
    return [t for t in specs if t.name in MEMBER_SAFE_TOOLS]


def _admin_crud_tools() -> list[ToolSpec]:
    """CRUD tools — partitioned by tier via ``MEMBER_SAFE_TOOLS``.

    The member-safe subset (create/update task, stream, sprint, tag
    attach/detach) is described with its authority contract; the rest
    (``delete_task``/``delete_stream``/``manage_team``/``manage_user``/
    ``manage_settings``/``send_announcement``) is described as admin-only.
    Destructive tools (delete_task/delete_stream) take ``confirm``: the
    model must ask the requester first and only pass ``confirm=true``
    after an explicit yes visible in the conversation.
    """
    return [
        ToolSpec(
            name="create_task",
            description=(
                "Create a task or doc with full metadata (subject, description, "
                "priority, status, assignee, due date, tags, sprint). Returns "
                "the new task's id. REFUSED in simple-mode streams (they are "
                "chat-only) — use create_simple_topic there instead. Runs with "
                "the requester's authority: the target stream must be one they "
                "can see."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "subject": {"type": "string", "description": "Task title"},
                    "stream_id": {
                        "type": "string",
                        "description": "Stream id or name (defaults to the current stream)",
                    },
                    "description": {"type": "string", "description": "Task body / first message"},
                    "priority": {"type": "string", "description": "low, normal, high or urgent"},
                    "status": {
                        "type": "string",
                        "description": "not_started, in_progress, completed, blocked, cancelled",
                    },
                    "progress": {
                        "type": "string",
                        "description": "Progress bucket: empty, started, progressing, mostly_done, complete (a percentage like 50% is also accepted and bucketed)",
                    },
                    "assignee": {"type": "string", "description": "Assignee username/email/user id"},
                    "due_date": {"type": "string", "description": "YYYY-MM-DD or RFC3339 datetime"},
                    "tags": {"type": "array", "items": {"type": "string"}, "description": "Tag names to attach"},
                    "sprint_id": {"type": "string", "description": "Sprint id to assign the task to"},
                    "topic_type": {"type": "string", "description": "'task' (default) or 'doc'"},
                },
                "required": ["subject"],
            },
            handler=tool_create_task,
        ),
        ToolSpec(
            name="update_task",
            description=(
                "Update ANY field(s) of one task in one call: subject, status, "
                "priority, progress, assignee, due_date, description, tags, "
                "sprint, or move it to another stream. Unset fields stay "
                "unchanged; pass 'none' as assignee/due_date to clear them. "
                "Runs with the requester's authority: the task (and a move target "
                "stream) must be one they can see."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "topic_id": {"type": "string", "description": "Topic id, task id (S6-1) or exact subject"},
                    "subject": {"type": "string"},
                    "status": {"type": "string"},
                    "priority": {"type": "string"},
                    "progress": {
                        "type": "string",
                        "description": "Progress bucket: empty, started, progressing, mostly_done, complete (a percentage like 50% is also accepted and bucketed)",
                    },
                    "assignee": {"type": "string", "description": "username/email/id, or 'none' to unassign"},
                    "due_date": {"type": "string", "description": "YYYY-MM-DD/RFC3339, or 'none' to clear"},
                    "description": {"type": "string", "description": "Replaces the task description (first message)"},
                    "tags": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "REPLACE all tags with this list",
                    },
                    "add_tags": {"type": "array", "items": {"type": "string"}},
                    "remove_tags": {"type": "array", "items": {"type": "string"}},
                    "sprint_id": {"type": "string", "description": "Sprint id to move the task into"},
                    "remove_sprint": {"type": "boolean", "description": "Take the task out of its sprint"},
                    "stream_id": {"type": "string", "description": "Move the task to another stream"},
                },
                "required": ["topic_id"],
            },
            handler=tool_update_task,
        ),
        ToolSpec(
            name="delete_task",
            description=(
                "PERMANENTLY delete a task/topic (thread + history gone). Ask "
                "the requester for explicit confirmation first; pass "
                "confirm=true only after they clearly confirmed in this "
                "conversation. Admin only."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "topic_id": {"type": "string", "description": "Topic id, task id or exact subject"},
                    "confirm": {"type": "boolean", "description": "true only after the requester explicitly confirmed"},
                },
                "required": ["topic_id"],
            },
            handler=tool_delete_task,
        ),
        ToolSpec(
            name="create_stream",
            description=(
                "Create a project stream (lobby topic + owner subscription "
                "auto-created). Optionally assign teams. Stream Options: "
                "mode='simple' makes it a chat-only stream (no tasks/"
                "sprints — simple topics only), lobby_enabled=false "
                "soft-hides the lobby (row kept), lobby_read_only makes "
                "the lobby an announcement channel (activity flows, human "
                "chat off — owner/team-admins/bots still post), "
                "allow_simple_topics gates simple chat topics on project "
                "streams. Every tier: the requester becomes the owner; team_ids "
                "assignment stays admin-only."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "is_private": {"type": "boolean"},
                    "team_ids": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Team ids to restrict the stream to (omit for public)",
                    },
                    "mode": {
                        "type": "string",
                        "description": "'project' (default — tasks + sprints) or 'simple' (chat-only stream)",
                    },
                    "lobby_enabled": {
                        "type": "boolean",
                        "description": "Soft-hide switch (default true) — false hides the lobby from lists, the row is kept",
                    },
                    "lobby_read_only": {
                        "type": "boolean",
                        "description": "Read-only lobby (default false) — activity feed keeps flowing, human chat disabled (owner/team-admins/bots still post)",
                    },
                    "allow_simple_topics": {
                        "type": "boolean",
                        "description": "Allow simple chat topics on this project stream (implicit true when mode='simple')",
                    },
                },
                "required": ["name"],
            },
            handler=tool_create_stream,
        ),
        ToolSpec(
            name="update_stream",
            description=(
                "Update a stream's name/description/privacy, stream options "
                "(mode 'project'|'simple', lobby_enabled soft-hide, "
                "lobby_read_only broadcast mode, allow_simple_topics) "
                "and/or assign or unassign teams. Omitted options stay "
                "untouched. Every tier (access-scoped like the REST guard); team "
                "add/remove stays admin-only."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "stream_id": {"type": "string", "description": "Stream id or name"},
                    "name": {"type": "string"},
                    "description": {"type": "string"},
                    "is_private": {"type": "boolean"},
                    "add_team_ids": {"type": "array", "items": {"type": "string"}},
                    "remove_team_ids": {"type": "array", "items": {"type": "string"}},
                    "mode": {
                        "type": "string",
                        "description": "'project' or 'simple' (chat-only — simple topics only)",
                    },
                    "lobby_enabled": {
                        "type": "boolean",
                        "description": "Soft-hide switch — false hides the lobby from lists, the row is kept",
                    },
                    "lobby_read_only": {
                        "type": "boolean",
                        "description": "Read-only lobby — activity keeps flowing, human chat disabled (owner/team-admins/bots still post)",
                    },
                    "allow_simple_topics": {
                        "type": "boolean",
                        "description": "Allow simple chat topics (implicit true while mode='simple')",
                    },
                },
                "required": ["stream_id"],
            },
            handler=tool_update_stream,
        ),
        ToolSpec(
            name="delete_stream",
            description=(
                "PERMANENTLY delete a stream and ALL its content. Ask the "
                "requester for explicit confirmation first; pass confirm=true "
                "only after they clearly confirmed in this conversation. Admin only."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "stream_id": {"type": "string", "description": "Stream id or name"},
                    "confirm": {"type": "boolean", "description": "true only after the requester explicitly confirmed"},
                },
                "required": ["stream_id"],
            },
            handler=tool_delete_stream,
        ),
        ToolSpec(
            name="create_sprint",
            description=(
                "Start a sprint on a stream: hub doc auto-created (not pinned), "
                "participants notified. Dates default to today → +14 days. "
                "Every tier — the target stream must be one the requester can see. "
                "Refused when the stream has sprints disabled."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "name": {"type": "string"},
                    "stream_id": {"type": "string", "description": "Stream id or name (defaults to current)"},
                    "starts_at": {"type": "string", "description": "YYYY-MM-DD (default today)"},
                    "ends_at": {"type": "string", "description": "YYYY-MM-DD (default +14 days)"},
                },
                "required": ["name"],
            },
            handler=tool_create_sprint,
        ),
        ToolSpec(
            name="update_sprint",
            description=(
                "Extend a sprint's end date and/or close it (incomplete tasks carry over, review posted). Every tier — the sprint's stream must be visible to the requester."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "sprint_id": {"type": "string"},
                    "ends_at": {"type": "string", "description": "New end date (YYYY-MM-DD)"},
                    "close": {"type": "boolean", "description": "Close the sprint with carryover"},
                    "next_sprint_id": {"type": "string", "description": "Carry incomplete tasks into this sprint"},
                },
                "required": ["sprint_id"],
            },
            handler=tool_update_sprint,
        ),
        ToolSpec(
            name="assign_sprint",
            description=(
                "Move task(s) in or out of a sprint. Pass a single topic id OR "
                "a comma-separated list for bulk moves. Every tier — each task must "
                "be visible to the requester."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "topic_id": {"type": "string", "description": "Topic id(s), comma-separated for bulk"},
                    "sprint_id": {"type": "string", "description": "Target sprint id"},
                    "remove": {"type": "boolean", "description": "true to take the tasks out of their sprint"},
                },
                "required": ["topic_id"],
            },
            handler=tool_assign_sprint,
        ),
        ToolSpec(
            name="manage_tags",
            description=(
                "Tag administration: attach/detach tags on a task (every tier, "
                "visibility-scoped); create/rename/delete of the GLOBAL tag "
                "vocabulary stays admin-only."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "create | attach | detach | rename | delete"},
                    "topic_id": {"type": "string", "description": "Topic for attach/detach"},
                    "names": {"type": "array", "items": {"type": "string"}, "description": "Tag names"},
                    "rename_to": {"type": "string", "description": "New name (rename)"},
                },
                "required": ["action"],
            },
            handler=tool_manage_tags,
        ),
        ToolSpec(
            name="manage_team",
            description=(
                "Team administration: create teams, add/remove members, "
                "assign/unassign teams to streams, rename. Admin only."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "description": "create | add_members | remove_members | assign_stream | unassign_stream | rename",
                    },
                    "name": {"type": "string", "description": "Team name (create/rename)"},
                    "team_id": {"type": "string", "description": "Team id (all actions except create)"},
                    "description": {"type": "string"},
                    "members": {"type": "array", "items": {"type": "string"}, "description": "Usernames/emails/ids"},
                    "stream_id": {"type": "string", "description": "Stream for assign/unassign_stream"},
                },
                "required": ["action"],
            },
            handler=tool_manage_team,
        ),
        ToolSpec(
            name="manage_user",
            description=(
                "User administration: update a user's name/username, "
                "activate/deactivate their account, grant/revoke superuser, "
                "mark verified. Admin only."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "update"},
                    "user": {"type": "string", "description": "Username/email/user id"},
                    "name": {"type": "string"},
                    "username": {"type": "string"},
                    "is_active": {"type": "boolean"},
                    "is_superuser": {"type": "boolean"},
                    "is_verified": {"type": "boolean"},
                },
                "required": ["action", "user"],
            },
            handler=tool_manage_user,
        ),
        ToolSpec(
            name="manage_settings",
            description=(
                "Org-wide administration switches (the Admin → Settings "
                "surface): 'get' shows the effective DM policy and enterprise "
                "feature flags; 'update' flips them — allow_dms (true/false, "
                "org-wide direct messaging) and features (a map over "
                'timesheet / points / payroll, e.g. {"payroll": false}). '
                "Every change is audited. Admin only."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "get | update"},
                    "allow_dms": {"type": "boolean", "description": "Org-wide direct-messages switch (update)"},
                    "features": {
                        "type": "object",
                        "description": 'Feature flag map to merge, e.g. {"payroll": false} (update)',
                        "additionalProperties": {"type": "boolean"},
                    },
                },
                "required": ["action"],
            },
            handler=tool_manage_settings,
        ),
        ToolSpec(
            name="send_announcement",
            description=(
                "Broadcast an announcement: a bell notification to every "
                "recipient plus a chat line in the stream's lobby (when a "
                "stream is targeted). Recipients = a stream's subscribers "
                "(stream_id), specific users (usernames/emails/ids) and/or "
                "whole teams. Admin only — never for quiet pings."
            ),
            input_schema={
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Short notification title"},
                    "message": {"type": "string", "description": "Announcement body (markdown)"},
                    "stream_id": {
                        "type": "string",
                        "description": "Announce to this stream's subscribers (id or name)",
                    },
                    "users": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Additional recipients by username/email/id",
                    },
                    "teams": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Additional recipients: whole teams by id/name",
                    },
                },
                "required": ["title", "message"],
            },
            handler=tool_send_announcement,
        ),
    ]
