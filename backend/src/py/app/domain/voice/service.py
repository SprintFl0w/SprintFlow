"""Voice→task pipeline service — shared by the SAQ job and REST actions.

The transcript doc is a ``topic_type='transcript'`` topic owned by the
transcriber bot; its messages ARE the transcript (one message per ingested
batch, ``HH:MM **Speaker:** text``). This module holds the pieces both
callers need:

- :func:`build_transcript_text` — the doc's messages as one transcript string,
- :func:`summarize_with_llm` — structured summary via the Sprinty LLM path
  (the same configurable endpoint the agent uses),
- :func:`create_action_item_topics` — one task topic per action item,
  linked back to the transcript doc,
- :func:`authorize_meeting_place` — stream access / DM participant guard.

Used by ``jobs.voice_summarize_task`` (end-of-meeting automatic pass) and by
the REST buttons on the transcript doc (``POST /api/transcripts/{id}/
summarize|action-items|convert``).
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m

if TYPE_CHECKING:
    from uuid import UUID

logger = logging.getLogger(__name__)

MAX_TRANSCRIPT_CHARS = 24000
MAX_ACTION_ITEMS = 8

#: Hard cap for the inline LLM summarize call (button path — the request
#: must return; the SAQ path has no such limit).
SUMMARIZE_TIMEOUT_S = 90

TRANSCRIPT_TOPIC_TYPE = "transcript"
LEGACY_TRANSCRIPT_PREFIX = "Meeting transcript — "


def is_transcript_topic(topic: m.Topic | None) -> bool:
    """True for voice-pipeline transcript docs (new type or legacy prefix)."""
    if topic is None:
        return False
    topic_type = getattr(topic, "topic_type", "")
    if topic_type == TRANSCRIPT_TOPIC_TYPE:
        return True
    # rows created before the type existed carry the naming convention
    subject = getattr(topic, "subject", "") or ""
    return topic_type == "doc" and subject.startswith(LEGACY_TRANSCRIPT_PREFIX)


async def build_transcript_text(db: AsyncSession, doc: m.Topic) -> str:
    """All of the transcript doc's messages as one transcript string."""
    rows = (
        (
            await db.execute(
                select(m.Message)
                .where(m.Message.topic_id == str(doc.id), m.Message.is_deleted.is_(False))
                .order_by(m.Message.created_at.asc())
                .limit(500)
            )
        )
        .scalars()
        .all()
    )
    return "\n".join(msg.content for msg in rows)[-MAX_TRANSCRIPT_CHARS:]


async def summarize_with_llm(transcript: str, *, timeout_s: float = SUMMARIZE_TIMEOUT_S) -> dict | None:
    """Structured meeting summary via the Sprinty LLM path (None when off)."""
    from app.domain.bots.agent.config import load_agent_config
    from app.domain.bots.agent.llm import build_llm_client

    config = load_agent_config()
    client = build_llm_client(config)
    if client is None:
        return None

    prompt = (
        "You are a meeting assistant. Summarize the transcript below.\n"
        "Respond with ONLY a JSON object:\n"
        '{"summary": "2-3 sentence overview", "decisions": ["..."],\n'
        ' "action_items": [{"title": "short imperative task title", "details": "context"}]}\n'
        "Rules: max 6 decisions; max 8 action items; titles must be actionable;\n"
        "if there are no decisions or action items, use empty arrays.\n\n"
        "TRANSCRIPT:\n" + transcript
    )
    try:
        response = await asyncio.wait_for(
            client.complete([{"role": "user", "content": prompt}], tools=[]),
            timeout=timeout_s if timeout_s > 0 else None,
        )
        content = (response.content or "").strip()
        # tolerate fenced JSON
        if content.startswith("```"):
            content = content.strip("`")
            content = content.removeprefix("json")
        parsed = json.loads(content)
    except TimeoutError:
        logger.warning("voice.llm_timeout after %ss", timeout_s)
        return None
    except Exception as exc:  # noqa: BLE001 — fallback digest on any LLM failure
        logger.warning("voice.llm_failed: %s", str(exc)[:200])
        return None
    else:
        return parsed if isinstance(parsed, dict) else None


