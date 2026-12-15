"""Webhook domain dependencies."""

from __future__ import annotations

from app.domain.webhooks.service import WebhookBotService
from app.lib.deps import create_service_provider

provide_webhook_bot_service = create_service_provider(WebhookBotService)

__all__ = ("provide_webhook_bot_service",)
