"""Stream schemas for SprintFlow using msgspec."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

import msgspec

from app.lib.schema import CamelizedBaseStruct


class StreamStatusDef(msgspec.Struct, kw_only=True):
    """One entry of a stream's custom status workflow."""

    value: str
    label: str
    color: str | None = None
    emoji: str | None = None
    # Global semantic the value maps onto ("done", "started", "checked-in",
    # "blocked", "cancelled", "not_started") — drives /done-style shortcuts.
    semantic: str | None = None


class StreamCreate(msgspec.Struct):
    """Schema for creating a stream."""

    name: str
    description: str | None = None
    # Emoji identity (sidebar/lobby). Empty string normalizes to NULL.
    icon: str | None = None
    is_private: bool = False
    team_ids: list[UUID] | None = None  # Optional team assignments
    # Custom status workflow — omit/None to use the global vocabulary.
    statuses: list[StreamStatusDef] | None = None
    # Stream mode: 'project' (default) or 'simple' (chat-only stream).
    mode: str = "project"
    # Soft-hide switch: the lobby topic row is always kept; False only
    # removes the lobby from list surfaces (reversible).
    lobby_enabled: bool = True
    # Read-only lobby (2026-10-26): activity feed keeps flowing, human
    # chat disabled — bots/owner/superuser/team-admins still post.
    lobby_read_only: bool = False
    # Gates creating topic_type='simple' chat topics. Implicitly True when
    # mode == 'simple' (the service forces it so the flag stays honest).
    allow_simple_topics: bool = False
    # Sprint kill switch (2026-11-16): True = no sprints on this stream
    # (no planning, no auto-rollover, UI hidden). Default off.
    sprints_disabled: bool = False
    # Who may START a call (2026-12 Education Edition Phase 2): 'any' =
    # today's behavior; 'hosts' = owner + superusers only. None ⇒ the
    # service default applies ('any'; 'hosts' for classroom-enabled orgs).
    call_start_policy: str | None = None
    # Detached uploads claimed onto the stream — the description composer
    # uploads images/files before the stream exists and the description
    # markdown references their raw URLs.
    attachment_ids: list[str] | None = None


class StreamUpdate(msgspec.Struct):
    """Schema for updating a stream."""

    name: str | None = None
    description: str | None = None
    # Empty string clears the icon (back to the hue-tinted glyph fallback);
    # omitting the key leaves it untouched.
    icon: str | None = None
    is_private: bool | None = None
    is_active: bool | None = None
    # Stream mode ('project' | 'simple'), lobby soft-hide, the read-only
    # lobby switch and the simple-topic opt-in — omit (None) = untouched.
    mode: str | None = None
    lobby_enabled: bool | None = None
    lobby_read_only: bool | None = None
    allow_simple_topics: bool | None = None
    # Omitting (None) leaves the current value untouched.
    sprints_disabled: bool | None = None
    # Who may START a call ('any' | 'hosts') — omitting (None) leaves the
    # current value untouched.
    call_start_policy: str | None = None
    # An empty list clears the custom workflow (back to the global
    # vocabulary); omitting the key leaves it untouched.
    statuses: list[StreamStatusDef] | None = None


class StreamTeam(msgspec.Struct):
    id: UUID
    name: str
    slug: str


class StreamResponse(msgspec.Struct, kw_only=True):
    """Schema for stream response."""

    id: UUID
    name: str
    slug: str
    description: str | None = None
    # Emoji identity (null ⇒ hue-tinted hash/lock glyph fallback in the UI).
    icon: str | None = None
    is_private: bool
    is_active: bool
    created_at: datetime
    updated_at: datetime
    topic_count: int = 0  # Added for sidebar optimization
    last_activity_at: str | None = None  # newest message in the stream (activity sort)
    reactions: list[dict] = []  # flat per-user reactions for message rows
    active_sprint_count: int = 0  # sprints with status='active'
    # Stream-overhaul sidebar data:
    unread_count: int = 0  # the CALLER's unread messages across the stream
    incomplete_task_count: int = 0  # tasks not yet done/cancelled (custom semantics respected)
    is_pinned: bool = False  # the caller pinned this stream to the sidebar
    is_muted: bool = False  # the caller muted (hid) this stream from their sidebar
    owner_id: UUID | None = None  # powers the OWNER role badge in the UI (serialized as str)
    teams: list[StreamTeam] | None = None  # Team information for display
    statuses: list[StreamStatusDef] | None = None  # Custom status workflow
    logo_url: str | None = None  # uploaded stream logo (owner-managed, /api/media/{key})
    # Stream Options (2026-10) — defaults mirror the model columns so manual
    # constructor sites keep working.
    mode: str = "project"  # 'project' | 'simple' (chat-only stream)
    lobby_enabled: bool = True  # soft-hide: row kept, only surfaces drop it
    lobby_read_only: bool = False  # activity flows, human chat disabled
    allow_simple_topics: bool = False  # gates topic_type='simple' creation
    sprints_disabled: bool = False  # per-stream sprint kill switch
    # Who may START a call (2026-12 Education Edition Phase 2): 'any' =
    # today's behavior; 'hosts' = owner + superusers start, everyone else
    # waits. DMs are exempt at the call-service layer.
    call_start_policy: str = "any"
    # Moderation (2026-12): the caller may moderate this stream (owner,
    # superuser, or a team ADMIN/OWNER of an assigned team — D1). Drives the
    # "Moderate" menus on messages/members; the server is the authority.
    can_moderate: bool = False


