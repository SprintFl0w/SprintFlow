"""Dependency providers for the DM domain."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.dms.services import DirectMessageService


def provide_direct_message_service(db_session: AsyncSession) -> DirectMessageService:
    """Build a DirectMessageService bound to the request's session.

    ``db_session`` is the dependency key registered by the Advanced
    Alchemy Litestar plugin.
    """
    return DirectMessageService(db_session)
