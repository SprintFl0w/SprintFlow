"""Refcounted in-memory channels backend.

Fixes a Litestar memory-backend limitation: ``MemoryChannelsBackend`` tracks
subscribed channels in a plain set, so when one of several sockets watching a
channel disconnects, ``unsubscribe()`` removes the channel for EVERYONE —
subsequent publishes to it are silently dropped ("no-op" in publish()) until
some socket re-subscribes. With multiple viewers on a topic (or a socket
reconnecting mid-run, as happens during a long Sprinty agent run), replies and
typing signals vanish for the remaining viewers.

The subclass refcounts channel subscriptions: the channel stays registered
until its LAST subscriber leaves.
"""

from __future__ import annotations

from collections.abc import Iterable

from litestar.channels.backends.memory import MemoryChannelsBackend

IterableStr = Iterable[str]


class RefcountedMemoryBackend(MemoryChannelsBackend):
    def __init__(self, history: int = 0) -> None:
        super().__init__(history)
        self._refcounts: dict[str, int] = {}

    async def subscribe(self, channels: IterableStr) -> None:
        for channel in channels:
            self._refcounts[channel] = self._refcounts.get(channel, 0) + 1
        await super().subscribe(channels)

    async def unsubscribe(self, channels: IterableStr) -> None:
        for channel in channels:
            count = self._refcounts.get(channel, 0)
            if count > 1:
                self._refcounts[channel] = count - 1
            else:
                self._refcounts.pop(channel, None)
        # only truly unsubscribe channels whose last subscriber just left
        dying = [ch for ch in channels if ch not in self._refcounts]
        if dying:
            await super().unsubscribe(dying)
