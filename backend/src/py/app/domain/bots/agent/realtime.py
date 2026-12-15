"""Worker-safe realtime publishing for the Sprinty agent.

The SAQ worker is a separate process — the Litestar ``ChannelsPlugin`` does
not exist there, so job code cannot broadcast through the app singleton.
This module provides a tiny duck-typed stand-in with the one method the
agent actually uses, ``wait_published(event, channel)``:

- **In-app runs** (the queue-unreachable fallback): the real
  ``ChannelsPlugin`` is passed straight through.
- **Worker runs, prod channels mode**: a dedicated
  ``RedisChannelsStreamBackend`` publishing to the SAME redis streams the
  web app's plugin reads — sockets receive our events like any other
  broadcast (the plugin's subscriber loop decodes raw JSON bytes and pushes
  them to subscribers).
- **Worker runs, dev channels mode**: publishes are dropped (the dev memory
  backend is per-process and unreachable from the worker) — clients follow
  progress via the run-status polling endpoint instead.
"""

from __future__ import annotations

import contextlib
import json
import logging
from typing import Any

logger = logging.getLogger(__name__)

#: Match the web app's plugin history (create_channels_plugin default) so
#: worker publishes trim streams exactly like app publishes do.
_BRIDGE_HISTORY = 50


class NullBridge:
    """Drops every publish (dev worker mode — polling covers the UX)."""

    def __init__(self) -> None:
        self.kind = "null"

    async def wait_published(self, event: dict[str, Any], channel: str) -> None:
        logger.debug("sprinty.bridge.drop: %s -> %s", event.get("type"), channel)


class ChannelsPluginBridge:
    """Wraps the in-process ChannelsPlugin (same call signature)."""

    def __init__(self, channels: Any) -> None:
        self.channels = channels
        self.kind = "plugin"

    async def wait_published(self, event: dict[str, Any], channel: str) -> None:
        await self.channels.wait_published(event, channel)


class WorkerRedisBridge:
    """Publishes JSON events straight to the channels redis streams.

    Used inside the SAQ worker process where no ChannelsPlugin exists. The
    web app's ``ChannelsPlugin`` subscribes those same streams and forwards
    every payload to connected sockets — this is the exact contract its own
    ``_pub_worker`` uses (``backend.publish(json_bytes, [channels])``).
    """

    def __init__(self, backend: Any) -> None:
        self._backend = backend
        self.kind = "worker-redis"

    async def wait_published(self, event: dict[str, Any], channel: str) -> None:
        payload = json.dumps(event, default=str).encode()
        await self._backend.publish(payload, [channel])


_redis_bridge: WorkerRedisBridge | None = None


def _build_worker_redis_bridge() -> WorkerRedisBridge | None:
    """Lazy singleton; ``None`` when redis is not usable."""
    global _redis_bridge  # noqa: PLW0603 — module-level lazy singleton; rebuilt only when unset
    if _redis_bridge is not None:
        return _redis_bridge
    try:
        from litestar.channels.backends.redis import RedisChannelsStreamBackend
        from redis.asyncio import Redis

        from app.lib.settings import get_settings

        redis_url = get_settings().saq.REDIS_URL
        backend = RedisChannelsStreamBackend(
            history=_BRIDGE_HISTORY,
            redis=Redis.from_url(redis_url),
        )
        _redis_bridge = WorkerRedisBridge(backend)
    except Exception as exc:  # noqa: BLE001 — realtime must never break the run
        logger.warning("sprinty.bridge.init_failed: %r", exc)
        return None
    else:
        return _redis_bridge


def build_channels_bridge(channels: Any | None = None) -> Any:
    """The publisher for an agent run.

    ``channels`` (the request-scoped ChannelsPlugin) wins when present —
    that's the in-process fallback path. Without it we're in a worker:
    publish via redis streams in prod channels mode, drop in dev.
    """
    if channels is not None:
        return ChannelsPluginBridge(channels)

    with contextlib.suppress(Exception):  # settings/mode lookup must never raise
        from app.lib.websocket.plugin import get_channels_mode

        if get_channels_mode() == "prod":
            bridge = _build_worker_redis_bridge()
            if bridge is not None:
                return bridge
    return NullBridge()
