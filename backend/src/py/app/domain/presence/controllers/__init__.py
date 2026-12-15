"""Presence controllers: `GET /api/presence` — batch status snapshot.

Presence is event-driven over the omni socket (``presence.updated`` on the
``presence:all`` channel, which every authenticated socket subscribes to);
this endpoint hydrates the initial map at boot so the UI doesn't flash
everyone offline until the first event arrives.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from litestar import Controller, get
from sqlalchemy import select

from app.db import models as m
from app.domain.realtime.user_presence import compute_status

if TYPE_CHECKING:
    from litestar import Request
    from litestar.security.jwt import Token


class PresenceController(Controller):
    """User presence snapshot."""

    tags = ["Presence"]
    path = "/api/presence"

    @get(operation_id="GetUserPresence", path="/")
    async def get_presence(
        self,
        request: Request[m.User, Token, Any],
        ids: str | None = None,
    ) -> dict:
        """Presence status for active users (or the requested ids).

        Any active user may read presence — the same visibility as the user
        list itself. Uses the sessionless engine (same pattern as the omni
        handler's authorization lookups): a 3-column select doesn't need the
        AA repository machinery.

        Args:
            request: Authenticated request.
            ids: Optional comma-separated user ids to filter to.

        Returns:
            ``{"statuses": {user_id: "online"|"away"|"offline"},
            "last_seen": {user_id: iso}, "as_of": iso}`` — ``last_seen`` is
            the raw snapshot column (2026-11): the right-panel roster turns
            it into "offline for N days" hover labels.
        """
        wanted: list[str] = []
        if ids:
            import uuid as _uuid

            for raw in ids.split(","):
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    wanted.append(str(_uuid.UUID(raw)))
                except ValueError:
                    continue
            if not wanted:
                return {
                    "statuses": {},
                    "last_seen": {},
                    "as_of": datetime.now(UTC).isoformat(),
                }

        stmt = select(m.User.id, m.User.last_seen_at, m.User.presence_status).where(
            m.User.is_active.is_(True),
            m.User.is_bot.is_(False),
        )
        if wanted:
            stmt = stmt.where(m.User.id.in_(wanted))

        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.lib.settings import get_settings

        engine = get_settings().db.get_engine()
        session_factory = async_sessionmaker(engine, expire_on_commit=False)
        async with session_factory() as session:
            rows = (await session.execute(stmt)).all()

        statuses = {str(row.id): compute_status(row.last_seen_at, row.presence_status) for row in rows}
        last_seen = {
            str(row.id): (row.last_seen_at.isoformat() if row.last_seen_at else None) for row in rows
        }
        for wid in wanted:  # requested-but-unknown ids read as offline
            statuses.setdefault(wid, "offline")
            last_seen.setdefault(wid, None)
        return {
            "statuses": statuses,
            "last_seen": last_seen,
            "as_of": datetime.now(UTC).isoformat(),
        }
