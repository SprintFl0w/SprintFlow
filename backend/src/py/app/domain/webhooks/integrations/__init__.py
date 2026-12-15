"""Webhook integration payload parsers for SprintFlow.

Each integration converts one vendor webhook payload into Zulip-style
markdown chat messages (see ``base.WebhookMessage``). Registry names drive
the ``/api/external/{service}`` endpoint and the bot ``service`` column.
"""

from __future__ import annotations

from collections.abc import Mapping

from app.domain.webhooks.integrations.alertmanager import handle_alertmanager
from app.domain.webhooks.integrations.base import (
    MAX_CONTENT_LENGTH,
    MAX_LIST_ITEMS,
    WebhookHandler,
    WebhookMessage,
)
from app.domain.webhooks.integrations.generic import handle_generic
from app.domain.webhooks.integrations.gitea import handle_gitea
from app.domain.webhooks.integrations.github import handle_github
from app.domain.webhooks.integrations.gitlab import handle_gitlab

__all__ = (
    "INTEGRATIONS",
    "INTEGRATION_NAMES",
    "MAX_CONTENT_LENGTH",
    "MAX_LIST_ITEMS",
    "WebhookHandler",
    "WebhookMessage",
    "resolve_integration",
)

#: Integration registry — ``service`` column values map to payload parsers.
#: Gitea, Forgejo and Gogs share one payload format (gitea.py).
INTEGRATIONS: dict[str, WebhookHandler] = {
    "alertmanager": handle_alertmanager,
    "github": handle_github,
    "gitea": handle_gitea,
    "forgejo": handle_gitea,
    "gogs": handle_gitea,
    "gitlab": handle_gitlab,
    "generic": handle_generic,
}

INTEGRATION_NAMES: list[str] = sorted(INTEGRATIONS)


def resolve_integration(service: str) -> WebhookHandler:
    """Resolve a bot ``service`` value to its payload parser.

    Unknown service names fall back to the ``generic`` parser so that any
    custom integration works out of the box (Zulip-style ``{"message": …}``
    payloads, or pretty-printed JSON).
    """
    return INTEGRATIONS.get((service or "").lower().strip(), handle_generic)
