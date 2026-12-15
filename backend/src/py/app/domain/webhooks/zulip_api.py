"""Zulip REST API compat helpers (payload parsing, serialization, sending).

The HTTP surface lives in the controllers (``/api/v1/*``). This module keeps
the Zulip semantics testable without HTTP: form/JSON payload parsing,
narrow parsing, Zulip message dicts, and the send paths (stream + private)
that map onto SprintFlow streams/topics and DM threads.

Message ids: SprintFlow uses UUIDv7, Zulip integers — ``id`` fields carry
the UUID string. Zulip ordering semantics are preserved because UUIDv7 is
time-ordered.
"""

from __future__ import annotations

import contextlib
import json
from typing import TYPE_CHECKING, cast
from urllib.parse import parse_qs

from litestar.exceptions import HTTPException
from sqlalchemy import select

from app.db import models as m
from app.domain.webhooks.integrations.base import MAX_CONTENT_LENGTH

if TYPE_CHECKING:
    from litestar import Request
    from litestar.channels import ChannelsPlugin
    from sqlalchemy.ext.asyncio import AsyncSession

ZULIP_API_ERROR_STATUS_DEFAULT = 400


class ZulipApiError(HTTPException):
    """Zulip-style error — rendered as ``{"result": "error", "msg": …}``."""

    def __init__(self, msg: str, status_code: int = ZULIP_API_ERROR_STATUS_DEFAULT) -> None:
        super().__init__(status_code=status_code, detail=msg)

    @property
    def msg(self) -> str:
        return str(self.detail)


# ── payload parsing ────────────────────────────────────────────────────────


#: narrow operand pairs are exactly [operator, operand]
_NARROW_PAIR_LEN = 2


def parse_request_payload(request: Request, raw: bytes) -> dict:
    """Parse a Zulip API request body (form-encoded or JSON) into a dict.

    The zulip CLI/SDK sends ``application/x-www-form-urlencoded``; JSON
    bodies are equally accepted. Keys are taken verbatim (Zulip uses
    snake_case).
    """
    content_type = (request.headers.get("content-type") or "").lower()
    if not raw:
        return {}
    if "application/json" in content_type:
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError):
            msg = "Malformed JSON body"
            raise ZulipApiError(msg) from None
        return parsed if isinstance(parsed, dict) else {}
    # default: urlencoded (Zulip API convention)
    try:
        fields = parse_qs(raw.decode("utf-8"), keep_blank_values=True)
    except UnicodeDecodeError:
        msg = "Malformed request body"
        raise ZulipApiError(msg) from None
    return {key: values[0] for key, values in fields.items()}


def parse_to_field(payload: dict, message_type: str) -> list[str]:
    """Normalize the ``to`` field → list of recipients.

    Zulip: stream sends carry a single stream name (string); private sends
    carry a JSON-encoded list of emails. Some JSON clients pass a real
    list. Returns a list of strings either way.
    """
    to = payload.get("to")
    if isinstance(to, list):
        return [str(item).strip() for item in to if str(item).strip()]
    text = str(to or "").strip()
    if not text:
        msg = "Missing 'to' parameter"
        raise ZulipApiError(msg)
    if message_type == "private" and text.startswith("["):
        try:
            decoded = json.loads(text)
            if isinstance(decoded, list):
                return [str(item).strip() for item in decoded if str(item).strip()]
        except json.JSONDecodeError:
            pass
    return [text]


def parse_narrow(narrow_raw: str | None) -> list[tuple[str, str]]:
    """Parse the ``narrow`` JSON parameter → ``[(operator, operand), …]``."""
    if not narrow_raw:
        return []
    try:
        decoded = json.loads(narrow_raw)
    except json.JSONDecodeError:
        msg = "Malformed narrow parameter"
        raise ZulipApiError(msg) from None
    if not isinstance(decoded, list):
        msg = "Malformed narrow parameter"
        raise ZulipApiError(msg)
    pairs: list[tuple[str, str]] = []
    for item in decoded:
        if isinstance(item, (list, tuple)) and len(item) == _NARROW_PAIR_LEN:
            pairs.append((str(item[0]).lower(), str(item[1])))
        elif isinstance(item, dict) and "operator" in item:  # dict style narrow
            pairs.append((str(item["operator"]).lower(), str(item.get("operand", ""))))
    return pairs


