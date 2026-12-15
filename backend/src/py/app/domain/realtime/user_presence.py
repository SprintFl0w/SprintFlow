"""User presence (Online / Away / Offline) — shared helpers.

Model:
- ``user_account.last_seen_at`` — refreshed by the omni socket ping loop
  (the client pings every 15s; writes are coalesced to ≥45s per user) and
  by explicit client presence messages.
- ``user_account.presence_status`` — the client-declared state:
  ``online`` or ``away`` (away = 15 min without user input, decided
  client-side where the input events live).
- ``offline`` is DERIVED, never stored: a snapshot whose ``last_seen_at``
  is older than :data:`OFFLINE_AFTER_SECONDS` (or NULL) is offline. A live
  socket answers pings, so its last_seen_at is always fresh; a closed /
  crashed tab goes stale and flips to offline within ~5 minutes — and the
  omni handler additionally broadcasts an immediate ``presence.updated``
  offline event on socket disconnect.

Cross-worker correctness comes from the shared DB columns: every worker
holds different sockets but they all read/write the same rows, so any
worker can answer the REST snapshot consistently.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

logger = logging.getLogger(__name__)

#: Client-declared idle threshold — the web client sends
#: ``{"type": "presence", "status": "away"}`` after this many seconds
#: without pointer/key input, and ``online`` again on the next input.
AWAY_AFTER_IDLE_SECONDS = 15 * 60

#: A live client pings every 15s; a snapshot with last_seen_at older than
#: this is offline (socket gone, machine asleep, or crashed tab).
OFFLINE_AFTER_SECONDS = 300

#: Minimum gap between last_seen_at writes for one user (write coalescing
#: — the ping loop would otherwise hit the DB 4×/min per user).
TOUCH_THROTTLE_SECONDS = 45

_PRESENCE_STATUSES = ("online", "away", "offline")

# per-process throttle table: user_id -> monotonic ts of last write
_last_touch: dict[str, float] = {}

#: Prune threshold for the throttle table (very long-lived processes).
_LAST_TOUCH_PRUNE_SIZE = 4096
#: Entries older than this many seconds are pruned from the throttle table.
_LAST_TOUCH_TTL_SECONDS = 3600


def compute_status(last_seen_at: datetime | None, presence_status: str | None, *, now: datetime | None = None) -> str:
    """Derive the effective presence status from the stored columns."""
    now = now or datetime.now(UTC)
    if last_seen_at is None:
        return "offline"
    last_seen = last_seen_at if last_seen_at.tzinfo is not None else last_seen_at.replace(tzinfo=UTC)
    if (now - last_seen) > timedelta(seconds=OFFLINE_AFTER_SECONDS):
        return "offline"
    return "away" if presence_status == "away" else "online"


async def record_user_activity(
    user_id: str,
    status: str | None = None,
    *,
    force: bool = False,
) -> bool:
    """Write last_seen_at (and optionally presence_status) for a user.

    Throttled per process unless ``force`` (explicit online/away transitions
    bypass the throttle). Returns True when a write was issued.

    Uses a sessionless engine (same pattern as
    ``accounts.guards.current_user_from_token``) so it never leaks a pooled
    request session.
    """
    import uuid as _uuid

    try:
        uid = _uuid.UUID(str(user_id))
    except (ValueError, AttributeError, TypeError):
        return False  # bot ids ("bot:sprinty") and garbage never touch presence

    now_mono = time.monotonic()
    if not force:
        last = _last_touch.get(str(uid))
        if last is not None and (now_mono - last) < TOUCH_THROTTLE_SECONDS:
            return False
    _last_touch[str(uid)] = now_mono
    if len(_last_touch) > _LAST_TOUCH_PRUNE_SIZE:  # prune very long-lived processes
        cutoff = now_mono - _LAST_TOUCH_TTL_SECONDS
        for k in [k for k, v in _last_touch.items() if v < cutoff]:
            _last_touch.pop(k, None)

    from sqlalchemy import update

    from app.db import models as m
    from app.lib.settings import get_settings

    values: dict[str, Any] = {"last_seen_at": datetime.now(UTC)}
    if status in ("online", "away"):
        values["presence_status"] = status
    try:
        engine = get_settings().db.get_engine()
        async with engine.begin() as conn:
            await conn.execute(update(m.User).where(m.User.id == uid).values(**values))
    except Exception:  # noqa: BLE001 — presence writes must never break a socket
        logger.warning("presence.write_failed user=%s", user_id, exc_info=True)
        return False
    else:
        return True


__all__ = (
    "AWAY_AFTER_IDLE_SECONDS",
    "OFFLINE_AFTER_SECONDS",
    "TOUCH_THROTTLE_SECONDS",
    "compute_status",
    "record_user_activity",
)
