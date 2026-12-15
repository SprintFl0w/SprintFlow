"""Generic webhook fallback — Zulip "generic" integration compatible.

Accepts any JSON (or form) payload and turns it into a chat message:
- ``{"message": "…"}`` / ``{"text": "…"}`` / ``{"content": "…"}`` → posted as-is
  (Slack-compatible ``text`` included)
- any other JSON → pretty-printed JSON summary
- ``payload["topic"]`` / ``payload["stream"]`` may redirect delivery, similar
  to Zulip's generic webhook conventions.
"""

from __future__ import annotations

import json
from collections.abc import Mapping

from app.domain.webhooks.integrations.base import WebhookMessage, truncate


def handle_generic(payload: object, headers: Mapping[str, str]) -> list[WebhookMessage] | None:
    """Parse an arbitrary JSON payload into a chat message."""
    if not isinstance(payload, dict):  # parsed JSON may be any value — accept dicts only
        return None

    topic = payload.get("topic")
    stream = payload.get("stream")
    for key in ("message", "text", "content"):
        value = payload.get(key)
        if isinstance(value, str) and value.strip():
            return [WebhookMessage(content=truncate(value, 10_000), topic=topic, stream=stream)]

    try:
        pretty = json.dumps(payload, indent=2, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        pretty = str(payload)
    return [WebhookMessage(content=f"```json\n{truncate(pretty, 4_000)}\n```", topic=topic, stream=stream)]
