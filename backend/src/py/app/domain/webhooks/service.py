"""Webhook bot service for SprintFlow.

Two concerns:

1. **Registration** — ``WebhookBotService`` manages ``m.Bot`` rows: slug
   allocation, API-key generation/hashing, the backing ``is_bot=True``
   ``user_account`` identity, key rotation and deactivation.
2. **Delivery** — :func:`deliver_webhook_messages` resolves the target
   stream/topic for a parsed webhook payload and posts chat messages as the
   bot identity, broadcasting ``message.created`` exactly like human and
   system-bot messages.

Topic resolution order (Zulip-compatible):
    ``?topic=`` query param → payload ``topic`` field (generic integration)
    → bot ``default_topic_subject`` → the stream's ``(lobby)`` topic.

Stream resolution order:
    ``?stream=`` query param (name or slug) → bot ``default_stream_id``.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

import structlog
from advanced_alchemy.extensions.litestar import repository, service
from litestar.exceptions import HTTPException

from app.db import models as m

if TYPE_CHECKING:
    from collections.abc import Mapping
    from uuid import UUID

    from litestar.channels import ChannelsPlugin
    from sqlalchemy import Select
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.domain.webhooks.integrations.base import WebhookMessage

logger = structlog.get_logger()

#: Domain for webhook bot identities (never used for login).
BOT_EMAIL_DOMAIN = "bots.sprintflow.app"

SENDER_TYPE_BOT = "bot"


class WebhookError(HTTPException):
    """Webhook delivery error — rendered as a Zulip-style error envelope."""

    def __init__(self, detail: str, status_code: int = 400) -> None:
        super().__init__(status_code=status_code, detail=detail)


# ── API key helpers ────────────────────────────────────────────────────────


def generate_api_key() -> str:
    """Generate a Zulip-style bot API key (URL-safe random secret)."""
    return secrets.token_urlsafe(32)


def hash_api_key(key: str) -> str:
    """SHA-256 hex digest — stored column for constant-time lookup."""
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def slugify(value: str) -> str:
    """Lowercase URL-safe slug for bot slugs / emails / usernames."""
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return slug or "bot"


# ── registration ───────────────────────────────────────────────────────────


@dataclass(slots=True)
class RegisteredBot:
    """Registration result — plaintext API key is shown once (and stored
    encrypted, so admins can retrieve it later).
    """

    bot: m.Bot
    api_key: str


class WebhookBotService(service.SQLAlchemyAsyncRepositoryService[m.Bot]):
    """CRUD + authentication for registered webhook bots."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.Bot]):
        """Bot SQLAlchemy Repository."""

        model_type = m.Bot

    repository_type = Repo

    async def _unique_slug(self, name: str) -> str:
        base = slugify(name)
        slug = base
        counter = 2
        while await self.get_one_or_none(slug=slug) is not None:
            slug = f"{base}-{counter}"
            counter += 1
        return slug

    async def register(
        self,
        *,
        name: str,
        service_name: str,
        owner_id: UUID | str,
        description: str | None = None,
        stream_id: UUID | str | None = None,
        topic: str | None = None,
        secret: str | None = None,
        slug: str | None = None,
    ) -> RegisteredBot:
        """Register a new webhook bot and create its chat identity.

        Returns the bot row plus the plaintext API key (also stored
        encrypted for later admin display).

        ``slug`` pins the URL-safe identifier instead of deriving it from
        the name — used by provisioning/seed flows that must address the
        bot deterministically (e.g. the voice transcriber). Uniqueness is
        still enforced with a numeric suffix.
        """
        if slug:
            base = slugify(slug)
            slug_value = base
            counter = 2
            while await self.get_one_or_none(slug=slug_value) is not None:
                slug_value = f"{base}-{counter}"
                counter += 1
        else:
            slug_value = await self._unique_slug(name)
        api_key = generate_api_key()

        # backing chat identity (mirrors system bots: is_bot=True, never logs in)
        user = m.User(
            email=f"{slug_value}@{BOT_EMAIL_DOMAIN}",
            name=name,
            username=slug_value[:30],
            is_bot=True,
            is_active=False,
            is_verified=False,
            is_superuser=False,
        )
        self.repository.session.add(user)
        await self.repository.session.flush([user])

        bot = m.Bot(
            name=name,
            slug=slug_value,
            description=description or None,
            service=service_name,
            api_key_hash=hash_api_key(api_key),
            api_key_enc=api_key,
            secret_enc=secret or None,
            user_id=user.id,
            owner_id=owner_id,
            default_stream_id=str(stream_id) if stream_id else None,
            default_topic_subject=topic or None,
            is_active=True,
        )
        self.repository.session.add(bot)
        await self.repository.session.flush([bot])
        # populate the (selectin) relationship from the identity map so
        # `bot.user` never lazy-loads on rows created in this request
        bot.user = user
        logger.info("webhook_bot.registered: %s service=%s", slug_value, service_name)
        return RegisteredBot(bot=bot, api_key=api_key)

    # ── encrypted-column safety ─────────────────────────────────────────
    #
    # `m.Bot.api_key_enc` / `secret_enc` are Fernet-encrypted with the
    # app's SECRET_KEY. Instantiating a whole ORM row DECRYPTS those
    # columns — and if the SECRET_KEY changed since the row was written
    # (key rotation, restored .env, CI-created rows under another env),
    # that raises `cryptography.fernet.InvalidToken` and 500s whatever
    # touched the row. Neither auth (SHA-256 hash compare) nor key
    # rotation (writes a fresh value) ever needs to DECRYPT, so every
    # non-admin load below defers the encrypted columns, and the two
    # helpers read them column-at-a-time with InvalidToken tolerated.

    @staticmethod
    def _defer_encrypted(stmt: Select[tuple[m.Bot]]) -> Select[tuple[m.Bot]]:
        """Attach deferral of api_key_enc/secret_enc to a Bot select."""
        from sqlalchemy.orm import defer

        return stmt.options(
            defer(m.Bot.api_key_enc),
            defer(m.Bot.secret_enc),
        )

    async def get_lean(self, bot_id: UUID | str) -> m.Bot | None:
        """Whole Bot row minus the encrypted columns (deferred, never read)."""
        from sqlalchemy import select

        stmt = self._defer_encrypted(select(m.Bot)).where(m.Bot.id == bot_id)
        # repository.session is Any-typed (advanced_alchemy) — pin the row type
        return cast("m.Bot | None", (await self.repository.session.execute(stmt)).scalar_one_or_none())

    async def get_api_key(self, bot_id: UUID | str) -> str | None:
        """Plaintext API key for admin display, or None when the stored
        value can no longer be decrypted under the current SECRET_KEY
        (rotate the key to restore it).
        """
        from cryptography.fernet import InvalidToken
        from sqlalchemy import select

        try:
            # repository.session is Any-typed (advanced_alchemy) — pin the scalar type
            return cast(
                "str | None",
                (
                    await self.repository.session.execute(select(m.Bot.api_key_enc).where(m.Bot.id == bot_id))
                ).scalar_one_or_none(),
            )
        except InvalidToken:
            await logger.awarning(
                "webhook_bot.api_key_unreadable",
                bot_id=str(bot_id),
                hint="SECRET_KEY changed since this bot was registered — rotate the key",
            )
            return None

    async def get_signing_secret(self, bot: m.Bot) -> str | None:
        """HMAC signing secret for webhook signature verification.

        Tolerates undecryptable rows: a secret that fails to decrypt under
        the current SECRET_KEY returns None (verification is skipped for
        that bot — the API-key hash check still authenticates the caller)
        instead of 500ing every webhook the bot receives.
        """
        if "secret_enc" in bot.__dict__:
            # set in this request (register/rotate) — already plaintext
            return bot.secret_enc
        from cryptography.fernet import InvalidToken
        from sqlalchemy import select

        try:
            # repository.session is Any-typed (advanced_alchemy) — pin the scalar type
            return cast(
                "str | None",
                (
                    await self.repository.session.execute(select(m.Bot.secret_enc).where(m.Bot.id == bot.id))
                ).scalar_one_or_none(),
            )
        except InvalidToken:
            await logger.awarning(
                "webhook_bot.secret_unreadable",
                bot_id=str(bot.id),
                hint="signature verification skipped — rotate the bot key to restore",
            )
            return None

    async def get_secret_state(self, bot_id: UUID | str) -> bool:
        """Whether a signing secret is configured — SQL-level NULL check,
        never loads (and therefore never decrypts) the secret itself.
        """
        from sqlalchemy import select

        return bool(
            (
                await self.repository.session.execute(select(m.Bot.secret_enc.is_not(None)).where(m.Bot.id == bot_id))
            ).scalar_one()
        )

    async def authenticate(self, api_key: str, username: str | None = None) -> m.Bot:
        """Resolve a bot from its API key (Zulip-style auth).

        ``username`` (HTTP Basic auth user) must be the bot's email or slug
        when provided. Raises ``WebhookError(401)`` on any mismatch.

        ⚠️ Loads WITHOUT the encrypted columns — instantiating them would
        decrypt and 500 on rows written under an older SECRET_KEY. Auth
        only compares the SHA-256 hash column.
        """
        if not api_key:
            msg = "Missing API key"
            raise WebhookError(msg, status_code=401)
        key_hash = hash_api_key(api_key)
        from sqlalchemy import select

        stmt = self._defer_encrypted(select(m.Bot).where(m.Bot.api_key_hash == key_hash))
        # repository.session is Any-typed (advanced_alchemy) — pin the row type
        bot = cast("m.Bot | None", (await self.repository.session.execute(stmt)).scalar_one_or_none())
        if bot is None or not hmac.compare_digest(key_hash, bot.api_key_hash):
            msg = "Invalid API key"
            raise WebhookError(msg, status_code=401)
        if not bot.is_active:
            msg = "This bot has been deactivated"
            raise WebhookError(msg, status_code=401)
        if username:
            expected = {bot.slug.lower(), f"{bot.slug.lower()}@{BOT_EMAIL_DOMAIN}"}
            if bot.user is not None and bot.user.email:
                expected.add(bot.user.email.lower())
            if username.lower() not in expected:
                msg = "API key does not belong to this bot user"
                raise WebhookError(msg, status_code=401)
        return bot

    async def rotate_key(self, bot_id: UUID | str) -> RegisteredBot:
        """Replace the bot's API key. Old webhook URLs stop working.

        This is also the RECOVERY path for rows whose encrypted key can no
        longer be decrypted (SECRET_KEY mismatch): it only WRITES fresh
        values, so it works even when reading the old ciphertext fails.
        """
        bot = await self.get_lean(bot_id)
        if bot is None:
            msg = "Bot not found"
            raise WebhookError(msg, status_code=404)
        api_key = generate_api_key()
        bot.api_key_hash = hash_api_key(api_key)
        bot.api_key_enc = api_key
        await self.repository.session.commit()
        return RegisteredBot(bot=bot, api_key=api_key)

    async def deactivate(self, bot_id: UUID | str) -> m.Bot:
        """Deactivate a bot (webhook requests get 401, identity preserved)."""
        bot = await self.get_lean(bot_id)
        if bot is None:
            msg = "Bot not found"
            raise WebhookError(msg, status_code=404)
        bot.is_active = False
        await self.repository.session.commit()
        return bot

    async def activate(self, bot_id: UUID | str) -> m.Bot:
        bot = await self.get_lean(bot_id)
        if bot is None:
            msg = "Bot not found"
            raise WebhookError(msg, status_code=404)
        bot.is_active = True
        await self.repository.session.commit()
        return bot

    async def delete_bot(self, bot_id: UUID | str) -> None:
        """Delete the bot row; the backing user row cascades away.

        Bulk delete (no entity load): a whole-row instantiation would
        decrypt the encrypted columns and 500 on stale-key rows.
        """
        from sqlalchemy import delete as sa_delete

        await self.repository.session.execute(sa_delete(m.Bot).where(m.Bot.id == bot_id))
        await self.repository.session.commit()


