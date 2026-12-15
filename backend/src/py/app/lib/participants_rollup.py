"""Server-side cache for the stream participants rollup.

``GET /api/streams/{id}/participants`` aggregates EVERY message ever sent
in the stream (``GROUP BY topic_id, sender_id``) — the heaviest read in
the app. The per-client coalescer (``streamsApi.getParticipants``, 60s
TTL) cannot collapse requests ACROSS users, so on a team with 30
concurrent users the same stream's aggregate re-ran per browser —
400-700 ms each (3.8 s cold) — eating DB CPU and pool slots until every
unrelated endpoint queued behind it (the uniform-slowness signature).

The rollup is identical for every caller (no per-user data in the
payload), so it caches per worker keyed by stream id:

- **single-flight** — concurrent misses for the same stream share ONE
  compute (a cold stampede of 30 browsers runs the aggregate once, not
  30 times);
- **short TTL** — 5s bounds staleness to well under the clients' own 60s
  window; activity-driven refetches stay visually fresh.

Message writes are NOT hooked for invalidation on purpose: messages are
constructed directly at 14 call sites, and a hook missed on any one of
them silently serves stale counts forever. The 5s TTL is the freshness
contract instead — cheaper to reason about than 14 invalidation paths.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

#: How long a computed rollup may be served. Deliberately far below the
#: clients' 60s coalescing window — a refetch that survives it shows data
#: at most this old.
TTL_SECONDS = 5.0

#: Bound the cache (entries are ~6 kB payloads; 512 streams ≈ 3 MB).
_MAX_ENTRIES = 512

T = TypeVar("T")

# stream_id (str) -> (monotonic computed-at, payload)
_entries: dict[str, tuple[float, Any]] = {}
# stream_id (str) -> in-flight compute task (single-flight)
_inflight: dict[str, "asyncio.Task[Any]"] = {}


def get_cached(stream_id: str) -> Any | None:
    """Return a non-expired cached payload, or None."""
    entry = _entries.get(stream_id)
    if entry is None:
        return None
    at, payload = entry
    if time.monotonic() - at > TTL_SECONDS:
        _entries.pop(stream_id, None)
        return None
    return payload


def _store(stream_id: str, payload: Any) -> None:
    if len(_entries) >= _MAX_ENTRIES:
        _evict_one()
    _entries[stream_id] = (time.monotonic(), payload)


def _evict_one() -> None:
    """Drop an expired entry if any, else the soonest-to-expire one."""
    if not _entries:
        return
    now = time.monotonic()
    for sid, (at, _payload) in _entries.items():
        if now - at > TTL_SECONDS:
            _entries.pop(sid, None)
            return
    oldest_sid = min(_entries, key=lambda sid: _entries[sid][0])
    _entries.pop(oldest_sid, None)


def clear() -> None:
    """Test hook — drop every cached entry."""
    _entries.clear()
    _inflight.clear()


async def get_or_compute(
    stream_id: str,
    compute: Callable[[], Awaitable[T]],
) -> T:
    """Return the cached rollup, else compute it under a per-stream
    single-flight so concurrent misses share one DB pass.

    The compute closure binds the FIRST requester's session; that request
    stays open until the task resolves (we await it inline), so the
    session never outlives its request's DI scope.
    """
    cached = get_cached(stream_id)
    if cached is not None:
        return cached

    existing = _inflight.get(stream_id)
    if existing is not None:
        # Awaiting a Task never propagates cancellation into it — a
        # disconnecting client cannot kill the shared compute for the
        # other 29 waiters.
        return await asyncio.shield(existing)

    task = asyncio.get_running_loop().create_task(compute())
    _inflight[stream_id] = task
    try:
        payload = await task
    except BaseException:
        _inflight.pop(stream_id, None)
        raise
    else:
        if _inflight.get(stream_id) is task:
            _inflight.pop(stream_id, None)
        _store(stream_id, payload)
        return payload
