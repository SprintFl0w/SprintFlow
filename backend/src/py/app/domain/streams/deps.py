"""Streams domain dependencies."""

from __future__ import annotations

from app.domain.streams.services import StreamService
from app.domain.streams.services.library import StreamLibraryService
from app.domain.streams.services.pins import StreamPinService
from app.domain.streams.services.subscriptions import StreamSubscriptionService
from app.lib.deps import create_service_provider

provide_stream_service = create_service_provider(StreamService)
provide_pin_service = create_service_provider(StreamPinService)
provide_library_service = create_service_provider(StreamLibraryService)
provide_stream_subscription_service = create_service_provider(StreamSubscriptionService)

__all__ = (
    "provide_library_service",
    "provide_pin_service",
    "provide_stream_service",
    "provide_stream_subscription_service",
)