# ── delivery ───────────────────────────────────────────────────────────────


async def _resolve_stream(session: AsyncSession, bot: m.Bot, stream_param: str | None) -> m.Stream:
    """Resolve the target stream: ``?stream=`` name/slug, else the default."""
    from sqlalchemy import func, select

    from app.domain.dms.services import is_dm_host_stream

    async def _refuse_dm_container(stream: m.Stream) -> m.Stream:
        """``direct-messages`` is the DM container, not a delivery target.

        Its slug is guessable, so an integration pointing at it would drop bot
        threads INTO the private one-to-one container (and make whoever reads
        that container see them) instead of a real stream.
        """
        if is_dm_host_stream(stream):
            msg = "The direct-messages stream is not a delivery target"
            raise WebhookError(msg, status_code=400)
        return stream

    if stream_param:
        rows = await session.execute(select(m.Stream).where(func.lower(m.Stream.slug) == stream_param.lower().strip()))
        stream = rows.scalar_one_or_none()
        if stream is None:
            rows = await session.execute(
                select(m.Stream).where(func.lower(m.Stream.name) == stream_param.lower().strip())
            )
            stream = rows.scalar_one_or_none()
        if stream is None:
            msg = f"Stream '{stream_param}' does not exist"
            raise WebhookError(msg, status_code=404)
        return await _refuse_dm_container(stream)

    if bot.default_stream_id:
        stream = await session.get(m.Stream, str(bot.default_stream_id))
        if stream is None:
            msg = "The bot's default stream no longer exists"
            raise WebhookError(msg, status_code=404)
        return await _refuse_dm_container(stream)

    msg = "No target stream: pass ?stream=<name> or set a default stream on the bot"
    raise WebhookError(
        msg,
        status_code=400,
    )


