"""Sprinty agent tools — the actions Sprinty can take.

Every tool is an async handler bound to an :class:`AgentContext` (its own DB
session) and described by a JSON-Schema so both OpenAI and Anthropic
tool-calling protocols can use it unchanged.

Tool set:

Shared (visibility-scoped for normal users):

- ``run_slash_command``    — execute ANY SprintFlow slash command (task
  create/update, status, assign, due, sprint, projects, …) on behalf
  of the requesting user. This is the full chat API surface.
- ``search_topics``        — keyword retrieval over tasks/docs (RAG).
- ``search_messages``      — keyword retrieval over chat history (RAG).
- ``get_topic_context``    — a topic plus its recent conversation.
- ``sprint_overview``      — active sprint + status rollup for a stream.
- ``list_streams`` / ``list_tasks`` / ``my_tasks`` / ``get_stream_detail`` /
  ``list_sprints`` / ``get_sprint_detail`` / ``list_teams`` / ``list_users``
  — structured, user-scoped READ-ONLY listings (2026-09 capability
  expansion; ``list_users`` added 2026-10).
- Task linking (2026-10, mirrors the TopicRelations UI — every member who
  can see both tasks can link them): ``link_tasks`` (blocks / blocked_by /
  relates_to / duplicates), ``list_task_links``, ``unlink_tasks``.
- Careful member automations (2026-10): ``update_my_task`` — status and
  progress ONLY, on tasks the requester is assigned to or reported;
  ``manage_pins`` — the stream pinned bar (pin/unpin/list, visibility-
  scoped, same rules as the HTTP pin endpoints).

Superuser-only:

- ``query_database``       — guarded, strictly read-only SQL (SELECT/WITH)
  against the SprintFlow schema for aggregations and bulk reporting.
- CRUD (2026-09): ``create_task``, ``update_task``, ``delete_task``,
  ``create_stream``, ``update_stream``, ``delete_stream``,
  ``create_sprint``, ``update_sprint``, ``assign_sprint``,
  ``manage_tags``, ``manage_team``, ``manage_user`` — full create/
  update/delete capabilities with the same realtime broadcasts and
  activity trails the HTTP endpoints produce. Destructive tools take a
  ``confirm`` flag the model may only set after the requester explicitly
  confirmed in the conversation.
- Org administration (2026-10): ``manage_settings`` — the org-wide
  switches from the Admin UI (DM policy + feature flags), audited like
  ``PATCH /api/admin/settings``; ``send_announcement`` —
  bell notifications + lobby chat line to a stream's subscribers,
  specific users or whole teams.
"""

from __future__ import annotations

# isort: off
# Submodule imports follow the ORIGINAL definition order of tools.py so any
# future module-level registration side effects keep their historical order.
# (Today registration happens at call time inside build_tools().)

from app.domain.bots.agent.tools._context import (
    READONLY_COMMANDS,
    AgentContext,
    ToolSpec,
)
from app.domain.bots.agent.tools._query_tools import (
    tool_get_topic_context,
    tool_run_slash_command,
    tool_search_messages,
    tool_search_topics,
    tool_sprint_overview,
)
from app.domain.bots.agent.tools._doc_tools import (
    tool_list_attachments,
    tool_read_attachment,
    tool_read_document_url,
)
from app.domain.bots.agent.tools._doodle_tools import tool_draw_doodle
from app.domain.bots.agent.tools._sql_tools import tool_query_database
from app.domain.bots.agent.tools._registry import build_tools
from app.domain.bots.agent.tools._simple_topic_tools import tool_create_simple_topic
from app.domain.bots.agent.tools._task_tools import (
    tool_create_task,
    tool_delete_task,
    tool_update_task,
)
from app.domain.bots.agent.tools._stream_tools import (
    tool_create_stream,
    tool_delete_stream,
    tool_update_stream,
)
from app.domain.bots.agent.tools._sprint_tools import (
    tool_assign_sprint,
    tool_create_sprint,
    tool_update_sprint,
)
from app.domain.bots.agent.tools._admin_tools import (
    tool_manage_tags,
    tool_manage_team,
    tool_manage_user,
)
from app.domain.bots.agent.tools._list_tools import (
    tool_get_sprint_detail,
    tool_get_stream_detail,
    tool_list_sprints,
    tool_list_streams,
    tool_list_tasks,
    tool_list_teams,
    tool_my_tasks,
)
from app.domain.bots.agent.tools._link_tools import (
    tool_link_tasks,
    tool_list_task_links,
    tool_unlink_tasks,
)
from app.domain.bots.agent.tools._member_tools import (
    tool_list_users,
    tool_manage_pins,
    tool_update_my_task,
)
from app.domain.bots.agent.tools._org_tools import (
    tool_manage_settings,
    tool_send_announcement,
)

# isort: on

__all__ = [
    "READONLY_COMMANDS",
    "AgentContext",
    "ToolSpec",
    "build_tools",
    "tool_assign_sprint",
    "tool_create_simple_topic",
    "tool_create_sprint",
    "tool_create_stream",
    "tool_create_task",
    "tool_delete_stream",
    "tool_delete_task",
    "tool_draw_doodle",
    "tool_get_sprint_detail",
    "tool_get_stream_detail",
    "tool_get_topic_context",
    "tool_link_tasks",
    "tool_list_attachments",
    "tool_list_sprints",
    "tool_list_streams",
    "tool_list_task_links",
    "tool_list_tasks",
    "tool_list_teams",
    "tool_list_users",
    "tool_manage_pins",
    "tool_manage_settings",
    "tool_manage_tags",
    "tool_manage_team",
    "tool_manage_user",
    "tool_my_tasks",
    "tool_query_database",
    "tool_read_attachment",
    "tool_read_document_url",
    "tool_run_slash_command",
    "tool_search_messages",
    "tool_search_topics",
    "tool_send_announcement",
    "tool_sprint_overview",
    "tool_unlink_tasks",
    "tool_update_my_task",
    "tool_update_sprint",
    "tool_update_stream",
    "tool_update_task",
]
