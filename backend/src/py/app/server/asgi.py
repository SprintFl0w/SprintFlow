from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from litestar import Litestar


def create_app() -> Litestar:
    """Create ASGI application.

    Returns:
        The ASGI application.
    """
    from litestar_saq.config import QueueConfig

    # private SAQ hook (no public setter) — forces asyncpg autocommit pools
    QueueConfig._POOL_KWARGS = {"autocommit": True}  # type: ignore[attr-defined]
    from litestar import Litestar

    from app.server.core import ApplicationCore

    async def prewarm_db_pool(app: Litestar) -> None:
        """F7 v3 perf: open the pool's base connections and populate their
        prepared-statement caches before traffic arrives.

        Postgres plans each distinct statement per session — a burst that
        grows the pool pays full planning cost on every new connection
        (~100-200ms per hot query). Warming the base connections up front
        keeps burst traffic on warm plans.
        """
        import asyncio

        from advanced_alchemy.filters import LimitOffset
        from sqlalchemy import select
        from sqlalchemy.ext.asyncio import AsyncSession
        from sqlalchemy.orm import noload

        from app.db import models as m
        from app.domain.topics.services import TopicService
        from app.lib.settings import get_settings

        engine = get_settings().db.get_engine()
        # Warm the CONFIGURED base pool size — not a hardcoded count. This
        # runs per granian worker at boot: N workers × hardcoded 16 blew
        # past Postgres max_connections=100 at 6+ workers (lifespan crash:
        # TooManyConnectionsError before serving a single request). The
        # pool itself won't keep more than POOL_SIZE base connections
        # anyway, so warming beyond it is wasted work.
        pool_size = engine.pool.size() if hasattr(engine.pool, "size") else 16

        async def warm_one(idx: int) -> None:
            async with AsyncSession(engine) as session:
                # Run the hot statements on EVERY connection — prepared
                # statement (and plan) caches are per connection.
                await session.execute(select(m.User).limit(1))
                svc = TopicService(session=session)
                await svc.list_and_count(
                    LimitOffset(limit=1, offset=0),
                    load=[noload("*")],
                )
                await session.commit()

        await asyncio.gather(*(warm_one(i) for i in range(max(1, pool_size))))

    # Same-origin analytics proxy (no-op routes while UMAMI_INTERNAL_URL is
    # unset — see app/lib/analytics.py + docs/ANALYTICS.md).
    from app.lib.analytics import (
        analytics_collect,
        analytics_script,
        close_client as close_analytics_client,
        open_client as open_analytics_client,
    )

    return Litestar(
        plugins=[ApplicationCore()],
        route_handlers=[analytics_script, analytics_collect],
        on_startup=[prewarm_db_pool, open_analytics_client],
        on_shutdown=[close_analytics_client],
    )
