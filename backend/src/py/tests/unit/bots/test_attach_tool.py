"""Sprinty file tools — attach_files staging + move_message (2026-11).

The agent's attach_files tool must stage ONLY attachments the requester
can actually read (fail closed — a skipped id must not reveal whether it
was missing or unreadable), and move_message runs with the requester's
authority through the same service the REST endpoint uses.

Sessions are opened INSIDE each test (uuid-unique rows, like the
integration suite) so connection lifecycle never crosses event loops.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext
from app.domain.bots.agent.tools._file_tools import tool_attach_files, tool_move_message

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.anyio


# ── harness ────────────────────────────────────────────────────────────


def _ctx(session: AsyncSession, user: m.User) -> AgentContext:
    return AgentContext(
        session=session,
        requester_id=str(user.id),
        requester_name=user.name or "user",
        is_admin=bool(user.is_superuser),
    )


async def _mk_user(session: AsyncSession, name: str, *, superuser: bool = False) -> m.User:
    suffix = uuid.uuid4().hex[:8]
    user = m.User(
        email=f"{name}-{suffix}@tools.test",
        name=name,
        username=f"{name}-{suffix}",
        is_superuser=superuser,
    )
    session.add(user)
    await session.flush()
    return user


async def _mk_stream(session: AsyncSession, name: str, owner: m.User, *, private: bool = False) -> m.Stream:
    stream = m.Stream(name=f"{name}-{uuid.uuid4().hex[:8]}", is_private=private, owner_id=owner.id)
    session.add(stream)
    await session.flush()
    return stream


async def _mk_topic(session: AsyncSession, stream: m.Stream, subject: str, reporter: m.User) -> m.Topic:
    topic = m.Topic(stream_id=stream.id, subject=f"{subject} {uuid.uuid4().hex[:6]}", reporter_id=reporter.id)
    session.add(topic)
    await session.flush()
    return topic


async def _mk_message(session: AsyncSession, topic: m.Topic, sender: m.User, content: str = "hi") -> m.Message:
    message = m.Message(topic_id=topic.id, sender_id=sender.id, content=content)
    session.add(message)
    await session.flush()
    return message


def _mk_attachment(uploader: m.User, message: m.Message, filename: str = "spec.pdf") -> m.Attachment:
    return m.Attachment(
        uploader_id=uploader.id,
        message_id=message.id,
        filename=filename,
        mime_type="application/pdf",
        size_bytes=10,
        storage_key=f"2026/11/{uuid.uuid4().hex}/{filename}",
        preview_kind="pdf",
        kind="message",
    )


# ── attach_files: reply staging ────────────────────────────────────────


async def test_reply_staging_writes_notes(db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        topic = await _mk_topic(session, stream, "T1", alice)
        message = await _mk_message(session, topic, alice)
        att = _mk_attachment(alice, message)
        session.add(att)
        await session.flush()

        ctx = _ctx(session, alice)
        result = await tool_attach_files(ctx, [str(att.id)])

        assert "staged for your reply" in result
        assert "spec.pdf" in result
        assert ctx.notes["reply_attachment_ids"] == [str(att.id)]


async def test_unreadable_attachment_skipped_fail_closed(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        bob = await _mk_user(session, "bob")
        # bob's private stream — alice can read neither the message nor its file
        hidden = await _mk_stream(session, "private", bob, private=True)
        secret_topic = await _mk_topic(session, hidden, "Secret", bob)
        secret_message = await _mk_message(session, secret_topic, bob)
        secret_att = _mk_attachment(bob, secret_message, filename="secret.pdf")
        session.add(secret_att)
        await session.flush()

        ctx = _ctx(session, alice)
        result = await tool_attach_files(ctx, [str(secret_att.id)])

        assert "No readable files to attach" in result
        assert "Skipped 1" in result
        # nothing staged — and the note must not reveal the file's name
        assert "secret.pdf" not in result
        assert "reply_attachment_ids" not in ctx.notes


async def test_mixed_ids_stage_only_readable_ones(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        bob = await _mk_user(session, "bob")
        stream = await _mk_stream(session, "proj", alice)
        hidden = await _mk_stream(session, "private", bob, private=True)
        topic = await _mk_topic(session, stream, "T1", alice)
        message = await _mk_message(session, topic, alice)
        secret_topic = await _mk_topic(session, hidden, "Secret", bob)
        secret_message = await _mk_message(session, secret_topic, bob)

        visible = _mk_attachment(alice, message, filename="ok.pdf")
        hidden_att = _mk_attachment(bob, secret_message, filename="hidden.pdf")
        session.add_all([visible, hidden_att])
        await session.flush()

        ctx = _ctx(session, alice)
        result = await tool_attach_files(ctx, [str(visible.id), str(hidden_att.id)])

        assert "1 file(s) staged for your reply: ok.pdf" in result
        assert "Skipped 1" in result
        assert "hidden" not in result
        assert ctx.notes["reply_attachment_ids"] == [str(visible.id)]


async def test_junk_ids_are_skipped_not_crashed(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        ctx = _ctx(session, alice)
        result = await tool_attach_files(ctx, ["not-a-uuid", ""])
        assert "No readable files to attach" in result


# ── attach_files: topic target ─────────────────────────────────────────


async def test_topic_target_shares_onto_task_file_list(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        source_topic = await _mk_topic(session, stream, "Source", alice)
        task = await _mk_topic(session, stream, "Target", alice)
        message = await _mk_message(session, source_topic, alice)
        att = _mk_attachment(alice, message)
        session.add(att)
        await session.commit()

        ctx = _ctx(session, alice)
        result = await tool_attach_files(ctx, [str(att.id)], target="topic", topic_id=task.subject)

        assert "attached to" in result and task.subject in result
        rows = (
            await session.execute(m.Attachment.__table__.select().where(m.Attachment.topic_id == str(task.id)))
        ).all()
        assert len(rows) == 1
        # the source row is untouched (still on its message)
        src = await session.get(m.Attachment, att.id)
        assert str(src.message_id) == str(message.id)
        assert src.topic_id is None


# ── attach_files: message target ───────────────────────────────────────


async def test_message_target_appends_to_existing_message(
    db_cleanup: None,
    sessionmaker: async_sessionmaker[AsyncSession],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        topic = await _mk_topic(session, stream, "T1", alice)
        first = await _mk_message(session, topic, alice)
        second = await _mk_message(session, topic, alice, content="second")
        att = _mk_attachment(alice, first)
        session.add(att)
        await session.commit()

        published: list[tuple[dict, str]] = []

        class Bridge:
            async def wait_published(self, event: dict, channel: str) -> None:
                published.append((event, channel))

        ctx = _ctx(session, alice)
        ctx.channels = Bridge()
        result = await tool_attach_files(ctx, [str(att.id)], target="message", message_id=str(second.id))

        assert "attached to message" in result
        rows = (
            await session.execute(m.Attachment.__table__.select().where(m.Attachment.message_id == str(second.id)))
        ).all()
        assert len(rows) == 1
        # the full-payload message.edited event reaches the topic channel
        assert any(ch == f"topic:{topic.id}" for _, ch in published)
        event = next(e for e, ch in published if ch == f"topic:{topic.id}")
        assert event["type"] == "message.edited"
        assert event["message"]["id"] == str(second.id)
        assert len(event["attachments"]) == 1


async def test_message_target_refuses_other_peoples_human_messages(
    db_cleanup: None,
    sessionmaker: async_sessionmaker[AsyncSession],
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        bob = await _mk_user(session, "bob")
        stream = await _mk_stream(session, "proj", alice)
        topic = await _mk_topic(session, stream, "T1", alice)
        bobs_message = await _mk_message(session, topic, bob)
        att = _mk_attachment(alice, bobs_message)
        session.add(att)
        await session.commit()

        ctx = _ctx(session, alice)
        result = await tool_attach_files(ctx, [str(att.id)], target="message", message_id=str(bobs_message.id))

        assert "only attach files to your own messages" in result


async def test_message_target_allows_bot_messages(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        bot = await _mk_user(session, "sprinty", superuser=False)
        bot.is_bot = True
        await session.flush()
        stream = await _mk_stream(session, "proj", alice)
        topic = await _mk_topic(session, stream, "T1", alice)
        bot_message = await _mk_message(session, topic, bot)
        att = _mk_attachment(alice, bot_message)
        session.add(att)
        await session.commit()

        ctx = _ctx(session, alice)
        result = await tool_attach_files(ctx, [str(att.id)], target="message", message_id=str(bot_message.id))

        assert "attached to message" in result


# ── move_message tool ──────────────────────────────────────────────────


async def test_move_tool_moves_and_names_target(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        target = await _mk_topic(session, stream, "To", alice)
        message = await _mk_message(session, source, alice)

        ctx = _ctx(session, alice)
        result = await tool_move_message(ctx, str(message.id), target.subject)

        assert f"**{target.subject}**" in result
        moved = await session.get(m.Message, message.id)
        assert str(moved.topic_id) == str(target.id)


async def test_move_tool_refuses_foreign_message(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        bob = await _mk_user(session, "bob")
        stream = await _mk_stream(session, "proj", alice)
        source = await _mk_topic(session, stream, "From", alice)
        target = await _mk_topic(session, stream, "To", alice)
        message = await _mk_message(session, source, alice)
        await session.commit()
        # capture ids as plain strings — the tool's rollback expires the
        # seed instances, and expired-attribute access cannot lazy-load
        message_id = str(message.id)
        source_id = str(source.id)

        ctx = _ctx(session, bob)
        result = await tool_move_message(ctx, message_id, target.subject)

        assert "You can only move your own messages" in result
        # verify persisted state in a FRESH session — the tool rolled the
        # caller's transaction back, and the move must not have happened
        async with sessionmaker() as verify:
            moved = await verify.get(m.Message, message_id)
            assert str(moved.topic_id) == source_id  # untouched


async def test_move_tool_unknown_target(db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    async with sessionmaker() as session:
        alice = await _mk_user(session, "alice")
        ctx = _ctx(session, alice)
        result = await tool_move_message(ctx, "not-a-uuid", "No Such Topic")
        assert "not found" in result
