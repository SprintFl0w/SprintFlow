"""Sprinty file tools — ATTACH files to replies/tasks/messages and MOVE
messages between topics (2026-11).

Complements the xberg document readers in ``_doc_tools.py``: Sprinty could
already READ any attachment it can see; these tools let it SEND files back
(re-attach them to its reply, put them on a task's file list, decorate an
existing message) and relocate chat messages. Everything is visibility-
scoped through the requester's authority — an attachment the requester
cannot read is skipped with a note, never an error that leaks existence.
"""

from __future__ import annotations

import uuid as _uuid_mod

from litestar.exceptions import HTTPException

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _as_pk, _can_see_topic
from app.domain.bots.agent.tools._shared import _publish_event, _resolve_topic

# ── shared loading (fail closed) ───────────────────────────────────────


def _normalize_ids(attachment_ids: list[str] | str | None) -> list[str]:
    """Accept a list, one id, or a comma/space-separated string of ids."""
    if attachment_ids is None:
        return []
    if isinstance(attachment_ids, str):
        attachment_ids = attachment_ids.replace(",", " ").split()
    return [str(a).strip() for a in attachment_ids if str(a).strip()]


async def _load_readable_attachments(
    ctx: AgentContext, requester: m.User, attachment_ids: list[str] | str | None
) -> tuple[list[m.Attachment], list[str]]:
    """Resolve attachment ids to rows the requester may actually read.

    Returns (readable_rows, skipped_ids). An id that is missing OR unreadable
    is skipped — the summary never distinguishes the two, so a stranger
    probing ids cannot confirm existence (DM house style, fail closed).
    """
    from app.domain.files.visibility import attachment_readable

    readable: list[m.Attachment] = []
    skipped: list[str] = []
    for raw in _normalize_ids(attachment_ids):
        # A malformed id is treated like a missing one: skipped with a note,
        # never fed to a UUID column (asyncpg DataError) and never resolved
        # into a "not found" that confirms anything about real ids.
        try:
            pk = _uuid_mod.UUID(raw)
        except (ValueError, AttributeError, TypeError):
            skipped.append(raw)
            continue
        att = await ctx.session.get(m.Attachment, pk)
        if att is None or not await attachment_readable(ctx.session, att, requester):
            skipped.append(raw)
            continue
        readable.append(att)
    return readable, skipped


def _skip_note(skipped: list[str]) -> str:
    """A fail-closed note about skipped ids (no missing-vs-unreadable split)."""
    if not skipped:
        return ""
    return f" Skipped {len(skipped)} id(s) — not found or not readable: {', '.join(f'`{s}`' for s in skipped)}."


# ── tool: attach_files ─────────────────────────────────────────────────


