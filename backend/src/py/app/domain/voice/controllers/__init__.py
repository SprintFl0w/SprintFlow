"""Voice→task pipeline (ROADMAP §4.4).

A LiveKit Agents worker (taresh18/livekit-parakeet plugin → achetronic/parakeet
ASR server, see docs/PARAKEET.md) records room audio per participant and POSTS
transcript batches here. Batches append to a live ``topic_type='transcript'``
doc topic (same pattern as sprint scope docs); on ``final=true`` an SAQ job
summarizes the transcript through the Sprinty LLM path and turns action items
into real topics.

**Transcription is OPT-IN (2026-09):** a meeting place (sprint topic / DM)
carries ``topic.transcription_enabled`` (default False). The caller flips it
from the call dock's CC button (``POST /api/transcripts/toggle``). Three
layers enforce the default-off:

1. the join token only embeds the sf-transcriber agent dispatch when the
   flag is on (``calls/services.mint_token``) — no flag, no worker in the room;
2. the worker checks ``GET /api/voice/transcription/state`` before joining
   (``deploy/voice/worker.py`` entrypoint);
3. this ingestion endpoint acks batches for disabled places WITHOUT filing
   a doc / relaying / summarizing.

User-facing transcript actions (summarize / action items / convert to task)
live in :class:`TranscriptController` at ``/api/transcripts/*`` — NOT under
``/api/voice/*``, which is excluded from JWT auth (the ingestion endpoint
self-authenticates via the transcriber bot's API key).
"""

from __future__ import annotations

import contextlib
import json
import logging
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import UUID

from litestar import Controller, Request, Response, get, post
from litestar.channels import ChannelsPlugin
from litestar.datastructures import UploadFile
from litestar.enums import RequestEncodingType
from litestar.params import Body, Parameter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.domain.calls.services import parse_room
from app.domain.dms.services import DM_TOPIC_TYPE
from app.domain.voice.service import (
    LEGACY_TRANSCRIPT_PREFIX,
    TRANSCRIPT_TOPIC_TYPE,
    authorize_meeting_place,
    is_lobby_room,
    is_transcript_topic,
    meeting_label,
    resolve_meeting_topic,
    resolve_transcript_doc,
    store_recording_attachment,
    topic_created_event,
)
from app.domain.voice.stt import model_for_language
from app.domain.webhooks.controllers import _envelope, _error, parse_basic_auth
from app.domain.webhooks.deps import provide_webhook_bot_service
from app.domain.webhooks.service import (
    WebhookBotService,
    WebhookError,
    verify_signature,
)

logger = logging.getLogger(__name__)

# Backwards-compatible aliases — the shared bodies live in voice.service so
# the recording transcription job uses the exact same logic.
_is_lobby_room = is_lobby_room
_meeting_label = meeting_label
_resolve_meeting_topic = resolve_meeting_topic
_resolve_transcript_doc = resolve_transcript_doc


