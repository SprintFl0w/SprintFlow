"""Attachment controllers (F4): multipart upload + raw streaming + delete.

Attachment conversion is BROWSER-side (2026-10): the composer's staged chips
run GIF→animated-WebP (custom encoder) and video→WebM (WASM ffmpeg)
client-side and upload the result as a new attachment — the server only
stores and serves files.
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

import msgspec
from litestar import Controller, Response, delete, get, post
from litestar.datastructures import UploadFile
from litestar.enums import RequestEncodingType
from litestar.exceptions import HTTPException, NotFoundException
from litestar.params import Body, Parameter
from litestar.response import File
from sqlalchemy import select

from app.db import models as m
from app.domain.files.services import AttachmentService, read_upload_capped
from app.domain.files.visibility import attachment_readable
from app.lib import storage
from app.lib.deps import create_service_provider

provide_attachment_service = create_service_provider(AttachmentService)


class PurgeDraftsPayload(msgspec.Struct):
    """Attachment ids a composer is throwing away (never claimed by a message)."""

    ids: list[str] = []


class ClaimTopicPayload(msgspec.Struct):
    """Staged upload ids to hand to a task on save (ATT-019).

    ``topic_id`` is the required field, so it leads: msgspec refuses a
    required field that follows one with a default.
    """

    topic_id: str
    ids: list[str] = []


class AttachmentController(Controller):
    """Upload and serve attachments with inline previews."""

    tags = ["Attachments"]
    dependencies = {"attachment_service": provide_attachment_service}

    @get(operation_id="AttachmentCapabilities", path="/api/attachments/capabilities")
    async def capabilities(self, attachment_service: AttachmentService) -> dict:
        """What the server accepts — the client mirrors THIS, not a literal.

        Authenticated like every other attachment surface; it leaks nothing but
        the operator's own upload policy (ATTACHMENTS.md §5.6).
        """
        return attachment_service.capabilities()

    @post(operation_id="CreateAttachment", path="/api/attachments")
    async def upload(
        self,
        attachment_service: AttachmentService,
        current_user: m.User,
        data: Annotated[dict[str, UploadFile], Body(media_type=RequestEncodingType.MULTI_PART)],
        message_id: UUID | None = None,
        stream_id: UUID | None = None,
        topic_id: UUID | None = None,
        team_id: UUID | None = None,
        width: int | None = None,
        height: int | None = None,
        duration_ms: int | None = None,
    ) -> dict:
        """Upload a file; attach to a message immediately, bind to a
        stream/topic/team owner, or leave DETACHED (no owner query param) to
        claim later via the owner's create/save call — the description
        composers' pattern (create-topic/stream/team modals have no owner id
        yet). A ``topic_id`` binds the file to the TASK itself (its
        detail-panel file list) — gated by topic visibility, 404 for
        strangers. ``duration_ms`` is the uploader-measured length of an
        AUDIO upload (voice notes — there is no server-side audio probe);
        the service clamps it and applies it to audio rows only.
        """
        session = attachment_service.repository.session
        if topic_id is not None:
            # Same visibility rule as every other topic read/write: a caller
            # who cannot open the topic cannot attach files to it either
            # (DM strangers get 404, never 403).
            topic = await session.get(m.Topic, str(topic_id))
            from app.domain.messages.controllers import topic_visible_for_user

            if not await topic_visible_for_user(session, topic, current_user):
                raise HTTPException(status_code=404, detail="Topic not found")
        if message_id is not None:
            # Attaching by MESSAGE id is as much a write into that thread as
            # posting there: same visibility rule, 404 for strangers. Without
            # it any signed-in user could plant content on an arbitrary
            # message id — including inside someone else's DM.
            from app.domain.messages.controllers import topic_visible_for_user

            message = await session.get(m.Message, str(message_id))
            topic = None if message is None else await session.get(m.Topic, str(message.topic_id))
            if not await topic_visible_for_user(session, topic, current_user):
                raise HTTPException(status_code=404, detail="Message not found")
        if stream_id is not None:
            # A stream-bound upload lands a real row in that stream's list
            # (names are content), so the LIST guard applies to the WRITE too:
            # no access, no planting. Composer staging stays allowed — it
            # happens in containers the user already accesses (a DM host
            # passes via the dm_participant role).
            from app.domain.streams.guards import user_can_access_stream

            stream = await session.get(m.Stream, str(stream_id))
            if stream is None or not await user_can_access_stream(session, current_user, stream):
                raise HTTPException(status_code=404, detail="Stream not found")
        upload = data.get("file")
        if upload is None:
            raise HTTPException(status_code=400, detail="Missing 'file' part")
        # Chunked read: an oversized body is refused on the megabyte that
        # crosses the cap instead of being buffered whole in the worker.
        try:
            payload = await read_upload_capped(upload, attachment_service.MAX_FILE_SIZE)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        try:
            att = await attachment_service.create_upload(
                uploader_id=current_user.id,
                filename=upload.filename or "file",
                mime_type=upload.content_type or "application/octet-stream",
                data=payload,
                message_id=message_id,
                stream_id=stream_id,
                topic_id=topic_id,
                team_id=team_id,
                width=width,
                height=height,
                duration_ms=duration_ms,
            )
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return attachment_service.to_public(att)

    @get(operation_id="GetAttachmentRaw", path="/api/attachments/{attachment_id:uuid}/raw")
    async def raw(
        self,
        attachment_service: AttachmentService,
        current_user: m.User,
        attachment_id: UUID,
        download: bool = False,
    ) -> File | Response:
        """Stream the file (``?download=1`` saves it under its real name).

        ``raw_url`` stays inline-by-default so every existing preview keeps
        working. Types a browser would EXECUTE (HTML, XHTML, JS) never render in
        our origin: they go out as opaque bytes with an attachment disposition,
        and ``nosniff`` stops the viewer from re-guessing a type we did not
        approve. Files are private content, so responses are cache-private.
        """
        try:
            att = await attachment_service.get(attachment_id)
            # Without this, any authenticated user could download any
            # uploaded file — including ones inside someone else's DM.
            if not await attachment_readable(attachment_service.repository.session, att, current_user):
                raise HTTPException(status_code=404, detail="Attachment not found")
        except (NotFoundException, FileNotFoundError) as e:
            raise HTTPException(status_code=404, detail="Attachment not found") from e
        # object-store backends pull full bytes (≤150MB) — off the loop.
        # A missing object is an EXPECTED 404 (the row outlived its bytes —
        # purge, bucket loss), not a server fault: browsers re-request broken
        # <img> URLs on every render, and raising made litestar's exception
        # middleware log a full traceback at ERROR for each retry (journal
        # flood, prod 2026-11). Return a plain 404 instead — same body, no
        # traceback.
        try:
            payload, name = await storage.read_file_async(att.storage_key)
        except (NotFoundException, FileNotFoundError):
            return Response(status_code=404, content={"detail": "Attachment not found"})
        served_mime = storage.inline_mime_for(att.mime_type)
        disposition = storage.content_disposition_for(att.mime_type, download=download)
        headers = {
            "Content-Disposition": f'{disposition}; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private",
        }
        if isinstance(payload, bytes):
            # Object-store backends hand back full bytes (≤ 150 MB upload cap)
            headers["Content-Length"] = str(len(payload))
            return Response(content=payload, media_type=served_mime, headers=headers)
        return File(
            path=payload,
            filename=att.filename,
            media_type=served_mime,
            content_disposition_type=disposition,
            headers=headers,
        )

    @delete(operation_id="DeleteAttachment", path="/api/attachments/{attachment_id:uuid}")
    async def delete_attachment(
        self,
        attachment_service: AttachmentService,
        current_user: m.User,
        attachment_id: UUID,
    ) -> None:
        try:
            await attachment_service.remove(attachment_id, current_user.id, is_superuser=current_user.is_superuser)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e
        except NotFoundException as e:
            raise HTTPException(status_code=404, detail="Attachment not found") from e

    @post(operation_id="PurgeAttachmentDrafts", path="/api/attachments/purge-drafts")
    async def purge_drafts(
        self,
        attachment_service: AttachmentService,
        current_user: m.User,
        data: PurgeDraftsPayload,
    ) -> dict:
        """Discard staged uploads that never became a message (ATT-015).

        Composer chips are real rows the moment they are picked, so a draft the
        user abandons (chip removed, thread switched, tab closed) used to leave
        the row and its bytes behind forever. Only the caller's own UNCLAIMED
        rows can be purged, so this cannot delete a file anyone has already sent.
        """
        ids = [pid for pid in data.ids[:200] if pid]
        deleted = await attachment_service.purge_drafts(ids, current_user.id)
        return {"deleted": deleted}

    @post(operation_id="ClaimTopicAttachments", path="/api/attachments/claim", status_code=200)
    async def claim_topic_attachments(
        self,
        attachment_service: AttachmentService,
        current_user: m.User,
        data: ClaimTopicPayload,
    ) -> dict:
        """Hand the caller's own staged uploads to a task on save (ATT-019).

        The create/edit-task dialog stages exactly like the composers — on the
        stream, because the task it fills may not exist yet. Saving re-owns
        those rows onto the task, closing the abandoned-draft orphan named in
        docs/ATTACHMENTS.md §5.3. Only rows that are the caller's own AND
        claimed by nothing (no message, no topic) move; the topic must be one
        the caller can actually see, so a stranger gets the usual 404 and
        cannot even park files on a private task they cannot open.
        """
        from app.domain.messages.controllers import topic_visible_for_user

        session = attachment_service.repository.session
        try:
            # A malformed id is a stranger's probe, not a lookup: feeding one to
            # the UUID column is an asyncpg DataError (a 500 that confirms the
            # route exists). Fail closed as 404, the house style.
            topic_id = UUID(str(data.topic_id))
        except ValueError:
            raise HTTPException(status_code=404, detail="Topic not found") from None
        topic = await session.get(m.Topic, str(topic_id))
        if topic is None or not await topic_visible_for_user(session, topic, current_user):
            raise HTTPException(status_code=404, detail="Topic not found")
        rows = await attachment_service.claim_to_topic(data.ids, topic.id, current_user.id)
        return {"claimed": len(rows), "ids": [str(row.id) for row in rows]}

    @get(operation_id="ListMessageAttachments", path="/api/messages/{message_id:uuid}/attachments")
    async def list_for_message(
        self,
        attachment_service: AttachmentService,
        current_user: m.User,
        message_id: Annotated[UUID, Parameter(title="Message ID")],
    ) -> list[dict]:
        """Attachments on a message (task description, chat, or doc body)."""
        session = attachment_service.repository.session
        from app.domain.messages.controllers import topic_visible_for_user

        # The attachment list is a message read — same visibility rule, so
        # an outsider cannot even enumerate a DM thread's file names.
        message = await session.get(m.Message, str(message_id))
        topic = None if message is None else await session.get(m.Topic, str(message.topic_id))
        if not await topic_visible_for_user(session, topic, current_user):
            raise HTTPException(status_code=404, detail="Message not found")
        return [attachment_service.to_public(att) for att in await attachment_service.list_for_message(message_id)]

    @get(operation_id="ListTopicAttachments", path="/api/topics/{topic_id:uuid}/attachments")
    async def list_for_topic(
        self,
        attachment_service: AttachmentService,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> list[dict]:
        """The task's own file list (detail panel) — same topic-visibility
        rule as every other topic read (404 for strangers, DMs included).
        """
        session = attachment_service.repository.session
        from app.domain.messages.controllers import topic_visible_for_user

        topic = await session.get(m.Topic, str(topic_id))
        if not await topic_visible_for_user(session, topic, current_user):
            raise HTTPException(status_code=404, detail="Topic not found")
        return [attachment_service.to_public(att) for att in await attachment_service.list_for_topic(topic_id)]

    @get(operation_id="ListStreamAttachments", path="/api/streams/{stream_id:uuid}/attachments")
    async def list_for_stream(
        self,
        attachment_service: AttachmentService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> list[dict]:
        """Stream-description attachments.

        The list path used to have NO guard at all, so any signed-in user could
        enumerate another stream's file names (names are content — message pins
        and description uploads carry real titles). Same fail-closed house rule
        as every other read: a stranger gets 404, never 403. Inside the hidden
        DM container rows all share one stream id, so only their uploader may
        enumerate them.
        """
        from app.domain.dms.services import is_dm_host_stream
        from app.domain.streams.guards import user_can_access_stream

        session = attachment_service.repository.session
        stream = await session.get(m.Stream, str(stream_id))
        if stream is None or not await user_can_access_stream(session, current_user, stream):
            raise HTTPException(status_code=404, detail="Stream not found")
        rows = await attachment_service.list_for_stream(stream_id)
        if is_dm_host_stream(stream):
            rows = [att for att in rows if str(att.uploader_id) == str(current_user.id)]
        return [attachment_service.to_public(att) for att in rows]
