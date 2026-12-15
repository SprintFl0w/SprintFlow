"""Webhook controllers for SprintFlow.

- :class:`ExternalWebhookController` — the Zulip-compatible incoming webhook
  endpoint ``POST /api/external/{service}`` (self-authenticating via bot API
  key; excluded from JWT auth).
- :class:`ZulipCompatWebhookController` — literal Zulip path alias
  ``POST /v1/external/{service}`` so existing Zulip integration URLs work by
  swapping the hostname.
- :class:`ZulipRestCompatController` — Zulip REST API subset under
  ``/api/v1/*`` (send/fetch/edit/delete messages, streams, users, event
  queues) so zulip CLI/SDK/API-based integrations work unchanged.
- :class:`WebhookBotAdminController` — superuser API to register/manage bots.
"""

from __future__ import annotations

import base64
import json
from typing import TYPE_CHECKING, Annotated, Any, cast
from uuid import UUID

import structlog
from litestar import Controller, Request, Response, delete, get, patch, post
from litestar.channels import ChannelsPlugin
from litestar.di import Provide
from litestar.params import Parameter
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.domain.accounts.guards import requires_superuser
from app.domain.webhooks.deps import provide_webhook_bot_service
from app.domain.webhooks.integrations import INTEGRATION_NAMES, resolve_integration
from app.domain.webhooks.schemas import BotCreate
from app.domain.webhooks.service import (
    WebhookBotService,
    WebhookError,
    deliver_webhook_messages,
    verify_signature,
)
from app.domain.webhooks.zulip_api import (
    ZulipApiError,
    fetch_messages_for_narrow,
    parse_narrow,
    parse_request_payload,
    parse_to_field,
    private_message_dict,
    send_private_message,
    send_stream_message,
    stream_dict,
    stream_message_dict,
)

logger = structlog.get_logger()

#: Receipt-summary cap for a WebhookDelivery audit row.
WEBHOOK_DELIVERY_SUMMARY_CHARS = 160


def _envelope(result: str, msg: str, status_code: int) -> Response[dict]:
    """Zulip API response envelope: ``{"result": …, "msg": …}``."""
    return Response(
        content={"result": result, "msg": msg},
        status_code=status_code,
        media_type="application/json",
    )


def _error(msg: str, status_code: int) -> Response[dict]:
    return _envelope("error", msg, status_code)


def parse_basic_auth(header: str | None) -> tuple[str | None, str | None]:
    """Decode ``Authorization: Basic user:pass`` (Zulip bot auth style)."""
    if not header or not header.lower().startswith("basic "):
        return None, None
    try:
        decoded = base64.b64decode(header[6:].strip()).decode("utf-8")
        username, _, password = decoded.partition(":")
    except Exception:  # noqa: BLE001 - malformed auth header → anonymous
        return None, None
    else:
        return username or None, password or None


