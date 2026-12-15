"""Moderation domain dependencies."""

from __future__ import annotations

from app.domain.moderation.services import ModerationService
from app.lib.deps import create_service_provider

provide_moderation_service = create_service_provider(ModerationService)

__all__ = ("provide_moderation_service",)