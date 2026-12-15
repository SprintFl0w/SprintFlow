"""In-process event hub for the Zulip REST API compat layer.

Zulip interactive bots register an event queue (``POST /api/v1/register``)
and long-poll ``GET /api/v1/events``. This module implements a lightweight
in-memory equivalent: message events are published into per-queue bounded
buffers and drained via long polling.

Limitations (documented in the spec):
- per-process state — works with the dev single-worker granian setup;
  multi-worker deployments would shard queues across processes.
- queues are evicted FIFO beyond ``MAX_QUEUES`` and events beyond
  ``MAX_EVENTS_PER_QUEUE`` (real Zulip persists queues in the DB).
"""

from __future__ import annotations

import asyncio
import contextlib
import secrets
import time
from collections import deque
from dataclasses import dataclass, field

MAX_QUEUES = 100
MAX_EVENTS_PER_QUEUE = 500
DEFAULT_POLL_TIMEOUT = 30.0


@dataclass(slots=True)
class _Queue:
    id: str
    created_at: float
    events: deque = field(default_factory=lambda: deque(maxlen=MAX_EVENTS_PER_QUEUE))
    cond: asyncio.Condition = field(default_factory=asyncio.Condition)

    @property
    def last_event_id(self) -> int:
        return self.events[-1][0] if self.events else -1


class ZulipEventHub:
    """Registry of bot event queues fed by in-process message events."""

    def __init__(self) -> None:
        self._queues: dict[str, _Queue] = {}
        self._next_event_id = 0

    # ── publishing ────────────────────────────────────────────────────

    def publish(self, event: dict) -> int | None:
        """Append ``event`` to every registered queue (no-op when none).

        Returns the assigned event id, or ``None`` when there were no
        queues to notify. Never raises — event fanout is best-effort and
        must not break the request that produced the message.
        """
        if not self._queues:
            return None
        self._next_event_id += 1
        event = {**event, "id": self._next_event_id}
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        for queue in list(self._queues.values()):
            # fanout must never break requests
            with contextlib.suppress(Exception):
                queue.events.append((self._next_event_id, event))
                if loop is not None:
                    loop.create_task(_wake(queue.cond))
        return self._next_event_id

    # ── queue lifecycle ───────────────────────────────────────────────

    def register(self) -> tuple[str, int]:
        """Create an event queue → ``(queue_id, last_event_id)``."""
        # evict the oldest queue at capacity (real Zulip expires idle queues too)
        while len(self._queues) >= MAX_QUEUES:
            oldest = min(self._queues.values(), key=lambda q: q.created_at)
            self._queues.pop(oldest.id, None)
        queue_id = secrets.token_urlsafe(24)
        self._queues[queue_id] = _Queue(id=queue_id, created_at=time.monotonic())
        return queue_id, -1

    def get_queue(self, queue_id: str) -> _Queue | None:
        return self._queues.get(queue_id)

    def delete(self, queue_id: str) -> bool:
        return self._queues.pop(queue_id, None) is not None

    def queue_count(self) -> int:
        return len(self._queues)

    # ── polling ───────────────────────────────────────────────────────

    async def poll(
        self,
        queue_id: str,
        last_event_id: int = -1,
        timeout_seconds: float = DEFAULT_POLL_TIMEOUT,
    ) -> list[dict] | None:
        """Wait up to ``timeout_seconds`` seconds for new events on a queue.

        Returns buffered events newer than ``last_event_id`` immediately
        when present, ``[]`` on clean timeout, or ``None`` when the queue
        id is unknown (caller maps to 400).
        """
        queue = self._queues.get(queue_id)
        if queue is None:
            return None

        def _pending() -> list[dict]:
            return [event for eid, event in queue.events if eid > last_event_id]

        pending = _pending()
        if pending:
            return pending

        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_seconds
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                return []
            try:
                async with queue.cond:
                    await asyncio.wait_for(queue.cond.wait(), timeout=remaining)
            except TimeoutError:
                return _pending() or []
            pending = _pending()
            if pending:
                return pending


async def _wake(cond: asyncio.Condition) -> None:
    # stale queues/loops must not error
    with contextlib.suppress(Exception):
        async with cond:
            cond.notify_all()


#: Process-wide singleton (in-memory by design — see module docstring).
hub = ZulipEventHub()