# ── serialization ──────────────────────────────────────────────────────────


def stream_message_dict(message: m.Message, topic: m.Topic, sender: m.User, stream_name: str) -> dict:
    """Zulip-shaped message dict for a stream message.

    ``stream_name`` is passed explicitly — reading ``topic.stream`` would
    lazy-load (unsafe on topics created within the same request).
    """
    timestamp = int(message.created_at.timestamp()) if message.created_at else 0
    return {
        "id": str(message.id),
        "type": "stream",
        "sender_id": str(sender.id),
        "sender_email": sender.email,
        "sender_full_name": sender.name or sender.email,
        "sender_realm_str": "",
        "timestamp": timestamp,
        "client": "SprintFlow",
        "content": message.content,
        "content_type": "text/html",
        "display_recipient": stream_name,
        # modern + legacy topic keys (Zulip carries both historically)
        "topic": topic.subject,
        "subject": topic.subject,
        "topic_links": [],
        "is_me_message": False,
        "reactions": [],
    }


def private_message_dict(message: m.Message, topic: m.Topic, sender: m.User, other: m.User) -> dict:
    """Zulip-shaped message dict for a private (DM) message."""
    timestamp = int(message.created_at.timestamp()) if message.created_at else 0
    return {
        "id": str(message.id),
        "type": "private",
        "sender_id": str(sender.id),
        "sender_email": sender.email,
        "sender_full_name": sender.name or sender.email,
        "timestamp": timestamp,
        "client": "SprintFlow",
        "content": message.content,
        "content_type": "text/html",
        "display_recipient": [
            {
                "id": str(other.id),
                "email": other.email,
                "full_name": other.name or other.email,
                "is_mirror_dummy": False,
            }
        ],
        "is_me_message": False,
        "reactions": [],
    }


def stream_dict(stream: m.Stream) -> dict:
    """Zulip-shaped stream/subscription dict."""
    return {
        "stream_id": str(stream.id),
        "name": stream.name,
        "description": stream.description or "",
        "invite_only": bool(stream.is_private),
        "is_web_public": not bool(stream.is_private),
        "is_archived": not bool(stream.is_active),
    }


async def publish_message_event(session: AsyncSession, message: m.Message, topic: m.Topic, sender: m.User) -> None:
    """Fan a message into registered Zulip event queues (best-effort).

    Called (awaited) from every message-creation path (API sends, webhook
    delivery, bot posts, human chat messages). No-op when no bot has
    registered an event queue; never raises — events must not break
    message flow. All relationship data is fetched explicitly (async-safe
    even for rows created within the same request).
    """
    with contextlib.suppress(Exception):  # event fanout must never break requests
        from app.domain.webhooks.zulip_hub import hub

        if hub.queue_count() == 0:
            return
        topic_type = getattr(topic, "topic_type", "task")
        if topic_type == "dm":
            other_id = topic.assignee_id if str(topic.assignee_id) != str(sender.id) else topic.reporter_id
            if other_id is None or str(other_id) == str(sender.id):
                other = sender
            else:
                # column-tuple select — avoids ORM identity-map type mixing
                row = (
                    await session.execute(
                        select(m.User.id, m.User.email, m.User.name, m.User.username).where(m.User.id == other_id)
                    )
                ).first()
                if row is None:
                    other = sender
                else:
                    from types import SimpleNamespace

                    # duck-typed stand-in for the ORM user — carries exactly
                    # the surface private_message_dict reads (id/email/name)
                    other = cast("m.User", SimpleNamespace(id=row[0], email=row[1], name=row[2], username=row[3]))
            payload = private_message_dict(message, topic, sender, other)
        else:
            stream_name = await session.scalar(select(m.Stream.name).where(m.Stream.id == topic.stream_id))
            payload = stream_message_dict(message, topic, sender, stream_name or "")
        hub.publish({"type": "message", "message": payload, "flags": []})


