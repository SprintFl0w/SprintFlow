"""Topic presence registry (F2) — who is viewing a topic right now.

Process-local TTL registry. Clients send ``{"type": "presence.heartbeat",
"topic_id": "..."}`` over their existing omni/topic WebSocket subscription;
the server records the viewer and broadcasts throttled
``topic.presence.updated`` events. Production multi-process deployments can
swap the dict for a Redis hash with the same interface.
"""

from __future__ import annotations

import time
from typing import Any

PRESENCE_TTL_SECONDS = 60.0


class TopicPresenceRegistry:
    """In-memory TTL registry of topic viewers."""

    def __init__(self, ttl_seconds: float = PRESENCE_TTL_SECONDS) -> None:
        self._ttl = ttl_seconds
        # topic_id -> user_id -> {"name", "email", "seen_at"}
        self._viewers: dict[str, dict[str, dict[str, Any]]] = {}

    def heartbeat(
        self,
        topic_id: str,
        user_id: str,
        name: str | None = None,
        email: str | None = None,
        *,
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        """Record a viewer heartbeat and return the current viewer list."""
        now = now if now is not None else time.time()
        topic_viewers = self._viewers.setdefault(topic_id, {})
        # drop expired entries for this topic
        for uid in list(topic_viewers):
            if now - topic_viewers[uid]["seen_at"] > self._ttl:
                del topic_viewers[uid]
        topic_viewers[user_id] = {
            "name": name or "Unknown",
            "email": email,
            "seen_at": now,
        }
        return self.viewers(topic_id, now=now)

    def leave(self, topic_id: str, user_id: str) -> list[dict[str, Any]]:
        """Remove a viewer (socket closed / navigated away)."""
        topic_viewers = self._viewers.get(topic_id)
        if topic_viewers and user_id in topic_viewers:
            del topic_viewers[user_id]
        return self.viewers(topic_id)

    def viewers(self, topic_id: str, *, now: float | None = None) -> list[dict[str, Any]]:
        """Current (non-expired) viewers of a topic, oldest heartbeat first."""
        now = now if now is not None else time.time()
        topic_viewers = self._viewers.get(topic_id, {})
        out = []
        for uid, info in sorted(topic_viewers.items(), key=lambda kv: kv[1]["seen_at"]):
            if now - info["seen_at"] > self._ttl:
                continue
            out.append({"user_id": uid, "name": info["name"], "email": info["email"]})
        return out

    def viewers_many(self, topic_ids: list[str]) -> dict[str, list[dict[str, Any]]]:
        """Batch viewer lookup for list rendering."""
        return {tid: self.viewers(tid) for tid in topic_ids}

    def clear(self) -> None:
        """Reset registry (tests)."""
        self._viewers.clear()


topic_presence = TopicPresenceRegistry()
