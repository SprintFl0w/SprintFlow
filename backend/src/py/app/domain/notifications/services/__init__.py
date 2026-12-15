"""Notification service for SprintFlow."""

from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from typing import Any, cast
from uuid import UUID

from advanced_alchemy.extensions.litestar import repository, service
from litestar.channels import ChannelsPlugin
from sqlalchemy import func, select
from sqlalchemy.orm import joinedload, noload

from app.db import models as m

logger = logging.getLogger(__name__)


class NotificationService(service.SQLAlchemyAsyncRepositoryService[m.Notification]):
    """Service for creating and reading user notifications."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.Notification]):
        """Notification SQLAlchemy Repository."""

        model_type = m.Notification

    repository_type = Repo

    async def list_for_user(
        self,
        user_id: UUID,
        unread_only: bool = False,
        limit: int = 30,
        offset: int = 0,
    ) -> tuple[list[m.Notification], int]:
        """List notifications for a user, newest first.

        perf(2026-09): ``NotificationResponse.from_model`` touches only the
        ``actor`` relationship — load exactly that (columns-only) instead of
        the model-level selectins, which dragged user + topic (and through
        the topic its whole message/activity history) on every page load.
        """
        stmt = (
            self.repository.statement.where(m.Notification.user_id == user_id)
            .options(
                joinedload(m.Notification.actor).options(noload("*")),
                noload(m.Notification.user),
                noload(m.Notification.topic),
            )
            .order_by(m.Notification.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        if unread_only:
            stmt = stmt.where(m.Notification.is_read == False)  # noqa: E712

        items = await self.repository.list(statement=stmt)

        count_stmt = select(func.count()).select_from(m.Notification).where(m.Notification.user_id == user_id)
        if unread_only:
            count_stmt = count_stmt.where(m.Notification.is_read == False)  # noqa: E712
        total = await self.repository.session.scalar(count_stmt) or 0

        return items, int(total)

    async def unread_count(self, user_id: UUID) -> int:
        """Count unread notifications for a user."""
        count_stmt = (
            select(func.count())
            .select_from(m.Notification)
            .where(m.Notification.user_id == user_id)
            .where(m.Notification.is_read == False)  # noqa: E712
        )
        return int(await self.repository.session.scalar(count_stmt) or 0)

    async def mark_read(self, user_id: UUID, notification_id: UUID) -> m.Notification | None:
        """Mark a single notification as read (only when owned by user)."""
        notification: m.Notification | None = await self.repository.get_one_or_none(
            m.Notification.id == notification_id,
            m.Notification.user_id == user_id,
        )
        if notification is None or notification.is_read:
            return notification
        notification.is_read = True
        return cast("m.Notification", await self.repository.update(notification))

    async def mark_all_read(self, user_id: UUID) -> int:
        """Mark all of a user's notifications as read. Returns count updated."""
        stmt = (
            select(m.Notification).where(m.Notification.user_id == user_id).where(m.Notification.is_read == False)  # noqa: E712
        )
        unread = (await self.repository.session.execute(stmt)).scalars().all()
        for notification in unread:
            notification.is_read = True
        await self.repository.session.commit()
        return len(unread)

    async def notify(
        self,
        channels: ChannelsPlugin | None,
        *,
        recipient_ids: Sequence[UUID | str | None],
        type: str,  # noqa: A002 — keyword is the caller-facing API (every call site passes type=...)
        title: str,
        body: str | None = None,
        resource_type: str | None = None,
        resource_id: UUID | str | None = None,
        topic_id: UUID | str | None = None,
        stream_id: UUID | str | None = None,
        actor_id: UUID | str | None = None,
        # Display name for the realtime ping payload (desktop popups render
        # "X mentioned/replied to you" without a REST round-trip; the bell
        # list hydrates the actor relationship from the REST response).
        actor_name: str | None = None,
    ) -> list[m.Notification]:
        """Create notifications for recipients and publish realtime pings.

        Recipients that do not resolve to a real user (or equal the actor)
        are skipped. Returns the created notifications.
        """
        # Deduplicate while preserving order
        unique_ids: list[str] = []
        for recipient in recipient_ids:
            if recipient is None:
                continue
            recipient_str = str(recipient)
            if recipient_str == (str(actor_id) if actor_id else None):
                continue
            if recipient_str not in unique_ids:
                unique_ids.append(recipient_str)

        created: list[m.Notification] = []
        from app.lib.utils.pk import coerce_pk

        for recipient_id in unique_ids:
            # perf(2026-11): UUID pk — str pks never hit the identity map
            # (each get re-ran User's roles/teams selectin cascade).
            user = await self.repository.session.get(m.User, coerce_pk(recipient_id))
            if user is None or not user.is_active:
                continue

            notification = m.Notification(
                user_id=recipient_id,
                actor_id=str(actor_id) if actor_id else None,
                type=type,
                title=title[:200],
                body=body,
                resource_type=resource_type,
                resource_id=resource_id,
                topic_id=str(topic_id) if topic_id else None,
                stream_id=str(stream_id) if stream_id else None,
                is_read=False,
            )
            self.repository.session.add(notification)
            created.append(notification)

        if created:
            await self.repository.session.commit()

        if channels is not None:
            for notification in created:
                try:
                    await channels.wait_published(
                        {
                            "type": "notification.created",
                            "notification_id": str(notification.id),
                            "user_id": str(notification.user_id),
                            "title": notification.title,
                            # body + actor let clients render desktop
                            # notifications (service worker) with a preview
                            # without an extra REST round-trip.
                            "body": notification.body,
                            "actor_id": (str(notification.actor_id) if notification.actor_id else None),
                            "actor_name": actor_name,
                            "notification_type": notification.type,
                            "resource_type": notification.resource_type,
                            "resource_id": (str(notification.resource_id) if notification.resource_id else None),
                            "topic_id": (str(notification.topic_id) if notification.topic_id else None),
                            "stream_id": (str(notification.stream_id) if notification.stream_id else None),
                        },
                        f"user:{notification.user_id}",
                    )
                except Exception:
                    logger.exception("Failed to publish notification event")

        logger.info(
            "notify(): created %d notification(s) for %d recipient(s)",
            len(created),
            len(unique_ids),
        )
        return created

    async def to_response_items(
        self, notifications: list[m.Notification], viewer_id: UUID | str | None = None
    ) -> list[dict[str, Any]]:
        """Serialize notification models to response dicts.

        Titles are HUMANIZED per viewer: legacy rows (and any path that
        slipped through) may carry a DM topic's raw subject — the sorted
        uuid pair from ``dm_subject()`` — which reads as garbage in the
        bell. DM-topic rows are rewritten around the peer's name; any
        residual uuid-pair substring collapses to "Direct message".
        """
        from app.domain.notifications.schemas import NotificationResponse

        contexts = await _dm_title_contexts(self.repository.session, notifications, viewer_id)
        items = []
        for n in notifications:
            row = _struct_to_dict(NotificationResponse.from_model(n))
            ctx = contexts.get(str(n.topic_id)) if n.topic_id else None
            if ctx is not None:
                row["title"] = _humanize_dm_title(n, ctx)
            items.append(row)
        return items


