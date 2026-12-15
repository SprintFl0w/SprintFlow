"""Sprinty document-reading tools (xberg-backed attachments and web URLs)."""

from __future__ import annotations

from app.db import models as m
from app.domain.bots.agent.tools._context import (
    AgentContext,
    _as_pk,
    _can_see_stream,
    _can_see_topic,
    _visible_stream_ids,
)

# ── document reading (xberg) ───────────────────────────────────────────
#
# Sprinty reads documents with xberg (https://docs.xberg.io — 100+ formats:
# PDF, Office, images/scans via OCR, EPUB, email, archives, code, web URLs).
# Every attachment in SprintFlow rides the ``attachment`` table — on a
# MESSAGE (chat in topics/lobbies, DMs, task/doc descriptions) or on a
# STREAM (description files + reading-room library items) — so the tools
# below address exactly those two anchor surfaces, visibility-scoped.


_BYTES_PER_UNIT = 1024


def _human_size(num: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if abs(num) < _BYTES_PER_UNIT or unit == "GB":
            return f"{num:.1f} {unit}" if unit != "B" else f"{int(num)} B"
        num /= _BYTES_PER_UNIT
    return f"{num:.1f} GB"


def _clip_document(text: str, limit: int = 16000) -> str:
    """Length clip that PRESERVES markdown structure (unlike _clip)."""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n[… truncated after {limit} characters — ask for specific sections]"


async def _load_attachment_checked(ctx: AgentContext, attachment_id: str) -> tuple[m.Attachment | None, str]:
    """Load one attachment and enforce the requester's visibility.

    Returns (attachment, error). Message attachments inherit the visibility
    of their message's topic (chat/lobby/DM/task/doc); stream attachments
    the visibility of the stream. A stranger gets "not found" — confirming
    an attachment's existence is a leak (DM house style).
    """

    att = await ctx.session.get(m.Attachment, _as_pk(attachment_id))
    if att is None:
        return None, f"Attachment `{attachment_id}` not found."

    if att.message_id:
        message = await ctx.session.get(m.Message, _as_pk(att.message_id))
        if message is None:
            return None, f"Attachment `{attachment_id}` not found."
        topic = await ctx.session.get(m.Topic, _as_pk(message.topic_id))
        if topic is None or not await _can_see_topic(ctx, topic):
            return None, f"Attachment `{attachment_id}` not found."
        return att, ""

    if att.stream_id:
        from app.domain.dms.services import is_dm_host_stream

        stream = await ctx.session.get(m.Stream, _as_pk(att.stream_id))
        if stream is None or not await _can_see_stream(ctx, stream):
            return None, f"Attachment `{attachment_id}` not found."
        # The hidden DM host container pools every DM's staged drafts onto
        # ONE stream. A host row is readable only by its uploader — mirror,
        # don't fork, the stream list endpoint (docs/ATTACHMENTS.md §2).
        if is_dm_host_stream(stream) and str(att.uploader_id) != str(ctx.requester_id):
            return None, f"Attachment `{attachment_id}` not found."
        return att, ""

    return None, f"Attachment `{attachment_id}` is not attached to anything (detached upload)."


def _attachment_line(att: m.Attachment, *, context: str) -> str:
    where = f" — {context}" if context else ""
    ocr_hint = " (OCR'd when read)" if att.preview_kind in ("image",) else ""
    return (
        f"- `{att.id}` **{att.filename}** — {att.mime_type}, "
        f"{_human_size(att.size_bytes)}, preview `{att.preview_kind}`{ocr_hint}{where}"
    )


async def tool_list_attachments(
    ctx: AgentContext,
    scope: str = "topic",
    topic_id: str | None = None,
    stream_id: str | None = None,
    message_id: str | None = None,
) -> str:
    """List documents Sprinty can read, scoped to what the requester may see.

    scope: "topic" (default — every attachment on the topic's messages,
    which covers chat threads, lobbies, DMs and task/doc descriptions),
    "stream" (stream-description files + reading-room library items), or
    "message" (one message's attachments).
    """
    from sqlalchemy import select

    scope = (scope or "topic").strip().lower()
    await _visible_stream_ids(ctx)

    if scope == "message":
        resolved = str(message_id or "").strip()
        if not resolved:
            return "Pass message_id for scope=message."
        message = await ctx.session.get(m.Message, _as_pk(resolved))
        if message is None:
            return f"Message `{resolved}` not found."
        topic = await ctx.session.get(m.Topic, _as_pk(message.topic_id))
        if topic is None or not await _can_see_topic(ctx, topic):
            return f"Message `{resolved}` not found."
        rows = (
            (
                await ctx.session.execute(
                    select(m.Attachment).where(m.Attachment.message_id == message.id).order_by(m.Attachment.created_at)
                )
            )
            .scalars()
            .all()
        )
        if not rows:
            return "That message has no attachments."
        return "Attachments on this message:\n" + "\n".join(
            _attachment_line(att, context="on this message") for att in rows
        )

    if scope == "stream":
        resolved = str(stream_id or ctx.stream_id or "").strip()
        if not resolved:
            return "Pass stream_id (or ask inside a project) for scope=stream."
        stream = await ctx.session.get(m.Stream, _as_pk(resolved))
        if stream is None or not await _can_see_stream(ctx, stream):
            return "That project is not visible to you (team-restricted)."
        rows = (
            (
                await ctx.session.execute(
                    select(m.Attachment).where(m.Attachment.stream_id == stream.id).order_by(m.Attachment.created_at)
                )
            )
            .scalars()
            .all()
        )
        # The hidden DM host container pools EVERY DM's staged drafts onto one
        # stream; only the requester's own rows are ever listable there — same
        # rule as GET /api/streams/{id}/attachments, admins included.
        from app.domain.dms.services import is_dm_host_stream

        if is_dm_host_stream(stream):
            rows = [att for att in rows if str(att.uploader_id) == str(ctx.requester_id)]
        if not rows:
            return (
                f"No documents are attached to the **{stream.name}** stream (description files or reading-room shelf)."
            )
        return f"Documents on stream **{stream.name}**:\n" + "\n".join(
            _attachment_line(
                att,
                context="reading-room library file" if att.kind == "library" else "stream description",
            )
            for att in rows
        )

    # default: every attachment across the topic's messages (this covers
    # regular chat, the (lobby), DM threads and task/doc descriptions —
    # a topic's description IS its first message)
    resolved_topic = str(topic_id or ctx.topic_id or "").strip()
    if not resolved_topic:
        return "Pass topic_id (or ask inside a conversation) to list its attachments."
    topic = await ctx.session.get(m.Topic, _as_pk(resolved_topic))
    if topic is None or not await _can_see_topic(ctx, topic):
        return "That conversation or task is outside your access."
    pairs = (
        await ctx.session.execute(
            select(m.Attachment, m.Message)
            .join(m.Message, m.Message.id == m.Attachment.message_id)
            .where(m.Message.topic_id == topic.id)
            .order_by(m.Message.created_at, m.Attachment.created_at)
        )
    ).all()
    # ⚠️ was `if not rows:` — `rows` only exists in the message/stream
    # branches, so EVERY topic-scope listing died with UnboundLocalError
    # (execute_tool masked it as "Tool list_attachments crashed: …").
    if not pairs:
        return (
            f"No documents are attached to any message in **{topic.subject}**. "
            "Stream-level files (if any) are a scope=stream call away."
        )
    lines = [f"Documents in **{topic.subject}** (topic `{topic.id}`):"]
    for att, message in pairs:
        context = "description/first message" if message.is_first_message else f"message `{str(message.id)[:8]}…`"
        lines.append(_attachment_line(att, context=context))
    return "\n".join(lines)


async def tool_read_attachment(ctx: AgentContext, attachment_id: str, max_chars: int = 16000) -> str:
    """Read one attachment's CONTENT as markdown via xberg.

    Works for documents attached to any message (topics, lobbies, DMs —
    including messages addressed directly to Sprinty), to task/doc
    descriptions, or to a stream (description files and reading-room
    items). Scanned pages and images are OCR'd automatically.
    """
    from app.lib import storage
    from app.lib import xberg as xberg_lib

    att, error = await _load_attachment_checked(ctx, attachment_id)
    if error:
        return error
    assert att is not None  # noqa: S101 — mypy narrowing; _load_attachment_checked returns (att, error) pairs

    try:
        # agent runs are asyncio tasks on the serving loop — storage reads
        # (object backends pull full bytes) must stay off it
        import asyncio

        payload, _filename = await asyncio.to_thread(storage.read_file, att.storage_key)
    except FileNotFoundError:
        return f"Attachment `{attachment_id}` exists but its file is missing from storage."
    except Exception as exc:  # noqa: BLE001 — storage backend problems
        return f"Could not load `{att.filename}` from storage: {exc}"

    try:
        if isinstance(payload, bytes):
            extraction = await xberg_lib.extract_bytes(payload, att.filename, att.mime_type)
        else:
            extraction = await xberg_lib.extract_path(payload, att.mime_type)
    except xberg_lib.XbergError as exc:
        return f"Could not read `{att.filename}`: {exc}"

    limit = max(2000, min(int(max_chars or 16000), 16000))
    header = (
        f"# {att.filename}\n"
        f"({att.mime_type}, {_human_size(att.size_bytes)}"
        + (", OCR applied" if extraction.ocr_used else "")
        + f", rendered as {extraction.output_format})\n\n"
    )
    body = _clip_document(extraction.content, limit)
    if extraction.warning:
        body = f"_{extraction.warning}_\n\n" + body
    return header + body


async def tool_read_document_url(ctx: AgentContext, url: str, max_chars: int = 16000) -> str:
    """Fetch a PUBLIC web page/document URL and extract its content (xberg).

    Only http(s) URLs on public hosts — internal/private addresses are
    refused. Useful when someone links a spec, RFC, blog post or hosted
    PDF in the conversation.
    """
    from app.lib import xberg as xberg_lib

    try:
        # SSRF guard FIRST — holds even if the extraction backend changes
        url = xberg_lib.assert_public_http_url(url)
        extraction = await xberg_lib.extract_url(url)
    except xberg_lib.XbergError as exc:
        return f"Could not read that URL: {exc}"

    limit = max(2000, min(int(max_chars or 16000), 16000))
    header = f"# {extraction.filename}\n(extracted from `{url}`, rendered as {extraction.output_format})\n\n"
    body = _clip_document(extraction.content, limit)
    if extraction.warning:
        body = f"_{extraction.warning}_\n\n" + body
    return header + body
