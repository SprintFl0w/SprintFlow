"""Topic domain dependencies."""

from __future__ import annotations

from app.domain.topics.services import TopicReadStateService, TopicService
from app.lib.deps import create_service_provider

provide_topic_service = create_service_provider(TopicService)
provide_topic_read_state_service = create_service_provider(TopicReadStateService)

__all__ = ("provide_topic_read_state_service", "provide_topic_service")
