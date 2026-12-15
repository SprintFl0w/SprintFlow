"""Note controllers — the "Note to self" threads (DM mode).

Notes created INSIDE a stream go through the regular topic create endpoint
(``POST /api/topics`` with ``topic_type: "note"`` — or the ``/notes <title>``
slash command); this controller owns the private per-user threads:

- ``GET  /api/notes/self`` — ALL of the caller's self-note threads, newest
  activity first (the sidebar's NOTES section boots from this).
- ``POST /api/notes/self`` — add ONE more self-note thread ("add multiple
  sections"); optional ``{"subject": "..."}`` body, defaults to "Note to
  self". Returns the routing ids — the "Note to Self" button calls this,
  then navigates.

Every thread is owner-private (reporter == assignee == caller); the
message/topic read guards enforce the same rule everywhere else.
"""

from __future__ import annotations

from typing import Any

import msgspec
from litestar import Controller, get, post
from litestar.channels import ChannelsPlugin
from litestar.di import Provide

from app.db import models as m
from app.domain.notes.deps import provide_note_service
from app.domain.notes.services import NoteService


class SelfNoteCreate(msgspec.Struct):
    """Body for adding a self-note section (subject optional)."""

    subject: str | None = None


class NoteController(Controller):
    """Self-note ("Note to self") endpoints."""

    tags = ["Notes"]
    path = "/api/notes"
    dependencies = {
        "note_service": Provide(provide_note_service),
    }

    @get(operation_id="ListSelfNotes", path="/self")
    async def list_self_notes(
        self,
        note_service: NoteService,
        current_user: m.User,
    ) -> dict:
        """All of the caller's self-note threads (newest activity first)."""
        topics = await note_service.list_self_notes(current_user.id)
        items = [self._topic_dict(t) for t in topics]
        return {"items": items, "count": len(items)}

    @post(operation_id="CreateSelfNote", path="/self")
    async def create_self_note(
        self,
        note_service: NoteService,
        channels: ChannelsPlugin,
        current_user: m.User,
        data: SelfNoteCreate | None = None,
    ) -> dict:
        """Add one more self-note thread (idempotent-friendly, always new)."""
        subject = (data.subject if data is not None else None) or None
        topic = await note_service.create_self_note(current_user.id, subject=subject, channels=channels)
        return {
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
            "subject": topic.subject,
        }

    @staticmethod
    def _topic_dict(topic: m.Topic) -> dict[str, Any]:
        return {
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
            "subject": topic.subject,
            "topic_type": topic.topic_type,
            "last_activity_at": (topic.last_activity_at.isoformat() if topic.last_activity_at else None),
            "created_at": (topic.created_at.isoformat() if topic.created_at else None),
        }
