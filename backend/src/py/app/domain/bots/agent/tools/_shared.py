"""Shared lookups and cross-cutting helpers for the Sprinty CRUD tools."""

from __future__ import annotations

import contextlib
import uuid as _uuid_mod
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext

logger = structlog.get_logger()


# ── shared lookups ─────────────────────────────────────────────────────


async def _first_message_map(session: AsyncSession, topic_ids: Iterable[object]) -> dict:
    """First message content per topic (the task description, F7)."""
    ids = [str(tid) for tid in topic_ids if tid]
    if not ids:
        return {}
    from sqlalchemy import select

    rows = await session.execute(
        select(m.Message.topic_id, m.Message.content)
        .where(m.Message.topic_id.in_(ids))
        .where(m.Message.is_first_message == True)  # noqa: E712
        .where(m.Message.is_deleted == False)  # noqa: E712
    )
    return {str(row_id): content for row_id, content in rows.all()}


async def _stream_name_map(session: AsyncSession, stream_ids: Iterable[object]) -> dict:
    ids = {str(sid) for sid in stream_ids if sid}
    if not ids:
        return {}
    from sqlalchemy import select

    rows = await session.execute(select(m.Stream.id, m.Stream.name).where(m.Stream.id.in_(ids)))
    return {str(row_id): name for row_id, name in rows.all()}


async def _user_name_map(session: AsyncSession, user_ids: Iterable[object]) -> dict:
    ids = {str(uid) for uid in user_ids if uid}
    if not ids:
        return {}
    from sqlalchemy import select

    rows = await session.execute(
        select(m.User.id, m.User.name, m.User.username, m.User.email).where(m.User.id.in_(ids))
    )
    return {str(row_id): (name or username or email) for row_id, name, username, email in rows.all()}


# ════════════════════════════════════════════════════════════════════════
# 2026-09 capability expansion — helpers + structured CRUD tools
# (superusers) and user-scoped read-only tools (everyone).
# ════════════════════════════════════════════════════════════════════════


async def _resolve_user(session: AsyncSession, identifier: str | None) -> m.User | None:
    """Resolve a user by UUID, username or email (``None`` when unknown)."""
    if not identifier:
        return None
    from sqlalchemy import select

    text = str(identifier).strip().lstrip("@")
    if not text or text.lower() in ("none", "null", "unassigned", "me"):
        return None
    try:
        pk = _uuid_mod.UUID(text)
    except ValueError:
        pk = None
    stmt = select(m.User)
    if pk is not None:
        stmt = stmt.where(m.User.id == pk)
    else:
        stmt = stmt.where((m.User.username == text) | (m.User.email == text.lower()) | (m.User.name == text))
    return (await session.execute(stmt)).scalars().first()


async def _resolve_stream(session: AsyncSession, identifier: str | None) -> m.Stream | None:
    """Resolve a stream by UUID or (case-insensitive) name."""
    if not identifier:
        return None
    from sqlalchemy import func, select

    text = str(identifier).strip()
    try:
        pk = _uuid_mod.UUID(text)
    except ValueError:
        return (
            (await session.execute(select(m.Stream).where(func.lower(m.Stream.name) == text.lower()))).scalars().first()
        )
    return await session.get(m.Stream, pk)


async def _resolve_topic(session: AsyncSession, identifier: str | None) -> m.Topic | None:
    """Resolve a topic by UUID, short task id (``S6-1``) or exact subject."""
    if not identifier:
        return None
    from sqlalchemy import func, select

    text = str(identifier).strip()
    try:
        pk = _uuid_mod.UUID(text)
    except ValueError:
        pk = None
    if pk is not None:
        return await session.get(m.Topic, pk)
    row = (await session.execute(select(m.Topic).where(func.lower(m.Topic.task_id) == text.lower()))).scalars().first()
    if row is not None:
        return row
    return (await session.execute(select(m.Topic).where(func.lower(m.Topic.subject) == text.lower()))).scalars().first()


# len("YYYY-MM-DD") — a bare date (no time component) is pinned to noon UTC
_ISO_DATE_ONLY_LENGTH = 10


def _parse_datetime_value(text: str) -> datetime:
    """Parse a user/LLM-supplied date/datetime (raises ValueError)."""
    raw = str(text).strip()
    if not raw:
        msg = "empty date"
        raise ValueError(msg)
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        # bare date → noon UTC so the calendar day survives every timezone
        parsed = (
            parsed.replace(hour=12, minute=0, tzinfo=UTC)
            if len(raw) <= _ISO_DATE_ONLY_LENGTH
            else parsed.replace(tzinfo=UTC)
        )
    return parsed