async def _find_or_create_topic(
    session: AsyncSession, stream: m.Stream, subject: str, reporter_id: UUID
) -> tuple[m.Topic, bool]:
    """Find a topic by exact (then case-insensitive) subject, or create it.

    Returns ``(topic, created)`` — ``created`` lets callers broadcast
    ``topic.created`` so open sidebars pick the new thread up in realtime.
    """
    from sqlalchemy import func, select

    from app.lib.utils.stream_statuses import default_status_for_stream

    subject = subject.strip()
    rows = await session.execute(select(m.Topic).where(m.Topic.stream_id == stream.id, m.Topic.subject == subject))
    topic = rows.scalar_one_or_none()
    if topic is not None:
        return topic, False
    rows = await session.execute(
        select(m.Topic).where(
            m.Topic.stream_id == stream.id,
            func.lower(m.Topic.subject) == subject.lower(),
        )
    )
    topic = rows.scalar_one_or_none()
    if topic is not None:
        return topic, False

    # Sprint auto-add (2026-11-16): webhook-spun tasks ride the SAME rule
    # as hand-created ones — when the stream has `sprint_auto_add_tasks`
    # ON and an ACTIVE sprint exists (and sprints aren't disabled), the
    # task is born in the sprint instead of the backlog. Best-effort: a
    # failure here must not break the webhook.
    sprint_id: str | None = None
    try:
        from app.domain.sprints.services import auto_add_sprint_id

        auto_sprint = await auto_add_sprint_id(session, stream.id)
        sprint_id = str(auto_sprint) if auto_sprint is not None else None
    except Exception:  # noqa: BLE001 — webhook flow continues without the sprint
        logger.warning("webhook.sprint_auto_add_failed: stream %s", stream.slug, exc_info=True)

    topic = m.Topic(
        stream_id=str(stream.id),
        subject=subject[:1024],
        topic_type="task",
        # Custom per-stream workflows: a webhook-spun task must START inside
        # the stream's own vocabulary (a global "not_started" default would
        # be an invalid value there) — same rule TopicService.create uses.
        status=await default_status_for_stream(session, stream.id),
        priority="normal",
        progress="empty",
        reporter_id=str(reporter_id),
        sprint_id=sprint_id,
        last_activity_at=datetime.now(UTC),
    )
    session.add(topic)
    await session.flush([topic])
    logger.info("webhook.topic_created: %s in stream %s", subject, stream.slug)
    return topic, True


