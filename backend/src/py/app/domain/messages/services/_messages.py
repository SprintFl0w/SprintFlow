"""Message service core — repository wiring and message CRUD.

``MessageServiceBase`` is the Advanced Alchemy service every messages-domain
behaviour mixes into: the reaction surface (``_reactions.py``) and the
slash-command executor (``_commands*.py``) both subclass it, and the package
``__init__`` composes the final ``MessageService`` from them.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.extensions.litestar import repository, service
from advanced_alchemy.filters import CollectionFilter
from sqlalchemy.orm import joinedload, noload, selectinload

from app.db import models as m
from app.lib.utils.emoji_parser import extract_task_from_message
from app.lib.utils.pk import coerce_pk
from app.lib.utils.slash_commands import parse_slash_command

if TYPE_CHECKING:
    from advanced_alchemy.filters import StatementFilter
    from litestar.channels import ChannelsPlugin
    from sqlalchemy.sql.elements import ColumnElement

    from app.domain.messages.schemas import MessageCreate
    from app.lib.utils.slash_commands import SlashCommand


class MessageServiceBase(service.SQLAlchemyAsyncRepositoryService[m.Message]):
    """Service for message operations using Repository pattern."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.Message]):
        """Message SQLAlchemy Repository."""

        model_type = m.Message

    repository_type = Repo

    if TYPE_CHECKING:
        # ``create`` hands parsed slash commands to the executor mixed in
        # from `_commands.py`; declared here so this base module stays free
        # of import cycles. The real implementation lives on
        # ``MessageCommandDispatch``.
        async def _process_slash_commands(
            self,
            message: m.Message,
            command: SlashCommand,
            channels: ChannelsPlugin | None = None,
        ) -> None: ...

    async def list_and_count_for_topic(
        self,
        topic_id: UUID | str,
        *filters: StatementFilter | ColumnElement[bool],
    ) -> tuple[list[m.Message], int]:
        """List and count non-deleted messages of a topic, newest first.

        Chat pages are anchored on the newest messages: the default ordering is
        ``created_at`` descending, so page 1 (``currentPage``) holds the most
        recent messages and older pages are reached either with ``currentPage``
        or the ``createdBefore`` cursor filter provided by the framework's
        filter dependencies.

        Args:
            topic_id: The topic whose messages are listed.
            *filters: Advanced Alchemy filters (pagination, ``createdBefore``/
                ``createdAfter``, ...) supplied by the framework filter deps.

        Returns:
            Tuple of the message rows for the requested page and the total
            number of non-deleted messages in the topic.
        """
        # ``self.repository`` is dynamically typed (set from ``repository_type``),
        # so its return is Any — materialize into the declared shapes.
        found, total = await self.repository.list_and_count(
            CollectionFilter(field_name="topic_id", values=[str(topic_id)]),
            CollectionFilter(field_name="is_deleted", values=[False]),
            *filters,
            order_by=[(m.Message.created_at, True)],  # newest first
            load=[
                # perf(2026-09): MessageResponse.from_orm reads only the
                # sender columns and reactions (+reaction user name). Load
                # exactly that instead of the model-level selectins, which
                # cascaded into sender.messages (95 queries / 50 rows).
                # Message.topic is never serialized here.
                joinedload(m.Message.sender).options(noload("*")),
                selectinload(m.Message.reactions).options(
                    joinedload(m.MessageReaction.user).options(noload("*")),
                ),
                noload(m.Message.topic),
            ],
        )
        messages: list[m.Message] = list(found)
        return messages, total

    async def _resolve_tag_rows(self, names: list[str]) -> list[m.Tag]:
        """Get-or-create Tag rows by slug (≤10 names, deduped)."""
        from advanced_alchemy.utils.text import slugify
        from sqlalchemy import select as _select

        resolved: list[m.Tag] = []
        seen: set[str] = set()
        for name in names[:10]:
            slug = slugify(name)
            if not slug or slug in seen:
                continue
            seen.add(slug)
            existing = (
                await self.repository.session.execute(_select(m.Tag).where(m.Tag.slug == slug))
            ).scalar_one_or_none()
            if existing is None:
                existing = m.Tag(name=name[:60], slug=slug)
                self.repository.session.add(existing)
            resolved.append(existing)
        return resolved

    # The domain-facing CRUD signatures below narrow Advanced Alchemy's
    # generic ``dict | model | Struct | …`` unions to this service's real
    # inputs. mypy's Liskov check cannot express that deliberate narrowing
    # (the base accepts a union of many payload shapes), hence the scoped
    # ``[override]`` silences — call sites stay fully type-checked.
    async def create(  # type: ignore[override]  # narrows AA's union payload to MessageCreate + required sender_id/channels
        self,
        data: MessageCreate,
        sender_id: UUID,
        channels: ChannelsPlugin | None = None,
    ) -> m.Message:
        """Create a new message."""
        # Read-only lobby gate (2026-10-26): the single chokepoint for
        # EVERY human posting path (chat controller, doc backlinks, any
        # future service caller) — bots never ride this method (they use
        # BotService.post_message), so announcements/transcripts/webhooks
        # flow untouched. Reading is never gated — a broadcast lobby,
        # not a hidden one. The topic row is fetched anyway two lines
        # below, so this costs one extra seek at most on lobby posts.
        gate_topic = await self._get_topic(str(data.topic_id))
        if gate_topic is not None and getattr(gate_topic, "topic_type", "task") == "lobby":
            from app.domain.streams.policy import enforce_lobby_post_allowed

            author = await self.repository.session.get(m.User, coerce_pk(str(sender_id)))
            await enforce_lobby_post_allowed(self.repository.session, author, gate_topic)

        message = await super().create(
            {
                "topic_id": str(data.topic_id),
                "sender_id": str(sender_id),
                "content": data.content,
                "is_first_message": data.is_first_message,
                # share-event announcements (2026-10-27) — null on chat
                "meta": getattr(data, "meta", None),
            }
        )

        topic = await self.repository.session.get(m.Topic, coerce_pk(str(data.topic_id)))
        str(topic.stream_id) if topic else None

        # F1: chat activity bump — topic sorts by last message in room lists
        if topic is not None:
            from datetime import UTC, datetime

            topic.last_activity_at = datetime.now(UTC)
            await self.repository.session.flush()

        # F4: claim detached uploads onto this message
        if getattr(data, "attachment_ids", None):
            from app.domain.files.services import AttachmentService

            att_service = AttachmentService(session=self.repository.session)
            await att_service.attach_to_message(data.attachment_ids, message.id, sender_id)

        # DMs are conversations, not task surfaces: no task extraction from
        # the first message and no slash-command execution against the DM
        # topic (commands there are handled by the Sprinty agent instead).
        is_dm = getattr(topic, "topic_type", "task") == "dm" if topic else False
        # Simple topics (2026-10) are chat threads too — no task-id
        # extraction from their first message (they never become tasks).
        # Slash commands DO run there: the dispatcher refuses the task
        # ones with the simple-topic refusal.
        is_chat_only = is_dm or getattr(topic, "topic_type", "task") == "simple"

        if data.is_first_message and not is_chat_only:
            parsed = extract_task_from_message(data.content)
            if parsed and topic:
                topic.task_id = parsed.task_id
                topic.task_type = parsed.task_type
                await self.repository.session.flush()

        if not data.is_first_message and not is_dm:
            commands = parse_slash_command(data.content)
            if commands:
                await self._process_slash_commands(message, commands, channels)
        elif is_dm and not data.is_first_message:
            # DM chats don't run slash commands (the Sprinty agent handles
            # them) — /schedule is the one deterministic exception: it is a
            # conversational action ("send this later"), not a task surface
            # edit, and executing it here (instead of through the agent)
            # keeps it instant and prevents a double schedule.
            commands = parse_slash_command(data.content)
            if commands and str(commands.command_type).startswith("schedule"):
                await self._process_slash_commands(message, commands, channels)

        return message

    async def _get_topic(self, topic_id: str) -> m.Topic | None:
        """Get topic by ID."""
        # session is dynamically typed on the AA service — pin the shape.
        # perf(2026-11): coerce to the column-native UUID — a str pk never
        # hits the identity map, so every get re-SELECTed the topic AND its
        # whole selectin cascade (11 statements) even for a repeat get in
        # the same request.
        topic: m.Topic | None = await self.repository.session.get(m.Topic, coerce_pk(topic_id))
        return topic

    async def update(  # type: ignore[override]  # narrows AA's (data, item_id) form to (message_id, content)
        self, message_id: UUID, content: str
    ) -> m.Message:
        """Update a message."""
        message = await self.get(message_id)

        message.content = content
        message.is_edited = True
        message.edited_at = datetime.now(tz=datetime.now().astimezone().tzinfo)

        updated: m.Message = await self.repository.update(message)
        return updated

    async def delete(  # type: ignore[override]  # narrows AA's (data, item_id) form to (message_id,) soft delete
        self, message_id: UUID
    ) -> None:
        """Soft delete a message."""
        message = await self.get(message_id)

        message.is_deleted = True
        await self.repository.update(message)
