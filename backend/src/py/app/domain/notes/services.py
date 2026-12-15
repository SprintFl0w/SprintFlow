"""Note-topic service and the shared note rules.

A note is ``Topic.topic_type == "note"`` and comes in two flavors:

- **In-stream note** — lives in a normal stream (``reporter`` = creator,
  ``assignee`` NULL). Visible to stream members like any topic, but excluded
  from every TASK surface (topic lists default, board, sprint rollups,
  search) — it surfaces in the stream's NOTES section instead. Task
  semantics (status/priority/progress/assignee/due) do not apply: using any
  task command CONVERTS the note into a task (same stream) and then applies.
- **Self-note** ("Note to self") — ONE private thread per user inside the
  hidden DM host stream (``reporter == assignee == owner``): DM mode. It is
  owner-only on every read/write path (404 for everyone else, mirroring the
  DM privacy rule) and never converts — the DM container has no board for a
  task to land on.

Sprint membership is refused for every note flavor ("Notes are drafts").
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import or_, select

from app.db import models as m

if TYPE_CHECKING:
    from uuid import UUID

    from litestar.channels import ChannelsPlugin
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()

NOTE_TOPIC_TYPE = "note"

#: The one self-note thread per user ("DM to self"). Created on demand by
#: POST /api/notes/self; the sidebar's NOTES section lists it.
SELF_NOTE_SUBJECT = "Note to self"

#: Refusal for task-field edits that arrive on a self-note (PATCH /status/
#: progress/priority/assignee/due, sprint moves). The note stays a note.
NOTE_NOT_A_TASK_MESSAGE = (
    "Note to self is a private draft — status, priority, progress, assignment and sprints do not apply."
)

#: Refusal for sprint membership on ANY note (in-stream included). Converting
#: is the path to a sprint: run a task command, then add the task.
NOTES_CANNOT_SPRINT = "Notes are drafts and cannot be added to a sprint. Convert the note to a task first."

#: Read-only / note-flavored slash commands that do NOT convert a self-note.
#: Mirrors DM_SAFE_SLASH_COMMANDS plus the two edits a private draft allows.
SELF_NOTE_SAFE_SLASH_COMMANDS = frozenset({
    "help",
    "bot_info",
    "list_tasks",
    "list_my",
    "list_projects",
    "title_update",
    "desc_update",
})

#: Slash commands whose execution on an in-stream note CONVERTS it to a task
#: first (the spec: "using any Task commands will convert it to task topic").
#: Sprint commands are deliberately absent — they are refused for notes.
NOTE_CONVERTING_SLASH_COMMANDS = frozenset({
    "task_state",
    "status_update",
    "progress_update",
    "increment_progress",
    "priority_update",
    "assign",
    "unassign",
    "due_date",
    "tags_update",
})


def is_note(topic: object) -> bool:
    """True for any note topic (in-stream or self-note)."""
    return getattr(topic, "topic_type", "task") == NOTE_TOPIC_TYPE


def exclude_self_notes_clause(topic_ref: Any = None) -> Any:
    """SQL clause dropping SELF-NOTE rows from stream-scoped surfaces.

    Stream activity/lobby rollups are stream-scoped, but the hidden DM host
    stream hosts EVERY user's self-note — without this, one participant's
    activity feed would surface other people's private drafts. In-stream
    notes (``assignee IS NULL``) stay included; they belong to their stream.
    """
    ref = topic_ref if topic_ref is not None else m.Topic
    return or_(
        ref.topic_type != NOTE_TOPIC_TYPE,
        ref.assignee_id.is_(None),
        ref.reporter_id != ref.assignee_id,
    )


def is_self_note(topic: object) -> bool:
    """True for the private "Note to self" thread (reporter == assignee).

    In-stream notes always carry ``assignee_id IS NULL`` — the equality can
    only hold for the DM-container flavor, which makes this the structural
    marker every privacy check keys on.
    """
    if not is_note(topic):
        return False
    reporter = getattr(topic, "reporter_id", None)
    assignee = getattr(topic, "assignee_id", None)
    return reporter is not None and assignee is not None and str(reporter) == str(assignee)


def note_visible_for_user(topic: m.Topic | None, user_id: UUID | str) -> bool:
    """The note visibility rule (caller already resolved the topic row).

    Self-notes: owner only. In-stream notes: delegated to the stream guard
    by the caller (same as tasks). Everything else: True.
    """
    if topic is None:
        return False
    if is_self_note(topic):
        return str(topic.reporter_id) == str(user_id)
    return True


class NoteService:
    """Find-or-create the caller's self-note thread."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def find_self_note(self, user_id: UUID | str) -> m.Topic | None:
        """The caller's existing "Note to self" thread, if any."""
        user_id = str(user_id)
        return (
            await self.session.execute(
                select(m.Topic)
                .where(m.Topic.topic_type == NOTE_TOPIC_TYPE)
                .where(m.Topic.reporter_id == user_id)
                .where(m.Topic.assignee_id == user_id)
                .order_by(m.Topic.created_at)
                .limit(1)
            )
        ).scalar_one_or_none()

    async def list_self_notes(self, user_id: UUID | str) -> list[m.Topic]:
        """ALL of the caller's self-note threads (multiple "sections").

        The self-note surface works like Chat-with-Sprinty but with many
        note topics: each "Note to Self" click adds one more. Newest
        activity first so the sidebar's NOTES section reads like a room
        list.
        """
        user_id = str(user_id)
        rows = (
            await self.session.execute(
                select(m.Topic)
                .where(m.Topic.topic_type == NOTE_TOPIC_TYPE)
                .where(m.Topic.reporter_id == user_id)
                .where(m.Topic.assignee_id == user_id)
                .order_by(m.Topic.last_activity_at.desc().nullslast())
                .limit(100)
            )
        ).scalars()
        return list(rows.all())

    async def create_self_note(
        self,
        user_id: UUID | str,
        *,
        subject: str | None = None,
        channels: ChannelsPlugin | None = None,
    ) -> m.Topic:
        """Add one more self-note thread ("section") for the caller.

        Always creates — multiple note topics per user are the product
        (2026-10 revision of the one-thread design). ``subject`` defaults
        to "Note to self"; the owner can rename it (PATCH subject).
        """
        from app.domain.dms.services import DirectMessageService

        # The DM host stream is the private container — reuse its finder so
        # notes and DMs always share one hidden stream.
        dm_service = DirectMessageService(self.session)
        stream = await dm_service._dm_stream(str(user_id))  # noqa: SLF001 — same-house private container helper

        topic = m.Topic(
            stream_id=stream.id,
            subject=(subject or SELF_NOTE_SUBJECT).strip() or SELF_NOTE_SUBJECT,
            topic_type=NOTE_TOPIC_TYPE,
            reporter_id=user_id,
            assignee_id=user_id,
            status="not_started",
            priority="normal",
            progress="empty",
        )
        self.session.add(topic)
        await self.session.flush([topic])
        topic.last_activity_at = topic.created_at
        await self.session.flush()
        await self.session.commit()
        logger.info("note.self_created", topic_id=str(topic.id), user_id=str(user_id))

        # Realtime: the owner's personal channel hears it so an open sidebar
        # grows its NOTES section without a reload (same pattern as dm.created).
        if channels is not None:
            try:
                await channels.wait_published(
                    {
                        "type": "note.created",
                        "topic_id": str(topic.id),
                        "stream_id": str(stream.id),
                        "subject": topic.subject,
                    },
                    f"user:{user_id}",
                )
            except Exception as exc:  # noqa: BLE001 — events must never break requests
                logger.warning("note.created_publish_failed: %r", exc)

        return topic


async def convert_note_to_task(topic: m.Topic) -> dict[str, Any]:
    """Flip an in-stream note into a task (same stream) — the change record.

    Returns the ``{"field": "topic_type", "old_value": "note", "new_value":
    "task"}`` change dict so callers fold it into their existing
    activity/event machinery (PATCH's changes loop, the slash-command
    dispatcher). Does NOT commit and does NOT publish — the caller's flow
    owns both, keeping exactly one activity row and one realtime event.
    """
    old_type = topic.topic_type
    topic.topic_type = "task"
    return {"field": "topic_type", "old_value": old_type, "new_value": "task"}