async def broadcast_topic_created(
    session: AsyncSession,
    channels: ChannelsPlugin | None,
    topic: m.Topic,
    stream: m.Stream | None = None,
) -> None:
    """Broadcast ``topic.created`` for an integration-created topic.

    The frontend sidebar upserts topics from this event's ``topic`` payload
    (same shape the REST ``POST /api/topics`` broadcast uses), so threads
    spun up by GitHub/Gitea/GitLab/alertmanager/Zulip-API sends appear in
    realtime instead of only after a reload. Never raises.
    """
    if channels is None or topic is None or not topic.stream_id:
        return
    try:
        import msgspec

        from app.domain.topics.schemas import TopicResponse
        from app.domain.topics.services import TopicService

        # Populate the stream relationship from the identity map — a fresh
        # topic would otherwise lazy-load inside to_schema (MissingGreenlet
        # on rows created in the same request; see AGENTS.md zulip gotchas).
        # NOTE: check __dict__, NOT getattr() — attribute access itself is
        # what triggers the lazy load.
        if "stream" not in topic.__dict__ or topic.__dict__.get("stream") is None:
            if stream is not None and str(stream.id) == str(topic.stream_id):
                topic.stream = stream
            else:
                # SA relationship attr — mypy sees the comparator union, the
                # runtime accepts the mapped instance (None when unresolvable)
                topic.stream = await session.get(m.Stream, str(topic.stream_id))  # type: ignore[assignment]

        payload: dict | None = None
        try:
            svc = TopicService(session=session)
            payload = msgspec.to_builtins(svc.to_schema(topic, schema_type=TopicResponse))
        except Exception:  # noqa: BLE001 - payload is best-effort, event is not
            payload = None

        event = {
            "type": "topic.created",
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
            "subject": topic.subject,
            "status": topic.status,
            "priority": topic.priority,
            "progress": topic.progress,
            "task_id": topic.task_id,
            "task_type": topic.task_type,
            "topic_type": getattr(topic, "topic_type", "task"),
            "reporter_id": str(topic.reporter_id) if topic.reporter_id else None,
            "created_by": str(topic.reporter_id) if topic.reporter_id else None,
        }
        if payload is not None:
            event["topic"] = payload
        await channels.wait_published(event, f"topic:{topic.id}")
        await channels.wait_published(event, f"stream:{topic.stream_id}")
    except Exception as exc:  # noqa: BLE001 - broadcasting must never break delivery
        logger.warning("webhook.topic_created_broadcast_failed: %r", exc)


