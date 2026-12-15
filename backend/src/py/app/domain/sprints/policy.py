"""Org-level sprint gate (2026-12) — ONE switch dominating every stream.

The gate sits ABOVE the per-stream ``sprints_disabled`` switch:

1. **Org gate** (superuser-managed):
   ``system_setting['sprints']['disabled']``. When ON, the sprint surface is
   off for EVERY stream no matter what the per-stream switch says; when OFF,
   the per-stream switch decides per stream.
2. **Per-stream** (stream-manager-managed): ``stream.sprints_disabled`` —
   the existing kill switch (start/plan refused, auto-close closes without
   planning, tasks carry to the backlog).

**Bulk mirror (both directions).** Toggling the gate flips
``stream.sprints_disabled`` on EVERY stream row:

- ON → every row ``True``: stream-scoped read paths (the auto-add resolver's
  ``sprints_disabled.is_(False)`` filter, board/WS payloads, Sprinty tools)
  stay correct without each one re-deriving the org value;
- OFF → every row ``False``: per-stream opt-outs reset to a clean slate, and
  their owners re-apply any stream-level switch they want.

New streams default to ``sprints_disabled=True`` while the gate is ON.
``sprints_disabled_for_stream`` additionally ORs the gate in
(defense-in-depth — a stale row must never beat the gate), so the two can
never drift apart on any code path.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import structlog
from sqlalchemy import select, update

from app.db import models as m

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()

SPRINTS_SETTINGS_KEY = "sprints"
DISABLED_FIELD = "disabled"


async def get_org_sprints_payload(session: AsyncSession) -> dict:
    """The stored org sprints payload (``{}`` when unset)."""
    row = await session.scalar(select(m.SystemSetting.value).where(m.SystemSetting.key == SPRINTS_SETTINGS_KEY))
    return row if isinstance(row, dict) else {}


async def get_org_sprints_disabled(session: AsyncSession) -> bool:
    """The org gate — True only when a superuser explicitly turned it on."""
    return bool((await get_org_sprints_payload(session)).get(DISABLED_FIELD, False))


async def set_org_sprints_disabled(
    session: AsyncSession,
    disabled: bool,
    *,
    actor_id: object | None = None,
) -> bool:
    """Flip the org gate AND bulk-mirror it onto every stream row.

    The mirror runs in the SAME transaction as the setting write, so a crash
    mid-write can never leave the gate and the rows disagreeing. Returns the
    new gate value.
    """
    value = {DISABLED_FIELD: bool(disabled)}
    setting = await session.scalar(select(m.SystemSetting).where(m.SystemSetting.key == SPRINTS_SETTINGS_KEY))
    if setting is None:
        setting = m.SystemSetting(
            key=SPRINTS_SETTINGS_KEY,
            value=value,
            description="Org-wide sprint gate (superuser managed; dominates stream switches).",
        )
        session.add(setting)
    else:
        setting.value = value
    # updated_by_id is a str column; the actor UUID is stringified
    setting.updated_by_id = actor_id if actor_id is None else str(actor_id)  # type: ignore[assignment]

    await session.execute(update(m.Stream).values(sprints_disabled=value[DISABLED_FIELD]))
    await session.commit()
    logger.info("sprints.org_gate_changed", disabled=value[DISABLED_FIELD], actor=str(actor_id))
    return value[DISABLED_FIELD]


async def sprints_disabled_effective(session: AsyncSession, stream_id: UUID | str) -> bool:
    """Org gate OR per-stream switch — the sprint surface is off when EITHER is."""
    if await get_org_sprints_disabled(session):
        return True
    row = (
        await session.execute(select(m.Stream.sprints_disabled).where(m.Stream.id == stream_id))
    ).scalar_one_or_none()
    return bool(row)


__all__ = [
    "DISABLED_FIELD",
    "SPRINTS_SETTINGS_KEY",
    "get_org_sprints_disabled",
    "get_org_sprints_payload",
    "set_org_sprints_disabled",
    "sprints_disabled_effective",
]
