"""Stream library controllers — the reading-room shelf (files + links)."""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Annotated, cast
from uuid import UUID

from litestar import Controller, delete, get, patch, post
from litestar.channels import ChannelsPlugin
from litestar.datastructures import UploadFile
from litestar.enums import RequestEncodingType
from litestar.exceptions import HTTPException
from litestar.params import Body, Parameter

from app.db import models as m
from app.domain.files.services import AttachmentService, read_upload_capped
from app.domain.streams.deps import provide_library_service
from app.domain.streams.schemas import LibraryItemResponse, LibraryItemUpdate, LibraryLinkCreate
from app.domain.streams.services.library import StreamLibraryError, StreamLibraryService
from app.lib.deps import create_service_provider

if TYPE_CHECKING:
    from app.domain.messages.services import MessageService

provide_attachment_service = create_service_provider(AttachmentService)


class StreamLibraryController(Controller):
    """Add files/links to a stream's reading room and review them."""

    tags = ["Streams"]
    dependencies = {
        "library_service": provide_library_service,
        "attachment_service": provide_attachment_service,
    }

    async def _accessible_stream(
        self,
        library_service: StreamLibraryService,
        current_user: m.User,
        stream_id: UUID,
    ) -> m.Stream:
        """Stream the caller may see, else 404.

        Library titles/descriptions are free-form member content, so the
        shelf is no more readable than the stream it belongs to.
        """
        from app.domain.streams.guards import user_can_access_stream

        session = library_service.repository.session
        # the AA repository attribute is untyped to mypy — pin the row type here
        stream: m.Stream | None = await session.get(m.Stream, str(stream_id))
        if stream is None or not await user_can_access_stream(session, current_user, stream):
            raise HTTPException(status_code=404, detail="Stream not found")
        return stream

    @staticmethod
    def _to_response(
        item: m.StreamLibraryItem,
        attachment_service: AttachmentService,
        users: dict[str, m.User],
    ) -> LibraryItemResponse:
        reviewer = users.get(str(item.reviewed_by)) if item.reviewed_by else None
        uploader = users.get(str(item.uploader_id))
        att = (
            attachment_service.to_public(item.attachment)
            if item.kind == "file" and item.attachment is not None
            else None
        )
        return LibraryItemResponse(
            id=str(item.id),
            stream_id=str(item.stream_id),
            kind=item.kind,
            title=item.title,
            description=item.description,
            url=item.url,
            attachment=att,
            review_status=item.review_status,
            reviewed_by=str(item.reviewed_by) if item.reviewed_by else None,
            reviewed_by_name=reviewer.name if reviewer else None,
            reviewed_at=item.reviewed_at.isoformat() if item.reviewed_at else None,
            uploader_id=str(item.uploader_id),
            uploader_name=uploader.name if uploader else None,
            position=item.position,
            created_at=item.created_at.isoformat() if item.created_at else None,
        )

    async def _load_users(
        self,
        library_service: StreamLibraryService,
        items: list[m.StreamLibraryItem],
    ) -> dict[str, m.User]:
        """Batch user names for the page's rows (no N+1)."""
        ids = {str(item.uploader_id) for item in items}
        ids |= {str(item.reviewed_by) for item in items if item.reviewed_by}
        if not ids:
            return {}
        from sqlalchemy import select
        from sqlalchemy.orm import noload

        rows = await library_service.repository.session.execute(
            select(m.User).where(m.User.id.in_(ids)).options(noload("*"))
        )
        return {str(u.id): u for u in rows.scalars().all()}

    @get(operation_id="ListStreamLibrary", path="/api/streams/{stream_id:uuid}/library")
    async def list_library(
        self,
        library_service: StreamLibraryService,
        attachment_service: AttachmentService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> list[LibraryItemResponse]:
        """The stream's shelved files and links, in display order."""
        await self._accessible_stream(library_service, current_user, stream_id)
        items = await library_service.list_for_stream(stream_id)
        users = await self._load_users(library_service, items)
        return [self._to_response(item, attachment_service, users) for item in items]

    @post(
        operation_id="AddStreamLibraryFile",
        path="/api/streams/{stream_id:uuid}/library/files",
    )
    async def add_file(
        self,
        channels: ChannelsPlugin,
        library_service: StreamLibraryService,
        attachment_service: AttachmentService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: Annotated[dict[str, UploadFile], Body(media_type=RequestEncodingType.MULTI_PART)],
        title: str | None = None,
        description: str | None = None,
    ) -> LibraryItemResponse:
        """Upload a file straight onto the stream's reading-room shelf."""
        await self._accessible_stream(library_service, current_user, stream_id)
        upload = data.get("file")
        if upload is None:
            raise HTTPException(status_code=400, detail="Missing 'file' part")
        try:
            # Capped read, same as POST /api/attachments — an oversized shelf
            # upload is refused mid-stream instead of buffered whole.
            payload = await read_upload_capped(upload, attachment_service.MAX_FILE_SIZE)
            att = await attachment_service.create_upload(
                uploader_id=current_user.id,
                filename=upload.filename or "file",
                mime_type=upload.content_type or "application/octet-stream",
                data=payload,
                stream_id=stream_id,
            )
            # Reading-room files are their own category — the stream
            # description attachment list must not show them.
            att.kind = "library"
            item = await library_service.add_file(
                stream_id=stream_id,
                uploader_id=current_user.id,
                attachment_id=att.id,
                title=title,
                description=description,
            )
        except StreamLibraryError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        await self._notify(channels, library_service, stream_id, "added", item)
        users = await self._load_users(library_service, [item])
        return self._to_response(item, attachment_service, users)

    @post(operation_id="AddStreamLibraryLink", path="/api/streams/{stream_id:uuid}/library/links")
    async def add_link(
        self,
        channels: ChannelsPlugin,
        library_service: StreamLibraryService,
        attachment_service: AttachmentService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: LibraryLinkCreate,
    ) -> LibraryItemResponse:
        """Attach an external link (repo, design, spec, …) to the stream."""
        await self._accessible_stream(library_service, current_user, stream_id)
        try:
            item = await library_service.add_link(
                stream_id=stream_id,
                uploader_id=current_user.id,
                url=data.url,
                title=data.title,
                description=data.description,
            )
        except StreamLibraryError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        await self._notify(channels, library_service, stream_id, "added", item)
        users = await self._load_users(library_service, [item])
        return self._to_response(item, attachment_service, users)

    @patch(operation_id="UpdateStreamLibraryItem", path="/api/streams/{stream_id:uuid}/library/{item_id:uuid}")
    async def update_item(
        self,
        channels: ChannelsPlugin,
        library_service: StreamLibraryService,
        attachment_service: AttachmentService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        item_id: Annotated[UUID, Parameter(title="Library item ID")],
        data: LibraryItemUpdate,
    ) -> LibraryItemResponse:
        """Rename/annotate a shelf item or set its review status."""
        await self._accessible_stream(library_service, current_user, stream_id)
        import msgspec

        updates = {k: v for k, v in msgspec.to_builtins(data).items() if v is not None}
        try:
            item = await library_service.update_item(
                item_id,
                stream_id=stream_id,
                data=updates,
                reviewer_id=current_user.id if updates.get("review_status") else None,
            )
        except StreamLibraryError as e:
            raise HTTPException(status_code=404 if "not found" in str(e).lower() else 400, detail=str(e)) from e
        await self._notify(channels, library_service, stream_id, "updated", item)
        users = await self._load_users(library_service, [item])
        return self._to_response(item, attachment_service, users)

    @delete(
        operation_id="RemoveStreamLibraryItem",
        path="/api/streams/{stream_id:uuid}/library/{item_id:uuid}",
        status_code=200,
    )
    async def remove_item(
        self,
        channels: ChannelsPlugin,
        library_service: StreamLibraryService,
        attachment_service: AttachmentService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        item_id: Annotated[UUID, Parameter(title="Library item ID")],
    ) -> dict:
        """Remove a shelf item (uploader, stream owner, or superuser)."""
        stream = await self._accessible_stream(library_service, current_user, stream_id)
        existing = await library_service.repository.session.get(m.StreamLibraryItem, str(item_id))
        if existing is None or str(existing.stream_id) != str(stream_id):
            raise HTTPException(status_code=404, detail="Library item not found")
        allowed = (
            current_user.is_superuser
            or str(existing.uploader_id) == str(current_user.id)
            or (stream.owner_id is not None and str(stream.owner_id) == str(current_user.id))
        )
        if not allowed:
            raise HTTPException(status_code=403, detail="Only the uploader or the stream owner can remove this item")
        await library_service.remove_item(item_id, stream_id=stream_id)
        await self._notify(channels, library_service, stream_id, "removed", existing)
        return {"removed": True, "id": str(item_id)}

    async def _notify(
        self,
        channels: ChannelsPlugin,
        library_service: StreamLibraryService,
        stream_id: UUID,
        action: str,
        item: m.StreamLibraryItem,
    ) -> None:
        """Realtime nudge so open reading rooms refresh (best-effort)."""
        with contextlib.suppress(Exception):  # events must never break requests
            await channels.wait_published(
                {
                    "type": "stream.library_changed",
                    "stream_id": str(stream_id),
                    "action": action,
                    "item_id": str(item.id),
                    "kind": item.kind,
                },
                channels=f"stream:{stream_id}",
            )

    # ────────────────────────────────────────────────────────────────────
    # Reading room: every file SHARED in the stream (chat, task file lists,
    # description) — the "all documents shared in the stream" shelf.
    # ────────────────────────────────────────────────────────────────────
    @get(operation_id="ListStreamSharedFiles", path="/api/streams/{stream_id:uuid}/shared-files")
    async def list_shared_files(
        self,
        library_service: StreamLibraryService,
        attachment_service: AttachmentService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> list[dict]:
        """Every file shared across this stream, newest first.

        Chat uploads (any topic of the stream, lobby included), a task's own
        detail-panel file list and the stream-description files — one shelf
        so nothing shared in the stream is unreadable from the reading room.
        Decorated with the sharing topic and uploader name; download still
        goes through the per-attachment visibility-checked ``/raw`` endpoint.
        """
        await self._accessible_stream(library_service, current_user, stream_id)
        return await attachment_service.list_shared_in_stream(stream_id)

    # ────────────────────────────────────────────────────────────────────
    # Reading room: the caller's SAVED messages for this stream.
    # ────────────────────────────────────────────────────────────────────
    @get(operation_id="ListStreamSavedMessages", path="/api/streams/{stream_id:uuid}/saved")
    async def list_stream_saved(
        self,
        library_service: StreamLibraryService,
        attachment_service: AttachmentService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """The caller's saved messages that live in this stream, newest save first.

        Saves are stream-scoped by default (``saved_item.stream_id``); legacy
        NULL-context rows still resolve through the message → topic join so
        nothing disappears. DM containment: inside the hidden host stream a
        caller only ever sees their own threads' saves.
        """
        await self._accessible_stream(library_service, current_user, stream_id)
        from sqlalchemy import func, or_, select

        limit = max(1, min(limit, 200))
        offset = max(0, offset)
        session = library_service.repository.session
        stmt = (
            select(
                m.SavedItem,
                m.Message,
                m.Topic.subject.label("topic_subject"),
                m.Topic.topic_type.label("topic_type"),
                m.User.name.label("sender_name"),
            )
            .join(m.Message, m.SavedItem.message_id == m.Message.id)
            .join(m.Topic, m.Message.topic_id == m.Topic.id)
            .join(m.User, m.Message.sender_id == m.User.id)
            .where(
                m.SavedItem.user_id == str(current_user.id),
                m.Topic.stream_id == str(stream_id),
                # DM privacy — never surface another pair's private saves
                or_(
                    m.Topic.topic_type != "dm",
                    m.Topic.reporter_id == str(current_user.id),
                    m.Topic.assignee_id == str(current_user.id),
                ),
            )
            .order_by(m.SavedItem.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await session.execute(stmt)).all()
        total = (
            await session.execute(
                select(func.count())
                .select_from(m.SavedItem)
                .join(m.Message, m.SavedItem.message_id == m.Message.id)
                .join(m.Topic, m.Message.topic_id == m.Topic.id)
                .where(
                    m.SavedItem.user_id == str(current_user.id),
                    m.Topic.stream_id == str(stream_id),
                    or_(
                        m.Topic.topic_type != "dm",
                        m.Topic.reporter_id == str(current_user.id),
                        m.Topic.assignee_id == str(current_user.id),
                    ),
                )
            )
        ).scalar_one()

        items: list[dict] = []
        messages = [msg for _saved, msg, *_ in rows]
        attachments_map: dict[str, list[dict]] = {}
        if messages:
            from app.domain.messages.controllers import _attachments_map

            # _attachments_map only reads .repository.session; same cast as
            # streams/controllers/_activity.py uses for the topic service
            attachments_map = await _attachments_map(cast("MessageService", attachment_service), messages)
        for saved, msg, topic_subject, topic_type, sender_name in rows:
            items.append(
                {
                    "id": str(saved.id),
                    "message_id": str(msg.id),
                    "topic_id": str(msg.topic_id),
                    "topic_subject": topic_subject,
                    "topic_type": topic_type,
                    "stream_id": str(saved.stream_id) if saved.stream_id else str(stream_id),
                    "sender_id": str(msg.sender_id),
                    "sender_name": sender_name,
                    "content": msg.content,
                    "created_at": msg.created_at.isoformat() if msg.created_at else None,
                    "saved_at": saved.created_at.isoformat() if saved.created_at else None,
                    "attachments": attachments_map.get(str(msg.id), []),
                }
            )
        return {"items": items, "total": int(total), "limit": limit, "offset": offset}
