"""Zero-copy attachment sharing + reference-counted byte deletion (2026-11).

An ``Attachment`` has exactly ONE owner plus a ``storage_key`` pointing at
bytes in app/lib/storage. Sharing creates a NEW row referencing the SAME
key (no bytes duplicated, no owner stolen); deletion of the underlying
bytes must only happen when the last row referencing them goes away.

Sessions are opened INSIDE each test (uuid-unique rows, like the
integration suite) so connection lifecycle never crosses event loops.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest

from app.db import models as m
from app.domain.files.services import AttachmentService
from app.lib import storage

if TYPE_CHECKING:
    from pathlib import Path

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.anyio


# ── harness ────────────────────────────────────────────────────────────


async def _mk_user(session: AsyncSession, name: str) -> m.User:
    suffix = uuid.uuid4().hex[:8]
    user = m.User(email=f"{name}-{suffix}@sharing.test", name=name, username=f"{name}-{suffix}")
    session.add(user)
    await session.flush()
    return user


async def _mk_stream(session: AsyncSession, name: str, owner: m.User | None = None) -> m.Stream:
    stream = m.Stream(name=f"{name}-{uuid.uuid4().hex[:8]}", is_private=False, owner_id=owner.id if owner else None)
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


def _mk_attachment(
    uploader: m.User,
    *,
    message: m.Message | None = None,
    topic: m.Topic | None = None,
    filename: str = "spec.pdf",
    storage_key: str = "2026/11/k/spec.pdf",
) -> m.Attachment:
    return m.Attachment(
        uploader_id=uploader.id,
        message_id=message.id if message else None,
        topic_id=topic.id if topic else None,
        filename=filename,
        mime_type="application/pdf",
        size_bytes=1234,
        storage_key=storage_key,
        width=800,
        height=600,
        thumb_key="2026/11/k/spec_thumb.webp",
        preview_kind="pdf",
        is_animated=False,
        duration_ms=None,
        kind="message" if message else ("topic" if topic else "message"),
    )


# ── share_to_message ───────────────────────────────────────────────────


async def test_share_to_message_creates_new_row_same_key(
    db_cleanup, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        uploader = await _mk_user(session, "alice")
        bot = await _mk_user(session, "sprinty")
        stream = await _mk_stream(session, "proj", owner=uploader)
        topic = await _mk_topic(session, stream, "T1", uploader)
        source_message = await _mk_message(session, topic, uploader)
        reply = await _mk_message(session, topic, uploader, content="reply")

        att = _mk_attachment(uploader, message=source_message)
        session.add(att)
        await session.flush()

        created = await AttachmentService(session=session).share_to_message([str(att.id)], reply.id, bot.id)
        await session.flush()

        assert len(created) == 1
        row = created[0]
        assert row.id != att.id
        # same bytes, same metadata — a fresh OWNER, nothing moved
        assert row.storage_key == att.storage_key
        assert row.filename == "spec.pdf"
        assert row.mime_type == "application/pdf"
        assert row.size_bytes == 1234
        assert row.width == 800 and row.height == 600
        assert row.thumb_key == "2026/11/k/spec_thumb.webp"
        assert row.preview_kind == "pdf"
        assert row.is_animated is False
        assert str(row.message_id) == str(reply.id)
        assert str(row.uploader_id) == str(bot.id)
        assert row.kind == "message"

        # the SOURCE row is untouched — still on the original message
        source = await session.get(m.Attachment, att.id)
        assert str(source.message_id) == str(source_message.id)
        assert str(source.uploader_id) == str(uploader.id)


async def test_share_to_message_dedupes_and_skips_unknown_ids(
    db_cleanup, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        uploader = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", owner=uploader)
        topic = await _mk_topic(session, stream, "T1", uploader)
        message = await _mk_message(session, topic, uploader)
        att = _mk_attachment(uploader, message=message)
        session.add(att)
        await session.flush()

        svc = AttachmentService(session=session)
        created = await svc.share_to_message(
            [str(att.id), str(att.id), "not-a-uuid", "00000000-0000-0000-0000-000000000000"],
            message.id,
            uploader.id,
        )
        assert len(created) == 1  # deduped; junk + unknown ids ignored


async def test_share_to_topic_creates_topic_rows(db_cleanup, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
    async with sessionmaker() as session:
        uploader = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", owner=uploader)
        source_topic = await _mk_topic(session, stream, "Source task", uploader)
        target_topic = await _mk_topic(session, stream, "Target task", uploader)
        message = await _mk_message(session, source_topic, uploader)

        att = _mk_attachment(uploader, message=message)
        session.add(att)
        await session.flush()

        created = await AttachmentService(session=session).share_to_topic([str(att.id)], target_topic.id, uploader.id)
        await session.flush()

        assert len(created) == 1
        row = created[0]
        assert str(row.topic_id) == str(target_topic.id)
        assert row.message_id is None
        assert row.kind == "topic"
        assert row.storage_key == att.storage_key

        # source untouched — still on its message
        source = await session.get(m.Attachment, att.id)
        assert str(source.message_id) == str(message.id)
        assert source.topic_id is None


# ── remove() reference counting ────────────────────────────────────────


@pytest.fixture(name="storage_dir")
def fx_storage_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Local storage rooted at a throwaway dir (xdist-worker unique)."""
    monkeypatch.setenv("ATTACHMENT_STORAGE_BACKEND", "local")
    monkeypatch.setenv("ATTACHMENT_STORAGE_DIR", str(tmp_path / "attachments"))
    return tmp_path / "attachments"