class VoiceController(Controller):
    """Transcript ingestion for the voice→task pipeline (bot-authenticated)."""

    tags = ["Voice"]
    path = "/api/voice"
    dependencies = {
        "webhook_bot_service": provide_webhook_bot_service,
    }

    @get(
        operation_id="GetVoiceTranscriptionState",
        path="/transcription/state",
        status_code=200,
    )
    async def transcription_state(
        self,
        request: Request,
        db_session: AsyncSession,
        webhook_bot_service: WebhookBotService,
        room: Annotated[str, Parameter(query="room")] = "",
    ) -> dict | Response[dict]:
        """Whether transcription is enabled for a room (worker pre-join check).

        Same bot auth as the ingestion endpoint. Rooms without a meeting
        binding are "disabled" — transcription is opt-in per meeting place.
        """
        api_key = request.query_params.get("api_key") or parse_basic_auth(request.headers.get("authorization"))[1]
        if api_key is None:
            return _error("Missing API key", 401)
        try:
            await webhook_bot_service.authenticate(
                api_key,
                username=parse_basic_auth(request.headers.get("authorization"))[0],
            )
        except WebhookError as exc:
            return _error(str(exc.detail), exc.status_code)

        # LOBBIES TRANSCRIBE TOO (2026-10 user ask): resolve_meeting_topic
        # maps `sf-stream-*` rooms to the stream's lobby topic, whose own
        # opt-in flag / language apply. (The old lobby hard-veto is gone.)
        meeting = await _resolve_meeting_topic(db_session, topic_id=None, room=room)
        if meeting is None:
            return {"result": "success", "enabled": False, "reason": "no meeting binding"}
        language = str(getattr(meeting, "transcription_language", "") or "")
        return {
            "result": "success",
            "enabled": bool(getattr(meeting, "transcription_enabled", False)),
            "topic_id": str(meeting.id),
            # WHICH language this place transcribes in — the worker maps it
            # to the audio.cpp model (stt_model) when configured; empty =
            # default (whisper-large-v3, English).
            "language": language,
            "stt_model": model_for_language(language),
        }

    @post(path="/transcript", operation_id="IngestVoiceTranscript", status_code=200)
    async def ingest_transcript(
        self,
        request: Request,
        channels: ChannelsPlugin,
        db_session: AsyncSession,
        webhook_bot_service: WebhookBotService,
        task_queues: Any = None,
    ) -> Response[dict]:
        """Append transcript segments to the meeting's live transcript topic.

        Auth mirrors external webhooks: HTTP Basic ``bot-email:api-key`` or
        ``?api_key=`` — the transcriber worker runs as a registered webhook
        bot. Body::

            {
              "room": "sf-topic-<uuid>",
              "segments": [{"speaker": "Alice", "text": "..."}],
              "final": false                   # true -> enqueue summarize job
            }

        OPT-IN: batches for places without ``transcription_enabled`` are
        acknowledged cleanly (2xx) and dropped.
        """
        raw = await request.body()
        basic_user, basic_password = parse_basic_auth(request.headers.get("authorization"))
        api_key = request.query_params.get("api_key") or basic_password
        if api_key is None:
            return _error("Missing API key", 401)
        try:
            bot = await webhook_bot_service.authenticate(api_key, username=basic_user)
            # safe read — an undecryptable signing secret (SECRET_KEY
            # changed since registration) skips verification instead of
            # 500ing; the API-key hash still authenticates the caller
            signing_secret = await webhook_bot_service.get_signing_secret(bot)
            if signing_secret and not verify_signature(signing_secret, raw, request.headers):
                return _error("Invalid webhook signature", 401)

            try:
                body = json.loads(raw or b"{}")
            except json.JSONDecodeError:
                return _error("Request body must be a JSON object", 400)
            if not isinstance(body, dict):
                return _error("Request body must be a JSON object", 400)

            room = str(body.get("room") or "").strip()[:120]
            segments = body.get("segments") or []
            if not room or not isinstance(segments, list) or not segments:
                return _error("room and a non-empty segments array are required", 400)

            # LOBBY rooms resolve to the stream's lobby topic (2026-10 user
            # ask — lobbies transcribe through the same opt-in gate below).
            final = bool(body.get("final"))
            topic_id = body.get("topic_id") or None

            # ── OPT-IN GATE ─────────────────────────────────────────
            # Transcription is disabled by default: batches for places
            # that never opted in are acknowledged without filing.
            meeting_topic = await _resolve_meeting_topic(db_session, topic_id=topic_id, room=room)
            if meeting_topic is None:
                return _envelope(
                    "success",
                    "no meeting place bound to this room — transcription is opt-in",
                    200,
                )
            if not getattr(meeting_topic, "transcription_enabled", False):
                return _envelope("success", "transcription is disabled for this meeting", 200)

            resolved = await _resolve_transcript_doc(db_session, meeting_topic=meeting_topic)
            if resolved is None:
                return _error("meeting stream could not be resolved", 400)
            topic, stream = resolved

            event_segments = [
                {"speaker": str(seg.get("speaker") or "Unknown"), "text": str(seg.get("text") or "").strip()}
                for seg in segments
                if str(seg.get("text") or "").strip()
            ]
            lines = [f"**{seg['speaker']}:** {seg['text']}" for seg in event_segments]
            if not lines:
                return _envelope("success", "nothing to append", 200)

            stamp = datetime.now(UTC).strftime("%H:%M")
            message = m.Message(
                topic_id=str(topic.id),
                sender_id=bot.user_id,
                sender_type="bot",
                content=f"🎙️ `{stamp}` " + "  \n".join(lines),
            )
            db_session.add(message)
            topic.last_activity_at = datetime.now(UTC)
            await db_session.flush()
            await db_session.commit()

            stream_id_str = str(stream.id)
            event = {
                "type": "transcript.appended",
                "topic_id": str(topic.id),
                "stream_id": stream_id_str,
                "room": room,
                "message_id": str(message.id),
                "at": stamp,
                # the lines themselves — the dock's live transcript panel
                # renders straight from the event (message.created is NOT
                # broadcast for ingested transcripts)
                "segments": event_segments[:50],
                "final": final,
            }
            # broadcast must not break ingestion
            with contextlib.suppress(Exception):
                await channels.wait_published(event, f"topic:{topic.id}")
                # DM PRIVACY: the hidden holder stream reaches superusers /
                # its owner — DM spoken content must never ride it. DM
                # meetings relay onto the DM topic channel (the two
                # participants only) instead of the stream channel.
                if getattr(meeting_topic, "topic_type", "task") == DM_TOPIC_TYPE:
                    await channels.wait_published(event, f"topic:{meeting_topic.id}")
                else:
                    await channels.wait_published(event, f"stream:{stream_id_str}")

            if final:
                queue = task_queues.get("background-tasks") if task_queues is not None else None
                if queue is not None:
                    await queue.enqueue(
                        "voice_summarize_task",
                        topic_id=str(topic.id),
                        stream_id=stream_id_str,
                        room=room,
                        timeout=240,
                    )
                else:
                    logger.warning("voice.finalize_skipped: SAQ queue unavailable")

            return _envelope(
                "success",
                f"appended {len(lines)} segment(s)" + (" — summarizing" if final else ""),
                200,
            )
        except WebhookError as exc:
            return _error(str(exc.detail), exc.status_code)