# ── sending ────────────────────────────────────────────────────────────────


async def resolve_stream_for_send(session: AsyncSession, bot: m.Bot, stream_name: str) -> m.Stream:
    """Resolve a stream by name or slug (case-insensitive) for API sends."""
    from sqlalchemy import func

    from app.domain.dms.services import is_dm_host_stream

    name = (stream_name or "").strip()
    if not name:
        msg = "Missing 'to' parameter"
        raise ZulipApiError(msg)
    rows = await session.execute(select(m.Stream).where(func.lower(m.Stream.slug) == name.lower()))
    stream = rows.scalar_one_or_none()
    if stream is None:
        rows = await session.execute(select(m.Stream).where(func.lower(m.Stream.name) == name.lower()))
        stream = rows.scalar_one_or_none()
    if stream is None:
        msg = f"Invalid stream name '{name}'"
        raise ZulipApiError(msg)
    # ``direct-messages`` is the container behind one-to-one threads, not a
    # channel an integration may post into (its slug is guessable).
    if is_dm_host_stream(stream):
        msg = "The direct-messages stream is not a delivery target"
        raise ZulipApiError(msg)
    return stream


async def resolve_topic_for_send(
    session: AsyncSession,
    bot: m.Bot,
    stream: m.Stream,
    topic_name: str | None,
) -> tuple[m.Topic, bool]:
    """Resolve the topic for an API send: explicit → bot default → lobby.

    Returns ``(topic, created)`` so callers can broadcast ``topic.created``
    for freshly created integration threads (sidebar realtime).
    """
    from app.domain.webhooks.service import _find_or_create_topic, _resolve_lobby

    subject = (topic_name or "").strip() or bot.default_topic_subject or ""
    if subject:
        return await _find_or_create_topic(session, stream, subject, reporter_id=bot.user_id)
    return await _resolve_lobby(session, stream), False


async def post_api_message(
    session: AsyncSession,
    channels: ChannelsPlugin | None,
    bot: m.Bot,
    topic: m.Topic,
    content: str,
) -> m.Message:
    """Post an API message as the bot identity and broadcast it."""
    from app.domain.webhooks.service import _post_as_bot

    content = (content or "").strip()
    if not content:
        msg = "Message must not be empty"
        raise ZulipApiError(msg)
    if len(content) > MAX_CONTENT_LENGTH:
        msg = "Message too long (max 10000 characters)"
        raise ZulipApiError(msg)
    return await _post_as_bot(session, channels, bot, topic, content)


async def send_stream_message(
    session: AsyncSession,
    channels: ChannelsPlugin | None,
    bot: m.Bot,
    *,
    stream_name: str,
    topic_name: str | None,
    content: str,
) -> m.Message:
    """Zulip ``type=stream`` send → SprintFlow stream/topic message."""
    from app.domain.webhooks.service import broadcast_topic_created

    stream = await resolve_stream_for_send(session, bot, stream_name)
    topic, created = await resolve_topic_for_send(session, bot, stream, topic_name)
    if created:
        await broadcast_topic_created(session, channels, topic, stream)
    return await post_api_message(session, channels, bot, topic, content)


async def send_private_message(
    session: AsyncSession,
    channels: ChannelsPlugin | None,
    bot: m.Bot,
    *,
    recipient: str,
    content: str,
) -> tuple[m.Message, m.Topic, m.User]:
    """Zulip ``type=private`` send → SprintFlow DM thread message.

    ``recipient`` is an email or username; the DM thread between the bot
    identity and the target is found-or-created.
    """
    from sqlalchemy import func

    from app.domain.dms.services import DirectMessageService

    query = (recipient or "").strip()
    if not query:
        msg = "Missing 'to' parameter"
        raise ZulipApiError(msg)
    rows = await session.execute(select(m.User).where(func.lower(m.User.email) == query.lower()))
    target = rows.scalar_one_or_none()
    if target is None:
        rows = await session.execute(select(m.User).where(func.lower(m.User.username) == query.lower()))
        target = rows.scalar_one_or_none()
    if target is None:
        msg = f"User not authorized to execute queries on behalf of '{query}'"
        raise ZulipApiError(msg, status_code=400)
    if target.id == bot.user_id:
        msg = "Cannot send a private message to yourself"
        raise ZulipApiError(msg)

    dm_service = DirectMessageService(session=session)
    topic, _created = await dm_service.find_or_create(bot.user_id, target.id, channels=channels)
    message = await post_api_message(session, channels, bot, topic, content)
    return message, topic, target


