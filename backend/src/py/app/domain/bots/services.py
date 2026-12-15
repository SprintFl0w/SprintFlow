"""Bot messaging service for SprintFlow.

``BotService`` is the single entry point for posting messages as a bot. It
owns three concerns:

1. **Identity** — ``get_bot`` resolves (and lazily creates) the backing
   ``user_account`` row for a bot, cached per session.
2. **Chat presence** — ``post_message`` persists a bot-authored message and
   broadcasts ``message.created`` to the topic and stream channels exactly
   like a human message, but with ``sender_type: "bot"``.
3. **Alerts** — ``post_alert`` posts an alert message and additionally fans
   out per-user ``Notification`` rows (actor = the bot) so the bell inbox
   picks them up even when the user isn't watching the stream.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import structlog

from app.db import models as m
from app.domain.bots.definitions import SYSTEM_BOTS, BotDefinition

if TYPE_CHECKING:
    from uuid import UUID

    from litestar.channels import ChannelsPlugin
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()

#: ``Message.sender_type`` values
SENDER_TYPE_USER = "user"
SENDER_TYPE_BOT = "bot"
SENDER_TYPE_SYSTEM = "system"


class BotService:
    """Posts messages and alerts on behalf of system bots."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self._resolved: dict[str, m.User] = {}

    # ── identity ────────────────────────────────────────────────────

    async def get_bot(self, bot_key: str = "sprinty") -> m.User:
        """Resolve a bot to its backing user account, creating it if needed.

        The bot row is looked up by its well-known email and cached for the
        lifetime of this service instance (i.e. the request/transaction).
        """
        definition = SYSTEM_BOTS.get(bot_key)
        if definition is None:
            msg = f"Unknown bot: {bot_key}"
            raise KeyError(msg)

        cached = self._resolved.get(bot_key)
        if cached is not None:
            return cached

        from sqlalchemy import select

        bot_user = (
            await self.session.execute(select(m.User).where(m.User.email == definition.email))
        ).scalar_one_or_none()

        if bot_user is None:
            bot_user = m.User(
                email=definition.email,
                name=definition.name,
                username=definition.username,
                is_bot=True,
                # bots never authenticate and are not real people
                is_active=False,
                is_verified=False,
                is_superuser=False,
            )
            self.session.add(bot_user)
            await self.session.flush([bot_user])
            logger.info("bot.created: %s", bot_key, user_id=str(bot_user.id))

        self._resolved[bot_key] = bot_user
        return bot_user

    async def sprinty(self) -> m.User:
        """The default system bot."""
        return await self.get_bot("sprinty")

    # ── chat presence ───────────────────────────────────────────────

    async def post_message(
        self,
        topic_id: str | UUID,
        content: str,
        *,
        channels: ChannelsPlugin | None = None,
        bot_key: str = "sprinty",
        bot_user_id: str | UUID | None = None,
        commit: bool = True,
        attachment_ids: list[str] | None = None,
    ) -> m.Message | None:
        """Persist a bot-authored message in a topic and broadcast it.

        Returns the created message, or ``None`` when the topic does not
        exist. Mirrors the human ``message.created`` broadcast payload but
        tags it with ``sender_type: "bot"`` so live clients render the bot
        identity immediately (late joiners hydrate the full sender via the
        messages API).

        ``attachment_ids`` (2026-11): attachment rows the agent staged with
        its ``attach_files`` tool (validated + visibility-checked there) —
        ZERO-COPY shared onto the reply as new rows referencing the same
        storage_key, with the bot user as uploader. Runs after the message
        row is flushed and BEFORE the activity bump/publish so the claim
        rides the same commit as the reply.
        """
        from datetime import UTC, datetime

        topic = await self.session.get(m.Topic, str(topic_id))
        if topic is None:
            return None

        # ``bot_user_id`` posts as a CUSTOM bot's identity (2026-10); the
        # default resolves the system bot by key.
        if bot_user_id is not None:
            bot_user = await self.session.get(m.User, str(bot_user_id))
            if bot_user is None:
                return None
        else:
            bot_user = await self.get_bot(bot_key)
        message = m.Message(
            topic_id=str(topic_id),
            sender_id=bot_user.id,
            sender_type=SENDER_TYPE_BOT,
            content=content,
        )
        self.session.add(message)
        await self.session.flush([message])

        # Staged files the agent validated in this run (attach_files
        # target='reply'): share them onto the reply — new rows, same bytes,
        # sources untouched. No event-shape change: the bot's created event
        # carries no payload and live clients fetch the message via REST.
        if attachment_ids:
            from uuid import UUID as _UUID

            from app.domain.files.services import AttachmentService

            att_service = AttachmentService(session=self.session)
            await att_service.share_to_message(attachment_ids, _UUID(str(message.id)), _UUID(str(bot_user.id)))

        # keep room lists ordered by activity like human messages do
        topic.last_activity_at = datetime.now(UTC)
        await self.session.flush()

        if commit:
            await self.session.commit()

        logger.info("bot.publish.begin: %s channels=%s", str(message.id), channels is not None)
        if channels is not None:
            stream_id = str(topic.stream_id) if topic.stream_id else None
            is_dm = getattr(topic, "topic_type", "task") == "dm"
            event = {
                "type": "message.created",
                "message_id": str(message.id),
                "topic_id": str(topic_id),
                "stream_id": None if is_dm else stream_id,
                "sender_id": str(bot_user.id),
                "sender_type": SENDER_TYPE_BOT,
                "sender_name": bot_user.name,
                "content": content,
                "is_first_message": False,
            }
            try:
                await channels.wait_published(event, f"topic:{topic_id}")
                # DM traffic stays on the topic channel — stream listeners
                # (lobby, sidebar rollups) must not see private threads.
                if stream_id and not is_dm:
                    await channels.wait_published(event, f"stream:{stream_id}")
            except Exception as exc:  # noqa: BLE001 - events must never break requests
                logger.warning("bot.broadcast_failed: %s — %r", str(message.id), exc)
            if is_dm:
                # personal-channel side-channel so closed DM threads still
                # refresh the participants' sidebar lists/badges
                from app.domain.dms.services import publish_dm_message

                await publish_dm_message(
                    channels, topic, message, sender_name=bot_user.name, session=self.session
                )
            logger.info("bot.publish.done: %s", str(message.id))

        # Reply notifications (2026-11): a bot reply that >>refs a message
        # rings the referenced message's owner (never the bot — inactive
        # accounts are skipped). Only on committed replies: commit=False
        # callers (slash-command results) post inside a larger transaction
        # that notify()'s internal commit must not close early.
        if commit:
            try:
                from app.domain.notifications.replies import notify_reply_owners

                await notify_reply_owners(
                    self.session, channels, topic=topic, reply_message=message, actor=bot_user
                )
            except Exception as exc:  # noqa: BLE001 - notifications never break bot replies
                logger.warning("bot.reply_notify_failed: %s — %r", str(message.id), exc)

        # zulip-compat event queues (best-effort, no-op when none registered)
        from app.domain.webhooks.zulip_api import publish_message_event

        await publish_message_event(self.session, message, topic, bot_user)

        return message

    async def post_command_result(
        self,
        topic_id: str | UUID | None,
        content: str,
        *,
        channels: ChannelsPlugin | None = None,
        commit: bool = True,
    ) -> m.Message | None:
        """Post a slash/system-command result as the system bot.

        ``topic_id`` may be ``None`` when the command ran outside a topic
        context (omnibar project commands) — in that case there is nothing
        to post to and the caller shows the returned text directly.
        """
        if topic_id is None:
            return None
        return await self.post_message(
            topic_id,
            content,
            channels=channels,
            commit=commit,
        )

    # ── alerts ──────────────────────────────────────────────────────

    async def post_alert(
        self,
        content: str,
        *,
        title: str,
        topic: m.Topic | None = None,
        stream_id: str | UUID | None = None,
        recipient_ids: list[UUID | str | None] | None = None,
        notif_type: str = "bot_alert",
        body: str | None = None,
        channels: ChannelsPlugin | None = None,
        exclude_user_ids: list[UUID | str | None] | None = None,
        bot_key: str = "sprinty",
        post_chat: bool = True,
        commit: bool = True,
    ) -> m.Message | None:
        """Raise a bot alert: an optional chat line plus per-user notifications.

        The chat line lands in the topic thread when ``post_chat`` is set (used
        for stream-wide announcements). When a command result line was already
        posted, callers pass ``post_chat=False`` and only the bell
        notifications fan out. Every resolved recipient gets a
        ``Notification`` row with the bot as actor and a realtime ping on
        their ``user:{id}`` channel — so the bell rings even outside the
        stream. ``exclude_user_ids`` lets callers suppress the user who
        triggered the event.
        """
        message: m.Message | None = None
        if topic is not None and post_chat:
            message = await self.post_message(
                topic.id,
                content,
                channels=channels,
                commit=commit,
            )

        resolved_recipients = await self._resolve_recipients(recipient_ids, exclude_user_ids=exclude_user_ids)
        if resolved_recipients:
            try:
                from app.domain.notifications.services import NotificationService

                notification_service = NotificationService(session=self.session)
                bot_user = await self.get_bot(bot_key)
                await notification_service.notify(
                    channels,
                    recipient_ids=resolved_recipients,
                    actor_id=bot_user.id,
                    type=notif_type,
                    title=title,
                    body=body or content[:200],
                    resource_type="topic",
                    resource_id=str(topic.id) if topic is not None else None,
                    topic_id=str(topic.id) if topic is not None else None,
                    stream_id=str(stream_id) if stream_id is not None else None,
                )
            except Exception:
                logger.exception("bot.alert_notify_failed: %s", title)

        return message

    async def _resolve_recipients(
        self,
        recipient_ids: list[UUID | str | None] | None,
        *,
        exclude_user_ids: list[UUID | str | None] | None = None,
    ) -> list[UUID | str | None]:
        """Deduplicate recipients, dropping excluded users and other bots.

        The declared element type is the NotificationService.notify union —
        every resolved id is a ``str`` (a member of that union); the wider
        annotation keeps the notify call site variance-clean.
        """
        excluded = {str(uid) for uid in (exclude_user_ids or []) if uid is not None}
        seen: set[str] = set()
        unique: list[UUID | str | None] = []
        for recipient in recipient_ids or []:
            if recipient is None:
                continue
            key = str(recipient)
            if key in seen or key in excluded:
                continue
            seen.add(key)
            unique.append(key)
        return unique

    # ── convenience ─────────────────────────────────────────────────

    async def stream_subscriber_ids(self, stream_id: str | UUID) -> list[str]:
        """IDs of everyone subscribed to a stream (for stream-wide alerts)."""
        from sqlalchemy import select

        rows = await self.session.execute(
            select(m.StreamSubscription.user_id).where(m.StreamSubscription.stream_id == str(stream_id))
        )
        return [str(uid) for uid in rows.scalars().all()]

    def bot_info(self, bot_key: str = "sprinty") -> BotDefinition:
        """Static identity/description for a bot (used by /sprinty etc.)."""
        return SYSTEM_BOTS[bot_key]


def bot_display(user: m.User | None) -> str | None:
    """Human label for a user row — bot-aware ("Sprinty" not "sprinty")."""
    if user is None:
        return None
    # Display name = profile name only (username is never a display name).
    return user.name or user.email
