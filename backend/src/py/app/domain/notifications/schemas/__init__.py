"""Notification schemas for SprintFlow."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from msgspec import Struct


class NotificationActor(Struct, kw_only=True):
    """Lightweight actor info embedded in notifications."""

    id: str
    name: str | None = None
    email: str | None = None
    avatar_url: str | None = None
    is_bot: bool = False


class NotificationResponse(Struct, kw_only=True):
    """Schema for notification responses."""

    id: UUID
    type: str
    title: str
    body: str | None = None
    resource_type: str | None = None
    resource_id: UUID | None = None
    topic_id: UUID | None = None
    stream_id: UUID | None = None
    is_read: bool
    created_at: datetime
    actor: NotificationActor | None = None

    @classmethod
    def from_model(cls, notification: Any) -> NotificationResponse:
        """Build a response from a Notification model instance."""
        actor = None
        if notification.actor is not None:
            actor = NotificationActor(
                id=str(notification.actor.id),
                name=notification.actor.name,
                email=notification.actor.email,
                avatar_url=notification.actor.avatar_url,
                is_bot=bool(getattr(notification.actor, "is_bot", False)),
            )
        return cls(
            id=notification.id,
            type=notification.type,
            title=notification.title,
            body=notification.body,
            resource_type=notification.resource_type,
            resource_id=notification.resource_id,
            topic_id=notification.topic_id,
            stream_id=notification.stream_id,
            is_read=notification.is_read,
            created_at=notification.created_at,
            actor=actor,
        )


class NotificationListResponse(Struct):
    """Paginated notification list response."""

    items: list[NotificationResponse]
    unread_count: int
    total: int