async def fetch_messages_for_narrow(
    session: AsyncSession,
    bot: m.Bot,
    *,
    narrow: list[tuple[str, str]],
    anchor: str,
    num_before: int,
    num_after: int,
) -> tuple[list[tuple[m.Message, m.Topic, m.User]], m.Stream]:
    """Resolve a GET /messages narrow → ``([(message, topic, sender)…], stream)``.

    Supported operators: ``stream``, ``topic``, ``sender``, ``search``.
    Unknown operators are ignored (lenient compat). ``anchor`` accepts
    ``"newest"``, ``"first_unread"`` (treated as newest) or a message id.
    Returns oldest→newest (Zulip ordering).

    Entities are loaded with relationships suppressed (``Load(...).noload("*")``):
    freshly-created rows carry in-memory identity keys while DB-loaded rows
    carry driver-native UUIDs, and a mixed selectin population would fail —
    callers serialize from the explicit triple instead of relationships.
    """
    from datetime import UTC, datetime

    from sqlalchemy import func
    from sqlalchemy.orm import Load

    stream_op = next((val for op, val in narrow if op == "stream"), None)
    if stream_op is None:
        msg = "Missing narrow: a 'stream' operator is required"
        raise ZulipApiError(msg)
    stream = await resolve_stream_for_send(session, bot, stream_op)

    topic_op = next((val for op, val in narrow if op == "topic"), None)
    sender_op = next((val for op, val in narrow if op == "sender"), None)
    search_op = next((val for op, val in narrow if op == "search"), None)

    query = (
        select(m.Message, m.Topic, m.User)
        .join(m.Topic, m.Message.topic_id == m.Topic.id)
        .join(m.User, m.Message.sender_id == m.User.id)
        .where(m.Topic.stream_id == stream.id)
        .where(m.Message.is_deleted.is_(False))
        .options(
            Load(m.Message).noload("*"),
            Load(m.Topic).noload("*"),
            Load(m.User).noload("*"),
        )
    )
    if topic_op:
        query = query.where(func.lower(m.Topic.subject) == topic_op.strip().lower())
    if sender_op:
        query = query.where(func.lower(m.User.email) == sender_op.strip().lower())
    if search_op:
        query = query.where(m.Message.content.ilike(f"%{search_op}%"))

    rows = await session.execute(query.order_by(m.Message.created_at.desc()).limit(500))
    triples = [(row[0], row[1], row[2]) for row in rows.all()]  # newest first
    epoch = datetime(1970, 1, 1, tzinfo=UTC)

    anchor = (anchor or "newest").strip().lower()
    if anchor in ("", "newest", "first_unread", "0"):
        window = triples[: max(num_before, 1)]
        return list(reversed(window)), stream

    # anchor = specific message id → window around it (uuidv7 ⇒ id order == time order)
    anchor_rows = await session.execute(select(m.Message).where(m.Message.id == anchor))
    anchor_message = anchor_rows.scalar_one_or_none()
    if anchor_message is None:
        msg = f"Invalid message(s): anchor {anchor}"
        raise ZulipApiError(msg)
    anchor_time = anchor_message.created_at or epoch
    before = [t for t in triples if (t[0].created_at or epoch) < anchor_time][:num_before]
    at_and_after = [t for t in triples if (t[0].created_at or epoch) >= anchor_time][: num_after + 1]
    return list(reversed(before + at_and_after)), stream