async def _uploaded_attachment(
    session: AsyncSession, uploader: m.User, message: m.Message, storage_dir: Path
) -> m.Attachment:
    key, size = storage.save_bytes(b"pdf-bytes-here", "spec.pdf")
    assert (storage_dir / key).is_file()
    att = m.Attachment(
        uploader_id=uploader.id,
        message_id=message.id,
        filename="spec.pdf",
        mime_type="application/pdf",
        size_bytes=size,
        storage_key=key,
        preview_kind="pdf",
        kind="message",
    )
    session.add(att)
    await session.flush()
    return att


async def test_remove_deletes_bytes_when_last_reference(
    db_cleanup: None,
    sessionmaker: async_sessionmaker[AsyncSession],
    storage_dir: Path,
) -> None:
    async with sessionmaker() as session:
        uploader = await _mk_user(session, "alice")
        stream = await _mk_stream(session, "proj", owner=uploader)
        topic = await _mk_topic(session, stream, "T1", uploader)
        message = await _mk_message(session, topic, uploader)
        att = await _uploaded_attachment(session, uploader, message, storage_dir)

        await AttachmentService(session=session).remove(att.id, requester_id=uploader.id)
        await session.commit()

        # the last row referencing the key is gone → the bytes go with it
        with pytest.raises(FileNotFoundError):
            storage.open_file(att.storage_key)
        assert await session.get(m.Attachment, att.id) is None


async def test_remove_keeps_bytes_while_sibling_exists(
    db_cleanup: None,
    sessionmaker: async_sessionmaker[AsyncSession],
    storage_dir: Path,
) -> None:
    async with sessionmaker() as session:
        uploader = await _mk_user(session, "alice")
        bot = await _mk_user(session, "sprinty")
        stream = await _mk_stream(session, "proj", owner=uploader)
        topic = await _mk_topic(session, stream, "T1", uploader)
        message = await _mk_message(session, topic, uploader)
        reply = await _mk_message(session, topic, uploader, content="reply")
        att = await _uploaded_attachment(session, uploader, message, storage_dir)

        svc = AttachmentService(session=session)
        # zero-copy share → two rows, one storage_key
        shared = await svc.share_to_message([str(att.id)], reply.id, bot.id)
        await session.flush()

        # removing the ORIGINAL row must NOT corrupt the sibling's file
        await svc.remove(att.id, requester_id=uploader.id)
        await session.commit()

        path, filename = storage.open_file(att.storage_key)
        assert path.is_file() and filename == "spec.pdf"
        sibling = await session.get(m.Attachment, shared[0].id)
        assert sibling is not None
        assert sibling.storage_key == att.storage_key


async def test_remove_then_sibling_remove_deletes_bytes(
    db_cleanup: None,
    sessionmaker: async_sessionmaker[AsyncSession],
    storage_dir: Path,
) -> None:
    """The bytes only die when the LAST row referencing them goes."""
    async with sessionmaker() as session:
        uploader = await _mk_user(session, "alice")
        bot = await _mk_user(session, "sprinty")
        stream = await _mk_stream(session, "proj", owner=uploader)
        topic = await _mk_topic(session, stream, "T1", uploader)
        message = await _mk_message(session, topic, uploader)
        reply = await _mk_message(session, topic, uploader, content="reply")
        att = await _uploaded_attachment(session, uploader, message, storage_dir)

        svc = AttachmentService(session=session)
        shared = await svc.share_to_message([str(att.id)], reply.id, bot.id)
        await svc.remove(att.id, requester_id=uploader.id)
        await session.commit()
        # sibling still serves the file
        assert storage.open_file(att.storage_key)[0].is_file()

        await svc.remove(shared[0].id, requester_id=bot.id)
        await session.commit()
        with pytest.raises(FileNotFoundError):
            storage.open_file(att.storage_key)
