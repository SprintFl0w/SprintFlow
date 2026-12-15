"""Prometheus Alertmanager webhook parser (Zulip-style output).

Alertmanager posts its generic webhook JSON to Zulip's
``/v1/external/alertmanager``; one message per alert. Handles both
``firing`` and ``resolved`` statuses (send_resolved: true).
"""

from __future__ import annotations

from collections.abc import Mapping

from app.domain.webhooks.integrations.base import (
    MAX_LIST_ITEMS,
    WebhookMessage,
    first_line,
    md_link,
    truncate,
)


def _label_str(labels: dict) -> str:
    """Render non-essential labels as ``key=value`` chips (alertname excluded)."""
    parts = [f"`{key}={value}`" for key, value in sorted(labels.items()) if key != "alertname"]
    return " · ".join(parts[:6])


def _alert_message(alert: dict, status: str) -> WebhookMessage | None:
    labels = alert.get("labels") or {}
    annotations = alert.get("annotations") or {}
    alertname = labels.get("alertname") or labels.get("alert_name") or "unnamed alert"
    generator = alert.get("generatorURL")
    icon = "🔥" if status == "firing" else "✅"
    status_word = "**FIRING**" if status == "firing" else "**RESOLVED**"

    summary = first_line(annotations.get("summary") or annotations.get("description"))
    title = md_link(truncate(alertname, 120), generator)
    content = f"{icon} Alertmanager: {status_word} — {title}"
    if summary:
        content += f"\n> {truncate(summary)}"
    label_str = _label_str(labels)
    if label_str:
        content += f"\n{label_str}"
    return WebhookMessage(content=content, topic=str(alertname))


def handle_alertmanager(payload: object, headers: Mapping[str, str]) -> list[WebhookMessage] | None:
    """Parse an Alertmanager webhook payload into chat messages."""
    if not isinstance(payload, dict):  # parsed JSON may be any value — accept dicts only
        return None
    alerts = payload.get("alerts")
    if not isinstance(alerts, list):
        return None
    group_status = payload.get("status", "firing")

    messages: list[WebhookMessage] = []
    for alert in alerts[:MAX_LIST_ITEMS]:
        if not isinstance(alert, dict):
            continue
        status = alert.get("status") or group_status or "firing"
        if isinstance(status, dict):  # v4 payloads may nest {"state": …}
            status = status.get("state", "firing")
        rendered = _alert_message(alert, str(status))
        if rendered is not None:
            messages.append(rendered)
    if not messages and not alerts:
        return []
    return messages
