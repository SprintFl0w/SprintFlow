"""Litestar ChannelsPlugin configuration for SprintFlow.

This module provides the ChannelsPlugin configuration for real-time messaging.
It supports both in-memory (development) and Redis (production) backends.
"""

from __future__ import annotations

import os
from typing import Literal

from litestar.channels import ChannelsPlugin
from litestar.channels.backends.redis import RedisChannelsStreamBackend


def create_channels_plugin(
    mode: Literal["dev", "prod"] = "dev",
    history: int = 50,
    redis_url: str | None = None,
) -> ChannelsPlugin:
    """Create ChannelsPlugin with appropriate backend.

    Args:
        mode: 'dev' for in-memory backend, 'prod' for Redis backend
        history: Number of messages to retain in history
        redis_url: Redis URL for production backend

    Returns:
        Configured ChannelsPlugin instance

    Example:
        # Development (in-memory)
        plugin = create_channels_plugin(mode='dev', history=50)

        # Production (Redis)
        plugin = create_channels_plugin(
            mode='prod',
            history=100,
            redis_url='redis://localhost:6379'
        )
    """
    if mode == "dev":
        # Use in-memory backend for development. The stock MemoryChannelsBackend
        # keeps a plain SET of subscribed channels: when ANY socket on a channel
        # disconnects, unsubscribe() removes the channel globally and every
        # OTHER viewer of that topic silently stops receiving publishes (agent
        # replies, typing stops, messages) until they resubscribe. The
        # refcounted subclass below keeps the channel alive while at least one
        # subscriber remains.
        from app.lib.websocket.refcounted_backend import RefcountedMemoryBackend

        return ChannelsPlugin(
            backend=RefcountedMemoryBackend(history=history),
            arbitrary_channels_allowed=True,
            create_ws_route_handlers=True,
        )

    # Use Redis (valkey) backend for production — REQUIRED when more than
    # one process publishes or holds sockets (granian spawns 2 workers via
    # SO_REUSEPORT + the worker service): the in-memory backend is
    # per-process, so publishes from one worker never reach sockets on
    # another ("realtime stops working after a while").
    if not redis_url:
        redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")

    from redis.asyncio import Redis

    return ChannelsPlugin(
        backend=RedisChannelsStreamBackend(history=history, redis=Redis.from_url(redis_url)),
        arbitrary_channels_allowed=True,
        create_ws_route_handlers=True,
    )


def get_channels_mode() -> Literal["dev", "prod"]:
    """Get the current channels mode from environment.

    Returns:
        'dev' or 'prod' based on SPRINTFLOW_CHANNELS_MODE env var
    """
    # env var is trusted to hold one of the two declared modes; anything
    # else keeps the previous behavior (the Literal is a declaration, not
    # a runtime guard) — preserved verbatim
    return os.getenv("SPRINTFLOW_CHANNELS_MODE", "dev").lower()  # type: ignore[return-value]


def create_production_channels_plugin(
    history: int = 100,
) -> ChannelsPlugin:
    """Create ChannelsPlugin configured for production use.

    This is a convenience function that creates a ChannelsPlugin
    with Redis backend using environment variables.

    Args:
        history: Number of messages to retain

    Returns:
        Configured ChannelsPlugin for production
    """
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    return create_channels_plugin(
        mode="prod",
        history=history,
        redis_url=redis_url,
    )


__all__ = [
    "create_channels_plugin",
    "create_production_channels_plugin",
    "get_channels_mode",
]
