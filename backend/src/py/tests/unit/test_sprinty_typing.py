"""Sprinty typing fan-out — the lobby hears "Sprinty is typing".

The lobby's omni socket subscribes ``stream:{id}`` ONLY (no topic route is
open in the lobby view), while the ChatBox rides ``topic:{id}``. Sprinty's
typing signal must therefore reach BOTH channels for topics in a normal
stream, and stay topic-scoped for the hidden DM host container (private
threads pool there — their typing must never surface on a stream channel).
"""

from __future__ import annotations

from typing import Any

import pytest

from app.domain.bots.agent.service import (
    BOT_TYPING_IDENTITY,
    _typing_fanout_target,
    emit_typing,
)

pytestmark = pytest.mark.anyio


class RecordingBridge:
    """Duck-typed stand-in for the channels bridge that records publishes."""

    def __init__(self) -> None:
        self.published: list[tuple[dict[str, Any], str]] = []

    async def wait_published(self, event: dict[str, Any], channel: str) -> None:
        self.published.append((event, channel))


@pytest.fixture(name="bridge")
def fx_bridge() -> RecordingBridge:
    return RecordingBridge()


# ── Pure fan-out decision ──────────────────────────────────────────────


def test_normal_stream_topic_fans_out_to_stream_channel() -> None:
    assert _typing_fanout_target("task", "my-project", "stream-1") == "stream:stream-1"


def test_lobby_topic_fans_out_to_stream_channel() -> None:
    assert _typing_fanout_target("lobby", "my-project", "stream-1") == "stream:stream-1"


def test_dm_topic_stays_topic_scoped() -> None:
    assert _typing_fanout_target("dm", "direct-messages", "stream-1") is None


def test_dm_host_container_stays_topic_scoped() -> None:
    # a note/notebook topic in the hidden host stream — same skip
    assert _typing_fanout_target("note", "direct-messages", "stream-1") is None


def test_topic_without_stream_has_no_fanout() -> None:
    assert _typing_fanout_target("task", None, None) is None


# ── emit_typing broadcast shape ─────────────────────────────────────────


async def test_emit_typing_publishes_to_every_target(bridge: RecordingBridge, monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_channels(topic_id: str) -> list[str]:
        return [f"topic:{topic_id}", "stream:stream-1"]

    monkeypatch.setattr("app.domain.bots.agent.service._typing_channels", fake_channels)

    await emit_typing(bridge, "topic-1", True)

    assert [(event, channel) for event, channel in bridge.published] == [
        (
            {
                "type": "typing",
                "is_typing": True,
                "topic_id": "topic-1",
                "stream_id": "stream-1",
                **BOT_TYPING_IDENTITY,
            },
            "topic:topic-1",
        ),
        (
            {
                "type": "typing",
                "is_typing": True,
                "topic_id": "topic-1",
                "stream_id": "stream-1",
                **BOT_TYPING_IDENTITY,
            },
            "stream:stream-1",
        ),
    ]


async def test_emit_typing_stop_publishes_is_typing_false(
    bridge: RecordingBridge, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_channels(topic_id: str) -> list[str]:
        return [f"topic:{topic_id}"]

    monkeypatch.setattr("app.domain.bots.agent.service._typing_channels", fake_channels)

    await emit_typing(bridge, "topic-1", False)

    assert len(bridge.published) == 1
    event, channel = bridge.published[0]
    assert channel == "topic:topic-1"
    assert event["is_typing"] is False
    assert "stream_id" not in event


async def test_emit_typing_without_channels_is_a_noop(bridge: RecordingBridge) -> None:
    await emit_typing(None, "topic-1", True)
    assert bridge.published == []


async def test_emit_typing_survives_publisher_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    redis_down = RuntimeError("redis down")

    class FailingBridge:
        async def wait_published(self, event: dict[str, Any], channel: str) -> None:
            raise redis_down

    async def fake_channels(topic_id: str) -> list[str]:
        return [f"topic:{topic_id}"]

    monkeypatch.setattr("app.domain.bots.agent.service._typing_channels", fake_channels)

    # must not raise — the typing signal never breaks the run
    await emit_typing(FailingBridge(), "topic-1", True)