def fallback_summary_payload(transcript: str) -> dict:
    """Offline digest when the LLM endpoint is unavailable."""
    return {
        "summary": "(LLM endpoint unavailable — raw transcript digest)",
        "decisions": [],
        "action_items": [],
        "digest": transcript[-2000:],
    }


def format_summary_message(doc_label: str, payload: dict) -> str:
    """Markdown summary message (posted into the transcript doc / lobby)."""
    lines = [f"📋 **Meeting summary** — {doc_label}".rstrip(" —")]
    overview = (payload.get("summary") or "").strip()
    if overview:
        lines.append(overview)
    lines.extend(f"✅ **Decision:** {decision}" for decision in (payload.get("decisions") or [])[:6])
    return "\n".join(lines)


async def create_action_item_topics(
    db: AsyncSession,
    *,
    stream: m.Stream,
    doc: m.Topic,
    items: list[dict[str, Any]],
    bot_user_id: UUID | None,
    source_label: str,
) -> list[m.Topic]:
    """Create one task topic per action item, linked back to the doc.

    Mirrors the end-of-meeting job: task rows + a first message pointing at
    the transcript source. Caller commits and broadcasts.
    """
    created: list[m.Topic] = []
    for item in items[:MAX_ACTION_ITEMS]:
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        details = str(item.get("details") or "").strip()
        topic = m.Topic(
            stream_id=str(stream.id),
            subject=title[:140],
            topic_type="task",
            status="not_started",
            priority="normal",
            progress="empty",
            reporter_id=bot_user_id or doc.reporter_id,
            last_activity_at=datetime.now(UTC),
        )
        db.add(topic)
        await db.flush()
        first = m.Message(
            topic_id=str(topic.id),
            sender_id=bot_user_id or doc.reporter_id,
            sender_type="bot",
            content=(
                f"🎙️ Action item from **{source_label}**\n\n{details}\n\n"
                f"Source: [Meeting transcript](/streams/{stream.id}/topics/{doc.id})"
            ),
            is_first_message=True,
        )
        db.add(first)
        await db.flush()
        # str-in-memory preserved verbatim: the UUID column's bind processor
        # coerces it on flush exactly as before.
        topic.first_message_id = cast("UUID | None", str(first.id))
        created.append(topic)
    return created


async def authorize_meeting_place(db: AsyncSession, topic: m.Topic, user: m.User) -> None:
    """Raise when ``user`` may not act on this meeting place / transcript.

    DM topics: participants only. Everything else: stream access.
    """
    from litestar.exceptions import PermissionDeniedException

    from app.domain.dms.services import DM_TOPIC_TYPE
    from app.domain.streams.guards import user_can_access_stream

    if getattr(topic, "topic_type", "") == DM_TOPIC_TYPE:
        if str(topic.reporter_id) != str(user.id) and str(topic.assignee_id) != str(user.id):
            raise PermissionDeniedException(detail="This conversation is private.")
        return
    stream = await db.get(m.Stream, topic.stream_id)
    if stream is None or not await user_can_access_stream(db, user, stream):
        raise PermissionDeniedException(detail="You do not have access to this stream.")


def topic_created_event(topic: m.Topic) -> dict[str, Any]:
    """Minimal ``topic.created`` payload for stream-channel fan-out."""
    return {
        "type": "topic.created",
        "topic_id": str(topic.id),
        "stream_id": str(topic.stream_id),
        "subject": topic.subject,
        "status": topic.status,
        "priority": topic.priority,
        "progress": topic.progress,
        "task_id": topic.task_id,
        "topic_type": topic.topic_type,
    }


# ── meeting-place resolution (shared by the ingestion controller and the
#    recording transcription job) ────────────────────────────────────────