async def _resolve_lobby(session: AsyncSession, stream: m.Stream) -> m.Topic:
    """The stream's global-chat topic (fallback delivery surface)."""
    from sqlalchemy import select

    rows = await session.execute(
        select(m.Topic).where(
            m.Topic.stream_id == stream.id,
            m.Topic.topic_type == "lobby",
        )
    )
    topic = rows.scalar_one_or_none()
    if topic is not None:
        return topic
    # legacy stream without a lobby — create one
    topic = m.Topic(
        stream_id=str(stream.id),
        subject="lobby",
        topic_type="lobby",
        status="not_started",
        priority="normal",
        progress="empty",
        reporter_id=stream.owner_id,
        last_activity_at=datetime.now(UTC),
    )
    session.add(topic)
    await session.flush([topic])
    return topic


# ── PR auto-close (2026-10 Gitea overhaul) ─────────────────────────────────


#: Statuses that mean "this task is already finished" — a merged PR must
#: never resurrect (or double-close) a topic sitting in one of them.
#: Custom workflows are covered via their ``semantic``; the global
#: vocabulary's literal values are listed alongside.
_TERMINAL_STATUS_SEMANTICS = {"done", "cancelled"}
_TERMINAL_STATUSES = {"completed", "cancelled", "deployed"}


