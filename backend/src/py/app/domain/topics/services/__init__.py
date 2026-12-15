"""Topic service for SprintFlow."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID

from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import func, select

from app.db import models as m
from app.domain.topics.services.read_state import TopicReadStateService
from app.lib.utils.emoji_parser import extract_task_from_topic_subject

__all__ = (
    "SIMPLE_NOT_A_TASK_MESSAGE",
    "SIMPLE_TASK_REFUSING_SLASH_COMMANDS",
    "SIMPLE_TOPIC_TYPE",
    "TopicReadStateService",
    "TopicService",
)

if TYPE_CHECKING:
    from app.domain.topics.schemas import TopicCreate, TopicUpdate


from app.lib.utils.emoji_parser import (
    normalize_priority,
    normalize_progress,
    normalize_status,
)

SIMPLE_TOPIC_TYPE = "simple"

#: Refusal for task-field edits that arrive on a simple topic (PATCH
#: status/priority/progress/assignee/due, sprint moves, task slash
#: commands). Simple topics are plain chat threads: they never convert
#: (unlike notes) and never carry task semantics.
SIMPLE_NOT_A_TASK_MESSAGE = (
    "Simple topics are chat threads — status, priority, progress, assignment, due dates and sprints do not apply."
)

#: Slash commands that mutate the CURRENT topic's task metadata (the same
#: set that converts notes) plus sprint membership. All refused on simple
#: topics — read-only lists, help, /task (a NEW task in the stream) and
#: title/description edits still pass.
SIMPLE_TASK_REFUSING_SLASH_COMMANDS = frozenset({
    "task_state",
    "status_update",
    "progress_update",
    "increment_progress",
    "priority_update",
    "assign",
    "unassign",
    "due_date",
    "tags_update",
    "sprint_join",
    "sprint_leave",
    "sprint_start",
})


class TopicService(service.SQLAlchemyAsyncRepositoryService[m.Topic]):
    """Service for topic (task) operations."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.Topic]):
        """Topic SQLAlchemy Repository."""

        model_type = m.Topic

    repository_type = Repo

    async def create(  # type: ignore[override]  # AA base takes generic data/kwargs; our callers always pass (TopicCreate, sender_id)
        self,
        data: TopicCreate,
        sender_id: UUID,
    ) -> m.Topic:
        """Create a new topic (with optional first message)."""
        from app.lib.utils.stream_statuses import default_status_for_stream, resolve_status_input

        # Stream moderation (2026-12): a muted/timed-out or banned sender
        # cannot create topics in the stream (reading is never revoked, but
        # every write is). Superusers and bots are exempt — the policy
        # evaluator returns early for them. Single chokepoint: the HTTP
        # controller AND internal callers (Sprinty tools, webhooks) all ride
        # this, so a muted user cannot bypass a mute via an agent tool.
        from app.domain.moderation.policy import enforce_stream_post_allowed
        from app.lib.utils.pk import coerce_pk

        sender = await self.repository.session.get(m.User, coerce_pk(sender_id))
        if sender is not None:
            await enforce_stream_post_allowed(self.repository.session, sender, data.stream_id)

        # ⭐ Simple streams (2026-10) only carry simple chat topics — no
        # task topics and no docs (docs are sprint-hub infra; sprints do
        # not exist in simple mode). Notes stay allowed (drafts, not PM);
        # transcripts/lobbies/DMs keep their own rules upstream. A missing
        # stream row falls through to the pre-existing FK failure. ValueError
        # is this service's established validation contract (the custom
        # workflow rejection rides it): the controller 400s with the
        # message, the /task command posts ⚠️ into chat, the agent tool
        # answers "Task rejected: …".
        if (data.topic_type or "task") in ("task", "doc"):
            stream_row = await self.repository.session.get(m.Stream, str(data.stream_id))
            if stream_row is not None and getattr(stream_row, "mode", "project") == "simple":
                raise ValueError("This is a Simple stream — only simple topics can be created here.")
            # Edition template (2026-12): the Vanilla org admits simple
            # topics ONLY (its streams are simple-only, but this keeps the
            # rule honest for pre-existing project streams and for internal
            # callers that bypass the stream row). Notes, lobbies, DMs and
            # transcripts keep their own rules above/below.
            from app.lib.templates import template_is_vanilla

            if await template_is_vanilla(self.repository.session):
                raise ValueError("The workspace edition is Vanilla — only simple topics are allowed.")

        # ⭐ Simple topics are only allowed where the stream opts in — the
        # same rule the controller enforces, mirrored here so INTERNAL
        # callers (the Sprinty agent tools, future integrations) cannot
        # bypass it. The hidden DM host stream refuses outright. A missing
        # stream row falls through to the pre-existing FK failure. The
        # assignee forced-NULL below already covers the no-task-metadata
        # half of the controller guard.
        if (data.topic_type or "task") == SIMPLE_TOPIC_TYPE:
            simple_stream = await self.repository.session.get(m.Stream, str(data.stream_id))
            if simple_stream is not None:
                from app.domain.dms.services import is_dm_host_stream

                if is_dm_host_stream(simple_stream) or not (
                    getattr(simple_stream, "mode", "project") == "simple"
                    or getattr(simple_stream, "allow_simple_topics", False)
                ):
                    raise ValueError("Simple topics are not enabled on this stream.")

        # Extract task metadata from subject
        parsed = extract_task_from_topic_subject(data.subject)
        # Notes and simple topics are not tasks — no task metadata is parsed
        # from the subject and assignment never applies (status keeps the
        # stream default). Notes may later CONVERT via task commands; simple
        # topics never do (guards upstream refuse instead).
        if (data.topic_type or "task") in ("note", SIMPLE_TOPIC_TYPE):
            parsed = None
            data.assignee_id = None

        # Build topic data (canonical values only).
        # Explicit fields win over subject-text parsing: quick-capture flows
        # (GTD dashboard, /task command) pass priority/assignee/due directly,
        # while bare subjects keep their emoji/prefix encoding.
        raw_status = data.status if data.status is not None else (parsed.status if parsed else None)
        if raw_status:
            status = await resolve_status_input(self.repository.session, data.stream_id, raw_status)
        else:
            # No explicit status: the stream's workflow default (first custom
            # value when a custom vocabulary exists, else the global default).
            status = await default_status_for_stream(self.repository.session, data.stream_id)
        topic_data = {
            "stream_id": str(data.stream_id),
            "subject": data.subject,
            "status": status,
            "priority": normalize_priority(
                data.priority if data.priority is not None else (parsed.priority if parsed else None)
            ),
            "progress": normalize_progress(
                data.progress if data.progress is not None else (parsed.progress if parsed else None)
            ),
            "task_id": parsed.task_id if parsed else None,
            "task_type": parsed.task_type if parsed else None,
            "assignee_id": data.assignee_id,
            "due_date": data.due_date,
            # Classroom lessons-as-tasks (2026-12): the assignment's lesson.
            # Persisted verbatim — the model column + wire field exist and
            # nothing else derives it.
            "parent_topic_id": data.parent_topic_id,
            "reporter_id": sender_id,
            "last_activity_at": datetime.now(UTC),
            "topic_type": (data.topic_type or "task"),
        }

        # ── Automatic sprint planning (2026-11) ─────────────────────────
        # When the stream enables `sprint_auto_add_tasks` (the sprint bar's
        # "Auto-add" toggle), every NEW task lands in the stream's ACTIVE
        # sprint instead of the backlog — all new tasks join the sprint
        # without anyone dragging them. The switch is STREAM-level, so it
        # keeps applying across sprint rollovers (automatic continuation):
        # when the next sprint activates, new tasks flow into it too.
        # Only bare task topics auto-join (docs/notes/simple/DMs/lobbies
        # never ride sprints); an explicit assignment still wins later.
        # `auto_add_sprint_id` is the SHARED resolver — webhook-created
        # tasks run the exact same rule (2026-11-16), and a stream with
        # sprints disabled never auto-adds.
        auto_added_sprint: UUID | None = None
        if (data.topic_type or "task") == "task":
            from app.domain.sprints.services import auto_add_sprint_id

            auto_added_sprint = await auto_add_sprint_id(self.repository.session, data.stream_id)
            if auto_added_sprint is not None:
                topic_data["sprint_id"] = auto_added_sprint

        # Create the topic
        topic = await super().create(topic_data)

        # Tag names (2026-10): quick capture / create modal pass explicit
        # tag names — resolve (get-or-create) and attach.
        tag_names = getattr(data, "tags", None) or []
        if tag_names:
            from app.domain.tags.services import resolve_tag_rows

            topic.tag_objs = await resolve_tag_rows(self.repository.session, tag_names)
            await self.repository.session.flush()

        # Create first message if content provided
        if data.content:
            message = m.Message(
                topic_id=str(topic.id),
                sender_id=str(sender_id),
                content=data.content,
                is_first_message=True,
            )
            self.repository.session.add(message)
            await self.repository.session.flush()  # Get message ID

            # Set first_message_id on topic
            # str pk on a UUID column: SQLAlchemy coerces on flush (house str-id convention)
            topic.first_message_id = str(message.id)  # type: ignore[assignment]

            # Claim the description composer's detached uploads onto the
            # first message (the markdown body references their raw URLs).
            # Claim failures must never break topic creation.
            attachment_ids = getattr(data, "attachment_ids", None) or []
            if attachment_ids:
                with contextlib.suppress(Exception):
                    from app.domain.files.services import AttachmentService

                    await AttachmentService(session=self.repository.session).bind_attachments(
                        attachment_ids, message_id=message.id
                    )

            await self.repository.session.commit()
        else:
            # No message to create, just return the topic
            pass

        # Auto-add bookkeeping (best-effort, 2026-11): a Sprinty trail line
        # in the thread documents WHY the task is in the sprint, and the
        # hub doc's Scope section re-syncs so it shows the new member.
        # `sync_scope_doc` commits the open transaction (covers the
        # no-description path too); a failure here never fails the create.
        if auto_added_sprint is not None:
            with contextlib.suppress(Exception):
                from app.domain.bots.services import BotService
                from app.domain.sprints.services import SprintService

                sprint_svc = SprintService(session=self.repository.session)
                sprint_name = (
                    await self.repository.session.execute(
                        select(m.Sprint.name).where(m.Sprint.id == auto_added_sprint)
                    )
                ).scalar_one_or_none()
                if sprint_name:
                    await BotService(session=self.repository.session).post_message(
                        str(topic.id),
                        f"🏃 auto-added to **{sprint_name}** (sprint auto-add on)",
                        commit=False,
                    )
                await sprint_svc.sync_scope_doc(auto_added_sprint)

        return topic

    async def update_status(
        self,
        topic_id: UUID,
        status: str,
        updated_by: UUID,
        *,
        channels: object | None = None,
    ) -> m.Topic:
        """Update topic status (canonical value enforced).

        Business rule: marking a task completed also completes progress.
        Honors custom per-stream status vocabularies when the stream defines
        one (raises ``ValueError`` for values outside the workflow).
        """
        from app.lib.utils.stream_statuses import load_stream_statuses, resolve_status_input, semantic_of

        topic = await self.get(topic_id)
        old_status = topic.status
        status = await resolve_status_input(self.repository.session, topic.stream_id, status)
        topic.status = status

        old_progress = topic.progress
        # Linked transitions (2026-10) — one authority (see field_links.py).
        from app.domain.topics.services.field_links import apply_status_progress_links

        await apply_status_progress_links(
            topic,
            session=self.repository.session,
            stream_id=topic.stream_id,
            explicit_status=True,
            explicit_progress=False,
        )

        await self.repository.update(topic)

        # Create activity log
        self.repository.session.add(
            m.TaskActivity(
                topic_id=str(topic_id),
                user_id=str(updated_by),
                activity_type="status_change",
                field_changed="status",
                old_value=old_status,
                new_value=status,
            )
        )
        if topic.progress != old_progress:
            self.repository.session.add(
                m.TaskActivity(
                    topic_id=str(topic_id),
                    user_id=str(updated_by),
                    activity_type="field_update",
                    field_changed="progress",
                    old_value=old_progress,
                    new_value=topic.progress,
                )
            )
        await self.repository.session.commit()

        return topic

    async def search(
        self,
        query: str,
        stream_id: UUID | None = None,
        limit: int = 50,
        load: list | None = None,
        current_user_id: UUID | None = None,
        exclude_lobby: bool = False,
        unread_topic_ids: list[UUID] | None = None,
        read_topic_ids: list[UUID] | None = None,
    ) -> list[m.Topic]:
        """Search topics by text and Zulip-style task operators.

        Full-text over the subject (expression tsvector, GIN-indexed) OR'd
        with a substring ILIKE for short/partial tokens (task ids like
        ``S6-4`` tokenize poorly in websearch queries). The legacy
        ``search_vector`` column was never populated — the expression is what
        the index actually covers.

        Operators inside the query filter on task metadata — ``status:``,
        ``priority:``, ``progress:``, ``due:`` (today/tomorrow/soon/
        overdue/none or an absolute date), ``assignee:me|@name``,
        ``is:task|doc`` and ``seen:yes|no`` (alias ``read:``) — shared
        vocabulary in ``app.lib.utils.search_query``. The seen/read-state
        id sets arrive precomputed via ``unread_topic_ids`` /
        ``read_topic_ids`` (the controller owns the read-state service).

        ``exclude_lobby`` drops the stream's (chat) lobby topic — the task
        BOARD's filter mode uses it so a group's search token narrows to
        exactly the board group's member set (the lobby is a chat surface,
        every other search caller wants it included).

        ``unread_topic_ids`` / ``read_topic_ids`` (2026-10): the caller's
        read-state split for the ``is:unread`` / ``is:read`` operators —
        the CONTROLLER computes the id sets from the unread rollup (it owns
        the read-state service) and passes them in as pre-pagination
        filters. ``None`` = no constraint; an empty ``unread_topic_ids``
        honestly matches nothing.
        """
        from sqlalchemy import or_

        from app.lib.utils.search_query import (
            due_condition,
            parse_search_operators,
            priority_condition,
            progress_condition,
            resolve_user_id,
            sprint_condition,
            status_condition,
            tag_condition,
        )

        q = (query or "").strip()
        if not q:
            return []
        clean, ops = parse_search_operators(q)

        conditions = [
            # Search is a task surface — draft notes never appear in it
            # (they live in their stream's NOTES section instead).
            m.Topic.topic_type != "note",
        ]
        if exclude_lobby:
            conditions.append(m.Topic.topic_type != "lobby")
        if unread_topic_ids is not None:
            if not unread_topic_ids:
                return []  # nothing unread in scope — honest empty result
            conditions.append(m.Topic.id.in_(unread_topic_ids))
        if read_topic_ids is not None:
            conditions.append(m.Topic.id.not_in(read_topic_ids))
        if clean:
            tsq = func.websearch_to_tsquery("simple", clean)
            tsv = func.to_tsvector("simple", m.Topic.subject)
            conditions.append(
                or_(
                    tsv.op("@@")(tsq),
                    m.Topic.subject.ilike(f"%{clean}%"),
                    m.Topic.task_id.ilike(f"%{clean}%"),
                )
            )
        if ops["status"]:
            conditions.append(status_condition(m.Topic.status, ops["status"]))
        if ops["priority"]:
            conditions.append(priority_condition(m.Topic.priority, ops["priority"]))
        if ops["progress"]:
            conditions.append(progress_condition(m.Topic.progress, ops["progress"]))
        if ops["due"]:
            due_c = due_condition(m.Topic.due_date, m.Topic.status, ops["due"])
            if due_c is not None:
                conditions.append(due_c)
        if ops["topic"]:
            conditions.append(m.Topic.subject.ilike(f"%{ops['topic']}%"))
        if ops["sprint"]:
            sprint_c = sprint_condition(m.Topic.sprint_id, ops["sprint"])
            if sprint_c is not None:
                conditions.append(sprint_c)
        if ops["tag"]:
            tag_c = tag_condition(m.Topic.id, ops["tag"])
            if tag_c is not None:
                conditions.append(tag_c)
        if ops["assignee"]:
            if current_user_id is None:
                return []
            assignee_id = await resolve_user_id(self.repository.session, ops["assignee"], current_user_id)
            if assignee_id is None:
                return []
            conditions.append(m.Topic.assignee_id == assignee_id)
        if ops["is"]:
            is_val = ops["is"].rstrip("s")
            if is_val in ("task", "doc"):
                conditions.append(m.Topic.topic_type == is_val)
            else:
                return []

        stmt = select(m.Topic)
        if conditions:
            stmt = stmt.where(*conditions)
        if clean:
            stmt = stmt.order_by(
                func.ts_rank_cd(tsv, func.websearch_to_tsquery("simple", clean)).desc(),
                m.Topic.last_activity_at.desc().nullslast(),
            )
        else:
            stmt = stmt.order_by(m.Topic.last_activity_at.desc().nullslast())
        stmt = stmt.limit(limit)
        if load:
            stmt = stmt.options(*load)

        if stream_id:
            stmt = stmt.where(m.Topic.stream_id == str(stream_id))

        result = await self.repository.session.execute(stmt)
        return list(result.scalars().all())
