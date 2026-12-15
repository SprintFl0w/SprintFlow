"""Topic schemas for SprintFlow using msgspec."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

import msgspec
from msgspec import UNSET, UnsetType


class StreamSummary(msgspec.Struct, kw_only=True):
    """Stream summary for inclusion in topic responses."""

    id: UUID
    name: str
    icon: str
    description: str | None = None


class TopicCreate(msgspec.Struct):
    """Schema for creating a topic."""

    stream_id: UUID
    subject: str
    content: str | None = None
    # Metadata fields for full task creation. ``None`` means "not provided"
    # — the service then falls back to whatever the subject text itself
    # encodes (emoji/prefix parsing), so quick-capture and rich creation
    # flows can both set fields explicitly.
    priority: str | None = None
    status: str | None = None
    progress: str | None = None
    assignee_id: UUID | None = None
    # Wire type is str (JSON has no datetime type): accepts a full
    # RFC3339 datetime OR a bare date ('2026-10-15' — what every
    # <input type=date> produces). The controller normalizes a bare date
    # to 12:00 UTC so the picked day survives every timezone.
    # ⚠ msgspec forbids `datetime | str` unions (two str-likes), hence
    # not `datetime | str | None`.
    due_date: str | None = None
    parent_topic_id: UUID | None = None
    tags: list[str] | None = None
    # 'task' (default) | 'doc' | 'transcript' | 'lobby' | 'dm' | 'poll' |
    # 'note' | 'simple'. 'lobby' is rejected by the controller (created
    # automatically with the stream); 'dm' is born only via POST
    # /api/dms/{user_id}; 'simple' requires the stream to opt in
    # (mode='simple' or allow_simple_topics) and never carries task
    # metadata (no parsing, no assignee).
    topic_type: str | None = None
    # Detached uploads claimed onto the description's first message — the
    # description composer uploads images/files before the topic exists and
    # the markdown body references their raw URLs.
    attachment_ids: list[str] | None = None


class TopicUpdate(msgspec.Struct):
    """Schema for updating a topic.

    assignee_id uses UNSET as default so an explicit ``null`` in the
    payload means "unassign" while an omitted key means "leave as is".
    """

    subject: str | None = None
    status: str | None = None
    priority: str | None = None
    progress: str | None = None
    assignee_id: UUID | None | UnsetType = UNSET
    # F6 sprint membership: UNSET = leave as is, explicit null = remove from
    # the sprint, UUID = move into that sprint (validated against the
    # topic's stream in the controller).
    sprint_id: UUID | None | UnsetType = UNSET
    # See TopicCreate.due_date — RFC3339 datetime or bare 'YYYY-MM-DD'.
    # UNSET default: an explicit ``null`` clears the due date, an omitted
    # key leaves it as is (same semantics as assignee_id above).
    due_date: str | None | UnsetType = UNSET
    # Tag NAMES (2026-10 tagging UI). UNSET = leave as is; an explicit list
    # REPLACES the tag set (empty list clears). Unknown names are created.
    tags: list[str] | None | UnsetType = UNSET
    # Lesson grouping (2026-12): the parent topic. UNSET = leave as is,
    # explicit null = clear (unfile), UUID = nest under that lesson.
    parent_topic_id: UUID | None | UnsetType = UNSET


class StreamInfo(msgspec.Struct):
    """Stream information for embedding in topic responses."""

    id: UUID
    name: str
    description: str | None = None
    # Stream identity for the topic-header badge: uploaded logo (may be
    # null — the frontend falls back to the stream's hue chip).
    logo_url: str | None = None


class TopicResponse(msgspec.Struct, kw_only=True):
    """Schema for topic response."""

    id: UUID
    stream_id: UUID
    stream: StreamInfo | None = None
    subject: str
    first_message_id: UUID | None = None
    description: str | None = None
    task_id: str | None = None
    task_type: str | None = None
    status: str
    priority: str
    progress: str
    topic_type: str = "task"  # 'task' | 'doc' | 'transcript' | 'lobby' | 'dm' | 'poll' | 'note' | 'simple'
    # Voice transcription opt-in for this meeting place (call dock CC button)
    transcription_enabled: bool = False
    sprint_id: UUID | None = None  # F6: sprint membership (grouping lens)
    # Tag NAMES (2026-10). ⚠ The ORM relationship is `Topic.tag_objs` — a
    # model attribute named `tags` would feed msgspec's from_attributes
    # conversion a list[Tag] and 500 every response. Response sites set
    # `.tags` explicitly from `topic.tag_names` when the relationship is
    # loaded; unset otherwise (defaults to []).
    tags: list[str] = []
    assignee_id: UUID | None = None
    reporter_id: UUID
    due_date: datetime | None = None
    parent_topic_id: UUID | None = None
    created_at: datetime
    updated_at: datetime
    # F1 room-list extensions (populated on list endpoints when requested)
    last_activity_at: datetime | None = None
    last_message_id: UUID | None = None
    last_message_at: datetime | None = None
    last_message_preview: str | None = None
    last_message_sender_id: UUID | None = None
    last_message_sender_name: str | None = None
    unread_count: int = 0
    has_mention: bool = False
    # Lobby capability (2026-10-26): whether the CALLER may post in this
    # lobby (read-only switch). Populated ONLY by the lobby-topic GET for
    # its caller; every other path leaves the default — an UNSET flag
    # never locks a composer (the authoritative 403 still guards the API).
    lobby_can_post: bool | None = None


class TopicListResponse(msgspec.Struct):
    """Paginated topic list response."""

    items: list[TopicResponse]
    total: int
    limit: int
    offset: int
