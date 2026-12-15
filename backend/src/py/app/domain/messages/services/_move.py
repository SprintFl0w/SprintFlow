"""Message move — relocate a chat message to another topic (2026-11).

A plain chat message can move from its topic to ANOTHER topic (any type:
task/doc/simple/lobby — across streams allowed). ``message.topic_id`` is a
plain FK, so no schema change rides along. Topic-scoped pins never follow
(their ``(topic_id, message_id)`` unique constraint would break on a later
re-move) and stream pins are dropped only when the move crosses streams
(same-stream pins keep working).

Splitting house rules: ``MessageServiceBase`` (``_messages.py``) is the
core and this module is another mixin composed into ``MessageService`` by
the package ``__init__`` — same shape as the reactions mixin.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, NamedTuple
from uuid import UUID

from litestar.exceptions import NotFoundException, PermissionDeniedException, ValidationException
from sqlalchemy import delete

from app.db import models as m
from app.domain.messages.services._messages import MessageServiceBase

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class MessageMoveResult(NamedTuple):
    """Everything the caller needs to announce a move.

    ``source`` is the ORIGINAL topic (the message's ``topic_id`` now points
    at ``target``, so the caller cannot re-derive it afterwards).
    """

    message: m.Message
    source: m.Topic
    target: m.Topic


class MessageMoveMixin(MessageServiceBase):
    """``move_message`` behaviour for :class:`MessageService`."""

    @staticmethod
    def _coerce_pk(value: UUID | str, *, detail: str) -> UUID:
        """Coerce an id to UUID — a non-UUID can never exist, so 404 it.

        Keeps ONE identity-map key type (the str-pk gotcha: mixed str/UUID
        keyed rows of the same class crash later selectin loads) and keeps
        a malformed id from reaching a UUID column as a DataError.
        """
        try:
            return UUID(str(value))
        except (ValueError, AttributeError, TypeError) as exc:
            raise NotFoundException(detail=detail) from exc

    async def _load_requester(self, requester_id: UUID) -> m.User | None:
        """The acting user row (visibility + lobby gates need the ORM row)."""
        return await self.repository.session.get(m.User, self._coerce_pk(requester_id, detail="Message not found"))

    async def _topic_visible(self, session: AsyncSession, topic: m.Topic | None, user: m.User) -> bool:
        """THE message-adjacent visibility rule — strangers get 404s, never 403s."""
        from app.domain.messages.controllers import topic_visible_for_user

        return await topic_visible_for_user(session, topic, user)

    async def move_message(
        self,
        message_id: UUID,
        target_topic_id: UUID,
        requester_id: UUID,
        is_superuser: bool = False,
    ) -> MessageMoveResult:
        """Move one chat message to another topic.

        Rules (DM/privacy house style — confirming existence is a leak):

        - 404 when the message is missing/deleted OR the requester cannot
          see its CURRENT topic (never reveal a message in a hidden thread);
        - 403 when the requester is neither the sender nor a superuser;
        - 400 ``ValueError`` (``ValidationException``) for anchored/system
          messages (first messages ARE the task description, call-start
          rows are system anchors) and for a no-op same-topic move;
        - 404 when the TARGET topic is missing or invisible to the
          requester; a lobby on a ``lobby_read_only`` stream additionally
          runs the standard lobby post gate.

        Effects: ``message.topic_id`` re-pointed, target activity bumped,
        topic pins dropped, stream pins dropped ONLY on a stream change.
        The caller owns commit (request-scoped sessions autocommit before
        send; the agent's tool commits explicitly) and event publishing.
        """
        session = self.repository.session

        # ── source: existence → deletion → visibility (404s first) ──────
        message = await session.get(m.Message, self._coerce_pk(message_id, detail="Message not found"))
        if message is None or message.is_deleted:
            raise NotFoundException(detail="Message not found")
        source_topic = await session.get(m.Topic, self._coerce_pk(message.topic_id, detail="Message not found"))
        requester = await self._load_requester(requester_id)
        if requester is None or not await self._topic_visible(session, source_topic, requester):
            raise NotFoundException(detail="Message not found")

        # ── authority (403) — the source is visible, so this is speakable ─
        if not is_superuser and str(message.sender_id) != str(requester_id):
            raise PermissionDeniedException(detail="You can only move your own messages")

        # ── moveable kinds (400) ─────────────────────────────────────────
        if message.is_first_message:
            msg = "The topic description is anchored — it cannot be moved"
            raise ValidationException(detail=msg)
        if message.sender_type == "system":
            msg = "System messages cannot be moved"
            raise ValidationException(detail=msg)

        # ── target: existence → visibility → lobby gate ──────────────────
        if str(target_topic_id) == str(message.topic_id):
            msg = "Message is already in that topic"
            raise ValidationException(detail=msg)
        target_topic = await session.get(m.Topic, self._coerce_pk(target_topic_id, detail="Topic not found"))
        if target_topic is None or not await self._topic_visible(session, target_topic, requester):
            raise NotFoundException(detail="Topic not found")
        if getattr(target_topic, "topic_type", "task") == "lobby":
            from app.domain.streams.policy import enforce_lobby_post_allowed

            await enforce_lobby_post_allowed(session, requester, target_topic)

        source_stream_id = str(source_topic.stream_id) if source_topic.stream_id else None
        target_stream_id = str(target_topic.stream_id) if target_topic.stream_id else None

        # ── effects ──────────────────────────────────────────────────────
        message.topic_id = target_topic.id
        target_topic.last_activity_at = datetime.now(UTC)
        # Topic-scoped pins never follow: their (topic_id, message_id)
        # unique constraint would also explode on a later re-move.
        await session.execute(delete(m.PinnedMessage).where(m.PinnedMessage.message_id == str(message.id)))
        # Stream pins keep working on a same-stream move; a CROSS-stream
        # move drops them (the pinned bar's deep-link would point at the
        # old stream's feed context).
        if source_stream_id != target_stream_id:
            await session.execute(delete(m.StreamPin).where(m.StreamPin.message_id == str(message.id)))
        await session.flush()
        return MessageMoveResult(message=message, source=source_topic, target=target_topic)
