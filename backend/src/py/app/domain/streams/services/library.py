"""Stream library service — the reading-room shelf (files + links)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import func, select

from app.db import models as m

#: Longest external link accepted on the reading-room shelf.
MAX_LIBRARY_URL_LENGTH = 2048


class StreamLibraryError(ValueError):
    """Raised for invalid library input (bad URL, wrong kind, …)."""


class StreamLibraryService(service.SQLAlchemyAsyncRepositoryService[m.StreamLibraryItem]):
    """CRUD for the stream reading-room shelf."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.StreamLibraryItem]):
        """StreamLibraryItem SQLAlchemy Repository."""

        model_type = m.StreamLibraryItem

    repository_type = Repo

    REVIEW_STATUSES = ("pending", "approved", "changes_requested")

    async def list_for_stream(self, stream_id: UUID) -> list[m.StreamLibraryItem]:
        """Items in display order (position, then newest)."""
        rows = await self.repository.session.execute(
            select(m.StreamLibraryItem)
            .where(m.StreamLibraryItem.stream_id == str(stream_id))
            .order_by(m.StreamLibraryItem.position, m.StreamLibraryItem.created_at.desc())
        )
        return list(rows.scalars().all())

    async def add_file(
        self,
        *,
        stream_id: UUID,
        uploader_id: UUID,
        attachment_id: UUID,
        title: str | None = None,
        description: str | None = None,
    ) -> m.StreamLibraryItem:
        """Shelve an uploaded attachment (already stored with kind='library')."""
        att = await self.repository.session.get(m.Attachment, str(attachment_id))
        if att is None or att.stream_id is None or str(att.stream_id) != str(stream_id):
            msg = "Attachment not found in this stream"
            raise StreamLibraryError(msg)
        if att.kind != "library":
            att.kind = "library"
        next_pos = await self._next_position(stream_id)
        return await self.create(
            {
                "stream_id": str(stream_id),
                "uploader_id": str(uploader_id),
                "kind": "file",
                "attachment_id": str(attachment_id),
                "title": (title or att.filename or "Untitled file").strip()[:255],
                "description": description,
                "position": next_pos,
            }
        )

    async def add_link(
        self,
        *,
        stream_id: UUID,
        uploader_id: UUID,
        url: str,
        title: str | None = None,
        description: str | None = None,
    ) -> m.StreamLibraryItem:
        """Shelve an external link (repo, design, spec, …)."""
        clean = (url or "").strip()
        if not clean.lower().startswith(("http://", "https://")):
            msg = "Only http(s) links can be attached"
            raise StreamLibraryError(msg)
        if len(clean) > MAX_LIBRARY_URL_LENGTH:
            msg = "Link is too long"
            raise StreamLibraryError(msg)
        fallback_title = title or clean.split("//", 1)[-1].split("/", 1)[0] or clean
        next_pos = await self._next_position(stream_id)
        return await self.create(
            {
                "stream_id": str(stream_id),
                "uploader_id": str(uploader_id),
                "kind": "link",
                "url": clean,
                "title": fallback_title.strip()[:255],
                "description": description,
                "position": next_pos,
            }
        )

    async def update_item(
        self,
        item_id: UUID,
        *,
        stream_id: UUID,
        data: dict[str, Any],
        reviewer_id: UUID | None = None,
    ) -> m.StreamLibraryItem:
        """Rename/annotate and/or set the review status (reviewer stamped)."""
        # the AA repository attribute is untyped to mypy — pin the row type here
        item: m.StreamLibraryItem | None = await self.repository.session.get(m.StreamLibraryItem, str(item_id))
        if item is None or str(item.stream_id) != str(stream_id):
            msg = "Library item not found"
            raise StreamLibraryError(msg)
        if data.get("title") is not None:
            item.title = str(data["title"]).strip()[:255] or item.title
        if "description" in data:
            item.description = data["description"]
        status = data.get("review_status")
        if status is not None:
            if status not in self.REVIEW_STATUSES:
                raise StreamLibraryError("review_status must be one of: " + ", ".join(self.REVIEW_STATUSES))
            item.review_status = status
            if reviewer_id is not None:
                item.reviewed_by = reviewer_id
                item.reviewed_at = datetime.now(UTC)
        await self.repository.update(item)
        return item

    async def remove_item(self, item_id: UUID, *, stream_id: UUID) -> m.StreamLibraryItem | None:
        """Delete a shelf row. The file attachment CASCADEs away with it."""
        item: m.StreamLibraryItem | None = await self.repository.session.get(m.StreamLibraryItem, str(item_id))
        if item is None or str(item.stream_id) != str(stream_id):
            return None
        await self.repository.delete(item.id)
        return item

    async def _next_position(self, stream_id: UUID) -> int:
        rows = await self.repository.session.execute(
            select(func.max(m.StreamLibraryItem.position)).where(m.StreamLibraryItem.stream_id == str(stream_id))
        )
        return int(rows.scalar_one() or 0) + 1
