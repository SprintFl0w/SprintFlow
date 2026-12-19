"""HN → simple-topics hourly sync (SAQ cron ``0 * * * *``).

See the package docstring for the shape. Every exit path returns a
summary dict and never raises — a cron job must not crash the worker.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import func, select
from structlog import get_logger

from app.db import models as m

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = get_logger()

HN_API_BASE = "https://hacker-news.firebaseio.com/v0"
TOP_N = 20
STREAM_SLUG = "hacker-news"
STREAM_NAME = "Hacker News"
BOT_SLUG = "hn-aggregator"
HTTP_TIMEOUT = 15.0

TASK_NAME = "hn_hourly_sync"


def _engine() -> Any:
    from app.lib.settings import get_settings

    return get_settings().db.get_engine()


async def hn_hourly_sync(ctx: dict[str, Any]) -> dict[str, Any]:
    """SAQ entry: one hourly sync on a fresh session."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    session_factory = async_sessionmaker(_engine(), expire_on_commit=False)
    async with session_factory() as session:
        try:
            result = await sync_top_stories(session)
        except Exception as exc:  # noqa: BLE001 — cron: log-and-continue
            await session.rollback()
            await logger.aerror("hn.sync_failed", error=f"{type(exc).__name__}: {exc}"[:300])
            return {"status": "error", "error": f"{type(exc).__name__}: {exc}"[:300]}
        await logger.ainfo("hn.sync", **result)
        return result


# ── the sync ─────────────────────────────────────────────────────────────


async def sync_top_stories(session: AsyncSession) -> dict[str, Any]:
    """Top 20 HN stories → one SIMPLE topic each (idempotent by subject)."""
    from app.domain.webhooks.service import _post_as_bot, broadcast_topic_created

    stream = await _ensure_stream(session)
    if stream is None:
        return {"status": "skipped", "reason": "no active superuser"}

    bot = await _ensure_bot(session, stream)
    if not bot.is_active:
        return {"status": "paused"}

    stories = await fetch_top(TOP_N)
    created = 0
    for item in stories:
        subject = story_subject(item)
        topic = await find_topic(session, stream.id, subject)
        if topic is not None:
            continue
        topic = await create_simple_topic(session, stream, bot, subject)
        created += 1
        await _post_as_bot(session, None, bot, topic, story_message(item))
        await broadcast_topic_created(session, None, topic, stream)

    await session.commit()
    return {"status": "ok", "stories": len(stories), "topics_created": created}


async def _first_superuser_id(session: AsyncSession) -> str | None:
    row = await session.execute(
        select(m.User.id).where(m.User.is_superuser.is_(True), m.User.is_active.is_(True)).limit(1)
    )
    return row.scalar_one_or_none()


async def _ensure_stream(session: AsyncSession) -> m.Stream | None:
    """The public simple-mode ``hacker-news`` stream (created when missing)."""
    owner_id = await _first_superuser_id(session)
    if owner_id is None:
        return None
    stream = (
        await session.execute(select(m.Stream).where(m.Stream.slug == STREAM_SLUG))
    ).scalar_one_or_none()
    if stream is not None:
        return stream
    stream = m.Stream(
        name=STREAM_NAME,
        slug=STREAM_SLUG,
        is_private=False,
        mode="simple",
        owner_id=owner_id,
        description="Top Hacker News stories — one simple topic per story, synced hourly.",
    )
    session.add(stream)
    await session.flush([stream])
    await logger.ainfo("hn.stream_created", id=str(stream.id))
    return stream


async def _ensure_bot(session: AsyncSession, stream: m.Stream) -> m.Bot:
    """The ``hn-aggregator`` webhook bot (re-created when missing)."""
    from app.domain.webhooks.service import WebhookBotService

    bot = (
        await session.execute(select(m.Bot).where(m.Bot.slug == BOT_SLUG))
    ).scalar_one_or_none()
    if bot is not None:
        return bot
    owner_id = await _first_superuser_id(session)
    registered = await WebhookBotService(session=session).register(
        name=STREAM_NAME,
        service_name="hackernews",
        owner_id=owner_id,
        slug=BOT_SLUG,
        description="Syncs HN's top 20 into simple topics every hour.",
        stream_id=stream.id,
    )
    await logger.ainfo("hn.bot_registered", id=str(registered.bot.id))
    return registered.bot


async def find_topic(session: AsyncSession, stream_id: str, subject: str) -> m.Topic | None:
    """Exact-then-case-insensitive subject lookup within the stream."""
    topic = (
        await session.execute(
            select(m.Topic).where(m.Topic.stream_id == stream_id, m.Topic.subject == subject)
        )
    ).scalar_one_or_none()
    if topic is not None:
        return topic
    return (
        await session.execute(
            select(m.Topic).where(
                m.Topic.stream_id == stream_id,
                func.lower(m.Topic.subject) == subject.lower(),
            )
        )
    ).scalar_one_or_none()


async def create_simple_topic(
    session: AsyncSession, stream: m.Stream, bot: m.Bot, subject: str
) -> m.Topic:
    from app.lib.utils.stream_statuses import default_status_for_stream

    topic = m.Topic(
        stream_id=str(stream.id),
        subject=subject,
        topic_type="simple",
        status=await default_status_for_stream(session, str(stream.id)),
        priority="normal",
        progress="empty",
        reporter_id=str(bot.user_id),
        last_activity_at=datetime.now(UTC),
    )
    session.add(topic)
    await session.flush([topic])
    return topic


# ── HN fetch + rendering ─────────────────────────────────────────────────


def story_subject(item: dict) -> str:
    """The topic subject = the story title."""
    return (str(item.get("title") or "").strip() or "(untitled)")[:1024]


def story_message(item: dict) -> str:
    """One markdown line: linked title, score, comments, article URL."""
    discussion = f"https://news.ycombinator.com/item?id={item['id']}"
    parts = [f"**[{story_subject(item)}]({discussion})**"]
    score = item.get("score")
    comments = item.get("descendants")
    stats = []
    if isinstance(score, int):
        stats.append(f"{score} points")
    if isinstance(comments, int):
        stats.append(f"{comments} comments")
    if stats:
        parts.append(" — " + " · ".join(stats))
    content = "".join(parts)
    url = item.get("url")
    if isinstance(url, str) and url and url != discussion:
        content += f"\n{url}"
    return content


async def fetch_top(n: int) -> list[dict]:
    """The current top ``n`` HN items (missing/deleted items dropped)."""
    import asyncio

    import httpx

    async with httpx.AsyncClient(timeout=HTTP_TIMEOUT, follow_redirects=True) as client:
        response = await client.get(f"{HN_API_BASE}/topstories.json")
        response.raise_for_status()
        ids = [int(sid) for sid in response.json()[:n] if sid]

        async def one(story_id: int) -> dict | None:
            try:
                item_response = await client.get(f"{HN_API_BASE}/item/{story_id}.json")
                item_response.raise_for_status()
                return item_response.json()
            except Exception:  # noqa: BLE001 — one bad item never kills the batch
                return None

        items = await asyncio.gather(*(one(sid) for sid in ids))

    return [item for item in items if item and item.get("title")]