# A DM subject is two canonical uuids joined by a dash (dm_subject()).
_DM_SUBJECT_RE = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    r"-"
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)


async def _dm_title_contexts(
    session: Any,
    notifications: list[m.Notification],
    viewer_id: UUID | str | None,
) -> dict[str, dict[str, Any]]:
    """One batched lookup: which notification topics are DMs, and what the
    viewer's peer is called there (two SELECTs total — never N+1).
    """
    topic_ids = {str(n.topic_id) for n in notifications if n.topic_id}
    if not topic_ids:
        return {}
    rows = (
        await session.execute(
            select(
                m.Topic.id,
                m.Topic.topic_type,
                m.Topic.reporter_id,
                m.Topic.assignee_id,
            ).where(m.Topic.id.in_(topic_ids))
        )
    ).all()
    dm_rows = [r for r in rows if getattr(r.topic_type, "value", r.topic_type) == "dm"]
    if not dm_rows:
        return {}
    peer_ids: set[str] = set()
    for r in dm_rows:
        for pid in (r.reporter_id, r.assignee_id):
            if pid and (viewer_id is None or str(pid) != str(viewer_id)):
                peer_ids.add(str(pid))
    names: dict[str, str] = {}
    if peer_ids:
        user_rows = (
            await session.execute(select(m.User.id, m.User.name, m.User.email).where(m.User.id.in_(peer_ids)))
        ).all()
        for r in user_rows:
            names[str(r.id)] = r.name or r.email or "Direct message"
    contexts: dict[str, dict[str, Any]] = {}
    for r in dm_rows:
        peer = None
        for pid in (r.reporter_id, r.assignee_id):
            if pid and (viewer_id is None or str(pid) != str(viewer_id)):
                peer = names.get(str(pid))
                break
        contexts[str(r.id)] = {"peer_name": peer}
    return contexts


def _humanize_dm_title(notification: m.Notification, ctx: dict[str, Any]) -> str:
    """Human title for a DM-topic notification row."""
    actor_name = None
    if notification.actor is not None:
        actor_name = notification.actor.name or notification.actor.email
    if notification.type == "message_new":
        return f"New message from {actor_name or ctx.get('peer_name') or 'a direct message'}"
    if notification.type == "reply":
        return f"{actor_name or 'Someone'} replied to your message"
    if notification.type == "mention":
        if actor_name:
            return f"{actor_name} mentioned you in a direct message"
        return "You were mentioned in a direct message"
    # any other type: collapse raw uuid-pair subjects in place
    raw = notification.title or ""
    if _DM_SUBJECT_RE.fullmatch(raw.strip()):
        return "Direct message"
    return _DM_SUBJECT_RE.sub("Direct message", raw)


def _struct_to_dict(value: Any) -> dict[str, Any]:
    """Convert a msgspec Struct into a JSON-compatible dict."""
    import msgspec

    return cast("dict[str, Any]", msgspec.to_builtins(value))
