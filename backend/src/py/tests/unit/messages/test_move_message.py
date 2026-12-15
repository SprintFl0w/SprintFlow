"""Message move between topics — service rules (2026-11).

404s never leak existence (invisible source/target), 403 is sender-only
(superusers exempt), 400s cover anchored first messages, system anchors
and no-op same-topic moves. Pins: topic pins never follow, stream pins
are dropped ONLY when the move crosses streams.

Sessions are opened INSIDE each test (uuid-unique rows, like the
integration suite) so connection lifecycle never crosses event loops.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest
from litestar.exceptions import NotFoundException, PermissionDeniedException

from app.db import models as m
from app.domain.messages.services import MessageService

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.anyio


# ── harness ────────────────────────────────────────────────────────────


async def _mk_user(session: AsyncSession, name: str, *, superuser: bool = False) -> m.User:
    suffix = uuid.uuid4().hex[:8]
    user = m.User(
        email=f"{name}-{suffix}@move.test",
        name=name,
        username=f"{name}-{suffix}",
        is_superuser=superuser,
    )
    session.add(user)
    await session.flush()
    return user


async def _mk_stream(session: AsyncSession, name: str, owner: m.User, *, private: bool = False) -> m.Stream:
    stream = m.Stream(
        name=f"{name}-{uuid.uuid4().hex[:8]}",
        is_private=private,
        owner_id=owner.id,
    )
    session.add(stream)
    await session.flush()
    return stream


async def _mk_topic(
    session: AsyncSession,
    stream: m.Stream,
    subject: str,
    reporter: m.User,
    *,
    topic_type: str = "task",
) -> m.Topic:
    topic = m.Topic(
        stream_id=stream.id,
        subject=f"{subject} {uuid.uuid4().hex[:6]}",
        reporter_id=reporter.id,
        topic_type=topic_type,
    )
    session.add(topic)
    await session.flush()
    return topic


async def _mk_message(
    session: AsyncSession,
    topic: m.Topic,
    sender: m.User,
    content: str = "hello",
    **kwargs: object,
) -> m.Message:
    message = m.Message(topic_id=topic.id, sender_id=sender.id, content=content, **kwargs)
    session.add(message)
    await session.flush()
    return message


def _service(session: AsyncSession) -> MessageService:
    return MessageService(session=session)


# ── happy path ─────────────────────────────────────────────────────────


async def test_move_happy_path_bumps_target_activity(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        target = await _mk_topic(session, stream, "To", alice)
        message = await _mk_message(session, source, alice)
        before = target.last_activity_at

        result = await _service(session).move_message(
            message_id=message.id, target_topic_id=target.id, requester_id=alice.id
        )
        await session.flush()

        moved = await session.get(m.Message, message.id)
        assert str(moved.topic_id) == str(target.id)
        assert result.source.id == source.id
        assert result.target.id == target.id
        assert target.last_activity_at is not None
        assert (before is None) or (target.last_activity_at > before)


# ── 404 — never leak existence ─────────────────────────────────────────


async def test_move_404_when_source_invisible(db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        bob = await _mk_user(session, "bob")
        hidden = await _mk_stream(session, "private", alice, private=True)
        source = await _mk_topic(session, hidden, "Secret", alice)
        target = await _mk_topic(session, hidden, "Other", alice)
        message = await _mk_message(session, source, alice)

        with pytest.raises(NotFoundException, match="Message not found"):
            await _service(session).move_message(message_id=message.id, target_topic_id=target.id, requester_id=bob.id)


async def test_move_404_when_message_missing_or_deleted(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        target = await _mk_topic(session, stream, "To", alice)
        message = await _mk_message(session, source, alice)
        message.is_deleted = True
        await session.flush()

        with pytest.raises(NotFoundException, match="Message not found"):
            await _service(session).move_message(
                message_id=message.id, target_topic_id=target.id, requester_id=alice.id
            )

        with pytest.raises(NotFoundException, match="Message not found"):
            await _service(session).move_message(
                message_id="00000000-0000-0000-0000-000000000000",
                target_topic_id=target.id,
                requester_id=alice.id,
            )


async def test_move_404_when_target_invisible(db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        bob = await _mk_user(session, "bob")
        public = await _mk_stream(session, "public", alice)
        # bob's private stream — alice is neither owner, subscriber nor team member
        hidden = await _mk_stream(session, "private", bob, private=True)
        source = await _mk_topic(session, public, "From", alice)
        secret_target = await _mk_topic(session, hidden, "Secret", bob)
        message = await _mk_message(session, source, alice)

        with pytest.raises(NotFoundException, match="Topic not found"):
            await _service(session).move_message(
                message_id=message.id, target_topic_id=secret_target.id, requester_id=alice.id
            )


# ── 403 — sender or superuser only ─────────────────────────────────────


async def test_move_403_for_non_sender(db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        bob = await _mk_user(session, "bob")
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        target = await _mk_topic(session, stream, "To", alice)
        message = await _mk_message(session, source, alice)

        with pytest.raises(PermissionDeniedException, match="You can only move your own messages"):
            await _service(session).move_message(message_id=message.id, target_topic_id=target.id, requester_id=bob.id)


async def test_move_superuser_may_move_anyones(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        root = await _mk_user(session, "root", superuser=True)
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        target = await _mk_topic(session, stream, "To", alice)
        message = await _mk_message(session, source, alice)

        result = await _service(session).move_message(
            message_id=message.id, target_topic_id=target.id, requester_id=root.id, is_superuser=True
        )
        assert result.target.id == target.id


# ── 400 — anchored / system / no-op ────────────────────────────────────


async def test_move_400_first_message_anchored(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        target = await _mk_topic(session, stream, "To", alice)
        description = await _mk_message(session, source, alice, is_first_message=True)

        with pytest.raises(ValueError, match="cannot be moved"):
            await _service(session).move_message(
                message_id=description.id, target_topic_id=target.id, requester_id=alice.id
            )


async def test_move_400_system_sender(db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        target = await _mk_topic(session, stream, "To", alice)
        anchor = await _mk_message(session, source, alice, sender_type="system")

        with pytest.raises(ValueError, match="System messages"):
            await _service(session).move_message(message_id=anchor.id, target_topic_id=target.id, requester_id=alice.id)


async def test_move_400_same_topic(db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        message = await _mk_message(session, source, alice)

        with pytest.raises(ValueError, match="already in that topic"):
            await _service(session).move_message(
                message_id=message.id, target_topic_id=source.id, requester_id=alice.id
            )


# ── pins ───────────────────────────────────────────────────────────────


async def test_topic_pins_never_follow(db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    async with sessionmaker() as session:
        from sqlalchemy import select

        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        target = await _mk_topic(session, stream, "To", alice)
        message = await _mk_message(session, source, alice)
        session.add(m.PinnedMessage(topic_id=source.id, message_id=message.id, pinned_by=alice.id))
        await session.flush()

        await _service(session).move_message(message_id=message.id, target_topic_id=target.id, requester_id=alice.id)
        await session.flush()

        remaining = (
            await session.execute(select(m.PinnedMessage).where(m.PinnedMessage.message_id == message.id))
        ).all()
        assert remaining == []


async def test_stream_pin_survives_same_stream_move(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        from sqlalchemy import select

        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        target = await _mk_topic(session, stream, "To", alice)
        message = await _mk_message(session, source, alice)
        session.add(m.StreamPin(stream_id=stream.id, message_id=message.id, pinned_by=alice.id))
        await session.flush()

        await _service(session).move_message(message_id=message.id, target_topic_id=target.id, requester_id=alice.id)
        await session.flush()

        remaining = (await session.execute(select(m.StreamPin).where(m.StreamPin.message_id == message.id))).all()
        assert len(remaining) == 1  # the pin keeps working within the stream


async def test_stream_pin_dropped_on_cross_stream_move(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        from sqlalchemy import select

        alice = await _mk_user(session, "alice")
        stream_a = await _mk_stream(session, "a", alice)
        stream_b = await _mk_stream(session, "b", alice)
        source = await _mk_topic(session, stream_a, "From", alice)
        target = await _mk_topic(session, stream_b, "To", alice)
        message = await _mk_message(session, source, alice)
        session.add(m.StreamPin(stream_id=stream_a.id, message_id=message.id, pinned_by=alice.id))
        await session.flush()

        await _service(session).move_message(message_id=message.id, target_topic_id=target.id, requester_id=alice.id)
        await session.flush()

        remaining = (await session.execute(select(m.StreamPin).where(m.StreamPin.message_id == message.id))).all()
        assert remaining == []


# ── read-only lobby gate ───────────────────────────────────────────────


async def test_move_into_read_only_lobby_refuses_non_moderator(
    db_cleanup: None,
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        member = await _mk_user(session, "member")
        stream = await _mk_stream(session, "broadcast", owner)
        stream.lobby_read_only = True
        lobby = await _mk_topic(session, stream, "lobby", owner, topic_type="lobby")
        source = await _mk_topic(session, stream, "From", member)
        message = await _mk_message(session, source, member)

        with pytest.raises(PermissionDeniedException, match="read-only"):
            await _service(session).move_message(
                message_id=message.id, target_topic_id=lobby.id, requester_id=member.id
            )
