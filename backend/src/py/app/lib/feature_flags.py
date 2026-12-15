"""Feature flags — ONE evaluator, two control planes (COMMUNITY edition).

In this community edition the enterprise surfaces (timesheet, gamification
points, payroll) are REMOVED: their API surface is gone and the UI shows
"Enterprise only". The flag registry itself STAYS — ``GET /api/features``,
the admin settings wire format and the Sprinty settings UI still read it —
but every flag is PINNED OFF:

1. **env override** — ``SPRINTFLOW_FEATURE_<NAME>`` and the master switch
   ``SPRINTFLOW_ENTERPRISE_FEATURES`` default to FALSE (unset = off).
2. **org override** — ``system_setting['feature_flags']`` JSONB still
   stores a map, but unknown/missing names resolve to False (never True).
3. **default** — disabled.

Nothing in the community codebase reads these flags to enable anything —
the enterprise modules they used to gate do not exist here. The module is
kept so the settings payloads keep their shape.
"""

from __future__ import annotations

import os
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from typing import Any

import structlog
from litestar.exceptions import PermissionDeniedException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m

logger = structlog.get_logger()

FEATURE_SETTINGS_KEY = "feature_flags"

#: The EnterpriseFlow feature registry (the only names this module knows).
#: Extend the tuple + dataclass together when a new enterprise feature lands.
ENTERPRISE_FEATURES: tuple[str, ...] = ("timesheet", "points", "payroll")

ENV_PREFIX = "SPRINTFLOW_FEATURE_"
ENV_MASTER = "SPRINTFLOW_ENTERPRISE_FEATURES"

_TRUTHY = {"1", "true", "yes", "on"}
_FALSY = {"0", "false", "no", "off"}


@dataclass(frozen=True)
class FeatureFlags:
    """Resolved org-wide feature flags (community defaults: everything off)."""

    timesheet: bool = False
    points: bool = False
    payroll: bool = False

    def as_dict(self) -> dict[str, bool]:
        """camelCase-free wire payload (plain feature-name → bool map)."""
        return {name: getattr(self, name) for name in ENTERPRISE_FEATURES}

    @staticmethod
    def is_known(name: str) -> bool:
        return name in ENTERPRISE_FEATURES


def env_enterprise_master() -> bool:
    """The env master switch (community default OFF) — off disables everything."""
    raw = os.environ.get(ENV_MASTER)
    if raw is None:
        return False
    return raw.strip().lower() in _TRUTHY


def env_feature_override(name: str) -> bool | None:
    """The per-feature env value, or None when the env is silent."""
    raw = os.environ.get(f"{ENV_PREFIX}{name.upper()}")
    if raw is None:
        return None
    value = raw.strip().lower()
    if value in _TRUTHY:
        return True
    if value in _FALSY:
        return False
    logger.warning("feature_flags.env_garbage", feature=name, value=raw)
    return None


def settings_from_payload(payload: Mapping[str, Any] | None) -> dict[str, bool]:
    """The stored org overrides, filtered to known names (unknown ignored)."""
    payload = payload if isinstance(payload, dict) else {}
    resolved: dict[str, bool] = {}
    for name in ENTERPRISE_FEATURES:
        if name in payload:
            resolved[name] = bool(payload[name])
    return resolved


async def get_feature_flags(session: AsyncSession) -> FeatureFlags:
    """Effective flags: env override → org override → default.

    Editions (classroom, …) are NOT part of this registry — they gate via
    their own policy modules (``domain/<ed>/policy.py``) with their own
    settings key. The boot payload (system controllers) merges both maps
    so the client still reads one payload.
    """
    if not env_enterprise_master():
        return FeatureFlags(timesheet=False, points=False, payroll=False)

    row = await session.scalar(select(m.SystemSetting.value).where(m.SystemSetting.key == FEATURE_SETTINGS_KEY))
    org = settings_from_payload(row if isinstance(row, dict) else None)

    resolved: dict[str, bool] = {}
    for name in ENTERPRISE_FEATURES:
        env = env_feature_override(name)
        if env is not None:
            resolved[name] = env
        else:
            resolved[name] = org.get(name, False)
    return FeatureFlags(**resolved)


async def is_edition_enabled(session: AsyncSession, name: str) -> bool:
    """Edition-surface check for service-level call sites.

    Routes to the edition's own policy module; unknown names are False
    (fail closed). Extend the mapping as editions land.
    """
    if name == "classroom":
        from app.domain.classroom.policy import classroom_enabled

        return await classroom_enabled(session)
    return False


async def is_feature_enabled(session: AsyncSession, name: str) -> bool:
    """One-feature check for service-level call sites (community: False)."""
    return getattr(await get_feature_flags(session), name, False)


async def set_feature_flags(
    session: AsyncSession,
    patch: Mapping[str, Any],
    *,
    actor_id: object | None = None,
) -> dict[str, bool]:
    """Merge a partial patch into the stored org overrides (known names only).

    Returns the EFFECTIVE map after the write (env overrides still win —
    the caller surfaces it so a superuser isn't confused by an env pin).
    """
    current_row = await session.scalar(select(m.SystemSetting).where(m.SystemSetting.key == FEATURE_SETTINGS_KEY))
    stored = settings_from_payload(current_row.value if current_row else None)

    changed = False
    for name in ENTERPRISE_FEATURES:
        if name in patch and patch[name] is not None:
            value = bool(patch[name])
            if stored.get(name, False) != value:
                stored[name] = value
                changed = True

    if changed or current_row is None:
        if current_row is None:
            current_row = m.SystemSetting(
                key=FEATURE_SETTINGS_KEY,
                value=dict(stored),
                description="Enterprise feature flags (superuser managed).",
            )
            session.add(current_row)
        else:
            current_row.value = dict(stored)
        if actor_id is not None:
            # updated_by_id is a UUID column; actor_id is `object | None` by
            # design (ids arrive as str/UUID from the caller)
            current_row.updated_by_id = str(actor_id)  # type: ignore[assignment]
        await session.commit()
        await logger.ainfo("feature_flags.changed", patch=dict(patch), actor=str(actor_id))

    return (await get_feature_flags(session)).as_dict()


def disabled_message(feature: str) -> str:
    """The human refusal for a gated surface (Litestar puts it in `detail`)."""
    return f"{feature.capitalize()} is an enterprise feature and is not available in this edition."


def enterprise_feature_gate(feature: str) -> Callable[[Any, Callable[..., Any]], Awaitable[None]]:
    """A Litestar GUARD that 403s every route of a controller when off.

    Wired via ``guards = [enterprise_feature_gate("payroll")]``. Guards run
    for EVERY handler of the controller (Litestar prunes declared-but-unused
    DI dependencies, so a dependency-based gate would never execute) and
    check the flags on a short-lived pooled session — DI sessions do not
    exist at guard time.
    """

    async def _guard(request: Any, route_handler: Callable[..., Any]) -> None:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.lib.settings import get_settings

        maker = async_sessionmaker(get_settings().db.get_engine(), expire_on_commit=False)
        async with maker() as session:
            if not await is_feature_enabled(session, feature):
                raise PermissionDeniedException(detail=disabled_message(feature))

    return _guard
