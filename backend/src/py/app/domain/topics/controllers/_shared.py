"""Shared helpers for the topic controllers (split out of the former monolith)."""

from __future__ import annotations

import contextlib

from datetime import UTC, datetime
from typing import TYPE_CHECKING

import msgspec
from litestar.exceptions import HTTPException
from sqlalchemy.orm import noload, selectinload

from app.db import models as m
from app.domain.dms.services import DirectMessageService
from app.domain.topics.schemas import TopicResponse
from app.domain.topics.services import TopicService

if TYPE_CHECKING:
    from advanced_alchemy.filters import FilterTypes

# F7 v3 perf: the Topic model's `lazy="selectin"` relationships cascade
# (stream → teams → members → users, messages → senders, activities, subtasks)
# — list/search/get responses only read scalar columns + stream info.
TOPIC_LIST_LOAD = [
    noload("*"),
    selectinload(m.Topic.stream).options(noload("*")),
    selectinload(m.Topic.tag_objs).options(noload("*")),
]

# A bare `YYYY-MM-DD` due date (all `<input type=date>` can send) is ten
# characters; anything longer already carries a time component.
BARE_DATE_MAX_LENGTH = 10


def _topic_payload(topic_service: TopicService, topic: m.Topic) -> dict | None:
    """Serialize the full topic for realtime event payloads."""
    try:
        schema = topic_service.to_schema(topic, schema_type=TopicResponse)
        payload: dict = msgspec.to_builtins(schema)
        with contextlib.suppress(Exception):
            payload["tags"] = list(topic.tag_names)
    except Exception:  # noqa: BLE001 - events must never break the request
        return None
    else:
        return payload


def _pagination_params(filters: list[FilterTypes]) -> tuple[int, int]:
    """Extract (limit, offset) from the framework's filter dependencies."""
    from advanced_alchemy.filters import LimitOffset

    limit, offset = 50, 0
    for f in filters:
        if isinstance(f, LimitOffset):
            return int(f.limit), int(f.offset)
    return limit, offset


def _coerce_due_date(value: str | datetime | None) -> datetime | None:
    """Normalize a due_date payload into a datetime.

    The wire type is str (JSON has no datetime type): accepts an RFC3339
    datetime or a bare date (`YYYY-MM-DD` — the only thing
    `<input type=date>` sends, and what the topic header's inline picker
    posts). A bare date becomes 12:00 UTC: noon survives every UTC±12
    timezone without shifting the calendar day the user picked (same
    trick CreateTopicModal uses on the wire). An empty string clears the
    field. Raises 400 on unparsable input.
    """
    if value is None or isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as e:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid due_date {value!r} — use YYYY-MM-DD or an RFC3339 datetime.",
        ) from e
    if parsed.tzinfo is None:
        if len(text) <= BARE_DATE_MAX_LENGTH:  # bare date → noon UTC
            parsed = parsed.replace(hour=12, minute=0, second=0, tzinfo=UTC)
        else:
            parsed = parsed.replace(tzinfo=UTC)
    return parsed


async def topic_stream_visible(topic_service: TopicService, topic: m.Topic, current_user: m.User) -> bool:
    """Visibility: DM participants; other topics need stream access.

    Shared by the activity log and the relation endpoints — the DM check
    comes first, everything else resolves through ``user_can_access_stream``.
    """
    if getattr(topic, "topic_type", "task") == "dm":
        return DirectMessageService.is_participant(topic, current_user.id)
    from app.domain.streams.guards import user_can_access_stream

    stream = await topic_service.repository.session.get(m.Stream, str(topic.stream_id))
    if stream is None:
        return False
    return await user_can_access_stream(topic_service.repository.session, current_user, stream)


def with_tag_names(schema: TopicResponse, topic: m.Topic) -> TopicResponse:
    """Attach tag NAMES to a topic response (2026-10 tagging UI).

    The ORM relationship is `Topic.tag_objs` (a model attribute named
    `tags` would hand msgspec's from_attributes conversion a list[Tag]
    and 500 the response), so responses set the wire field explicitly
    from the loaded relationship. No-op-safe: a topic whose tags are not
    loaded just keeps the default [].
    """
    with contextlib.suppress(Exception):
        schema.tags = list(topic.tag_names)
    return schema
