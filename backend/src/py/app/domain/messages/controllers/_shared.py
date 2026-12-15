"""Shared helpers for the message controllers.

``topic_visible_for_user`` is THE visibility rule for every message-adjacent
read surface (the files controller imports it from this package); the two
private payload helpers are imported by the streams/topics controllers.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.domain.dms.services import DirectMessageService
from app.domain.messages.schemas import MessageResponse

if TYPE_CHECKING:
    from app.domain.messages.services import MessageService


async def topic_visible_for_user(
    session: AsyncSession,
    topic: m.Topic | None,
    current_user: m.User,
) -> bool:
    """Shared visibility rule for message-adjacent surfaces (reused by the
    attachments controller).

    DM participants only for DMs; self-notes ("Note to self") owner-only;
    stream guards for everything else. A missing topic or failed stream
    lookup denies (fail closed).
    """
    if topic is None:
        return False
    if getattr(topic, "topic_type", "task") == "dm":
        return DirectMessageService.is_participant(topic, current_user.id)
    if getattr(topic, "topic_type", "task") == "note":
        from app.domain.notes.services import is_self_note, note_visible_for_user

        # In-stream notes fall through to the stream guard below; the
        # self-note is owner-only (404-equivalent for everyone else).
        if is_self_note(topic):
            return note_visible_for_user(topic, current_user.id)
    from app.domain.streams.guards import user_can_access_stream

    try:
        stream = await session.get(m.Stream, str(topic.stream_id))
        if stream is None:
            return False
        return await user_can_access_stream(session, current_user, stream)
    except Exception:  # noqa: BLE001 — fail closed on guard errors
        return False


def _message_payload(message: m.Message) -> dict[str, Any] | None:
    """Serialize a full message payload for realtime events.

    Returns None if the message cannot be serialized (e.g. sender missing);
    clients then fall back to fetching the message via REST.
    """
    try:
        return MessageResponse.from_orm(message).model_dump(mode="json")
    except Exception:  # noqa: BLE001 - events must never break the request
        return None


async def _message_event_payload(
    message: m.Message,
    message_service: "MessageService",
) -> dict[str, Any] | None:
    """Serialize a message payload for realtime events — WITH attachments.

    Chat clients replace their local row wholesale when the event for it
    lands (upsert keyed by id), so a payload without ``attachments`` blanks
    attachment-only messages the moment the event arrives ("the file upload
    ended up blank"). Uses the same batch loader as the list endpoint.
    Never raises — events must not break the request.
    """
    payload = _message_payload(message)
    if payload is None:
        return None
    try:
        att_map = await _attachments_map(message_service, [message])
        payload["attachments"] = att_map.get(str(message.id), [])
    except Exception:  # noqa: BLE001 - events must never break the request
        pass
    return payload


async def _attachments_map(message_service: MessageService, messages: list[m.Message]) -> dict[str, list[dict]]:
    """F4: batch-load attachments for messages → {message_id: [public dicts]}."""
    ids = [str(msg.id) for msg in messages]
    if not ids:
        return {}
    from sqlalchemy import select

    from app.domain.files.services import AttachmentService

    svc = AttachmentService(session=message_service.repository.session)
    rows = (
        (
            await svc.repository.session.execute(
                select(m.Attachment).where(m.Attachment.message_id.in_(ids)).order_by(m.Attachment.created_at)
            )
        )
        .scalars()
        .all()
    )
    out: dict[str, list[dict]] = {}
    for row in rows:
        out.setdefault(str(row.message_id), []).append(svc.to_public(row))
    return out