async def _auto_close_merged_pr_topic(
    session: AsyncSession,
    channels: ChannelsPlugin | None,
    bot: m.Bot,
    topic: m.Topic,
) -> None:
    """Close a PR's SprintFlow thread because its pull request was MERGED.

    The Gitea/Forgejo parser flags merged-PR messages with
    ``extra["auto_close_topic"]``; the delivery layer flips the receiving
    ``PR #N`` topic to the stream's done status (custom workflows resolve
    through the ``done`` semantic). Respects the TopicService rules:
    progress auto-completes, a TaskActivity row is logged under the bot's
    identity, and ``topic.status_changed`` fans out to the topic + stream
    channels so open boards/sidebars move the card in realtime.

    Best-effort and non-fatal: a custom workflow without any done status
    logs a warning and leaves the topic untouched. Never raises.
    """
    from app.domain.topics.services import TopicService
    from app.lib.utils.stream_statuses import (
        load_stream_statuses,
        resolve_semantic,
        semantic_of,
    )

    try:
        statuses = await load_stream_statuses(session, topic.stream_id)
        target = resolve_semantic(statuses, "done") or "completed"

        # Already finished (completed / cancelled / custom done value) —
        # closing again would only add noise rows to the activity log.
        current = str(topic.status or "")
        if (
            current == target
            or current in _TERMINAL_STATUSES
            or semantic_of(statuses, current) in _TERMINAL_STATUS_SEMANTICS
        ):
            return

        service = TopicService(session=session)
        old_status = topic.status
        await service.update_status(topic.id, target, bot.user_id, channels=channels)

        await _broadcast_topic_status_changed(session, channels, topic, old_status, target, bot)
        logger.info(
            "webhook.pr_auto_closed: topic=%s subject=%r status=%s→%s",
            topic.id,
            topic.subject,
            old_status,
            target,
        )
    except ValueError as exc:
        # Custom workflow without a done-ish status — leave the task open
        # rather than corrupting the vocabulary with a foreign value.
        await logger.awarning(
            "webhook.pr_auto_close_skipped: %r (stream %s)",
            exc,
            topic.stream_id,
        )
    except Exception as exc:  # noqa: BLE001 — closing must never break delivery
        await logger.awarning("webhook.pr_auto_close_failed: %r", exc)


async def _broadcast_topic_status_changed(
    session: AsyncSession,
    channels: ChannelsPlugin | None,
    topic: m.Topic,
    old_status: str,
    new_status: str,
    bot: m.Bot,
) -> None:
    """Fan out ``topic.status_changed`` for an integration-driven close.

    Same event shape the REST ``PATCH /topics/{id}/status`` route publishes
    (payload dict + full ``topic`` object), so every listener — sidebar,
    boards, the open topic page — updates without a refetch.
    """
    if channels is None:
        return
    try:
        import msgspec

        from app.domain.topics.schemas import TopicResponse
        from app.domain.topics.services import TopicService

        if "stream" not in topic.__dict__ or topic.__dict__.get("stream") is None:
            # SA relationship attr — mypy sees the comparator union, the
            # runtime accepts the mapped instance (None when unresolvable)
            topic.stream = await session.get(m.Stream, str(topic.stream_id))  # type: ignore[assignment]

        payload: dict | None = None
        try:
            svc = TopicService(session=session)
            payload = msgspec.to_builtins(svc.to_schema(topic, schema_type=TopicResponse))
        except Exception:  # noqa: BLE001 — payload is best-effort, event is not
            payload = None

        event: dict[str, Any] = {
            "type": "topic.status_changed",
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id) if topic.stream_id else None,
            "old_status": old_status,
            "new_status": new_status,
            "updated_by": str(bot.user_id),
        }
        if payload is not None:
            event["topic"] = payload

        stream_id = str(topic.stream_id) if topic.stream_id else None
        await channels.wait_published(event, f"topic:{topic.id}")
        if stream_id:
            await channels.wait_published(event, f"stream:{stream_id}")
    except Exception as exc:  # noqa: BLE001 — broadcasting must never break delivery
        logger.warning("webhook.topic_status_broadcast_failed: %r", exc)


