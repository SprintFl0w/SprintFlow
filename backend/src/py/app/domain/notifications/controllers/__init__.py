"""Notification controllers for SprintFlow."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated
from uuid import UUID

import msgspec
from litestar import Controller, get, post
from litestar.channels import ChannelsPlugin
from litestar.di import Provide
from litestar.params import Parameter

from app.db import models as m
from app.domain.notifications.deps import provide_notification_service
from app.domain.notifications.services import NotificationService

if TYPE_CHECKING:
    from litestar.di import Provide as ProvideType


class NotificationTestPayload(msgspec.Struct):
    """Payload for test notification endpoints.

    When ``target_user_id`` is omitted the notification is sent to the
    caller, so the pipeline can be verified end-to-end from one account.
    """

    target_user_id: UUID | None = None
    topic_id: UUID | None = None
    stream_id: UUID | None = None
    message: str | None = None


class NotificationController(Controller):
    """Controller for user notifications."""

    tags = ["Notifications"]
    path = "/api/notifications"
    dependencies = {
        "notification_service": Provide(provide_notification_service),
    }

    @get(operation_id="ListNotifications", path="")
    async def list_notifications(
        self,
        notification_service: NotificationService,
        current_user: m.User,
        unread_only: bool = False,
        limit: int = 30,
        offset: int = 0,
    ) -> dict:
        """List the current user's notifications."""
        items, total = await notification_service.list_for_user(
            current_user.id,
            unread_only=unread_only,
            limit=limit,
            offset=offset,
        )
        unread = await notification_service.unread_count(current_user.id)
        return {
            "items": await notification_service.to_response_items(items, viewer_id=current_user.id),
            "unread_count": unread,
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    @get(operation_id="GetUnreadNotificationCount", path="/unread-count")
    async def unread_count(
        self,
        notification_service: NotificationService,
        current_user: m.User,
    ) -> dict:
        """Return the unread notification count for the current user."""
        return {"unread_count": await notification_service.unread_count(current_user.id)}

    @post(
        operation_id="MarkNotificationRead",
        path="/{notification_id:uuid}/read",
    )
    async def mark_read(
        self,
        notification_service: NotificationService,
        current_user: m.User,
        notification_id: Annotated[UUID, Parameter(title="Notification ID")],
    ) -> dict:
        """Mark one notification as read."""
        notification = await notification_service.mark_read(current_user.id, notification_id)
        unread = await notification_service.unread_count(current_user.id)
        return {
            "success": notification is not None,
            "unread_count": unread,
        }

    @post(operation_id="MarkAllNotificationsRead", path="/read-all")
    async def mark_all_read(
        self,
        notification_service: NotificationService,
        current_user: m.User,
    ) -> dict:
        """Mark all of the current user's notifications as read."""
        updated = await notification_service.mark_all_read(current_user.id)
        return {"success": True, "updated": updated, "unread_count": 0}

    # ── test endpoints ────────────────────────────────────────────────

    @post(operation_id="TestMentionNotification", path="/test/mention")
    async def test_mention(
        self,
        channels: ChannelsPlugin,
        notification_service: NotificationService,
        current_user: m.User,
        data: NotificationTestPayload | None = None,
    ) -> dict:
        """Send a sample **mention** notification through the real pipeline.

        Defaults to notifying the caller; pass ``target_user_id`` to test
        delivery to another account. Persists a notification row and
        publishes the realtime ``notification.created`` ping.
        """
        payload = data or NotificationTestPayload()
        target = payload.target_user_id or current_user.id
        target_user = await notification_service.repository.session.get(m.User, target)
        if target_user is None:
            return {"success": False, "detail": "target user not found"}

        actor_name = current_user.name or current_user.email
        message = payload.message or "This is a test @mention — the bell should ring."
        created = await notification_service.notify(
            channels,
            recipient_ids=[target],
            actor_id=current_user.id if target != current_user.id else None,
            type="mention",
            title=f"{actor_name} mentioned you (test)",
            body=message,
            resource_type="topic",
            resource_id=payload.topic_id,
            topic_id=payload.topic_id,
            stream_id=payload.stream_id,
        )
        return {
            "success": True,
            "type": "mention",
            "created": len(created),
            "target_user_id": str(target),
            "unread_count": await notification_service.unread_count(target),
        }

    @post(operation_id="TestTaskAssignmentNotification", path="/test/task-assignment")
    async def test_task_assignment(
        self,
        channels: ChannelsPlugin,
        notification_service: NotificationService,
        current_user: m.User,
        data: NotificationTestPayload | None = None,
    ) -> dict:
        """Send a sample **task assignment** notification (type ``topic_assigned``).

        Defaults to notifying the caller; pass ``target_user_id`` to test
        delivery to another account.
        """
        payload = data or NotificationTestPayload()
        target = payload.target_user_id or current_user.id
        target_user = await notification_service.repository.session.get(m.User, target)
        if target_user is None:
            return {"success": False, "detail": "target user not found"}

        actor_name = current_user.name or current_user.email
        message = payload.message or "This is a test task-assignment notification."
        created = await notification_service.notify(
            channels,
            recipient_ids=[target],
            actor_id=current_user.id if target != current_user.id else None,
            type="topic_assigned",
            title=f"{actor_name} assigned you a task (test)",
            body=message,
            resource_type="topic",
            resource_id=payload.topic_id,
            topic_id=payload.topic_id,
            stream_id=payload.stream_id,
        )
        return {
            "success": True,
            "type": "topic_assigned",
            "created": len(created),
            "target_user_id": str(target),
            "unread_count": await notification_service.unread_count(target),
        }
