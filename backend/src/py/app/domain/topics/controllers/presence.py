"""Topic presence REST endpoint (F2): batch viewer lookup for lists."""

from __future__ import annotations

from litestar import Controller, get

from app.domain.realtime.presence import topic_presence


class TopicPresenceController(Controller):
    """Read-only presence lookups (heartbeats ride the WebSocket)."""

    tags = ["Topics"]

    @get(operation_id="GetTopicPresence", path="/api/topics/presence")
    async def topic_presence_batch(self, ids: str | None = None) -> dict:
        """Viewers per topic for a comma-separated id list.

        Returns ``{topics: {topic_id: {viewers: [{user_id, name, email}]}}}``.
        Expired (>60s silent) viewers are excluded.
        """
        topic_ids = [t for t in (ids or "").split(",") if t]
        viewers = topic_presence.viewers_many(topic_ids)
        return {"topics": {tid: {"viewers": viewers[tid], "count": len(viewers[tid])} for tid in topic_ids}}