#: Room-name scopes understood by the pipeline (`parse_room` shapes).
ROOM_TOPIC_PREFIX = "sf-topic-"
ROOM_STREAM_PREFIX = "sf-stream-"


def meeting_label(
    room: str,
    *,
    topic: m.Topic | None = None,
    stream: m.Stream | None = None,
) -> str:
    """Human calling-place label for a LiveKit room name.

    `sf-topic-<uuid>` → the meeting topic's subject ("Direct message" for
    DMs — uuid-pair DM subjects are meaningless), `sf-stream-<uuid>` →
    "<stream name> lobby", foreign room names pass through unchanged.
    """
    from app.domain.calls.services import parse_room

    parsed = parse_room(room)
    if parsed is None:
        return room
    scope, _resource_id = parsed
    if scope == "topic":
        if topic is not None and getattr(topic, "topic_type", "") == "lobby":
            # The lobby chat is the meeting place for `sf-stream-*` rooms —
            # its generic "lobby" subject must never leak as the label.
            if stream is not None and stream.name:
                return f"{stream.name} lobby"
            return "Stream lobby"
        if topic is not None and getattr(topic, "topic_type", "task") == "dm":
            return "Direct message"
        if topic is not None and topic.subject:
            return str(topic.subject)
        return "Sprint topic"
    if stream is not None and stream.name:
        return f"{stream.name} lobby"
    return "Stream lobby"


async def resolve_meeting_topic(
    db: AsyncSession,
    *,
    topic_id: str | None,
    room: str,
) -> m.Topic | None:
    """The meeting place a transcript batch / recording belongs to.

    `sf-topic-<uuid>` rooms (sprint topics AND DMs) resolve to that topic;
    `sf-stream-<uuid>` lobby rooms resolve to the stream's LOBBY TOPIC
    (2026-10 user ask — lobbies transcribe/record, the lobby chat is the
    meeting place); an explicit ``topic_id`` wins. Foreign names → None.
    """
    async def _safe_get(model: type, key: str) -> m.Topic | None:
        try:
            return await db.get(model, key)
        except Exception:  # noqa: BLE001 — malformed uuid inside a room name
            return None

    if topic_id:
        candidate = await _safe_get(m.Topic, str(topic_id))
        if candidate is not None:
            return candidate

    from app.domain.calls.services import parse_room

    parsed = parse_room(room)
    if parsed is None:
        return None
    scope, resource_id = parsed
    if scope == "stream":
        # The stream's single lobby chat (created with every stream) is the
        # meeting place for `sf-stream-*` rooms.
        return (
            (
                await db.execute(
                    select(m.Topic).where(
                        m.Topic.stream_id == resource_id,
                        m.Topic.topic_type == "lobby",
                    )
                )
            )
            .scalars()
            .first()
        )
    if scope != "topic":
        return None
    return await _safe_get(m.Topic, resource_id)


def is_lobby_room(room: str) -> bool:
    """Whether ``room`` is a stream-lobby room (`sf-stream-<uuid>`).

    No longer a transcription veto (2026-10 user ask — lobbies transcribe
    and record through their lobby topic); kept as the room-SCOPE check
    the label/tests use.
    """
    from app.domain.calls.services import parse_room

    parsed = parse_room(room)
    return parsed is not None and parsed[0] == "stream"


