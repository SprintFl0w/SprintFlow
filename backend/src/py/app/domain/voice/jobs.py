"""Voice→task summarize job — transcript → decisions → action-item topics.

Runs on ``final=true`` from the transcript ingestion endpoint. Pulls the
meeting's transcript messages, asks the Sprinty LLM (the same configurable
endpoint the agent uses — a local vLLM or any OpenAI-compatible server) for a
structured meeting summary, posts it into the stream, and creates one topic
per action item linked back to the transcript doc.

The heavy lifting lives in ``app.domain.voice.service`` so the transcript
doc's REST buttons (``POST /api/transcripts/{id}/summarize|action-items``)
reuse exactly the same summarize + action-item machinery.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from structlog import get_logger

from app.db import models as m
from app.domain.voice.service import (
    build_transcript_text,
    create_action_item_topics,
    fallback_summary_payload,
    summarize_with_llm,
)

if TYPE_CHECKING:
    from saq.types import Context
    from sqlalchemy.ext.asyncio import AsyncEngine

logger = get_logger()


def _engine() -> AsyncEngine:
    from app.lib.settings import get_settings

    return get_settings().db.get_engine()


async def voice_summarize_task(_: Context, topic_id: str, stream_id: str, room: str) -> dict:
    """Summarize a finished meeting transcript and create action-item topics."""
    from sqlalchemy import select
    from sqlalchemy.ext.asyncio import async_sessionmaker

    session_factory = async_sessionmaker(_engine(), expire_on_commit=False)
    async with session_factory() as session:
        doc = await session.get(m.Topic, str(topic_id))
        stream = await session.get(m.Stream, str(stream_id))
        if doc is None or stream is None:
            return {"status": "missing"}

        transcript = await build_transcript_text(session, doc)
        if not transcript.strip():
            return {"status": "empty"}

        summary_payload = await summarize_with_llm(transcript, timeout_s=0)
        if summary_payload is None:
            # Offline fallback: post the raw digest so the meeting still
            # produces an artifact even without an LLM endpoint.
            summary_payload = fallback_summary_payload(transcript)

        lobby = (
            (
                await session.execute(
                    select(m.Topic).where(m.Topic.stream_id == str(stream.id), m.Topic.topic_type == "lobby")
                )
            )
            .scalars()
            .first()
        )
        target = lobby or doc

        bot_user = doc.reporter_id  # the transcriber bot owns the transcript doc
        items = summary_payload.get("action_items") or []
        created = await create_action_item_topics(
            session,
            stream=stream,
            doc=doc,
            items=items,
            bot_user_id=bot_user,
            source_label=room,
        )
        await session.commit()

        summary_lines = ["📋 **Meeting summary** — " + (summary_payload.get("summary") or "").strip()]
        summary_lines.extend(f"✅ **Decision:** {d}" for d in (summary_payload.get("decisions") or [])[:6])
        posted = m.Message(
            topic_id=str(target.id),
            sender_id=bot_user,
            sender_type="bot",
            content="\n".join(summary_lines)
            + ("\n\n" + "\n".join(f"→ task: **{t.subject}**" for t in created) if created else "")
            + (f"\n\n📝 {summary_payload.get('digest')}" if summary_payload.get("digest") else ""),
        )
        session.add(posted)
        target.last_activity_at = datetime.now(UTC)
        await session.commit()

        await logger.ainfo(
            "voice.summarized",
            topic_id=str(doc.id),
            action_items=len(created),
        )
        return {"status": "ok", "action_items": len(created)}


# ── meeting-recording transcription (dock record button) ────────────────

#: Segments per filed transcript message — a 1h meeting transcribes to a
#: few pages instead of one kilomessage.
SEGMENTS_PER_PAGE = 40


def _voice_ingest_url() -> str:
    from app.lib.settings import get_settings

    return (
        get_settings().app.SPRINTFLOW_VOICE_URL
        or "http://127.0.0.1:8000/api/voice/transcript"
    ).rstrip("/")


def _bot_credentials() -> tuple[str, str]:
    from app.lib.settings import get_settings

    return (
        (get_settings().app.SPRINTFLOW_BOT_EMAIL or "").strip(),
        (get_settings().app.SPRINTFLOW_BOT_API_KEY or "").strip(),
    )


async def _extract_wav_16k_mono(data: bytes) -> bytes:
    """ffmpeg the uploaded container (webm/mp4/mkv/…) to 16 kHz mono WAV —
    the only format audio.cpp accepts (it does not transcode)."""
    import asyncio
    import shutil
    import tempfile

    if shutil.which("ffmpeg") is None:
        msg = "ffmpeg is not installed on this host (see deploy/audiocpp/README.md)"
        raise RuntimeError(msg)
    with tempfile.TemporaryDirectory(prefix="sf-voice-") as tmp:
        src = f"{tmp}/recording"
        dst = f"{tmp}/audio.wav"
        with open(src, "wb") as fh:
            fh.write(data)
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", src, "-vn", "-ac", "1", "-ar", "16000", "-f", "wav", dst,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            msg = f"ffmpeg failed: {stderr.decode(errors='replace')[:300]}"
            raise RuntimeError(msg)
        with open(dst, "rb") as fh:
            return fh.read()


async def _transcriber_bot(session) -> "m.Bot | None":
    """The seeded transcriber bot (authors failure notices)."""
    from sqlalchemy import select

    from app.lib.settings import get_settings

    email = (get_settings().SPRINTFLOW_BOT_EMAIL or "").strip()
    if not email:
        return None
    slug = email.split("@", 1)[0].strip()
    stmt = select(m.Bot).where((m.Bot.slug == slug) | (m.Bot.slug == email))
    try:
        return (await session.execute(stmt)).scalars().first()
    except Exception:  # noqa: BLE001 — notice path must never crash the job
        return None


async def _post_failure_notice(topic_id: str, text: str) -> None:
    """Best-effort bot message telling the meeting place the transcription
    failed — a silent no-op recording is the worst outcome."""
    from datetime import UTC, datetime

    from sqlalchemy import async_sessionmaker

    session_factory = async_sessionmaker(_engine(), expire_on_commit=False)
    try:
        async with session_factory() as session:
            bot = await _transcriber_bot(session)
            if bot is None or bot.user_id is None:
                await logger.awarning("voice.recording_notice_skipped: no transcriber bot")
                return
            topic = await session.get(m.Topic, str(topic_id))
            if topic is None:
                return
            session.add(
                m.Message(
                    topic_id=str(topic.id),
                    sender_id=bot.user_id,
                    sender_type="bot",
                    content=f"⚠️ Meeting-recording transcription failed — {text}",
                )
            )
            topic.last_activity_at = datetime.now(UTC)
            await session.commit()
    except Exception as exc:  # noqa: BLE001 — notice is best-effort
        await logger.awarning("voice.recording_notice_failed: {}", str(exc)[:200])


async def voice_transcribe_recording(
    _: "Context",
    attachment_id: str,
    topic_id: str,
    room: str,
    language: str = "",
    duration_s: int = 0,
) -> dict:
    """Transcribe an uploaded meeting recording through audio.cpp.

    Recording → 16 kHz mono WAV (ffmpeg) → ``POST /v1/audio/transcriptions``
    (whisper-large-v3, or the BuzzASR/burmese fine-tune when the meeting
    place's language is ``my``) → segments filed through the SAME
    bot-authenticated ingestion endpoint the live pipeline uses, with
    ``final=true`` on the last page so the summarize + action-item chain
    runs unchanged. Recording implies transcription consent — the meeting
    place's opt-in flag is turned on before filing.
    """
    from datetime import UTC, datetime

    import httpx
    from sqlalchemy import async_sessionmaker

    from app.domain.voice import stt
    from app.domain.voice.service import resolve_meeting_topic

    session_factory = async_sessionmaker(_engine(), expire_on_commit=False)
    async with session_factory() as session:
        att = await session.get(m.Attachment, str(attachment_id))
        if att is None:
            return {"status": "missing_attachment"}
        meeting = await session.get(m.Topic, str(topic_id))
        if meeting is None:
            return {"status": "missing_topic"}
        resolved = resolve_meeting_topic(session, topic_id=str(topic_id), room=room) or meeting
        lang = (language or getattr(resolved, "transcription_language", "") or "").strip().lower()
        # recording a meeting IS transcription consent — the ingestion gate
        # would otherwise silently drop every segment
        if not getattr(resolved, "transcription_enabled", False):
            resolved.transcription_enabled = True
        await session.commit()

        payload, filename = await _read_attachment_bytes(att)
        if payload is None:
            await _post_failure_notice(str(resolved.id), "the recording file could not be read back from storage.")
            return {"status": "unreadable"}

    try:
        wav = await _extract_wav_16k_mono(payload)
        result = await stt.transcribe_wav(wav, language=lang, filename=filename or "meeting.wav")
    except RuntimeError as exc:
        await _post_failure_notice(str(resolved.id), str(exc)[:400])
        await logger.awarning("voice.recording_transcribe_failed: {}", str(exc)[:200])
        return {"status": "failed", "error": str(exc)[:200]}

    text = (result.get("text") or "").strip()
    segments = result.get("segments") or []
    if not text and not segments:
        # whisper on silence/failed decode returns "" — tell the place, don't file nothing
        await _post_failure_notice(str(resolved.id), "no speech was recognized in the recording.")
        return {"status": "empty"}

    # page the transcript: one message per SEGMENTS_PER_PAGE segments
    pages: list[list[dict]] = []
    if segments:
        for i in range(0, len(segments), SEGMENTS_PER_PAGE):
            pages.append(
                [{"speaker": "Recording", "text": str(seg.get("text") or "").strip()} for seg in segments[i : i + SEGMENTS_PER_PAGE] if str(seg.get("text") or "").strip()]
            )
    else:
        pages = [[{"speaker": "Meeting recording", "text": text}]]
    pages = [p for p in pages if p]
    if not pages:
        return {"status": "empty"}

    bot_email, bot_key = _bot_credentials()
    if not bot_email or not bot_key:
        await _post_failure_notice(
            str(resolved.id),
            "transcriber bot credentials (SPRINTFLOW_BOT_EMAIL / SPRINTFLOW_BOT_API_KEY) are missing from the backend .env.",
        )
        return {"status": "unconfigured"}

    headers = {
        "Content-Type": "application/json",
        "Authorization": "Basic " + __import__("base64").b64encode(f"{bot_email}:{bot_key}".encode()).decode(),
    }
    # mirror the ingestion endpoint's optional webhook signature — an
    # operator-rotated signing secret must not 401 the job's posts
    secret = await _bot_signing_secret()
    delivered = 0
    async with httpx.AsyncClient(timeout=60.0) as client:
        for index, page in enumerate(pages):
            body = {
                "room": room,
                "topic_id": str(resolved.id),
                "segments": page,
                "final": index == len(pages) - 1,
            }
            raw = __import__("json").dumps(body).encode()
            send_headers = dict(headers)
            if secret:
                import hashlib
                import hmac

                send_headers["X-Hub-Signature-256"] = "sha256=" + hmac.new(
                    secret.encode(), raw, hashlib.sha256
                ).hexdigest()
            resp = await client.post(_voice_ingest_url(), content=raw, headers=send_headers)
            if resp.status_code == 200:
                delivered += 1
            else:
                await logger.awarning(
                    "voice.recording_ingest_failed status={} body={}",
                    resp.status_code,
                    resp.text[:200],
                )
    await logger.ainfo(
        "voice.recording_transcribed",
        topic_id=str(resolved.id),
        language=lang or "en",
        model=stt.model_for_language(lang),
        pages=delivered,
        duration_s=duration_s,
        at=datetime.now(UTC).isoformat(),
    )
    return {"status": "ok", "pages": delivered, "language": lang or "en"}


async def _read_attachment_bytes(att: "m.Attachment") -> tuple[bytes | None, str]:
    """Attachment payload as bytes — local paths are streamed, object
    backends return bytes. None on any read failure."""
    import asyncio

    from app.lib import storage

    try:
        resolved = await asyncio.to_thread(storage.read_file, att.storage_key)
    except FileNotFoundError:
        return None, att.filename
    except Exception as exc:  # noqa: BLE001 — surfaced via the failure notice
        await logger.awarning("voice.recording_read_failed: {}", str(exc)[:200])
        return None, att.filename
    path_or_bytes, filename = resolved
    if isinstance(path_or_bytes, bytes):
        return path_or_bytes, filename
    try:
        return await asyncio.to_thread(path_or_bytes.read_bytes), filename
    except OSError as exc:
        await logger.awarning("voice.recording_read_failed: {}", str(exc)[:200])
        return None, filename


async def _bot_signing_secret() -> str | None:
    """The transcriber bot's webhook signing secret (None when absent or
    unauthenticated — the API-key check still authenticates the job)."""
    from sqlalchemy import async_sessionmaker

    from app.domain.webhooks.service import WebhookBotService

    bot_email, bot_key = _bot_credentials()
    if not bot_email or not bot_key:
        return None
    session_factory = async_sessionmaker(_engine(), expire_on_commit=False)
    try:
        async with session_factory() as session:
            service = WebhookBotService(session=session)
            bot = await service.authenticate(bot_key, username=bot_email)
            return await service.get_signing_secret(bot)
    except Exception:  # noqa: BLE001 — verification is optional
        return None