class TranscriptController(Controller):
    """User-facing transcript actions (JWT-authenticated).

    Mounted at ``/api/transcripts`` — deliberately OUTSIDE ``/api/voice/*``,
    which the JWT auth middleware excludes for the bot-authenticated
    ingestion endpoint.
    """

    tags = ["Voice"]
    path = "/api/transcripts"

    @post(path="/recordings", operation_id="UploadMeetingRecording", status_code=202)
    async def upload_recording(
        self,
        request: Request,
        db_session: AsyncSession,
        current_user: m.User,
        task_queues: Any = None,
        data: Annotated[dict[str, UploadFile], Body(media_type=RequestEncodingType.MULTI_PART)] | None = None,
        topic_id: UUID | None = None,
        room: str = "",
        duration_s: int = 0,
        language: str = "",
    ) -> dict:
        """Upload a finished meeting recording and queue its transcription.

        The dock's record button stops MediaRecorder (mp4 preferred, webm
        fallback), uploads the blob here, and the SAQ
        ``voice_transcribe_recording`` job converts the container to 16 kHz
        mono WAV (ffmpeg), transcribes it through the audio.cpp server
        (whisper-large-v3 — or the BuzzASR/burmese fine-tune when the
        meeting place's language is ``my``), files the segments into the
        meeting's transcript doc through the SAME bot-authenticated
        ingestion endpoint (so the live relay + summarize chain run
        unchanged), and posts a notice on failure.

        The recording is stored as a topic-bound attachment (the meeting
        place's file list). Recording a meeting implies transcription
        consent — the job flips ``transcription_enabled`` on so the
        ingestion gate never silently drops it.
        """
        from litestar.exceptions import HTTPException, NotFoundException

        from app.domain.voice.service import (
            RECORDING_MIMES,
            resolve_meeting_topic,
            store_recording_attachment,
        )

        upload = (data or {}).get("file")
        if upload is None:
            raise HTTPException(status_code=400, detail="Missing 'file' part.")
        if topic_id is None:
            raise HTTPException(status_code=400, detail="topic_id is required.")

        meeting = await db_session.get(m.Topic, str(topic_id))
        if meeting is None:
            raise NotFoundException(detail="Topic not found.")
        await authorize_meeting_place(db_session, meeting, current_user)
        resolved_room = room or f"sf-topic-{meeting.id}"
        # LOBBY rooms are recordable too (2026-10 user ask): the lobby topic
        # resolved from the room IS the meeting place — the old hard veto is
        # gone and the recording files under the lobby chat like any other
        # meeting place.

        mime = (upload.content_type or "").split(";")[0].strip().lower()
        if mime and mime not in RECORDING_MIMES and not mime.startswith("video/") and not mime.startswith("audio/"):
            raise HTTPException(status_code=415, detail=f"Unsupported recording type: {mime or 'unknown'}")

        payload = await upload.read()
        if not payload:
            raise HTTPException(status_code=400, detail="Empty recording.")
        filename = upload.filename or f"meeting-recording.{ 'mp4' if mime.endswith('mp4') else 'webm' }"
        att = await store_recording_attachment(
            db_session,
            uploader_id=current_user.id,
            topic=meeting,
            filename=filename,
            mime_type=mime or "video/webm",
            data=payload,
            duration_s=int(duration_s or 0),
        )
        # recording a meeting IS transcription consent — the ingestion gate
        # must never silently drop the transcribed segments
        meeting.transcription_enabled = True
        await db_session.commit()

        queue = task_queues.get("background-tasks") if task_queues is not None else None
        if queue is not None:
            await queue.enqueue(
                "voice_transcribe_recording",
                attachment_id=str(att.id),
                topic_id=str(meeting.id),
                room=resolved_room,
                language=str(language or getattr(meeting, "transcription_language", "") or ""),
                timeout=7200,
            )
        else:
            logger.warning("voice.recording_queue_skipped: SAQ queue unavailable")
        return {
            "attachment_id": str(att.id),
            "topic_id": str(meeting.id),
            "status": "queued",
        }

    @post(path="/language", operation_id="SetTranscriptionLanguage", status_code=200)
    async def set_language(
        self,
        channels: ChannelsPlugin,
        db_session: AsyncSession,
        current_user: m.User,
        data: dict,
    ) -> dict:
        """Set the transcription language for a meeting place (sprint
        topic/DM).

        Body: ``{"topic_id": "...", "language": "my"}`` — a Whisper code.
        Empty string resets to the default (whisper-large-v3, English).
        Persists on the topic so future calls, the sf-transcriber worker's
        state check AND the recording pipeline all pick it up; broadcasts
        ``transcription.language_changed`` so open docks update live.
        """
        from app.domain.calls.services import room_for_topic

        topic_id = str((data or {}).get("topic_id") or "").strip()
        language = str((data or {}).get("language") or "").strip().lower()
        if not topic_id:
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="topic_id is required.")
        if len(language) > 12 or (language and not language.replace("-", "").isalpha()):
            raise HTTPException(status_code=400, detail="language must be a Whisper language code.")
        topic = await db_session.get(m.Topic, topic_id)
        if topic is None:
            from litestar.exceptions import NotFoundException

            raise NotFoundException(detail="Topic not found.")
        await authorize_meeting_place(db_session, topic, current_user)

        topic.transcription_language = language
        await db_session.commit()

        event = {
            "type": "transcription.language_changed",
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
            "room": room_for_topic(str(topic.id)),
            "language": language,
            "stt_model": model_for_language(language),
            "updated_by": str(current_user.id),
        }
        with contextlib.suppress(Exception):
            await channels.wait_published(event, f"topic:{topic.id}")
            if getattr(topic, "topic_type", "task") != DM_TOPIC_TYPE:
                await channels.wait_published(event, f"stream:{topic.stream_id}")
        return {
            "topic_id": str(topic.id),
            "transcription_language": language,
            "stt_model": model_for_language(language),
        }

    @post(path="/toggle", operation_id="ToggleTranscription", status_code=200)
    async def toggle_transcription(
        self,
        channels: ChannelsPlugin,
        db_session: AsyncSession,
        current_user: m.User,
        data: dict,
    ) -> dict:
        """Turn transcription ON/OFF for a meeting place (sprint topic/DM).

        Body: ``{"topic_id": "...", "enabled": true}``. Default is OFF —
        the call dock's CC button calls this. Persists on the topic, so the
        choice holds for future calls in the same place, and broadcasts
        ``transcription.toggled`` on the topic + stream channels so every
        open dock updates live.
        """
        from app.domain.calls.services import room_for_topic

        topic_id = str((data or {}).get("topic_id") or "").strip()
        enabled = bool((data or {}).get("enabled"))
        if not topic_id:
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="topic_id is required.")
        topic = await db_session.get(m.Topic, topic_id)
        if topic is None:
            from litestar.exceptions import NotFoundException

            raise NotFoundException(detail="Topic not found.")
        await authorize_meeting_place(db_session, topic, current_user)

        topic.transcription_enabled = enabled
        await db_session.commit()

        event = {
            "type": "transcription.toggled",
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
            "room": room_for_topic(str(topic.id)),
            "enabled": enabled,
            "updated_by": str(current_user.id),
        }
        # broadcast must not break the toggle
        with contextlib.suppress(Exception):
            await channels.wait_published(event, f"topic:{topic.id}")
            # DM PRIVACY: never put DM call events on the hidden holder
            # stream channel (superusers / its owner listen there) — the
            # topic channel above already reaches exactly the two
            # participants.
            if getattr(topic, "topic_type", "task") != DM_TOPIC_TYPE:
                await channels.wait_published(event, f"stream:{topic.stream_id}")
        return {
            "topic_id": str(topic.id),
            "transcription_enabled": enabled,
        }

    @post(path="/{topic_id:uuid}/summarize", operation_id="SummarizeTranscript", status_code=200)
    async def summarize(
        self,
        channels: ChannelsPlugin,
        db_session: AsyncSession,
        current_user: m.User,
        topic_id: UUID,
    ) -> dict:
        """Summarize a transcript doc NOW and post the summary into it."""
        from app.domain.bots.services import BotService
        from app.domain.voice.service import (
            build_transcript_text,
            fallback_summary_payload,
            format_summary_message,
            summarize_with_llm,
        )

        doc = await db_session.get(m.Topic, str(topic_id))
        if doc is None:
            from litestar.exceptions import NotFoundException

            raise NotFoundException(detail="Transcript not found.")
        if not is_transcript_topic(doc):
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="Not a meeting transcript.")
        await authorize_meeting_place(db_session, doc, current_user)

        transcript = await build_transcript_text(db_session, doc)
        if not transcript.strip():
            return {"status": "empty", "summary": None}

        payload = await summarize_with_llm(transcript) or fallback_summary_payload(transcript)
        content = format_summary_message(str(doc.subject), payload)
        message = await BotService(session=db_session).post_message(doc.id, content, channels=channels)
        return {
            "status": "ok",
            "summary": payload.get("summary"),
            "decisions": payload.get("decisions") or [],
            "action_items": payload.get("action_items") or [],
            "message_id": str(message.id) if message is not None else None,
        }

    @post(path="/{topic_id:uuid}/action-items", operation_id="TranscriptActionItems", status_code=200)
    async def action_items(
        self,
        channels: ChannelsPlugin,
        db_session: AsyncSession,
        current_user: m.User,
        topic_id: UUID,
    ) -> dict:
        """Convert a transcript's action items into real task topics.

        The LLM extracts action items from the transcript (same structured
        prompt as the end-of-meeting job); one task topic is created per
        item, each linked back to this transcript doc, and a result line is
        posted into the transcript thread.
        """
        from sqlalchemy import select

        from app.domain.bots.services import BotService
        from app.domain.voice.service import (
            build_transcript_text,
            create_action_item_topics,
            fallback_summary_payload,
            summarize_with_llm,
        )

        doc = await db_session.get(m.Topic, str(topic_id))
        if doc is None:
            from litestar.exceptions import NotFoundException

            raise NotFoundException(detail="Transcript not found.")
        if not is_transcript_topic(doc):
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="Not a meeting transcript.")
        await authorize_meeting_place(db_session, doc, current_user)

        stream = await db_session.get(m.Stream, doc.stream_id)
        transcript = await build_transcript_text(db_session, doc)
        if not transcript.strip() or stream is None:
            return {"status": "empty", "created": []}

        payload = await summarize_with_llm(transcript) or fallback_summary_payload(transcript)
        created = await create_action_item_topics(
            db_session,
            stream=stream,
            doc=doc,
            items=payload.get("action_items") or [],
            bot_user_id=doc.reporter_id,
            source_label=str(doc.subject),
        )
        await db_session.commit()

        for topic in created:
            # fan-out is best-effort
            with contextlib.suppress(Exception):
                await channels.wait_published(topic_created_event(topic), f"stream:{stream.id}")

        result_lines = ["🎯 **Action items**"] + [
            f"→ task: **[{t.subject}](/streams/{stream.id}/topics/{t.id})**" for t in created
        ]
        if not created:
            result_lines.append("_No action items found in this transcript._")
        await BotService(session=db_session).post_message(doc.id, "\n".join(result_lines), channels=channels)
        return {
            "status": "ok",
            "created": [{"id": str(t.id), "subject": t.subject, "stream_id": str(t.stream_id)} for t in created],
        }

    @post(path="/{topic_id:uuid}/convert", operation_id="ConvertTranscriptToTask", status_code=200)
    async def convert_to_task(
        self,
        channels: ChannelsPlugin,
        db_session: AsyncSession,
        current_user: m.User,
        topic_id: UUID,
    ) -> dict:
        """Convert a transcript doc into a real task topic (board-visible).

        The thread (transcript messages) stays intact — the doc simply
        becomes a ``task`` so it appears on the stream's taskboard and
        sidebar, ready to assign/schedule like any other topic.
        """
        doc = await db_session.get(m.Topic, str(topic_id))
        if doc is None:
            from litestar.exceptions import NotFoundException

            raise NotFoundException(detail="Transcript not found.")
        if not is_transcript_topic(doc):
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="Not a meeting transcript.")
        await authorize_meeting_place(db_session, doc, current_user)

        was_transcript = doc.topic_type == TRANSCRIPT_TOPIC_TYPE
        doc.topic_type = "task"
        await db_session.commit()

        event = {
            "type": "topic.updated",
            "topic_id": str(doc.id),
            "stream_id": str(doc.stream_id),
            "field": "topic_type",
            "old_value": TRANSCRIPT_TOPIC_TYPE if was_transcript else "doc",
            "new_value": "task",
            "updated_by": str(current_user.id),
        }
        # fan-out is best-effort
        with contextlib.suppress(Exception):
            await channels.wait_published(event, f"topic:{doc.id}")
            await channels.wait_published(event, f"stream:{doc.stream_id}")
        return {
            "topic_id": str(doc.id),
            "topic_type": "task",
            "subject": doc.subject,
            "stream_id": str(doc.stream_id),
        }
