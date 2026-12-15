"""Dependency providers for the bots domain."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.bots.services import BotService


def provide_bot_service(db_session: AsyncSession) -> BotService:
    """Build a BotService bound to the request's SQLAlchemy session.

    ``db_session`` is the dependency key registered by the Advanced
    Alchemy Litestar plugin.
    """
    return BotService(db_session)
