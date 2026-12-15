"""Stream pin service (F3) — pinned bar CRUD with ordering."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.db import models as m


class StreamPinError(Exception):
    """Pin operation validation error."""


class StreamPinService(service.SQLAlchemyAsyncRepositoryService[m.StreamPin]):
    """Manages a stream's pinned messages/topics/docs."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.StreamPin]):
        """StreamPin SQLAlchemy Repository."""

        model_type = m.StreamPin

    repository_type = Repo

    # 2026-10: the pinned bar is rendered on EVERY topic of the stream, so it
    # stays short by contract (product decision: 3).
    MAX_PINS_PER_STREAM = 3

    async def pin(
        self,
        stream_id: UUID,
        pinned_by: UUID,
        message_id: UUID | None = None,
        topic_id: UUID | None = None,
        label: str | None = None,
    ) -> m.StreamPin:
        """Pin a message or topic (docs included) to a stream."""
        if bool(message_id) == bool(topic_id):
            msg = "Exactly one of message_id or topic_id is required"
            raise StreamPinError(msg)

        # Idempotent: pinning the same target again returns the existing pin
        existing = await self.get_one_or_none(
            m.StreamPin.stream_id == str(stream_id),
            m.StreamPin.topic_id == str(topic_id) if topic_id else m.StreamPin.message_id == str(message_id),
        )
        if existing is not None:
            return existing

        count = await self.count(m.StreamPin.stream_id == str(stream_id))
        if count >= self.MAX_PINS_PER_STREAM:
            msg = f"Stream already has {self.MAX_PINS_PER_STREAM} pins — unpin one first"
            raise StreamPinError(msg)

        # derive a friendly label from the target
        if label is None:
            if topic_id:
                topic = await self.repository.session.get(m.Topic, str(topic_id))
                if topic is None:
                    msg = "Topic not found"
                    raise StreamPinError(msg)
                label = topic.subject[:120]
            else:
                msg = await self.repository.session.get(m.Message, str(message_id))
                if msg is None:
                    msg = "Message not found"
                    raise StreamPinError(msg)
                label = (msg.content or "")[:120]

        max_pos = await self.repository.session.execute(
            select(func.max(m.StreamPin.position)).where(m.StreamPin.stream_id == str(stream_id))
        )
        current_max = max_pos.scalar_one()
        next_position = 0 if current_max is None else current_max + 1

        try:
            return await self.create(
                {
                    "stream_id": str(stream_id),
                    "message_id": str(message_id) if message_id else None,
                    "topic_id": str(topic_id) if topic_id else None,
                    "pinned_by": str(pinned_by),
                    "position": next_position,
                    "label": label,
                }
            )
        except IntegrityError:
            # Lost a race with a proxy-retried duplicate — the unique index
            # rejected the insert; return the pin that already exists.
            await self.repository.session.rollback()
            existing = await self.get_one_or_none(
                m.StreamPin.stream_id == str(stream_id),
                m.StreamPin.topic_id == str(topic_id) if topic_id else m.StreamPin.message_id == str(message_id),
            )
            if existing is None:
                raise
            return existing

    async def list_pinned_items(
        self,
        stream: m.Stream,
        current_user: m.User,
        topic_id: UUID | None = None,
    ) -> list[dict]:
        """EVERYTHING pinned in a stream, for the bar shown on every topic.

        Merges the two pin stores the product has:

        * ``StreamPin`` — topics/docs pinned from the board and messages pinned
          in the lobby (stream-scoped, ordered, capped at
          ``MAX_PINS_PER_STREAM``).
        * ``PinnedMessage`` — the pinned-message banner inside a topic. Those
          rows are per topic, but the bar is stream-wide, so a pin made in one
          topic must be reachable from another (product decision 2026-10).

        ⚠️ DM host container: every DM in the org lives in ONE hidden stream,
        so a stream-wide query there would pool other people's private pins.
        In that container the topic-pin half is limited to ``topic_id`` AND the
        caller must be a participant of it — everything else is dropped.
        """
        from app.domain.dms.services import DirectMessageService, is_dm_host_stream

        stream_id = str(stream.id)
        items: list[dict] = []

        pins = (
            (
                await self.repository.session.execute(
                    select(m.StreamPin).where(m.StreamPin.stream_id == stream_id).order_by(m.StreamPin.position)
                )
            )
            .scalars()
            .all()
        )
        topics_by_id, messages_by_id = await self._prefetch_pin_targets(pins)

        for pin in pins:
            entry = self._enrich_pin(pin, topics_by_id, messages_by_id)
            entry["source"] = "stream"
            entry["pin_id"] = str(pin.id)
            # where the chip takes you: the pinned topic, or the topic that
            # holds a pinned message
            target = topics_by_id.get(str(entry["topic_id"])) if entry.get("topic_id") else None
            entry["topic_subject"] = target.subject if target is not None else None
            items.append(entry)

        seen_messages = {i["message_id"] for i in items if i.get("message_id")}

        stmt = (
            select(m.PinnedMessage, m.Message, m.Topic, m.User.name)
            .join(m.Message, m.PinnedMessage.message_id == m.Message.id)
            .join(m.Topic, m.Message.topic_id == m.Topic.id)
            .join(m.User, m.Message.sender_id == m.User.id, isouter=True)
            .where(m.Topic.stream_id == stream_id, m.Message.is_deleted.is_(False))
            .order_by(m.PinnedMessage.created_at.asc())
        )
        if is_dm_host_stream(stream):
            if topic_id is None:
                return items
            stmt = stmt.where(m.Topic.id == str(topic_id))
        rows = (await self.repository.session.execute(stmt)).all()

        for pin, message, topic, sender_name in rows:
            if is_dm_host_stream(stream) and not DirectMessageService.is_participant(topic, current_user.id):
                continue  # never pool strangers' private pins
            if str(message.id) in seen_messages:
                continue  # already listed as a stream pin (lobby pin)
            seen_messages.add(str(message.id))
            items.append(
                {
                    "id": f"topic-pin:{pin.id}",
                    "pin_id": None,
                    "source": "topic",
                    "kind": "message",
                    "message_id": str(message.id),
                    "topic_id": str(topic.id),
                    "topic_subject": topic.subject,
                    "label": (message.content or "")[:120],
                    "content": message.content,
                    "sender_name": sender_name,
                    "pinned_by": str(pin.pinned_by) if pin.pinned_by else None,
                    "pinned_at": pin.created_at.isoformat() if pin.created_at else None,
                    "created_at": pin.created_at.isoformat() if pin.created_at else None,
                    "position": None,
                    "status": topic.status,
                }
            )
        return items

    async def _prefetch_pin_targets(
        self, pins: Sequence[m.StreamPin]
    ) -> tuple[dict[str, m.Topic], dict[str, m.Message]]:
        """Batch-load every topic/message a set of pins points at.

        perf(2026-10-21): the pinned bar used to pay two sequential
        ``session.get()`` round-trips PER pin plus one more for the subject —
        ~10 sequential SELECTs stacked ~400ms onto every call at 30
        concurrent users. Two ``IN()`` queries now load everything in one
        round-trip each. Message-pin topics are included so
        ``list_pinned_items`` can resolve ``topic_subject`` from the same
        map without a fourth query.
        """
        message_ids = {str(p.message_id) for p in pins if p.message_id}
        messages_by_id: dict[str, m.Message] = {}
        if message_ids:
            rows = (
                await self.repository.session.execute(select(m.Message).where(m.Message.id.in_(message_ids)))
            ).scalars().all()
            messages_by_id = {str(msg.id): msg for msg in rows}

        topic_ids = {str(p.topic_id) for p in pins if p.topic_id} | {
            str(msg.topic_id) for msg in messages_by_id.values()
        }
        topics_by_id: dict[str, m.Topic] = {}
        if topic_ids:
            rows = (
                await self.repository.session.execute(select(m.Topic).where(m.Topic.id.in_(topic_ids)))
            ).scalars().all()
            topics_by_id = {str(t.id): t for t in rows}
        return topics_by_id, messages_by_id

    @staticmethod
    def _enrich_pin(
        pin: m.StreamPin, topics_by_id: dict[str, m.Topic], messages_by_id: dict[str, m.Message]
    ) -> dict:
        """Display dict for one pin, enriched from prefetched target maps."""
        entry: dict = {
            "id": str(pin.id),
            "stream_id": str(pin.stream_id),
            "message_id": str(pin.message_id) if pin.message_id else None,
            "topic_id": str(pin.topic_id) if pin.topic_id else None,
            "pinned_by": str(pin.pinned_by),
            "position": pin.position,
            "label": pin.label,
            "kind": None,
            "status": None,
            "created_at": pin.created_at.isoformat(),
        }
        if pin.topic_id:
            topic = topics_by_id.get(str(pin.topic_id))
            if topic is not None:
                entry["kind"] = "doc" if getattr(topic, "topic_type", "task") == "doc" else "topic"
                entry["status"] = topic.status
            else:
                entry["kind"] = "topic"  # deleted target: cascade will clean up
        else:
            msg = messages_by_id.get(str(pin.message_id))
            if msg is not None:
                entry["kind"] = "message"
                entry["topic_id"] = str(msg.topic_id)
                # full markdown body — the pinned bar renders pin content as
                # markdown with a read-more expander (2026-11-16 user ask),
                # so the 120-char label snippet is not enough there.
                entry["content"] = msg.content
        return entry

    async def unpin(self, pin_id: UUID) -> None:
        """Remove a pin and compact remaining positions."""
        pin = await self.get(pin_id)
        stream_id = pin.stream_id
        await self.delete(pin_id)
        remaining = (
            (
                await self.repository.session.execute(
                    select(m.StreamPin).where(m.StreamPin.stream_id == str(stream_id)).order_by(m.StreamPin.position)
                )
            )
            .scalars()
            .all()
        )
        for idx, item in enumerate(remaining):
            if item.position != idx:
                item.position = idx
        await self.repository.session.commit()

    async def reorder(self, stream_id: UUID, ordered_pin_ids: list[UUID]) -> list[m.StreamPin]:
        """Apply a full ordering of pin ids for a stream."""
        pins = (
            (await self.repository.session.execute(select(m.StreamPin).where(m.StreamPin.stream_id == str(stream_id))))
            .scalars()
            .all()
        )
        by_id = {p.id: p for p in pins}
        if set(by_id) != {UUID(str(p)) for p in ordered_pin_ids}:
            msg = "ordered pin ids must match the stream's pins exactly"
            raise StreamPinError(msg)
        for idx, pid in enumerate(ordered_pin_ids):
            by_id[UUID(str(pid))].position = idx
        await self.repository.session.commit()
        return sorted(pins, key=lambda p: p.position)

    async def list_for_stream(self, stream_id: UUID) -> list[dict]:
        """Pins in display order, enriched with target info for chip rendering.

        perf(2026-10-21): batched — one query for the pins plus one ``IN()``
        per target type, instead of two sequential ``session.get()``
        round-trips PER pin (this endpoint is called on every board open and
        by the agent's pin tools).
        """
        pins = (
            (
                await self.repository.session.execute(
                    select(m.StreamPin).where(m.StreamPin.stream_id == str(stream_id)).order_by(m.StreamPin.position)
                )
            )
            .scalars()
            .all()
        )
        topics_by_id, messages_by_id = await self._prefetch_pin_targets(pins)
        return [self._enrich_pin(pin, topics_by_id, messages_by_id) for pin in pins]