async def _post_as_bot(
    session: AsyncSession,
    channels: ChannelsPlugin | None,
    bot: m.Bot,
    topic: m.Topic,
    content: str,
) -> m.Message:
    """Persist + broadcast one bot-authored message (mirrors BotService)."""
    message = m.Message(
        topic_id=str(topic.id),
        sender_id=bot.user_id,
        sender_type=SENDER_TYPE_BOT,
        content=content,
    )
    session.add(message)
    await session.flush([message])

    topic.last_activity_at = datetime.now(UTC)
    await session.flush()

    if channels is not None:
        stream_id = str(topic.stream_id) if topic.stream_id else None
        event = {
            "type": "message.created",
            "message_id": str(message.id),
            "topic_id": str(topic.id),
            "stream_id": stream_id,
            "sender_id": str(bot.user_id),
            "sender_type": SENDER_TYPE_BOT,
            "sender_name": bot.name,
            "content": content,
            "is_first_message": False,
        }
        try:
            await channels.wait_published(event, f"topic:{topic.id}")
            if stream_id:
                await channels.wait_published(event, f"stream:{stream_id}")
        except Exception as exc:  # noqa: BLE001 - broadcasting must never break delivery
            logger.warning("webhook.broadcast_failed: %s — %r", str(message.id), exc)

        # Zulip private sends land in DM topics — ping both participants'
        # personal channels (dedicated type; never message.created on user
        # channels, an open thread's socket would see it twice).
        if getattr(topic, "topic_type", "task") == "dm":
            from app.domain.dms.services import publish_dm_message

            await publish_dm_message(
                channels, topic, message, sender_name=bot.name, session=session
            )

    # zulip-compat event queues (best-effort, no-op when none registered)
    # bot.user is always populated (selectin on load; set at register time)
    if bot.user is not None:
        from app.domain.webhooks.zulip_api import publish_message_event

        await publish_message_event(session, message, topic, bot.user)

    return message


async def deliver_webhook_messages(
    session: AsyncSession,
    channels: ChannelsPlugin | None,
    bot: m.Bot,
    messages: list[WebhookMessage],
    *,
    stream_param: str | None = None,
    topic_param: str | None = None,
) -> list[m.Message]:
    """Deliver parsed webhook messages into the resolved stream/topic.

    One webhook call = one transaction: every message is posted or none are.
    """
    stream = await _resolve_stream(session, bot, stream_param)
    lobby: m.Topic | None = None
    posted: list[m.Message] = []
    #: Topics flagged ``auto_close_topic`` by the parser (merged Gitea PRs).
    #: Closed AFTER the delivery commit so the one-webhook-one-transaction
    #: guarantee stays intact for the messages themselves.
    auto_close_targets: list[m.Topic] = []

    for item in messages:
        subject = topic_param or item.topic or bot.default_topic_subject
        if subject:
            topic, created = await _find_or_create_topic(session, stream, subject, reporter_id=bot.user_id)
            # Sidebar realtime: announce brand-new integration threads
            # BEFORE the first message lands on their channels.
            if created:
                await broadcast_topic_created(session, channels, topic, stream)
        else:
            if lobby is None:
                lobby = await _resolve_lobby(session, stream)
            topic = lobby
        posted.append(await _post_as_bot(session, channels, bot, topic, item.content))

        # Gitea/Forgejo overhaul: a MERGED pull request closes its thread.
        # Only when the PR's own subject chose the topic — an explicit
        # ``?topic=`` / bot-default override means the operator rerouted the
        # event, and THAT topic must not be closed on a merge.
        if item.extra.get("auto_close_topic") and subject == item.topic:
            auto_close_targets.append(topic)

    await session.commit()
    logger.info(
        "webhook.delivered: bot=%s stream=%s count=%d",
        bot.slug,
        stream.slug,
        len(posted),
    )

    for topic in auto_close_targets:
        await _auto_close_merged_pr_topic(session, channels, bot, topic)

    return posted


def verify_signature(secret: str, payload_body: bytes, headers: Mapping[str, str]) -> bool:
    """HMAC-SHA256 webhook verification (GitHub + Gitea/Forgejo styles).

    GitHub: ``X-Hub-Signature-256: sha256=<hex>``
    Gitea/Forgejo: ``X-Gitea-Signature`` / ``X-Forgejo-Signature`` (bare hex)
    """
    import hashlib as _hashlib

    digest = hmac.new(secret.encode("utf-8"), payload_body, _hashlib.sha256).hexdigest()
    candidates: list[str] = []
    for header in ("X-Hub-Signature-256", "X-Gitea-Signature", "X-Forgejo-Signature"):
        for key, value in headers.items():
            if key.lower() == header.lower():
                candidates.append(value.strip().lower().removeprefix("sha256="))
    if not candidates:
        return False
    return any(hmac.compare_digest(digest, c) for c in candidates)
