"""Attachment service (F4) — upload, attach to message/stream, delete."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import func, select

from app.db import models as m
from app.lib import storage
from app.lib.media_probe import probe_animation, sniff_media_mime

#: Sort floor for shared-file rows whose created_at is somehow NULL.
MIN_SORT_TIME = datetime(1970, 1, 1, tzinfo=UTC)

#: How much of a multipart part the upload path reads before giving up. Sized
#: like the cap itself so an oversized POST is refused on the Nth megabyte
#: instead of being buffered whole.
_READ_CHUNK_BYTES = 1024 * 1024


class _ReadablePart(Protocol):
    """The slice of ``litestar.datastructures.UploadFile`` the reader needs."""

    async def read(self, size: int = -1) -> bytes: ...


async def read_upload_capped(upload: _ReadablePart, max_bytes: int) -> bytes:
    """Read one multipart part, refusing to grow past ``max_bytes``.

    Litestar spools big parts to a temp file, but the handler still pulls them
    into one ``bytes`` object — reading in chunks is what keeps a 2 GB POST from
    buffering whole before the size rule rejects it. ``ValueError`` matches the
    other upload refusals, so the controller answers 400.
    """
    buf = bytearray()
    while True:
        chunk = await upload.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > max_bytes:
            msg = f"File exceeds the {max_bytes // (1024 * 1024)} MB limit"
            raise ValueError(msg)
    return bytes(buf)


class AttachmentService(service.SQLAlchemyAsyncRepositoryService[m.Attachment]):
    """Uploads and ownership for file attachments."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.Attachment]):
        """Attachment SQLAlchemy Repository."""

        model_type = m.Attachment

    repository_type = Repo

    # 150 MB — raised from 50 MB for video uploads (2026-10); WebM
    # conversion is capped separately (see the convert endpoint).
    MAX_FILE_SIZE = 150 * 1024 * 1024
    #: One file per request today (``POST /api/attachments`` takes one part).
    #: Named here so the client stops guessing it (capabilities endpoint).
    MAX_FILES_PER_REQUEST = 1

    #: Client-measured duration ceiling (1 h) for AUDIO rows. Voice notes
    #: report their length from the recorder's own clock — there is no
    #: server-side audio probe — so the wire value is clamped, not trusted
    #: blindly. Preview metadata only; it gates nothing.
    MAX_DURATION_MS = 60 * 60 * 1000

    @classmethod
    def capabilities(cls) -> dict[str, Any]:
        """What the server will accept — the client mirrors THIS, not a literal.

        ``GET /api/attachments/capabilities`` answers with it, so ops can move
        the cap without a frontend deploy (ATTACHMENTS.md §5.6).
        """
        return {
            "max_bytes": cls.MAX_FILE_SIZE,
            "max_files_per_request": cls.MAX_FILES_PER_REQUEST,
            "chunked": False,
            "filename_max_length": 200,
        }

    @staticmethod
    def validate_upload(*, data: bytes, filename: str) -> None:
        """The rules every upload must pass, independent of the database.

        Empty files are refused because they cost a storage key, a row and a
        preview for nothing; the size cap is re-checked here so the service stays
        correct even when a caller hands it bytes directly.
        """
        if not data:
            msg = "File is empty"
            raise ValueError(msg)
        if len(data) > AttachmentService.MAX_FILE_SIZE:
            msg = f"File exceeds the {AttachmentService.MAX_FILE_SIZE // (1024 * 1024)} MB limit"
            raise ValueError(msg)
        if not (filename or "").strip():
            msg = "File has no name"
            raise ValueError(msg)

    @staticmethod
    def _valid_ids(attachment_ids: list[Any]) -> list[str]:
        """Keep only well-formed UUIDs, deduped, capped at the request budget.

        These ids come straight off the wire. Feeding a malformed one into a
        UUID column's ``.in_()`` is an asyncpg DataError — a 500 that takes the
        whole batch with it (the calls domain learned this the hard way), so
        junk is dropped here and never reaches the query.
        """
        out: list[str] = []
        for value in dict.fromkeys(attachment_ids):
            try:
                out.append(str(UUID(str(value))))
            except (ValueError, TypeError):
                continue
        return out[:200]

    async def create_upload(
        self,
        *,
        uploader_id: UUID,
        filename: str,
        mime_type: str,
        data: bytes,
        message_id: UUID | None = None,
        stream_id: UUID | None = None,
        topic_id: UUID | None = None,
        team_id: UUID | None = None,
        width: int | None = None,
        height: int | None = None,
        duration_ms: int | None = None,
    ) -> m.Attachment:
        """Store file bytes and create the attachment row.

        Exactly one owner binds the file immediately; ZERO owners uploads it
        DETACHED — the description composers' pattern (create-topic/stream/
        team modals have no owner id yet): the composer inserts the raw URL
        into the markdown and the create/save call claims the row via
        :meth:`bind_attachments`. Detached rows are readable only by their
        uploader until claimed.

        Upload-time media probing: video containers are sniffed from magic
        bytes (``.webm`` arriving as octet-stream still gets the chat video
        player) and GIF/WebP rows carry ``is_animated``/``duration_ms`` so
        the frontend can honor the animated-content preferences without
        re-downloading anything. AUDIO rows (voice notes) have no server-side
        probe, so a client-measured ``duration_ms`` is accepted for them —
        clamped to a sane range and ignored for every other kind (the image
        probe is the authority there).
        """
        self.validate_upload(data=data, filename=filename)
        owners = [bool(message_id), bool(stream_id), bool(topic_id), bool(team_id)]
        if sum(owners) > 1:
            msg = "At most one of message_id, stream_id, topic_id or team_id is allowed"
            raise ValueError(msg)

        client_duration_ms = duration_ms  # rebound by the probe below
        mime_type = sniff_media_mime(mime_type, data)
        # probe_animation (Pillow frame walk) is sync CPU — keep it OFF the
        # event loop, or a big GIF stalls every request + socket on the
        # worker (unanswered pings → client reconnects → dropped publishes).
        is_animated, duration_ms = await asyncio.to_thread(probe_animation, data, mime_type)

        # Client-measured duration (voice notes, 2026-11): audio rows have no
        # server-side probe, so the recorder's own clock fills the gap. Same
        # trust level as width/height — clamped preview metadata, dropped when
        # absurd, and never applied where the probe already knows better.
        if (
            duration_ms is None
            and client_duration_ms is not None
            and mime_type.startswith("audio/")
            and 0 < client_duration_ms <= self.MAX_DURATION_MS
        ):
            duration_ms = client_duration_ms

        # Declared-dimension sanity (big-dims decision 2026-10): width/height
        # are uploader-claimed and only feed preview boxes, so absurd values
        # are dropped to NULL instead of stored (clients fall back to their
        # decode-measured size). Real photos stay far below the bound.
        if width is not None and not (1 <= width <= 20000):
            width = None
        if height is not None and not (1 <= height <= 20000):
            height = None

        # Save off-loop: a 150 MB write on the loop stalls every request and
        # socket on the worker for the whole write (the "friend needs F5"
        # class of bug — unanswered pings force reconnects, publishes in the
        # reconnect window are dropped).
        key, size = await storage.save_bytes_async(data, filename)
        return await self.create(
            {
                "message_id": str(message_id) if message_id else None,
                "stream_id": str(stream_id) if stream_id else None,
                "topic_id": str(topic_id) if topic_id else None,
                "team_id": str(team_id) if team_id else None,
                "uploader_id": str(uploader_id),
                "filename": storage.sanitize_filename(filename),
                "mime_type": mime_type or "application/octet-stream",
                "size_bytes": size,
                "storage_key": key,
                "width": width,
                "height": height,
                "preview_kind": storage.preview_kind_for(mime_type, filename),
                "is_animated": is_animated,
                "duration_ms": duration_ms,
                # topic-bound rows are the task's own file list, not chat
                "kind": "topic"
                if topic_id
                else ("stream" if stream_id else ("team" if team_id else "message")),
            }
        )

    async def bind_attachments(
        self,
        attachment_ids: list[str],
        *,
        message_id: UUID | None = None,
        stream_id: UUID | None = None,
        topic_id: UUID | None = None,
        team_id: UUID | None = None,
    ) -> list[m.Attachment]:
        """Claim detached uploads onto their owner (create/save paths).

        Description composers (create-topic/stream/team) upload DETACHED
        rows and claim them here. Only rows with NO owner at all are claimed
        — an already-bound row is left untouched (one-owner invariant), so
        replayed/retried saves stay idempotent. Unknown ids are ignored.
        NOTE: the message path is intentionally stricter — see
        :meth:`attach_to_message` — chat uploads bind a stream first and are
        THEN claimed onto the message (the row carries both ids), and only
        rows the SENDER uploaded move.
        """
        import uuid as _uuid

        clean_ids: list[str] = []
        for a in attachment_ids or []:
            if not a:
                continue
            try:
                _uuid.UUID(str(a))
            except (ValueError, AttributeError, TypeError):
                continue
            clean_ids.append(str(a))
        if not clean_ids:
            return []
        rows = (
            (await self.repository.session.execute(select(m.Attachment).where(m.Attachment.id.in_(clean_ids))))
            .scalars()
            .all()
        )
        bound: list[m.Attachment] = []
        for row in rows:
            if row.message_id or row.stream_id or row.topic_id or row.team_id:
                continue
            if message_id is not None:
                row.message_id = str(message_id)
            elif stream_id is not None:
                row.stream_id = str(stream_id)
                row.kind = "stream"
            elif topic_id is not None:
                row.topic_id = str(topic_id)
                row.kind = "topic"
            elif team_id is not None:
                row.team_id = str(team_id)
                row.kind = "team"
            else:
                continue
            bound.append(row)
        if bound:
            await self.repository.session.flush()
        return bound

    async def attach_to_message(
        self, attachment_ids: list[str], message_id: UUID, uploader_id: UUID
    ) -> list[m.Attachment]:
        """Claim detached uploads onto a newly created message.

        Only rows the SENDER uploaded are claimable: message create hands
        ``attachment_ids`` straight off the wire, and without the uploader
        filter one user could re-own another user's staged draft onto their
        own message, exposing it in their thread. Matches the ownership rule
        every other claim surface already holds (``purge_drafts``,
        ``claim_to_topic``).
        """
        clean_ids = self._valid_ids(attachment_ids)
        if not clean_ids:
            return []
        rows = (
            (
                await self.repository.session.execute(
                    select(m.Attachment)
                    .where(m.Attachment.id.in_(clean_ids))
                    .where(m.Attachment.uploader_id == str(uploader_id))
                    .where(m.Attachment.topic_id.is_(None))
                )
            )
            .scalars()
            .all()
        )
        attached: list[m.Attachment] = []
        for row in rows:
            # A row a TASK already owns is content, not a draft — it never
            # rides onto a chat message (claim_to_topic re-owns it onto the
            # task; the detail-panel file list is not a composer).
            if row.message_id is None:
                row.message_id = message_id
                attached.append(row)
        await self.repository.session.flush()
        return attached

    # ── zero-copy sharing (2026-11) ──────────────────────────────────────
    #
    # An Attachment has EXACTLY ONE owner (message_id | stream_id | topic_id
    # | team_id) plus a ``storage_key`` pointing at bytes in app/lib/storage.
    # To attach a file that lives on another message WITHOUT stealing it
    # from its owner and WITHOUT duplicating bytes, we create a NEW row
    # referencing the SAME storage_key. Source rows are never modified.

    async def _share_to(
        self,
        clean_ids: list[str],
        *,
        owner_column: str,
        owner_id: UUID,
        uploader_id: UUID,
        kind: str,
    ) -> list[m.Attachment]:
        """Create one new Attachment row per existing source, sharing bytes.

        The common body of :meth:`share_to_message` / :meth:`share_to_topic`:
        every source row keeps its bytes (same ``storage_key``) and its
        preview metadata; only the owner column, ``uploader_id`` and ``kind``
        differ. Sources are copied, never moved — the original message keeps
        its file.
        """
        sources = (
            (await self.repository.session.execute(select(m.Attachment).where(m.Attachment.id.in_(clean_ids))))
            .scalars()
            .all()
        )
        created: list[m.Attachment] = []
        for source in sources:
            row = m.Attachment(
                uploader_id=str(uploader_id),
                filename=source.filename,
                mime_type=source.mime_type,
                size_bytes=source.size_bytes,
                storage_key=source.storage_key,
                width=source.width,
                height=source.height,
                thumb_key=source.thumb_key,
                preview_kind=source.preview_kind,
                is_animated=source.is_animated,
                duration_ms=source.duration_ms,
                kind=kind,
            )
            setattr(row, owner_column, str(owner_id))
            self.repository.session.add(row)
            created.append(row)
        await self.repository.session.flush()
        return created

    async def share_to_message(self, attachment_ids: list[str], message_id: UUID, uploader_id: UUID) -> list[m.Attachment]:
        """Zero-copy share onto a message: NEW rows, SAME storage_key.

        Sprinty (and any future caller) attaches files that already live
        elsewhere — a message, a task's file list, a stream description —
        to its reply without re-uploading or stealing them from the
        original owner. Every id that resolves to an existing row yields
        one fresh ``kind="message"`` row on the target message; unknown
        ids are ignored. Source rows are NEVER modified.
        """
        clean_ids = self._valid_ids(attachment_ids)
        if not clean_ids:
            return []
        return await self._share_to(clean_ids, owner_column="message_id", owner_id=message_id, uploader_id=uploader_id, kind="message")

    async def share_to_topic(self, attachment_ids: list[str], topic_id: UUID, uploader_id: UUID) -> list[m.Attachment]:
        """Zero-copy share onto a task's own file list (detail panel)."""
        clean_ids = self._valid_ids(attachment_ids)
        if not clean_ids:
            return []
        return await self._share_to(clean_ids, owner_column="topic_id", owner_id=topic_id, uploader_id=uploader_id, kind="topic")

    async def _count_other_references(self, storage_key: str, exclude_id: UUID | None) -> int:
        """How many OTHER attachment rows point at the same stored bytes.

        One extra SELECT that makes byte deletion safe under sharing: with
        two rows referencing one storage_key, deleting the bytes on one row
        removal would corrupt the sibling's file. Autoflush is on, so rows
        created in this session count too (a share that has not committed
        yet still protects its sibling).
        """
        stmt = select(func.count()).select_from(m.Attachment).where(m.Attachment.storage_key == storage_key)
        if exclude_id is not None:
            stmt = stmt.where(m.Attachment.id != str(exclude_id))
        return int((await self.repository.session.execute(stmt)).scalar_one() or 0)

    async def _delete_bytes_if_last_reference(self, att: m.Attachment) -> None:
        """Delete stored bytes ONLY when no other attachment row shares them."""
        if await self._count_other_references(att.storage_key, att.id) == 0:
            # rmtree of a 150 MB payload is a multi-second blocking call — off-loop.
            await storage.delete_file_async(att.storage_key)

    async def list_for_message(self, message_id: UUID) -> list[m.Attachment]:
        return list(
            (
                await self.repository.session.execute(
                    select(m.Attachment)
                    .where(m.Attachment.message_id == str(message_id))
                    .order_by(m.Attachment.created_at)
                )
            )
            .scalars()
            .all()
        )

    async def list_for_topic(self, topic_id: UUID) -> list[m.Attachment]:
        """The task's own file list (detail panel), oldest first."""
        return list(
            (
                await self.repository.session.execute(
                    select(m.Attachment).where(m.Attachment.topic_id == str(topic_id)).order_by(m.Attachment.created_at)
                )
            )
            .scalars()
            .all()
        )

    async def list_for_stream(self, stream_id: UUID) -> list[m.Attachment]:
        """Stream-description attachments.

        Reading-room files (kind="library") are shelved under their own
        library endpoint — they must not pollute the description list.
        """
        return list(
            (
                await self.repository.session.execute(
                    select(m.Attachment)
                    .where(m.Attachment.stream_id == str(stream_id))
                    .where(m.Attachment.kind != "library")
                    .order_by(m.Attachment.created_at)
                )
            )
            .scalars()
            .all()
        )

    async def list_for_team(self, team_id: UUID) -> list[m.Attachment]:
        """Team-description attachments, oldest first."""
        return list(
            (
                await self.repository.session.execute(
                    select(m.Attachment)
                    .where(m.Attachment.team_id == str(team_id))
                    .order_by(m.Attachment.created_at)
                )
            )
            .scalars()
            .all()
        )

    #: Every file kind the reading room's shared-files shelf aggregates.
    SHARED_FILE_KINDS = ("message", "topic", "stream")

    async def list_shared_in_stream(self, stream_id: UUID, limit: int = 500) -> list[dict[str, Any]]:
        """Every file shared across the stream — the reading room's
        "shared files" shelf (2026-11).

        Aggregates the three non-shelf attachment kinds that live in this
        stream:

        - ``message``  — chat uploads, joined through message → topic so the
          authoritative location (not the upload-time stream stamp) decides;
        - ``topic``    — a task's own detail-panel file list;
        - ``stream``   — the stream-description files.

        Library-shelf rows (``kind="library"``) stay exclusive to the library
        endpoint, and DM threads are excluded — DMs share one hidden host
        stream, so its reading room must never pool private conversations'
        files. Rows are decorated with the sharing topic (subject/type) and
        the uploader's display name (one batched query — no N+1), newest
        first, capped at ``limit``.
        """
        session = self.repository.session
        topic_scope = (
            m.Topic.stream_id == str(stream_id),
            m.Topic.topic_type != "dm",
        )

        async def _fetch(stmt: Any) -> list[tuple[m.Attachment, Any, Any, Any]]:
            return (await session.execute(stmt)).all()  # type: ignore[return-value]

        # chat files (incl. lobby) — attachment → message → topic
        message_rows = await _fetch(
            select(m.Attachment, m.Topic.id, m.Topic.subject, m.Topic.topic_type)
            .join(m.Message, m.Attachment.message_id == m.Message.id)
            .join(m.Topic, m.Message.topic_id == m.Topic.id)
            .where(m.Attachment.kind == "message", *topic_scope)
            .order_by(m.Attachment.created_at.desc())
            .limit(limit)
        )
        # task file-list rows — attachment → topic directly
        topic_rows = await _fetch(
            select(m.Attachment, m.Topic.id, m.Topic.subject, m.Topic.topic_type)
            .join(m.Topic, m.Attachment.topic_id == m.Topic.id)
            .where(m.Attachment.kind == "topic", *topic_scope)
            .order_by(m.Attachment.created_at.desc())
            .limit(limit)
        )
        # stream-description files carry no topic context
        stream_rows = (
            (
                await session.execute(
                    select(m.Attachment)
                    .where(m.Attachment.stream_id == str(stream_id), m.Attachment.kind == "stream")
                    .order_by(m.Attachment.created_at.desc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )

        merged: list[tuple[m.Attachment, str | None, str | None, str | None]] = [
            (att, str(topic_id), subject, topic_type)
            for att, topic_id, subject, topic_type in [*message_rows, *topic_rows]
        ]
        # stream-description files carry no sharing topic
        merged.extend((att, None, None, None) for att in stream_rows)

        merged.sort(key=lambda row: row[0].created_at or MIN_SORT_TIME, reverse=True)
        merged = merged[:limit]

        uploader_ids = {str(att.uploader_id) for att, *_ in merged}
        names: dict[str, str | None] = {}
        if uploader_ids:
            from sqlalchemy.orm import noload

            user_rows = await session.execute(
                select(m.User).where(m.User.id.in_(uploader_ids)).options(noload("*"))
            )
            names = {str(u.id): u.name for u in user_rows.scalars().all()}

        return [
            {
                "id": str(att.id),
                "filename": att.filename,
                "mime_type": att.mime_type,
                "preview_kind": att.preview_kind,
                "size_bytes": att.size_bytes,
                "raw_url": f"/api/attachments/{att.id}/raw",
                "uploader_id": str(att.uploader_id),
                "uploader_name": names.get(str(att.uploader_id)),
                "topic_id": topic_id,
                "topic_subject": subject,
                "topic_type": topic_type or "stream",
                "created_at": att.created_at.isoformat() if att.created_at else None,
            }
            for att, topic_id, subject, topic_type in merged
        ]

    async def remove(self, attachment_id: UUID, requester_id: UUID, is_superuser: bool = False) -> None:
        """Delete an attachment (uploader or superuser only).

        Byte deletion is reference-counted (2026-11): a shared ``storage_key``
        may have sibling rows — this row's removal must not corrupt the file
        the siblings still serve. The bytes go away only when this is the
        LAST row referencing them.
        """
        att = await self.get(attachment_id)
        if not is_superuser and str(att.uploader_id) != str(requester_id):
            msg = "Only the uploader can delete this attachment"
            raise PermissionError(msg)
        await self._delete_bytes_if_last_reference(att)
        await self.delete(att.id)

    async def purge_drafts(self, attachment_ids: list[str], requester_id: UUID) -> int:
        """Throw away staged uploads that never became a message (ATT-015).

        Composer surfaces stage a real server row per file, so a draft the user
        abandons (chip removed, thread switched, tab closed mid-draft) leaves a
        row and its bytes behind forever — the orphan source named in
        ATTACHMENTS.md §5.2. This deletes rows that are
        ``uploader == caller`` AND still unclaimed (``message_id IS NULL``): a
        file somebody already sent can never be purged through here, and nobody
        else's rows are ever reachable. Content owned by a TASK (ATT-019's claim
        re-owns staged rows onto one) is never a draft either — a purge that
        raced a save would otherwise delete the task's own file. Returns how
        many rows went.
        """
        clean_ids = self._valid_ids(attachment_ids)
        if not clean_ids:
            return 0
        rows = (
            (
                await self.repository.session.execute(
                    select(m.Attachment)
                    .where(m.Attachment.id.in_(clean_ids))
                    .where(m.Attachment.uploader_id == str(requester_id))
                    .where(m.Attachment.message_id.is_(None))
                    .where(m.Attachment.topic_id.is_(None))
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            await self._delete_bytes_if_last_reference(row)
            await self.delete(row.id)
        return len(rows)

    async def claim_to_topic(
        self,
        attachment_ids: list[str],
        topic_id: UUID,
        requester_id: UUID,
    ) -> list[m.Attachment]:
        """Hand the caller's OWN staged uploads to a task (ATT-019).

        Create/edit-topic surfaces stage files exactly like the composers — on
        the stream — because the topic may not exist yet (docs/ATTACHMENTS.md
        §5.3 named that orphan). Saving re-owns those rows onto the topic:
        only rows that are the caller's own, have no message yet and belong
        to no topic move; a file somebody already sent or attached can never
        be re-pointed through here. Ownership rides with the caller, so no
        extra content-permission rule applies — the caller could already have
        dropped these same files in chat.
        """
        clean_ids = self._valid_ids(attachment_ids)
        if not clean_ids:
            return []
        rows = (
            (
                await self.repository.session.execute(
                    select(m.Attachment)
                    .where(m.Attachment.id.in_(clean_ids))
                    .where(m.Attachment.uploader_id == str(requester_id))
                    .where(m.Attachment.message_id.is_(None))
                    .where(m.Attachment.topic_id.is_(None))
                    # A reading-room shelf row is never a draft: re-owning it
                    # onto a task would move the bytes behind a shelf item
                    # somebody else may be reading.
                    .where(m.Attachment.kind != "library")
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            row.stream_id = None  # exactly one owner — the topic owns it now
            row.topic_id = topic_id
            row.kind = "topic"
        await self.repository.session.flush()
        return list(rows)

    def to_public(self, att: m.Attachment, base_url: str = "/api/attachments") -> dict[str, Any]:
        """Serializable shape for responses / WS payloads."""
        return {
            "id": str(att.id),
            "message_id": str(att.message_id) if att.message_id else None,
            "stream_id": str(att.stream_id) if att.stream_id else None,
            "topic_id": str(att.topic_id) if att.topic_id else None,
            "team_id": str(att.team_id) if att.team_id else None,
            "uploader_id": str(att.uploader_id),
            "filename": att.filename,
            "mime_type": att.mime_type,
            "size_bytes": att.size_bytes,
            "width": att.width,
            "height": att.height,
            "preview_kind": att.preview_kind,
            "animated": att.is_animated,
            "duration_ms": att.duration_ms,
            "raw_url": f"{base_url}/{att.id}/raw",
        }
