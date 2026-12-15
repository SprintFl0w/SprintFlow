"""Sprint domain dependencies."""

from __future__ import annotations

from app.domain.sprints.services import SprintService
from app.lib.deps import create_service_provider

provide_sprint_service = create_service_provider(SprintService)

__all__ = ("provide_sprint_service",)
