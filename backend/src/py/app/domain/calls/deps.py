"""Calls dependency providers."""

from __future__ import annotations

from collections.abc import AsyncGenerator

from litestar.channels import ChannelsPlugin
from litestar.params import Dependency
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.calls.services import CallService


async def provide_call_service(
    db_session: AsyncSession,
    channels: ChannelsPlugin = Dependency(),
) -> AsyncGenerator[CallService, None]:
    """Build a CallService bound to the request session + channels."""
    yield CallService(session=db_session, channels=channels)
