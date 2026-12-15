"""Message reaction endpoints — add / remove / list reactions (part of
:class:`MessageController`).
"""

from __future__ import annotations

from uuid import UUID

from litestar import delete, get, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException

from app.db import models as m
from app.domain.dms.services import DirectMessageService
from app.domain.messages.schemas import MessageResponse, ReactionRequest
from app.domain.messages.services import MessageService


class MessageReactionsEndpoints:
    """Reaction endpoints, mixed into :class:`MessageController`."""

    # ── Reactions (message_reaction REST surface) ─────────────────

    async def _reaction_guard(
        self,
        message_service: MessageService,
        message_id: UUID,
        current_user: m.User,
    ) -> tuple[m.Message, m.Topic | None]:
        """Load the message for reaction ops; enforce DM visibility."""
        message = await message_service.get_message_for_reactions(message_id)
        if message is None or message.is_deleted:
            raise HTTPException(status_code=404, detail="Message not found")
        topic = await message_service._get_topic(str(message.topic_id))
        if topic is not None and not DirectMessageService.is_participant(topic, current_user.id):
            raise HTTPException(status_code=404, detail="Message not found")
        return message, topic

    async def _publish_reaction_event(
        self,
        channels: ChannelsPlugin,
        event_type: str,
        message: m.Message,
        topic: m.Topic | None,
        emoji: str,
        user: m.User,
    ) -> None:
        """Broadcast a reaction change with the full updated reaction set.

        Clients swap ``reactions``/``aggregated`` into the message in place —
        no refetch needed. DM traffic never touches stream channels.
        """
        stream_id = str(topic.stream_id) if topic else None
        is_dm = getattr(topic, "topic_type", "task") == "dm" if topic else False
        reactions = MessageService.reactions_payload(message)
        event = {
            "type": event_type,
            "message_id": str(message.id),
            "topic_id": str(message.topic_id),
            "stream_id": None if is_dm else stream_id,
            "emoji": emoji,
            "user_id": str(user.id),
            "user_name": user.name,
            "reactions": reactions,
            "aggregated": MessageService.aggregate_reactions(reactions),
        }
        await channels.wait_published(event, f"topic:{message.topic_id}")
        if stream_id and not is_dm:
            await channels.wait_published(event, f"stream:{stream_id}")

    @post(operation_id="AddReaction", path="/{message_id:uuid}/reactions")
    async def add_reaction(
        self,
        message_id: UUID,
        channels: ChannelsPlugin,
        message_service: MessageService,
        data: ReactionRequest,
        current_user: m.User,
    ) -> MessageResponse:
        """Add the current user's reaction to a message (idempotent)."""
        _message, topic = await self._reaction_guard(message_service, message_id, current_user)
        try:
            updated = await message_service.add_reaction(message_id, current_user.id, data.emoji)
        except ValueError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        # `updated` is always a Message instance here (add_reaction raises
        # LookupError otherwise, and ORM objects are always truthy), so the
        # old `updated and data.emoji.strip()` always evaluated to the
        # right-hand operand — spelled out directly now.
        await self._publish_reaction_event(channels, "reaction.added", updated, topic, data.emoji.strip(), current_user)
        return MessageResponse.from_orm(updated)

    @delete(operation_id="RemoveReaction", path="/{message_id:uuid}/reactions", status_code=200)
    async def remove_reaction(
        self,
        message_id: UUID,
        emoji: str,
        channels: ChannelsPlugin,
        message_service: MessageService,
        current_user: m.User,
    ) -> MessageResponse:
        """Remove the current user's reaction (no-op when absent)."""
        _message, topic = await self._reaction_guard(message_service, message_id, current_user)
        updated = await message_service.remove_reaction(message_id, current_user.id, emoji)
        await self._publish_reaction_event(channels, "reaction.removed", updated, topic, emoji.strip(), current_user)
        return MessageResponse.from_orm(updated)

    @get(operation_id="ListMessageReactions", path="/{message_id:uuid}/reactions")
    async def list_reactions(
        self,
        message_id: UUID,
        message_service: MessageService,
        current_user: m.User,
    ) -> dict:
        """List a message's reactions, raw and aggregated."""
        message, _topic = await self._reaction_guard(message_service, message_id, current_user)
        reactions = MessageService.reactions_payload(message)
        return {
            "message_id": str(message_id),
            "reactions": reactions,
            "aggregated": MessageService.aggregate_reactions(reactions),
        }