async def resolve_transcript_doc(
    db: AsyncSession,
    *,
    meeting_topic: m.Topic,
) -> tuple[m.Topic, m.Stream] | None:
    """Find-or-create the meeting's transcript doc in its stream.

    The doc is a ``topic_type='transcript'`` topic named
    ``Meeting transcript — <label>`` (one per calling place), owned by the
    transcriber bot. Legacy rows filed as ``doc`` with the same subject are
    reused so pre-migration meetings keep one thread. Caller commits.
    """
    stream = await db.get(m.Stream, meeting_topic.stream_id)
    if stream is None:
        return None
    label = meeting_label(f"{ROOM_TOPIC_PREFIX}{meeting_topic.id}", topic=meeting_topic, stream=stream)
    subject = f"{LEGACY_TRANSCRIPT_PREFIX}{label}"
    existing = (
        (
            await db.execute(
                select(m.Topic).where(
                    m.Topic.stream_id == str(stream.id),
                    m.Topic.subject == subject,
                    m.Topic.topic_type.in_([TRANSCRIPT_TOPIC_TYPE, "doc"]),
                )
            )
        )
        .scalars()
        .first()
    )
    if existing is not None:
        return existing, stream
    topic = m.Topic(
        stream_id=str(stream.id),
        subject=subject,
        topic_type=TRANSCRIPT_TOPIC_TYPE,
        status="not_started",
        priority="normal",
        progress="empty",
        reporter_id=meeting_topic.reporter_id,
        transcription_enabled=True,  # the doc exists because transcription runs
        last_activity_at=datetime.now(UTC),
    )
    db.add(topic)
    await db.flush()
    return topic, stream


async def append_transcript_segments(
    db: AsyncSession,
    *,
    doc: m.Topic,
    bot_user_id: UUID,
    segments: list[dict[str, Any]],
) -> m.Message | None:
    """File one ingested batch as a transcript-doc message (caller commits).

    Same wire shape the dock's live panel renders from: one message,
    ``🎙️ `HH:MM`` stamp + ``**Speaker:** text`` lines. Returns None when
    nothing usable was passed.
    """
    lines = [f"**{str(seg.get('speaker') or 'Unknown')}:** {str(seg.get('text') or '').strip()}" for seg in segments]
    lines = [line for line in lines if line.split(":** ", 1)[-1].strip()]
    if not lines:
        return None
    stamp = datetime.now(UTC).strftime("%H:%M")
    message = m.Message(
        topic_id=str(doc.id),
        sender_id=bot_user_id,
        sender_type="bot",
        content=f"🎙️ `{stamp}` " + "  \n".join(lines),
    )
    db.add(message)
    doc.last_activity_at = datetime.now(UTC)
    await db.flush()
    return message


# ── meeting recordings (dock record button → upload → SAQ transcribe) ──

#: Recording mime types the dock may produce (MediaRecorder mp4/webm).
RECORDING_MIMES = (
    "video/mp4",
    "video/webm",
    "audio/mp4",
    "audio/webm",
    "video/x-matroska",
    "audio/x-matroska",
)


async def store_recording_attachment(
    db: AsyncSession,
    *,
    uploader_id: UUID,
    topic: m.Topic,
    filename: str,
    mime_type: str,
    data: bytes,
    duration_s: int = 0,
) -> m.Attachment:
    """Store a meeting recording as a topic-bound attachment.

    Mirrors AttachmentService.create_upload but with the RECORDING cap
    (chat's 150 MB is tuned for message files; a 1-2h meeting at the
    dock's bitrate lands well past it) and without the image probing.
    Caller commits.
    """
    from app.lib import storage

    max_bytes = _recording_cap()
    if len(data) > max_bytes:
        from litestar.exceptions import HTTPException

        raise HTTPException(
            status_code=413,
            detail=f"Recording exceeds the {max_bytes // (1024 * 1024)} MB limit.",
        )
    # up to 1.5GB writes must never run on the event loop (request path)
    key, size = await asyncio.to_thread(storage.save_bytes, data, filename)
    att = m.Attachment(
        topic_id=str(topic.id),
        uploader_id=str(uploader_id),
        filename=storage.sanitize_filename(filename),
        mime_type=mime_type or "video/webm",
        size_bytes=size,
        storage_key=key,
        preview_kind=storage.preview_kind_for(mime_type or "video/webm", filename),
        duration_ms=int(duration_s) * 1000 if duration_s else None,
        kind="topic",
    )
    db.add(att)
    await db.flush()
    return att


def _recording_cap() -> int:
    from app.lib.settings import get_settings

    return max(int(get_settings().app.RECORDING_MAX_BYTES), 1024 * 1024)
