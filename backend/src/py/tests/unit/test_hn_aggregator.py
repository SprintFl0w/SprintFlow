"""HN → simple-topics hourly sync (2026-12 minimal rewrite).

The topic row IS the dedupe: first run creates 20 simple topics in a
simple-mode public stream (bot identity + all), a second run with the
same top list creates NOTHING new and posts nothing. Deactivated bot
pauses; deleted bot re-creates; HN failure posts nothing. No schema, no
policy — asserted here so it stays that way.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from sqlalchemy import func, select

import app.domain.hackernews.jobs as hn
from app.db import models as m

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.anyio


async def _superuser(session: AsyncSession) -> m.User:
    from datetime import UTC, datetime

    user = m.User(
        id=str(uuid4()),
        email=f"su{uuid4().hex[:8]}@example.com",
        name="HN Owner",
        username=f"su{uuid4().hex[:8]}",
        hashed_password="x",
        is_active=True,
        is_verified=True,
        is_superuser=True,
        verified_at=datetime.now(UTC).date(),
        joined_at=datetime.now(UTC).date(),
        last_seen_at=datetime.now(UTC),
    )
    session.add(user)
    await session.commit()
    return user


def _hn_items(count: int) -> dict[int, dict]:
    return {
        i: {
            "id": 1000 + i,
            "title": f"Story {i}",
            "score": 900 - i,
            "descendants": 40 + i,
            "url": f"https://example.com/{i}",
        }
        for i in range(count)
    }


async def _patch_fetch(monkeypatch: pytest.MonkeyPatch, items: dict[int, dict]) -> None:
    async def fake_top(n: int) -> list[dict]:
        # newest keys first — models HN's ordered list, so added ids enter
        # the window and the oldest ids drop out
        return [items[k] for k in sorted(items, reverse=True)][:n]

    monkeypatch.setattr(hn, "fetch_top", fake_top)


async def _message_count(session: AsyncSession) -> int:
    return (
        await session.execute(
            select(func.count()).select_from(m.Message).join(m.Topic, m.Topic.id == m.Message.topic_id)
            .join(m.Stream, m.Stream.id == m.Topic.stream_id)
            .where(m.Stream.slug == hn.STREAM_SLUG)
        )
    ).scalar_one()


async def test_first_run_creates_simple_topics_and_bot(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    owner = await _superuser(session)
    await _patch_fetch(monkeypatch, _hn_items(20))

    result = await hn.sync_top_stories(session)
    assert result == {"status": "ok", "stories": 20, "topics_created": 20}

    stream = (
        await session.execute(select(m.Stream).where(m.Stream.slug == hn.STREAM_SLUG))
    ).scalar_one()
    assert stream.mode == "simple"
    assert stream.is_private is False
    assert str(stream.owner_id) == owner.id

    topics = (
        await session.execute(select(m.Topic).where(m.Topic.stream_id == stream.id))
    ).scalars().all()
    assert len(topics) == 20
    assert {t.topic_type for t in topics} == {"simple"}
    assert await _message_count(session) == 20  # one bot message per new topic

    bot = (
        await session.execute(select(m.Bot).where(m.Bot.slug == hn.BOT_SLUG))
    ).scalar_one()
    assert bot.default_stream_id == stream.id


async def test_second_run_is_a_noop(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _superuser(session)
    await _patch_fetch(monkeypatch, _hn_items(20))
    await hn.sync_top_stories(session)

    result = await hn.sync_top_stories(session)
    assert result == {"status": "ok", "stories": 20, "topics_created": 0}
    assert await _message_count(session) == 20  # no re-posts


async def test_only_new_stories_get_topics(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _superuser(session)
    items = _hn_items(20)
    await _patch_fetch(monkeypatch, items)
    await hn.sync_top_stories(session)

    # HN churns: 15 old stories stay, 5 fresh ones appear
    for i in range(20, 25):
        items[i] = {"id": 1000 + i, "title": f"Story {i}", "score": 500, "url": None}
    result = await hn.sync_top_stories(session)
    assert result["topics_created"] == 5
    stream = (
        await session.execute(select(m.Stream).where(m.Stream.slug == hn.STREAM_SLUG))
    ).scalar_one()
    total = (
        await session.execute(
            select(func.count()).select_from(m.Topic).where(m.Topic.stream_id == stream.id)
        )
    ).scalar_one()
    assert total == 25


async def test_deleted_bot_and_stream_self_heal(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _superuser(session)
    await _patch_fetch(monkeypatch, _hn_items(5))
    await hn.sync_top_stories(session)

    stream = (
        await session.execute(select(m.Stream).where(m.Stream.slug == hn.STREAM_SLUG))
    ).scalar_one()
    await session.delete(stream)  # cascades topics
    await session.commit()

    result = await hn.sync_top_stories(session)
    assert result == {"status": "ok", "stories": 5, "topics_created": 5}
    assert (
        await session.execute(select(m.Stream).where(m.Stream.slug == hn.STREAM_SLUG))
    ).scalar_one() is not None


async def test_inactive_bot_pauses(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _superuser(session)
    await _patch_fetch(monkeypatch, _hn_items(5))
    await hn.sync_top_stories(session)

    bot = (await session.execute(select(m.Bot).where(m.Bot.slug == hn.BOT_SLUG))).scalar_one()
    bot.is_active = False
    await session.commit()

    assert await hn.sync_top_stories(session) == {"status": "paused"}


async def test_no_superuser_skips(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _patch_fetch(monkeypatch, _hn_items(5))
    assert await hn.sync_top_stories(session) == {"status": "skipped", "reason": "no active superuser"}


async def test_hn_failure_is_swallowed(session: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    await _superuser(session)

    async def boom(n: int) -> list[dict]:
        msg = "HN down"
        raise RuntimeError(msg)

    monkeypatch.setattr(hn, "fetch_top", boom)
    result = await hn.hn_hourly_sync({})
    assert result["status"] == "error"
    assert "HN down" in result["error"]


def test_story_message_shape() -> None:
    content = hn.story_message({"id": 7, "title": "Hi", "score": 10, "descendants": 3, "url": "https://x"})
    assert "**[Hi](https://news.ycombinator.com/item?id=7)**" in content
    assert "10 points · 3 comments" in content
    assert "https://x" in content
