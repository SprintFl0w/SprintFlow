"""Notification domain dependencies."""

from __future__ import annotations

from app.domain.notifications.services import NotificationService
from app.lib.deps import create_service_provider

provide_notification_service = create_service_provider(NotificationService)

__all__ = ("provide_notification_service",)