def parse_webhook_payload(request: Request, raw: bytes) -> dict[str, Any] | None:
    """Parse JSON (or Slack/Gogs-style ``payload=`` form) webhook bodies."""
    content_type = (request.headers.get("content-type") or "").lower()
    try:
        if "application/x-www-form-urlencoded" in content_type:
            from urllib.parse import parse_qs

            fields = parse_qs(raw.decode("utf-8"))
            payload_value = fields.get("payload", [None])[0]
            if payload_value is None:
                # form-encoded key/values without a payload field — treat the
                # whole form as the payload (generic integrations)
                return {k: v[0] for k, v in fields.items()}
            parsed = json.loads(payload_value)
        else:
            parsed = json.loads(raw or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


async def process_incoming_webhook(
    request: Request,
    service: str,
    *,
    webhook_bot_service: WebhookBotService,
    db_session: AsyncSession,
    channels: ChannelsPlugin | None,
    enqueue: Any | None = None,
) -> Response[dict]:
    """Shared incoming-webhook flow (used by both the /api and /v1 paths).

    ``enqueue`` is an async callable ``(function_name, **kwargs) -> None``
    bound to the SAQ background queue; when present and
    ``WEBHOOK_OUTBOX_MODE=queue``, receipt persists an audit row and hands
    delivery to the outbox worker with retries.
    """
    raw = await request.body()
    basic_user, basic_password = parse_basic_auth(request.headers.get("authorization"))

    api_key = request.query_params.get("api_key") or basic_password
    if api_key is None:
        return _error("Missing API key", 401)

    try:
        bot = await webhook_bot_service.authenticate(api_key, username=basic_user)

        # safe read: a signing secret that can no longer be decrypted
        # (SECRET_KEY changed since registration) skips verification
        # instead of 500ing every webhook the bot receives — the API-key
        # hash check still authenticates the caller.
        signing_secret = await webhook_bot_service.get_signing_secret(bot)
        if signing_secret and not verify_signature(signing_secret, raw, request.headers):
            return _error("Invalid webhook signature", 401)

        payload = parse_webhook_payload(request, raw)
        if payload is None:
            return _error("Request body must be a JSON object", 400)

        handler = resolve_integration(service)
        messages = handler(payload, request.headers)
        if messages is None:
            return _error(f"Unrecognized {service} webhook payload", 400)
        if not messages:
            return _envelope("success", f"{service} event acknowledged (nothing to post)", 200)

        from app.lib.settings import get_settings

        enqueue_task = enqueue if enqueue is not None and get_settings().app.WEBHOOK_OUTBOX_MODE != "sync" else None
        event_type = next(
            (
                request.headers.get(h)
                for h in ("x-github-event", "x-gitea-event", "x-forgejo-event", "x-gitlab-event")
                if request.headers.get(h)
            ),
            None,
        )

        if enqueue_task is not None:
            # Outbox receipt: persist the event + routing, ack immediately.
            # Delivery (with retries + audit) happens in the SAQ worker.
            first = messages[0].content or ""
            delivery = m.WebhookDelivery(
                bot_id=bot.id,
                service=service,
                event_type=event_type,
                status="received",
                attempts=0,
                summary=(
                    first[:WEBHOOK_DELIVERY_SUMMARY_CHARS]
                    + ("…" if len(first) > WEBHOOK_DELIVERY_SUMMARY_CHARS else "")
                )
                if first
                else f"{len(messages)} message(s)",
                payload={
                    "messages": [
                        # `extra` rides along so parser-level delivery
                        # behaviors (e.g. the Gitea merged-PR auto-close
                        # flag) survive the queue into the outbox worker.
                        {
                            "content": mi.content[:10000],
                            "topic": mi.topic,
                            "stream": mi.stream,
                            "extra": mi.extra,
                        }
                        for mi in messages
                    ],
                    "stream_param": request.query_params.get("stream"),
                    "topic_param": request.query_params.get("topic"),
                },
            )
            db_session.add(delivery)
            await db_session.commit()
            await enqueue_task("deliver_webhook_outbox_task", delivery_id=str(delivery.id))
            return _envelope("success", f"queued {len(messages)} message(s)", 200)

        posted = await deliver_webhook_messages(
            db_session,
            channels,
            bot,
            messages,
            stream_param=request.query_params.get("stream"),
            topic_param=request.query_params.get("topic"),
        )
    except WebhookError as exc:
        return _error(str(exc.detail), exc.status_code)

    return _envelope("success", f"delivered {len(posted)} message(s)", 200)


class ExternalWebhookController(Controller):
    """Incoming webhook receiver (Zulip external-integration format)."""

    tags = ["Webhooks"]
    path = "/api/external"
    dependencies = {
        "webhook_bot_service": Provide(provide_webhook_bot_service),
    }

    @post(path="/{service:str}", operation_id="ReceiveExternalWebhook", status_code=200)
    async def receive(
        self,
        request: Request,
        service: Annotated[str, Parameter(title="Integration service name")],
        webhook_bot_service: WebhookBotService,
        db_session: AsyncSession,
        channels: ChannelsPlugin,
        task_queues: Any = None,
    ) -> Response[dict]:
        """Receive a vendor webhook and post messages into a stream/topic.

        Authentication (Zulip-style): HTTP Basic auth with the bot identity
        and API key, or an ``api_key`` query parameter. ``stream`` and
        ``topic`` query parameters override the bot's delivery defaults.
        """
        return await process_incoming_webhook(
            request,
            service,
            webhook_bot_service=webhook_bot_service,
            db_session=db_session,
            channels=channels,
            enqueue=_outbox_enqueue(task_queues),
        )


class ZulipCompatWebhookController(Controller):
    """Literal Zulip path alias — ``POST /v1/external/{service}``.

    Lets existing Zulip webhook integrations work against SprintFlow by
    swapping the hostname in their configured URL.
    """

    tags = ["Webhooks"]
    path = "/v1/external"
    include_in_schema = False
    dependencies = {
        "webhook_bot_service": Provide(provide_webhook_bot_service),
    }

    @post(path="/{service:str}", operation_id="ReceiveZulipCompatWebhook", status_code=200)
    async def receive(
        self,
        request: Request,
        service: Annotated[str, Parameter(title="Integration service name")],
        webhook_bot_service: WebhookBotService,
        db_session: AsyncSession,
        channels: ChannelsPlugin,
        task_queues: Any = None,
    ) -> Response[dict]:
        return await process_incoming_webhook(
            request,
            service,
            webhook_bot_service=webhook_bot_service,
            db_session=db_session,
            channels=channels,
            enqueue=_outbox_enqueue(task_queues),
        )


def _outbox_enqueue(task_queues: Any | None) -> Any | None:
    """Bind queue.enqueue for the background queue, or None when absent."""
    if task_queues is None:
        return None
    try:
        queue = task_queues.get("background-tasks")
    except Exception:  # noqa: BLE001 — fall back to sync delivery
        return None
    if queue is None:
        return None
    return queue.enqueue


def _bot_payload(
    bot: m.Bot,
    *,
    api_key: str | None = None,
    api_key_unreadable: bool = False,
    has_secret: bool | None = None,
) -> dict[str, Any]:
    """Serialize a bot row for the admin API (snake_case, like /api/bots).

    Callers pass `api_key`/`has_secret` explicitly — bot rows are loaded
    WITHOUT the Fernet-encrypted columns (a SECRET_KEY mismatch on old
    rows would 500 the decryption), so this function never touches
    `bot.api_key_enc` / `bot.secret_enc` itself.
    `api_key_unreadable=True` tells the UI to offer a key rotation.
    """
    if has_secret is None:
        # locally-known value (freshly registered bot) — safe
        has_secret = bot.__dict__.get("secret_enc") is not None
    data: dict[str, Any] = {
        "id": str(bot.id),
        "name": bot.name,
        "slug": bot.slug,
        "service": bot.service,
        "description": bot.description,
        "user_id": str(bot.user_id),
        "owner_id": str(bot.owner_id),
        "default_stream_id": str(bot.default_stream_id) if bot.default_stream_id else None,
        "default_topic_subject": bot.default_topic_subject,
        "is_active": bot.is_active,
        "has_secret": has_secret,
        "webhook_path": f"/api/external/{bot.service}",
        "created_at": bot.created_at.isoformat() if bot.created_at else None,
    }
    if api_key is not None:
        data["api_key"] = api_key
    if api_key_unreadable:
        data["api_key_unreadable"] = True
    return data


class WebhookBotAdminController(Controller):
    """Superuser management of registered webhook bots."""

    tags = ["Webhooks"]
    path = "/api/webhook-bots"
    guards = [requires_superuser]

    @get(path="/deliveries", operation_id="ListWebhookDeliveries")
    async def list_deliveries(
        self,
        webhook_bot_service: WebhookBotService,
        bot_id: UUID | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Delivery audit trail — recent webhook events and their lifecycle.

        Outbox deliveries land here on receipt and transition through
        ``received → processing → delivered`` (or ``failed`` after retries).
        """
        from sqlalchemy import func as sa_func
        from sqlalchemy import select

        session = webhook_bot_service.repository.session
        conditions = []
        if bot_id is not None:
            conditions.append(m.WebhookDelivery.bot_id == str(bot_id))
        if status is not None:
            conditions.append(m.WebhookDelivery.status == status)
        stmt = (
            select(m.WebhookDelivery, m.Bot.slug)
            .join(m.Bot, m.WebhookDelivery.bot_id == m.Bot.id)
            .where(*conditions)
            .order_by(m.WebhookDelivery.created_at.desc())
            .limit(max(1, min(limit, 200)))
            .offset(max(0, offset))
        )
        rows = (await session.execute(stmt)).all()
        total = (
            await session.execute(select(sa_func.count()).select_from(m.WebhookDelivery).where(*conditions))
        ).scalar_one()
        return {
            "items": [
                {
                    "id": str(d.id),
                    "bot_id": str(d.bot_id),
                    "bot_slug": slug,
                    "service": d.service,
                    "event_type": d.event_type,
                    "status": d.status,
                    "attempts": d.attempts,
                    "error": d.error,
                    "summary": d.summary,
                    "created_at": d.created_at.isoformat() if d.created_at else None,
                    "delivered_at": d.delivered_at.isoformat() if d.delivered_at else None,
                }
                for d, slug in rows
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
        }

    dependencies = {
        "webhook_bot_service": Provide(provide_webhook_bot_service),
    }

    @get(path="", operation_id="ListWebhookBots")
    async def list_bots(self, webhook_bot_service: WebhookBotService) -> dict:
        """Registered webhook bots (API keys included — superuser only).

        Rows load without the encrypted columns; each key is fetched
        separately and tolerated to fail (`api_key_unreadable` flag) so a
        SECRET_KEY mismatch on old rows can't 500 the admin page.
        """
        from sqlalchemy import select

        from app.db import models as m

        stmt = WebhookBotService._defer_encrypted(select(m.Bot)).order_by(m.Bot.created_at.desc())
        rows = await webhook_bot_service.repository.session.execute(stmt)
        bots = list(rows.scalars().all())
        payloads = []
        for bot in bots:
            api_key = await webhook_bot_service.get_api_key(bot.id)
            payloads.append(
                _bot_payload(
                    bot,
                    api_key=api_key,
                    api_key_unreadable=api_key is None,
                    has_secret=await webhook_bot_service.get_secret_state(bot.id),
                )
            )
        return {
            "bots": payloads,
            "services": INTEGRATION_NAMES,
            "count": len(bots),
        }

    @post(path="", operation_id="CreateWebhookBot", status_code=201)
    async def create_bot(
        self,
        data: BotCreate,
        webhook_bot_service: WebhookBotService,
        current_user: m.User,
    ) -> dict:
        """Register a webhook bot. Returns the API key (store it now)."""
        registered = await webhook_bot_service.register(
            name=data.name,
            service_name=data.service.strip().lower(),
            owner_id=current_user.id,
            description=data.description,
            stream_id=data.default_stream_id,
            topic=data.default_topic_subject,
            secret=data.secret,
        )
        return _bot_payload(registered.bot, api_key=registered.api_key)

    @get(path="/{bot_id:uuid}", operation_id="GetWebhookBot")
    async def get_bot(self, bot_id: UUID, webhook_bot_service: WebhookBotService) -> dict:
        # ⚠️ pre-existing: a missing bot id raises AttributeError → 500 here
        # (get_lean returns None); preserved verbatim for zero behavior change
        bot = cast(
            "m.Bot",
            await webhook_bot_service.get_lean(bot_id),
        )
        api_key = await webhook_bot_service.get_api_key(bot.id)
        return _bot_payload(
            bot,
            api_key=api_key,
            api_key_unreadable=api_key is None,
            has_secret=await webhook_bot_service.get_secret_state(bot.id),
        )

    @post(path="/{bot_id:uuid}/rotate-key", operation_id="RotateWebhookBotKey")
    async def rotate_key(self, bot_id: UUID, webhook_bot_service: WebhookBotService) -> dict:
        """Invalidate the current API key and mint a new one."""
        registered = await webhook_bot_service.rotate_key(bot_id)
        return _bot_payload(
            registered.bot,
            api_key=registered.api_key,
            has_secret=await webhook_bot_service.get_secret_state(bot_id),
        )

    @post(path="/{bot_id:uuid}/deactivate", operation_id="DeactivateWebhookBot")
    async def deactivate_bot(self, bot_id: UUID, webhook_bot_service: WebhookBotService) -> dict:
        bot = await webhook_bot_service.deactivate(bot_id)
        api_key = await webhook_bot_service.get_api_key(bot.id)
        return _bot_payload(
            bot,
            api_key=api_key,
            api_key_unreadable=api_key is None,
            has_secret=await webhook_bot_service.get_secret_state(bot.id),
        )

    @post(path="/{bot_id:uuid}/activate", operation_id="ActivateWebhookBot")
    async def activate_bot(self, bot_id: UUID, webhook_bot_service: WebhookBotService) -> dict:
        bot = await webhook_bot_service.activate(bot_id)
        api_key = await webhook_bot_service.get_api_key(bot.id)
        return _bot_payload(
            bot,
            api_key=api_key,
            api_key_unreadable=api_key is None,
            has_secret=await webhook_bot_service.get_secret_state(bot.id),
        )

    @delete(path="/{bot_id:uuid}", operation_id="DeleteWebhookBot", status_code=200)
    async def delete_bot(self, bot_id: UUID, webhook_bot_service: WebhookBotService) -> dict:
        await webhook_bot_service.delete_bot(bot_id)
        return {"result": "success", "msg": "bot deleted"}


# ── Zulip REST API compat (/api/v1/*) ──────────────────────────────────────


def _zulip_response(data: dict, status_code: int = 200) -> Response[dict]:
    """Zulip success envelope: ``{"result": "success", "msg": "", …data}``."""
    return Response(
        content={"result": "success", "msg": "", **data},
        status_code=status_code,
        media_type="application/json",
    )


def _zulip_error(msg: str, status_code: int = 400) -> Response[dict]:
    """Zulip error envelope: ``{"result": "error", "msg": …}``."""
    return Response(
        content={"result": "error", "msg": msg},
        status_code=status_code,
        media_type="application/json",
    )


def _zulip_api_exception_handler(request: Request, exc: ZulipApiError) -> Response[dict]:
    """Render any escaped ``ZulipApiError`` (e.g. auth) as a Zulip envelope."""
    return _zulip_error(str(exc.detail), exc.status_code)


async def _zulip_auth(request: Request, webhook_bot_service: WebhookBotService) -> m.Bot:
    """Authenticate a Zulip API request (HTTP Basic bot-email:api-key, or
    ``?api_key=`` for leniency) → the registered webhook bot.
    """
    basic_user, basic_password = parse_basic_auth(request.headers.get("authorization"))
    api_key = basic_password or request.query_params.get("api_key")
    if not api_key:
        msg = "Missing API key (Authorization: Basic email:api_key)"
        raise ZulipApiError(msg, status_code=401)
    try:
        return await webhook_bot_service.authenticate(api_key, username=basic_user)
    except WebhookError as exc:
        raise ZulipApiError(str(exc.detail), status_code=401) from None


async def _dm_other_user(db_session: AsyncSession, topic: m.Topic, sender_id: UUID | str) -> m.User:
    """The other DM participant — column-tuple select (identity-map-safe)."""
    from types import SimpleNamespace

    from sqlalchemy import select

    from app.db import models as m

    other_id = topic.assignee_id if str(topic.assignee_id) != str(sender_id) else topic.reporter_id
    if other_id is None:
        msg = "DM participant missing"
        raise ZulipApiError(msg)
    row = (
        await db_session.execute(
            select(m.User.id, m.User.email, m.User.name, m.User.username).where(m.User.id == other_id)
        )
    ).first()
    if row is None:
        msg = "DM participant missing"
        raise ZulipApiError(msg)
    # duck-typed stand-in for the ORM user — carries exactly the surface the
    # Zulip serializers read (id/email/name/username)
    return cast("m.User", SimpleNamespace(id=row[0], email=row[1], name=row[2], username=row[3]))


class ZulipRestCompatController(Controller):
    """Zulip REST API subset — bot/tool integrations speak this natively.

    Covers the endpoints external integrations actually call: send message
    (zulip CLI/SDK/Zapier/alert forwarders), fetch by narrow, edit/delete
    own messages, streams + users listings, and the event-queue
    register/events pair used by interactive bots. Message ids are UUID
    strings (SprintFlow ids) — treated as opaque by clients.
    """

    tags = ["Webhooks"]
    path = "/api/v1"
    include_in_schema = False
    dependencies = {
        "webhook_bot_service": Provide(provide_webhook_bot_service),
    }
    exception_handlers = {
        ZulipApiError: _zulip_api_exception_handler,
    }

    # ── messages ──────────────────────────────────────────────────────

    @post(path="/messages", operation_id="ZulipSendMessage")
    async def send_message(
        self,
        request: Request,
        webhook_bot_service: WebhookBotService,
        db_session: AsyncSession,
        channels: ChannelsPlugin,
    ) -> Response[dict]:
        """``POST /api/v1/messages`` — send a stream or private message."""
        bot = await _zulip_auth(request, webhook_bot_service)
        try:
            payload = parse_request_payload(request, await request.body())
            message_type = str(payload.get("type") or "stream").strip().lower()
            to_list = parse_to_field(payload, message_type)
            if message_type == "stream":
                topic = payload.get("topic") or payload.get("subject")
                message = await send_stream_message(
                    db_session,
                    channels,
                    bot,
                    stream_name=to_list[0],
                    topic_name=topic,
                    content=payload.get("content", ""),
                )
            elif message_type == "private":
                message, _topic, _target = await send_private_message(
                    db_session,
                    channels,
                    bot,
                    recipient=to_list[0],
                    content=payload.get("content", ""),
                )
            else:
                return _zulip_error(f"Invalid message type '{message_type}'")
            return _zulip_response({"id": str(message.id), "automatic_new_visibility_policy": 2})
        except ZulipApiError as exc:
            return _zulip_error(exc.msg, exc.status_code)
        except WebhookError as exc:
            return _zulip_error(str(exc.detail), exc.status_code)

    @get(path="/messages", operation_id="ZulipGetMessages")
    async def get_messages(
        self,
        request: Request,
        webhook_bot_service: WebhookBotService,
        db_session: AsyncSession,
    ) -> Response[dict]:
        """``GET /api/v1/messages`` — fetch by narrow (stream/topic/sender/search)."""
        bot = await _zulip_auth(request, webhook_bot_service)
        try:
            qp = request.query_params
            narrow = parse_narrow(qp.get("narrow"))
            num_before = int(qp.get("num_before") or 50)
            num_after = int(qp.get("num_after") or 0)
            if num_before + num_after == 0:
                num_before = 50
            triples, stream = await fetch_messages_for_narrow(
                db_session,
                bot,
                narrow=narrow,
                anchor=str(qp.get("anchor") or "newest"),
                num_before=num_before,
                num_after=num_after,
            )
        except ZulipApiError as exc:
            return _zulip_error(exc.msg, exc.status_code)
        except ValueError as exc:
            return _zulip_error(f"Invalid parameter: {exc}")

        out: list[dict] = []
        for message, topic, sender in triples:
            if getattr(topic, "topic_type", "task") == "dm":
                other = await _dm_other_user(db_session, topic, message.sender_id)
                out.append(private_message_dict(message, topic, sender, other))
            else:
                out.append(stream_message_dict(message, topic, sender, stream.name))
        return _zulip_response(
            {
                "messages": out,
                "found_anchor": True,
                "found_oldest": True,
                "found_newest": True,
                "history_limited": False,
            }
        )

    @get(path="/messages/{message_id:uuid}", operation_id="ZulipGetMessage")
    async def get_message(
        self,
        request: Request,
        message_id: UUID,
        webhook_bot_service: WebhookBotService,
        db_session: AsyncSession,
    ) -> Response[dict]:
        """``GET /api/v1/messages/{id}`` — raw message fetch."""
        from sqlalchemy import select
        from sqlalchemy.orm import Load

        from app.db import models as m

        await _zulip_auth(request, webhook_bot_service)
        row = await db_session.execute(
            select(m.Message, m.Topic, m.User)
            .join(m.Topic, m.Message.topic_id == m.Topic.id)
            .join(m.User, m.Message.sender_id == m.User.id)
            .where(m.Message.id == str(message_id))
            .options(
                Load(m.Message).noload("*"),
                Load(m.Topic).noload("*"),
                Load(m.User).noload("*"),
            )
        )
        triple = row.first()
        if triple is None:
            return _zulip_error(f"Invalid message(s): {message_id}", 404)
        message, topic, sender = triple
        if message.is_deleted:
            return _zulip_error(f"Invalid message(s): {message_id}", 404)
        if getattr(topic, "topic_type", "task") == "dm":
            other = await _dm_other_user(db_session, topic, message.sender_id)
            payload = private_message_dict(message, topic, sender, other)
        else:
            stream_name = await db_session.scalar(select(m.Stream.name).where(m.Stream.id == topic.stream_id))
            payload = stream_message_dict(message, topic, sender, stream_name or "")
        return _zulip_response({"message": payload, "raw_content": message.content})

    @patch(path="/messages/{message_id:uuid}", operation_id="ZulipEditMessage")
    async def edit_message(
        self,
        request: Request,
        message_id: UUID,
        webhook_bot_service: WebhookBotService,
        db_session: AsyncSession,
    ) -> Response[dict]:
        """``PATCH /api/v1/messages/{id}`` — edit content (own messages)."""
        from datetime import UTC, datetime

        from sqlalchemy import select

        from app.db import models as m

        bot = await _zulip_auth(request, webhook_bot_service)
        try:
            payload = parse_request_payload(request, await request.body())
        except ZulipApiError as exc:
            return _zulip_error(exc.msg, exc.status_code)
        content = str(payload.get("content") or "").strip()
        if not content:
            return _zulip_error("Message must not be empty")

        row = await db_session.execute(select(m.Message).where(m.Message.id == str(message_id)))
        message = row.scalar_one_or_none()
        if message is None or message.is_deleted:
            return _zulip_error(f"Invalid message(s): {message_id}", 404)
        if str(message.sender_id) != str(bot.user_id):
            return _zulip_error("You don't have permission to edit this message", 403)
        message.content = content
        message.is_edited = True
        message.edited_at = datetime.now(UTC)
        await db_session.commit()
        return _zulip_response({})

    @delete(path="/messages/{message_id:uuid}", operation_id="ZulipDeleteMessage", status_code=200)
    async def delete_message(
        self,
        request: Request,
        message_id: UUID,
        webhook_bot_service: WebhookBotService,
        db_session: AsyncSession,
    ) -> Response[dict]:
        """``DELETE /api/v1/messages/{id}`` — soft delete (own messages)."""
        from sqlalchemy import select

        from app.db import models as m

        bot = await _zulip_auth(request, webhook_bot_service)
        row = await db_session.execute(select(m.Message).where(m.Message.id == str(message_id)))
        message = row.scalar_one_or_none()
        if message is None or message.is_deleted:
            return _zulip_error(f"Invalid message(s): {message_id}", 404)
        if str(message.sender_id) != str(bot.user_id):
            return _zulip_error("You don't have permission to delete this message", 403)
        message.is_deleted = True
        await db_session.commit()
        return _zulip_response({})

    # ── streams & users ───────────────────────────────────────────────

    async def _visible_streams(self, db_session: AsyncSession, bot: m.Bot) -> list[m.Stream]:
        """Public streams + the bot's default (privacy-safe listing)."""
        from sqlalchemy import select

        from app.db import models as m

        rows = await db_session.execute(select(m.Stream).where(m.Stream.is_active.is_(True)).order_by(m.Stream.name))
        streams = [s for s in rows.scalars().all() if not s.is_private]
        if bot.default_stream_id and all(str(s.id) != str(bot.default_stream_id) for s in streams):
            default_stream = await db_session.get(m.Stream, str(bot.default_stream_id))
            if default_stream is not None:
                streams.append(default_stream)
        return streams

    @get(path="/streams", operation_id="ZulipGetStreams")
    async def get_streams(
        self,
        request: Request,
        webhook_bot_service: WebhookBotService,
        db_session: AsyncSession,
    ) -> Response[dict]:
        """``GET /api/v1/streams`` — public streams (+ the bot's default)."""
        bot = await _zulip_auth(request, webhook_bot_service)
        streams = await self._visible_streams(db_session, bot)
        return _zulip_response({"streams": [stream_dict(s) for s in streams]})

    @get(path="/users/me/subscriptions", operation_id="ZulipGetSubscriptions")
    async def get_subscriptions(
        self,
        request: Request,
        webhook_bot_service: WebhookBotService,
        db_session: AsyncSession,
    ) -> Response[dict]:
        """``GET /api/v1/users/me/subscriptions`` — the bot may post into
        any public stream, so subscriptions mirror the visible streams.
        """
        bot = await _zulip_auth(request, webhook_bot_service)
        streams = await self._visible_streams(db_session, bot)
        return _zulip_response({"subscriptions": [stream_dict(s) for s in streams]})

    @get(path="/users/me", operation_id="ZulipGetOwnUser")
    async def get_own_user(
        self,
        request: Request,
        webhook_bot_service: WebhookBotService,
    ) -> Response[dict]:
        """``GET /api/v1/users/me`` — the bot's own identity."""
        bot = await _zulip_auth(request, webhook_bot_service)
        user = bot.user
        return _zulip_response(
            {
                "user_id": str(bot.user_id),
                "email": user.email if user is not None else f"{bot.slug}@bots.sprintflow.app",
                "full_name": bot.name,
                "is_admin": False,
                "is_owner": False,
                "is_bot": True,
                "role": 400,
            }
        )

    @get(path="/users", operation_id="ZulipGetUsers")
    async def get_users(
        self,
        request: Request,
        webhook_bot_service: WebhookBotService,
        db_session: AsyncSession,
    ) -> Response[dict]:
        """``GET /api/v1/users`` — active users (bots included)."""
        from sqlalchemy import select

        from app.db import models as m

        await _zulip_auth(request, webhook_bot_service)
        rows = await db_session.execute(
            select(m.User).where(m.User.is_active.is_(True)).order_by(m.User.name).limit(200)
        )
        members = [
            {
                "user_id": str(u.id),
                "email": u.email,
                "full_name": u.name or u.email,
                "is_bot": bool(u.is_bot),
                "is_admin": bool(u.is_superuser),
                "is_owner": False,
                "is_active": True,
                "role": 400,
            }
            for u in rows.scalars().all()
        ]
        return _zulip_response({"members": members})

    # ── event queues (interactive bots) ───────────────────────────────

    @post(path="/register", operation_id="ZulipRegisterQueue")
    async def register_queue(
        self,
        request: Request,
        webhook_bot_service: WebhookBotService,
    ) -> Response[dict]:
        """``POST /api/v1/register`` — create an event queue."""
        await _zulip_auth(request, webhook_bot_service)
        from app.domain.webhooks.zulip_hub import hub

        queue_id, last_event_id = hub.register()
        return _zulip_response(
            {
                "queue_id": queue_id,
                "last_event_id": last_event_id,
                "zulip_version": "SprintFlow",
                "zulip_merge_base": "",
            }
        )

    @get(path="/events", operation_id="ZulipGetEvents")
    async def get_events(
        self,
        request: Request,
        webhook_bot_service: WebhookBotService,
    ) -> Response[dict]:
        """``GET /api/v1/events`` — long-poll an event queue."""
        await _zulip_auth(request, webhook_bot_service)
        from app.domain.webhooks.zulip_hub import DEFAULT_POLL_TIMEOUT, hub

        queue_id = request.query_params.get("queue_id") or ""
        if not queue_id or hub.get_queue(queue_id) is None:
            return _zulip_error(f"Bad event queue id: {queue_id}")
        try:
            last_event_id = int(request.query_params.get("last_event_id") or "-1")
        except ValueError:
            return _zulip_error("last_event_id must be an integer")
        dont_block = (request.query_params.get("dont_block") or "").lower() in ("true", "1", "yes")
        events = await hub.poll(
            queue_id,
            last_event_id=last_event_id,
            timeout_seconds=0.1 if dont_block else DEFAULT_POLL_TIMEOUT,
        )
        if events is None:
            return _zulip_error(f"Bad event queue id: {queue_id}")
        return _zulip_response(
            {
                "events": events,
                "queue_id": queue_id,
            }
        )

    @delete(path="/events/{queue_id:str}", operation_id="ZulipDeleteQueue", status_code=200)
    async def delete_queue(
        self,
        request: Request,
        queue_id: str,
        webhook_bot_service: WebhookBotService,
    ) -> Response[dict]:
        """``DELETE /api/v1/events/{queue_id}`` — tear down a queue."""
        await _zulip_auth(request, webhook_bot_service)
        from app.domain.webhooks.zulip_hub import hub

        if not hub.delete(queue_id):
            return _zulip_error(f"Bad event queue id: {queue_id}")
        return _zulip_response({})
