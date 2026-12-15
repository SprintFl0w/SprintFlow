"""Saved items & pinned message endpoints (part of :class:`MessageController`).

Every surface here is gated by the shared visibility rule: DM participants
only for DM threads, stream guards for everything else, 404 (never 403) on
a stranger's guess.
"""

from __future__ import annotations

import contextlib
from uuid import UUID

from litestar import delete, get, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException

from app.db import models as m
from app.domain.messages.controllers._reactions import MessageReactionsEndpoints
from app.domain.messages.controllers._shared import topic_visible_for_user
from app.domain.messages.services import MessageService


class MessageSavedPinsEndpoints(MessageReactionsEndpoints):
    """Saved-items and pin endpoints, mixed into :class:`MessageController`.

    Inherits the reaction endpoints' ``_reaction_guard`` (the DM-visibility
    loader every per-message write surface shares).
    """

    # ── Saved items & pinned messages ─────────────────────────────

    async def _topic_visible(
        self,
        message_service: MessageService,
        topic: m.Topic | None,
        current_user: m.User,
    ) -> bool:
        """DM participants only for DMs; stream guards for everything else."""
        return await topic_visible_for_user(message_service.repository.session, topic, current_user)

    @post(operation_id="SaveMessage", path="/{message_id:uuid}/saved")
    async def save_message(
        self,
        message_id: UUID,
        channels: ChannelsPlugin,
        message_service: MessageService,
        current_user: m.User,
    ) -> dict:
        """Bookmark this message for the current user (saved items)."""
        from sqlalchemy import select

        _message, topic = await self._reaction_guard(message_service, message_id, current_user)
        if not await self._topic_visible(message_service, topic, current_user):
            raise HTTPException(status_code=404, detail="Message not found")
        existing = (
            await message_service.repository.session.execute(
                select(m.SavedItem).where(
                    m.SavedItem.user_id == str(current_user.id),
                    m.SavedItem.message_id == str(message_id),
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            message_service.repository.session.add(
                m.SavedItem(
                    user_id=str(current_user.id),
                    message_id=str(message_id),
                    # Stream-specific save by default: the save belongs to the
                    # stream its message lives in, so the stream's reading
                    # room can list it. NULL only for legacy rows.
                    stream_id=str(topic.stream_id) if topic is not None and topic.stream_id else None,
                )
            )
            await message_service.repository.session.commit()
        # personal surface only — nobody else's bell/list changes
        with contextlib.suppress(Exception):  # events must never break requests
            await channels.wait_published(
                {"type": "message.saved", "message_id": str(message_id), "user_id": str(current_user.id)},
                f"user:{current_user.id}",
            )
        return {"saved": True, "message_id": str(message_id)}

    @delete(operation_id="UnsaveMessage", path="/{message_id:uuid}/saved", status_code=200)
    async def unsave_message(
        self,
        message_id: UUID,
        channels: ChannelsPlugin,
        message_service: MessageService,
        current_user: m.User,
    ) -> dict:
        """Remove the message from the current user's saved items."""
        from sqlalchemy import delete as sa_delete

        await message_service.repository.session.execute(
            sa_delete(m.SavedItem).where(
                m.SavedItem.user_id == str(current_user.id),
                m.SavedItem.message_id == str(message_id),
            )
        )
        await message_service.repository.session.commit()
        with contextlib.suppress(Exception):
            await channels.wait_published(
                {"type": "message.unsaved", "message_id": str(message_id), "user_id": str(current_user.id)},
                f"user:{current_user.id}",
            )
        return {"saved": False, "message_id": str(message_id)}

    @get(operation_id="ListSavedItems", path="/saved")
    async def list_saved_items(
        self,
        message_service: MessageService,
        current_user: m.User,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """The current user's saved messages, newest first, with context."""
        from sqlalchemy import func, select

        limit = max(1, min(limit, 200))
        offset = max(0, offset)
        session = message_service.repository.session
        base_conditions = [m.SavedItem.user_id == str(current_user.id)]
        stmt = (
            select(
                m.SavedItem,
                m.Message,
                m.Topic.subject.label("topic_subject"),
                m.Topic.topic_type.label("topic_type"),
                m.Stream.name.label("stream_name"),
                m.Stream.id.label("stream_id"),
                m.User.name.label("sender_name"),
            )
            .join(m.Message, m.SavedItem.message_id == m.Message.id)
            .join(m.Topic, m.Message.topic_id == m.Topic.id)
            .join(m.Stream, m.Topic.stream_id == m.Stream.id)
            .join(m.User, m.Message.sender_id == m.User.id)
            .where(*base_conditions)
            .order_by(m.SavedItem.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        rows = (await session.execute(stmt)).all()
        total = (
            await session.execute(select(func.count()).select_from(m.SavedItem).where(*base_conditions))
        ).scalar_one()
        items = [
            {
                "id": str(saved.id),
                "message_id": str(msg.id),
                "topic_id": str(msg.topic_id),
                "topic_subject": topic_subject,
                "topic_type": topic_type,
                "stream_id": str(stream_id),
                "stream_name": stream_name,
                "sender_id": str(msg.sender_id),
                "sender_name": sender_name,
                "content": msg.content,
                "created_at": msg.created_at.isoformat(),
                "saved_at": saved.created_at.isoformat() if saved.created_at else None,
            }
            for saved, msg, topic_subject, topic_type, stream_name, stream_id, sender_name in rows
        ]
        return {"items": items, "total": total, "limit": limit, "offset": offset}

    @post(operation_id="PinMessage", path="/{message_id:uuid}/pin")
    async def pin_message(
        self,
        message_id: UUID,
        channels: ChannelsPlugin,
        message_service: MessageService,
        current_user: m.User,
    ) -> dict:
        """Pin a message to the top of its topic (visible to participants)."""
        from sqlalchemy import select

        message, topic = await self._reaction_guard(message_service, message_id, current_user)
        if not await self._topic_visible(message_service, topic, current_user):
            raise HTTPException(status_code=404, detail="Message not found")
        existing = (
            await message_service.repository.session.execute(
                select(m.PinnedMessage).where(
                    m.PinnedMessage.topic_id == str(message.topic_id),
                    m.PinnedMessage.message_id == str(message_id),
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            message_service.repository.session.add(
                m.PinnedMessage(
                    topic_id=str(message.topic_id),
                    message_id=str(message_id),
                    pinned_by=str(current_user.id),
                )
            )
            await message_service.repository.session.commit()

        stream_id = str(topic.stream_id) if topic else None
        is_dm = getattr(topic, "topic_type", "task") == "dm" if topic else False
        event = {
            "type": "message.pinned",
            "message_id": str(message_id),
            "topic_id": str(message.topic_id),
            "stream_id": None if is_dm else stream_id,
            "pinned_by": str(current_user.id),
            "pinned_by_name": current_user.name,
        }
        await channels.wait_published(event, f"topic:{message.topic_id}")
        if stream_id and not is_dm:
            await channels.wait_published(event, f"stream:{stream_id}")
        return {"pinned": True, "message_id": str(message_id)}

    @delete(operation_id="UnpinMessage", path="/{message_id:uuid}/pin", status_code=200)
    async def unpin_message(
        self,
        message_id: UUID,
        channels: ChannelsPlugin,
        message_service: MessageService,
        current_user: m.User,
    ) -> dict:
        """Remove a pin from a message."""
        from sqlalchemy import delete as sa_delete

        message, topic = await self._reaction_guard(message_service, message_id, current_user)
        if not await self._topic_visible(message_service, topic, current_user):
            raise HTTPException(status_code=404, detail="Message not found")
        await message_service.repository.session.execute(
            sa_delete(m.PinnedMessage).where(
                m.PinnedMessage.topic_id == str(message.topic_id),
                m.PinnedMessage.message_id == str(message_id),
            )
        )
        await message_service.repository.session.commit()
        stream_id = str(topic.stream_id) if topic else None
        is_dm = getattr(topic, "topic_type", "task") == "dm" if topic else False
        event = {
            "type": "message.unpinned",
            "message_id": str(message_id),
            "topic_id": str(message.topic_id),
            "stream_id": None if is_dm else stream_id,
        }
        await channels.wait_published(event, f"topic:{message.topic_id}")
        if stream_id and not is_dm:
            await channels.wait_published(event, f"stream:{stream_id}")
        return {"pinned": False, "message_id": str(message_id)}

    @get(operation_id="ListTopicPins", path="/topics/{topic_id:uuid}/pins")
    async def list_topic_pins(
        self,
        topic_id: UUID,
        message_service: MessageService,
        current_user: m.User,
    ) -> dict:
        """Pinned messages for a topic, oldest pin first."""
        from sqlalchemy import select

        session = message_service.repository.session
        topic = await message_service._get_topic(str(topic_id))
        if topic is None or not await self._topic_visible(message_service, topic, current_user):
            raise HTTPException(status_code=404, detail="Topic not found")
        stmt = (
            select(
                m.PinnedMessage,
                m.Message,
                m.User.name.label("sender_name"),
            )
            .join(m.Message, m.PinnedMessage.message_id == m.Message.id)
            .join(m.User, m.Message.sender_id == m.User.id)
            .where(
                m.PinnedMessage.topic_id == str(topic_id),
                m.Message.is_deleted.is_(False),
            )
            .order_by(m.PinnedMessage.created_at.asc())
        )
        rows = (await session.execute(stmt)).all()
        return {
            "items": [
                {
                    "message_id": str(msg.id),
                    "content": msg.content,
                    "sender_name": sender_name,
                    "created_at": msg.created_at.isoformat(),
                    "pinned_by": str(pin.pinned_by) if pin.pinned_by else None,
                    "pinned_at": pin.created_at.isoformat() if pin.created_at else None,
                }
                for pin, msg, sender_name in rows
            ]
        }