def _is_clear_value(value: str | None) -> bool:
    return value is not None and str(value).strip().lower() in (
        "",
        "none",
        "null",
        "clear",
        "remove",
        "unassigned",
    )


async def _publish_event(channels: Any, event: dict, *channel_names: str | None) -> None:
    """Fan one event out to channels (never raises; bridge-compatible)."""
    if channels is None:
        return
    for name in channel_names:
        if not name:
            continue  # conditionally-built channel names may be None/empty
        try:
            await channels.wait_published(event, name)
        except Exception as exc:  # noqa: BLE001 — events must never break tools
            logger.warning("sprinty.tool.event_failed: %r", exc)


# ── member authority gates (2026-11) ───────────────────────────────────
#
# The task/stream/sprint CRUD tools run for EVERY tier now (2026-11 — the
# REST API never gated them, so Sprinty acting "with the requester's
# authority" must simply mirror what the requester could do themselves).
# The registry keeps ``delete_*`` / org / user tools admin-only; these
# helpers are the VISIBILITY half of the contract: a member may only
# touch streams/topics they can see, and an invisible target is refused
# with a plain "not found" so existence is never confirmed (DM house
# style). Admins pass through untouched.


async def _ensure_visible_stream(ctx: AgentContext, stream: m.Stream | None) -> str | None:
    """Refusal text when a NON-admin requester cannot see ``stream``."""
    if stream is None:
        return "Stream not found."
    if ctx.is_admin:
        return None
    from app.domain.bots.agent.tools._context import _can_see_stream

    if await _can_see_stream(ctx, stream):
        return None
    return "Stream not found."


async def _ensure_visible_topic(ctx: AgentContext, topic: m.Topic | None) -> str | None:
    """Refusal text when a NON-admin requester cannot see ``topic``."""
    if topic is None:
        return "Topic not found."
    if ctx.is_admin:
        return None
    from app.domain.bots.agent.tools._context import _can_see_topic

    if await _can_see_topic(ctx, topic):
        return None
    return "Topic not found."


async def _attach_tags(session: AsyncSession, topic: m.Topic, names: Iterable[str]) -> list[str]:
    """Get-or-create tags by name and attach them to the topic."""

    from app.domain.tags.services import TagService

    attached: list[str] = []
    tag_service = TagService(session=session)
    for name in names:
        clean = (name or "").strip()
        if not clean:
            continue
        try:
            tag = await tag_service.get_one_or_none(slug=clean.lower().replace(" ", "-"))
        except Exception:  # noqa: BLE001 — get_one_or_none raises when absent
            tag = None
        if tag is None:
            try:
                tag = await tag_service.create({"name": clean})
            except Exception:  # noqa: BLE001 — duplicate slug race
                tag = await tag_service.get_one_or_none(name=clean)
                if tag is None:
                    continue
        if tag not in topic.tag_objs:
            topic.tag_objs.append(tag)
            attached.append(tag.name)
    return attached


async def _detach_tags(session: AsyncSession, topic: m.Topic, names: Iterable[str]) -> list[str]:
    """Remove tags by name from the topic."""
    detached: list[str] = []
    wanted = {str(n).strip().lower() for n in names if str(n).strip()}
    for tag in list(topic.tag_objs):
        if tag.name.strip().lower() in wanted:
            topic.tag_objs.remove(tag)
            detached.append(tag.name)
    return detached


def _activity_row(topic_id: str, user_id: str, kind: str, field: str, old: Any, new: Any) -> m.TaskActivity:
    return m.TaskActivity(
        topic_id=str(topic_id),
        user_id=str(user_id),
        activity_type=kind,
        field_changed=field,
        old_value=str(old) if old is not None else None,
        new_value=str(new) if new is not None else None,
    )


async def _notify_assignment(ctx: AgentContext, topic: m.Topic, assignee_id: str) -> None:
    """Bell notification for a new assignee (same shape as the controller)."""
    with contextlib.suppress(Exception):
        from app.domain.notifications.services import NotificationService

        notification_service = NotificationService(session=ctx.session)
        await notification_service.notify(
            ctx.channels,
            recipient_ids=[assignee_id],
            actor_id=ctx.requester_id,
            type="topic_assigned",
            title=f"You were assigned to {topic.subject}",
            resource_type="topic",
            resource_id=str(topic.id),
            topic_id=str(topic.id),
            stream_id=str(topic.stream_id) if topic.stream_id else None,
        )
