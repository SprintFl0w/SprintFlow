"""Message domain dependencies."""

from __future__ import annotations

from app.domain.messages.services import MessageService
from app.lib.deps import create_service_provider

provide_message_service = create_service_provider(MessageService)

__all__ = ("provide_message_service",)
