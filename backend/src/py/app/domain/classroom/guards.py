"""Classroom edition guards — the gate dependency + helper checks.

The Edition Module Contract (docs/EDITIONS.md §1): when the edition is
off, every surface must refuse CLEANLY. Guards run before DI and open
their own short-lived session (the Litestar gotcha: declared-but-unused DI
dependencies are pruned, so a dependency-keyed gate would never run — the
``enterprise_feature_gate`` precedent).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from litestar.exceptions import PermissionDeniedException


def classroom_disabled_message() -> str:
    from app.domain.classroom.policy import classroom_disabled_message as _msg

    return _msg()


def classroom_feature_gate() -> Callable[[Any, Callable[..., Any]], Awaitable[None]]:
    """A Litestar GUARD that 403s every route of a controller when off.

    Opens its own short session (guards run before DI exists). Checks the
    ORG-WIDE master switch only — stream-scoped checks happen in the
    handlers where the stream id is known.
    """

    async def _guard(request: Any, route_handler: Callable[..., Any]) -> None:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.domain.classroom.policy import classroom_enabled
        from app.lib.settings import get_settings

        maker = async_sessionmaker(get_settings().db.get_engine(), expire_on_commit=False)
        async with maker() as session:
            if not await classroom_enabled(session):
                raise PermissionDeniedException(detail=classroom_disabled_message())

    return _guard


__all__ = ["classroom_feature_gate"]