async def tool_attach_files(
    ctx: AgentContext,
    attachment_ids: list[str],
    target: str = "reply",
    topic_id: str | None = None,
    message_id: str | None = None,
) -> str:
    """Attach files Sprinty can see to a reply, a task's file list, or an
    existing message.

    - ``target="reply"`` (default): stage the files for YOUR UPCOMING
      REPLY — they are claimed onto the reply when it posts. Ids must be
      validated now (unreadable ones are refused before the run ends).
    - ``target="topic"``: put the files on a TASK's own file list
      (``topic_id`` required — id / short task id like S6-1 / exact subject).
    - ``target="message"``: decorate an EXISTING message (``message_id``
      required — raw UUID). Only the message's sender, a superuser, or
      someone attaching to a BOT's message may do this.
    """
    target = (target or "reply").strip().lower()
    requester = await ctx.session.get(m.User, _as_pk(ctx.requester_id))
    if requester is None:
        return "Requester not found — cannot act."

    readable, skipped = await _load_readable_attachments(ctx, requester, attachment_ids)
    names = ", ".join(att.filename for att in readable) or "none"

    if target == "reply":
        if not readable:
            return f"No readable files to attach.{_skip_note(skipped)}"
        # The claim happens when the reply posts (BotService.post_message
        # → AttachmentService.share_to_message); a retry POPS this list so
        # it can never double-claim. Ids are strings — they ride back
        # through AttachmentService._valid_ids unchanged.
        staged = ctx.notes.setdefault("reply_attachment_ids", [])
        staged.extend(str(att.id) for att in readable)
        return f"{len(readable)} file(s) staged for your reply: {names}.{_skip_note(skipped)}"

    if target == "topic":
        if not topic_id:
            return "Pass topic_id (task id, short id like S6-1, or exact subject) for target='topic'."
        topic = await _resolve_topic(ctx.session, topic_id)
        if topic is None:
            return f"Topic `{topic_id}` not found."
        if not await _can_see_topic(ctx, topic):
            return f"Topic `{topic_id}` not found."
        if not readable:
            return f"No readable files to attach.{_skip_note(skipped)}"
        from app.domain.files.services import AttachmentService

        created = await AttachmentService(session=ctx.session).share_to_topic(
            [str(att.id) for att in readable],
            _as_pk(topic.id),
            _as_pk(requester.id),  # type: ignore[arg-type]
        )
        await ctx.session.commit()
        return f"{len(created)} file(s) attached to **{topic.subject}**'s file list: {names}.{_skip_note(skipped)}"

    if target == "message":
        if not message_id:
            return "Pass message_id (raw UUID) for target='message'."
        try:
            message_pk = _uuid_mod.UUID(str(message_id).strip())
        except (ValueError, AttributeError, TypeError):
            return f"`{message_id}` is not a message UUID."
        # Load with the SERIALIZATION shape (sender + reactions — what
        # MessageResponse.from_orm reads). ``session.get`` does not apply
        # the mapper-level selectins, so building the event payload from a
        # bare get would hit lazy loads (MissingGreenlet) and the event
        # would land without its payload.
        from app.domain.messages.services import MessageService

        message_service = MessageService(session=ctx.session)
        message = await message_service.get_message_for_reactions(message_pk)
        if message is None or message.is_deleted or message.is_first_message or message.sender_type == "system":
            return f"Message `{message_id}` not found or cannot be decorated."
        topic = await ctx.session.get(m.Topic, _as_pk(message.topic_id))
        from app.domain.messages.controllers import topic_visible_for_user

        if topic is None or not await topic_visible_for_user(ctx.session, topic, requester):
            return f"Message `{message_id}` not found or cannot be decorated."
        # Attachable by the sender, a superuser, or onto a BOT's message
        # (Sprinty finishing its own earlier reply, custom bots, …).
        sender_is_bot = bool(message.sender.is_bot)
        if str(message.sender_id) != str(requester.id) and not requester.is_superuser and not sender_is_bot:
            return "You can only attach files to your own messages (or a bot's)."
        if not readable:
            return f"No readable files to attach.{_skip_note(skipped)}"

        from app.domain.files.services import AttachmentService

        created = await AttachmentService(session=ctx.session).share_to_message(
            [str(att.id) for att in readable],
            _as_pk(message.id),
            _as_pk(requester.id),  # type: ignore[arg-type]
        )

        # Serialize BEFORE the commit — post-commit expiry would make the
        # payload builder hit lazy loads (MissingGreenlet) and the event
        # would land without its payload.
        from app.domain.messages.controllers._shared import _message_event_payload

        payload = await _message_event_payload(message, message_service)
        await ctx.session.commit()

        # Live clients patch rows wholesale from event payloads — an event
        # without the attachments list would blank the row it just landed
        # on. Mirror the controllers' update_message event shape.
        event: dict = {
            "type": "message.edited",
            "message_id": str(message.id),
            "topic_id": str(message.topic_id),
            "stream_id": str(topic.stream_id) if topic.stream_id else None,
            "sender_id": str(message.sender_id),
            "content": message.content,
        }
        if payload is not None:
            event["message"] = payload
            event["attachments"] = payload.get("attachments", [])
        # DM traffic never touches stream channels — same rule as everywhere.
        stream_channel = (
            f"stream:{topic.stream_id}" if topic.stream_id and getattr(topic, "topic_type", "task") != "dm" else None
        )
        await _publish_event(ctx.channels, event, f"topic:{message.topic_id}", stream_channel)
        return f"{len(created)} file(s) attached to message `{str(message.id)[:8]}…`: {names}.{_skip_note(skipped)}"

    return "target must be one of: 'reply' (your upcoming reply), 'topic' (a task's file list), 'message' (an existing message)."


# ── tool: move_message ─────────────────────────────────────────────────


def _tool_http_error(exc: HTTPException) -> str:
    """Readable text for the service's 404/403/400 house exceptions."""
    detail = getattr(exc, "detail", "") or "not possible"
    return str(detail).rstrip(".") + "."


async def tool_move_message(ctx: AgentContext, message_id: str, target: str) -> str:
    """Move one of the requester's chat messages into another topic.

    ``message_id`` is a RAW message UUID (find one via search_messages);
    ``target`` is a topic id, short task id (S6-1) or exact subject. Runs
    with the requester's authority: admins may move anyone's messages,
    members only their own. Topic pins do not follow, and stream pins are
    dropped when the move crosses streams.
    """
    from uuid import UUID

    from app.domain.messages.services import MessageService

    topic = await _resolve_topic(ctx.session, target)
    if topic is None:
        return f"Target topic `{target}` not found (use a topic id, short task id like S6-1, or exact subject)."

    try:
        pk = UUID(str(message_id))
    except (ValueError, AttributeError, TypeError):
        return f"`{message_id}` is not a message UUID — find one via search_messages first."

    service = MessageService(session=ctx.session)
    try:
        result = await service.move_message(
            message_id=pk,
            target_topic_id=topic.id,
            requester_id=ctx.requester_id,  # type: ignore[arg-type]
            is_superuser=ctx.is_admin,
        )
    except HTTPException as exc:
        await ctx.session.rollback()
        return _tool_http_error(exc)
    await ctx.session.commit()
    return (
        f"Moved the message into **{result.target.subject}** "
        f"(task `{result.target.task_id or '—'}`, from {result.source.subject})."
    )
