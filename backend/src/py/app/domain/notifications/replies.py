"""Reply notifications — "if your message got replied, notify its owner".

A reply in SprintFlow is a `>>shortid` reference inside the message body
(4chan-style, see the frontend's ``$lib/utils/chat-refs.ts``): the composer
stages one leading ``>>shortid`` line per target, and inline ``>>ref``s
render as jump chips. The short id is the shortest unique TAIL (5-16 hex
chars) of the referenced message's uuid, so ownership resolution is a
suffix match against the topic's messages.

``notify_reply_owners`` is the single entry point every message-creation
path calls (human ``create_message``, scheduled sends, bot replies): it
extracts the refs from the reply body, resolves each to the referenced
message's SENDER, and rings the ``reply`` notification bell for every
owner except the replier themself. Bots never receive it (``notify``
skips inactive accounts and bot accounts are ``is_active=False``).
"""

from __future__ import annotations

import logging
import re
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.db import models as m

logger = logging.getLogger(__name__)

# Same shape the frontend extractor uses (chat-refs.ts extractRefShorts):
# lowercase hex tails of 5+ chars. The composer only inserts tails derived
# from real message ids, so anything else fails resolution silently.
REPLY_REF_RE = re.compile(r">>([0-9a-f]{5,})")

# Leading `>>shortid` lines (the staged reply targets) — used to strip the
# refs back OFF the body for the notification preview so the popup shows
# what the person WROTE, not the mechanical ref lines.
LEADING_REF_LINE_RE = re.compile(r"^>>[0-9a-f]{5,}[ \t]*(?:\r?\n|$)")

# How deep back (newest-first) the resolver looks for ref targets. Refs are
# inserted from the composer's loaded window, so virtually every target is
# recent; the cap keeps a pathological 100k-message topic from turning one
# reply into a full-table walk. Rides ``ix_message_topic_created``.
RESOLVE_WINDOW = 1000


def extract_reply_ref_shorts(content: str | None) -> list[str]:
    """Every ``>>shortid`` ref in the body (deduped, first-appearance order).

    Inline refs count as replies too — the frontend renders them as jump
    chips and collects backlinks from them (``extractRefShorts``), so the
    notification semantics match the visible affordance.
    """
    out: list[str] = []
    seen: set[str] = set()
    for match in REPLY_REF_RE.finditer(content or ""):
        short = match.group(1)
        if short not in seen:
            seen.add(short)
            out.append(short)
    return out


def strip_leading_ref_lines(content: str | None) -> str:
    """The reply body with its staged leading ``>>ref`` lines removed."""
    body = content or ""
    while True:
        stripped = LEADING_REF_LINE_RE.sub("", body, count=1)
        if stripped == body:
            return body.strip()
        body = stripped


async def resolve_reply_owners(
    session: Any,
    topic_id: UUID | str,
    shorts: list[str],
    *,
    window: int = RESOLVE_WINDOW,
) -> dict[str, UUID]:
    """Map each ref short id to the SENDER of the message it points at.

    One bounded query per reply (only fired when the body actually carries
    refs): the topic's most recent ``window`` messages, resolved in Python
    by uuid-tail suffix. When a short happens to match several rows (a
    collision with a message outside the composer's window), the NEWEST
    match wins — the one the replier saw on screen.
    """
    if not shorts:
        return {}
    rows = (
        await session.execute(
            select(m.Message.id, m.Message.sender_id)
            .where(m.Message.topic_id == str(topic_id))
            .order_by(m.Message.created_at.desc())
            .limit(window)
        )
    ).all()

    owners: dict[str, UUID] = {}
    # Newest-first rows: the FIRST suffix hit per short is the newest match.
    for short in shorts:
        for row in rows:
            msg_id = str(row.id)
            if msg_id.endswith(short):
                owners[short] = row.sender_id
                break
    return owners


async def notify_reply_owners(
    session: Any,
    channels: Any,
    *,
    topic: Any,
    reply_message: Any,
    actor: Any,
    stream_id: UUID | str | None = None,
    is_dm: bool | None = None,
) -> list[m.Notification]:
    """Notify the owner(s) of every ``>>ref``-ed message about the reply.

    Returns the created notification rows (empty when the body carries no
    resolvable refs — the overwhelmingly common case, zero extra queries).
    """
    shorts = extract_reply_ref_shorts(getattr(reply_message, "content", None))
    if not shorts or topic is None:
        return []

    owners_by_short = await resolve_reply_owners(session, topic.id, shorts)
    if not owners_by_short:
        return []

    # Dedupe owners (one row per person even when several of their messages
    # were ref-ed) preserving order; notify() itself drops the actor.
    recipient_ids: list[UUID] = []
    for sender_id in owners_by_short.values():
        if sender_id not in recipient_ids:
            recipient_ids.append(sender_id)

    actor_name = getattr(actor, "name", None) or getattr(actor, "email", None) or "Someone"
    if is_dm is None:
        is_dm = getattr(topic, "topic_type", "task") == "dm"
    if is_dm:
        title = f"{actor_name} replied to your message"
    else:
        title = f"{actor_name} replied to your message in {topic.subject}"
    body = strip_leading_ref_lines(getattr(reply_message, "content", None))[:200] or None

    from app.domain.notifications.services import NotificationService

    notification_service = NotificationService(session=session)
    created = await notification_service.notify(
        channels,
        recipient_ids=recipient_ids,
        actor_id=getattr(actor, "id", None),
        type="reply",
        title=title,
        body=body,
        # resource = the REPLY row: the bell's deep link jumps straight to
        # it (?message=<id> — the search deep-link consumer), the reply in
        # context beats the referenced message.
        resource_type="message",
        resource_id=str(reply_message.id),
        topic_id=str(topic.id),
        stream_id=str(stream_id) if stream_id else (str(topic.stream_id) if topic.stream_id else None),
        actor_name=actor_name,
    )
    logger.info(
        "reply.notify: %d ref(s) → %d owner notification(s) in topic %s",
        len(shorts),
        len(created),
        topic.id,
    )
    return created