class StreamSubscriptionCreate(msgspec.Struct, kw_only=True):
    """Schema for creating a stream subscription."""

    stream_id: UUID
    is_muted: bool = False
    is_topically_unsubscribed: bool = False


class StreamSubscriptionResponse(msgspec.Struct, kw_only=True):
    """Schema for stream subscription response."""

    id: UUID
    user_id: UUID
    stream_id: UUID
    is_muted: bool
    is_topically_unsubscribed: bool
    created_at: datetime
    updated_at: datetime


class StreamActivityActor(msgspec.Struct, kw_only=True):
    """Who performed a lobby activity."""

    id: str
    name: str | None = None
    username: str | None = None
    avatar_url: str | None = None
    is_bot: bool = False


class StreamActivityItem(msgspec.Struct, kw_only=True):
    """One merged lobby feed item (F7 Stream Lobby).

    type:
      - message.created        → a chat message in a child topic
                                 (is_first_message=True marks the task-creation
                                 moment — the description IS the first message)
      - topic.status_changed   → TaskActivity with field_changed='status'
      - topic.sprint_changed   → TaskActivity with field_changed like 'sprint%'
      - topic.updated          → any other TaskActivity field change
    """

    id: str
    type: str
    topic_id: str
    topic_subject: str
    topic_status: str | None = None
    topic_type: str = "task"  # 'task' | 'doc' | 'lobby' (F7 v3: stream-global chat)
    actor: StreamActivityActor | None = None
    content: str | None = None
    is_first_message: bool = False
    # Structured message meta (message rows only) — call_started rows carry
    # {"kind": "call_started", "room", ...} so the lobby can collapse
    # consecutive announcements into one row.
    meta: dict | None = None
    # Flat per-user reactions for message rows (lobby ReactionBar parity).
    reactions: list[dict] = []
    # F4: attachments claimed by the message (message rows only) so the
    # lobby's ChatBox-parity rows render rich previews.
    attachments: list[dict] = []
    field_changed: str | None = None
    old_value: str | None = None
    new_value: str | None = None
    created_at: datetime


class LobbyReadResponse(msgspec.Struct, kw_only=True):
    """Per-user lobby high-water mark (F7 v2) — None until first visit."""

    last_seen_at: datetime | None = None


# ── Reading room: the stream's library (files + links) ─────────────────


class LibraryLinkCreate(msgspec.Struct):
    """Attach an external link (repo, design, spec, …) to a stream."""

    url: str
    title: str | None = None
    description: str | None = None


class LibraryItemUpdate(msgspec.Struct):
    """Rename/annotate a library item or move its review status."""

    title: str | None = None
    description: str | None = None
    # pending | approved | changes_requested
    review_status: str | None = None


class LibraryItemResponse(msgspec.Struct, kw_only=True):
    """One shelved file or link with reviewer metadata."""

    id: str
    stream_id: str
    kind: str  # file | link
    title: str
    description: str | None = None
    url: str | None = None
    attachment: dict | None = None  # AttachmentService.to_public for kind=file
    review_status: str = "pending"
    reviewed_by: str | None = None
    reviewed_by_name: str | None = None
    reviewed_at: str | None = None
    uploader_id: str = ""
    uploader_name: str | None = None
    position: int = 0
    created_at: str | None = None
