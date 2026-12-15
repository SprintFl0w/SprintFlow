"""Sprinty conversation sessions — multi-turn memory + chat grouping.

A **session** is one continuous Sprinty conversation inside a topic (the
Sprinty DM thread, or a sprint topic where someone @mentions Sprinty).
Sessions solve two problems:

1. **Agent memory** — the agent used to see only the topic's last 10
   messages (everyone's chatter, truncated at 200 chars). Now the LLM gets
   the session's real prior user/assistant turns, so follow-up questions
   ("and who's assigned to the second one?") work.
2. **Chat grouping** — private DM chats with Sprinty render one divider per
   session (``GET /api/bots/sprinty/sessions``), like ChatGPT's conversation
   blocks, and a "New session" action force-starts one.

A session stays open while its requester keeps talking within
``SPRINTY_SESSION_GAP_MINUTES`` (default 30); after the idle gap the next
message starts a fresh session. ``start_message_id`` pins the first message
so the UI draws the exact boundary.

**Resume (2026-11)**: an older session can be resumed
(``resume_session`` + ``POST /api/bots/sprinty/sessions/{id}/resume``) —
the next message continues THAT conversation. ``resumed_at`` records the
event; the conversation timeline is a sequence of events (starts +
resumes) and each event owns a message segment, so a resumed session's
agent memory is exactly its original turns plus everything since the
resume point — interleaved sessions keep their own turns.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m

logger = logging.getLogger(__name__)

#: A session stays open for this many minutes after its last exchange.
SESSION_GAP_MINUTES_DEFAULT = 30

#: How much of the session's history the LLM sees (user/assistant turns).
#: 10× bump (2026-10): 16 turns → 160.
HISTORY_MESSAGE_LIMIT = 160

#: Per-message clip for history turns fed to the model (10× bump: 600 → 6000).
HISTORY_MESSAGE_CLIP = 6000

#: Slack around a session's creation when windowing its messages (the
#: trigger message is written milliseconds before the session row).
WINDOW_EPSILON_S = 5


def session_gap() -> timedelta:
    """Configured open-window (``SPRINTY_SESSION_GAP_MINUTES``)."""
    import os

    try:
        minutes = float(os.getenv("SPRINTY_SESSION_GAP_MINUTES", "") or SESSION_GAP_MINUTES_DEFAULT)
    except ValueError:
        minutes = SESSION_GAP_MINUTES_DEFAULT
    return timedelta(minutes=max(minutes, 1.0))


def _title_from(content: str | None) -> str | None:
    """Short session title from the first message (plain text, ~80 chars)."""
    import re

    text = re.sub(r"\s+", " ", content or "").strip()
    if not text:
        return None
    return text[:80]


async def resolve_session(
    db: AsyncSession,
    *,
    topic_id: str,
    requester_id: str,
    trigger_message_id: str | None = None,
    content: str | None = None,
) -> m.SprintySession:
    """Find-or-create the open session for ``(topic, requester)``.

    The most recently ACTIVE session wins when its ``last_message_at``
    (or creation) is within the gap window; otherwise a fresh session
    starts, titled from the triggering message. Activity — not creation —
    is the sort key so a RESUMED older session (``resume_session`` bumps
    ``last_message_at``) beats a stale newer one. Never raises — on any
    error a throwaway in-memory session is returned so a run never blocks
    on session state.
    """
    now = datetime.now(UTC)
    try:
        rows = (
            (
                await db.execute(
                    select(m.SprintySession)
                    .where(
                        m.SprintySession.topic_id == str(topic_id),
                        m.SprintySession.requester_id == str(requester_id),
                    )
                    .order_by(
                        m.SprintySession.last_message_at.desc().nulls_last(),
                        m.SprintySession.created_at.desc(),
                    )
                    .limit(1)
                )
            )
            .scalars()
            .all()
        )
        latest = rows[0] if rows else None
        if latest is not None:
            anchor = latest.last_message_at or latest.created_at
            if anchor is not None and anchor.tzinfo is None:
                anchor = anchor.replace(tzinfo=UTC)
            if anchor is not None and now - anchor <= session_gap():
                latest.last_message_at = now
                await db.commit()
                return latest

        session = m.SprintySession(
            topic_id=str(topic_id),
            requester_id=str(requester_id),
            title=_title_from(content),
            start_message_id=str(trigger_message_id) if trigger_message_id else None,
            last_message_at=now,
        )
        db.add(session)
        await db.commit()
        logger.info(
            "sprinty.session.started: %s topic=%s requester=%s",
            session.id,
            topic_id,
            requester_id,
        )
    except Exception:
        logger.exception("sprinty.session.resolve_failed")
        await db.rollback()
        return m.SprintySession(
            topic_id=str(topic_id),
            requester_id=str(requester_id),
            title=_title_from(content),
            last_message_at=now,
        )
    else:
        return session


async def resume_session(db: AsyncSession, session: m.SprintySession) -> m.SprintySession:
    """Resume an older session: the next message in the topic continues it.

    Two stamps move together: ``last_message_at`` → now (the activity clock
    ``resolve_session`` sorts by — the resumed session immediately beats
    any stale newer one) and ``resumed_at`` → now (the resume EVENT the
    chat UI renders as a "Resumed — <title>" divider and the history
    segmentation extends from). Idempotent-ish: resuming an already-active
    session just re-bumps the idle clock.
    """
    now = datetime.now(UTC)
    session.last_message_at = now
    session.resumed_at = now
    await db.commit()
    logger.info(
        "sprinty.session.resumed: %s topic=%s requester=%s",
        session.id,
        session.topic_id,
        session.requester_id,
    )
    return session


async def is_session_active(session: m.SprintySession) -> bool:
    """Within the gap window of its last exchange?"""
    anchor = session.last_message_at or session.created_at
    if anchor is None:
        return False
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=UTC)
    return datetime.now(UTC) - anchor <= session_gap()


async def force_new_session(
    db: AsyncSession,
    *,
    topic_id: str,
    requester_id: str,
    title: str | None = None,
) -> m.SprintySession:
    """Start a brand-new session NOW (the chat UI's "New session" button)."""
    session = m.SprintySession(
        topic_id=str(topic_id),
        requester_id=str(requester_id),
        title=(title or "").strip()[:200] or None,
        last_message_at=datetime.now(UTC),
    )
    db.add(session)
    await db.commit()
    return session


async def list_sessions(
    db: AsyncSession,
    *,
    topic_id: str,
    requester_id: str | None = None,
    limit: int = 50,
) -> list[m.SprintySession]:
    """A topic's sessions, newest first (optionally only the requester's)."""
    stmt = (
        select(m.SprintySession)
        .where(m.SprintySession.topic_id == str(topic_id))
        .order_by(m.SprintySession.created_at.desc())
        .limit(limit)
    )
    if requester_id:
        stmt = stmt.where(m.SprintySession.requester_id == str(requester_id))
    return list((await db.execute(stmt)).scalars().all())


async def session_segments(
    db: AsyncSession,
    session: m.SprintySession,
) -> list[tuple[datetime, datetime | None]]:
    """The message-time windows that belong to ONE session.

    The topic's conversation timeline for this requester is a sequence of
    EVENTS — every session start and every resume opens a segment that
    runs until the next event (or open-ended for the last one). A session
    owns its original segment PLUS one segment per resume, which is what
    makes "resume an older session" take over the conversation from that
    point while every interleaved session keeps its own turns.

    Returns ``[(start, end | None), …]`` (UTC, end ``None`` = open).
    """
    if not session.id or not session.created_at:
        return []

    rows = (
        (
            await db.execute(
                select(m.SprintySession)
                .where(
                    m.SprintySession.topic_id == str(session.topic_id),
                    m.SprintySession.requester_id == str(session.requester_id),
                )
            )
        )
        .scalars()
        .all()
    )

    def _utc(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)

    events: list[tuple[datetime, str, str]] = []  # (at, session_id, kind)
    for row in rows:
        created = _utc(row.created_at)
        if created is not None:
            events.append((created, str(row.id), "start"))
        resumed = _utc(row.resumed_at)
        if resumed is not None:
            events.append((resumed, str(row.id), "resume"))
    events.sort(key=lambda e: e[0])

    segments: list[tuple[datetime, datetime | None]] = []
    target_id = str(session.id)
    for index, (at, event_session, _kind) in enumerate(events):
        end = events[index + 1][0] if index + 1 < len(events) else None
        if event_session == target_id:
            segments.append((at, end))
    if not segments:
        created = _utc(session.created_at)
        if created is not None:
            segments.append((created, None))
    return segments


async def session_history(
    db: AsyncSession,
    session: m.SprintySession,
    *,
    requester_id: str,
    sprinty_id: str,
    exclude_message_id: str | None = None,
    limit: int = HISTORY_MESSAGE_LIMIT,
) -> list[dict]:
    """The session's prior turns as OpenAI-style chat messages.

    Only the session participants' rows count (the requester's questions and
    Sprinty's answers) — other people's topic chatter stays out of the
    model's context. Oldest → newest, trailing ``limit`` turns.

    Messages are gathered across the session's SEGMENTS (original + every
    resume): resuming an older session continues ITS conversation, and the
    turns of sessions that ran in between stay out of the resumed context.
    """
    # unflushed sessions (the resolve_session fallback) carry NULL id/
    # created_at until flush — truthiness matches the runtime exactly
    segments = await session_segments(db, session)
    if not segments:
        return []

    rows = (
        (
            await db.execute(
                select(m.Message)
                .where(
                    m.Message.topic_id == str(session.topic_id),
                    m.Message.is_deleted.is_(False),
                    m.Message.sender_id.in_([str(requester_id), str(sprinty_id)]),
                )
                .order_by(m.Message.created_at.asc())
                .limit(4000)
            )
        )
        .scalars()
        .all()
    )

    def _in_segments(at: datetime) -> bool:
        if at.tzinfo is None:
            at = at.replace(tzinfo=UTC)
        for start, end in segments:
            if at >= start - timedelta(seconds=WINDOW_EPSILON_S) and (end is None or at < end):
                return True
        return False

    turns: list[dict] = []
    for message in rows:
        if exclude_message_id and str(message.id) == str(exclude_message_id):
            continue
        if message.created_at is None or not _in_segments(message.created_at):
            continue
        body = (message.content or "").strip()
        if not body:
            continue
        role = "assistant" if str(message.sender_id) == str(sprinty_id) else "user"
        turns.append({"role": role, "content": body[:HISTORY_MESSAGE_CLIP]})
    return turns[-limit:]
