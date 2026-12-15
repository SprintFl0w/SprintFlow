"""Webhook outbox worker — SAQ task delivering queued webhook events.

Receipt flow (``domain/webhooks/controllers``): authenticate → parse →
persist a ``received`` ``WebhookDelivery`` row → enqueue this task →
ack 200 immediately. The task re-plays ``deliver_webhook_messages`` from
the stored payload, so vendor timeouts never abort the receipt transaction
and every attempt is auditable. Retries: exponential backoff up to
``WEBHOOK_OUTBOX_MAX_ATTEMPTS`` (vendors still redeliver per their own
policy — this is a second safety net).

Trade-off: the worker process has no Litestar channels plugin, so outbox
deliveries post messages without realtime fanout — clients pick them up on
their next refetch. Use ``WEBHOOK_OUTBOX_MODE=sync`` to restore inline
delivery (with broadcast) when Redis workers are unavailable.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from structlog import get_logger

from app.db import models as m

if TYPE_CHECKING:
    from saq.types import Context
    from sqlalchemy.ext.asyncio import AsyncEngine

logger = get_logger()

MAX_ATTEMPTS = 5
BACKOFF_SECONDS = (30, 120, 600, 1800)
TASK_NAME = "deliver_webhook_outbox_task"


def _engine() -> AsyncEngine:
    from app.lib.settings import get_settings

    return get_settings().db.get_engine()


async def deliver_webhook_outbox_task(_: Context, delivery_id: str) -> dict:
    """Deliver one queued webhook event; reschedules itself with backoff."""
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.domain.webhooks.integrations.base import WebhookMessage
    from app.domain.webhooks.service import deliver_webhook_messages

    session_factory = async_sessionmaker(_engine(), expire_on_commit=False)
    async with session_factory() as session:
        delivery = await session.get(m.WebhookDelivery, str(delivery_id))
        if delivery is None:
            return {"status": "missing"}
        if delivery.status == "delivered":
            return {"status": "already_delivered"}

        delivery.status = "processing"
        delivery.attempts = (delivery.attempts or 0) + 1
        await session.commit()

        payload = delivery.payload or {}
        # lean load: a Bot row's Fernet-encrypted columns may be
        # undecryptable if SECRET_KEY changed since registration — the
        # delivery path never reads them, so defer instead of 500ing the
        # retry task (same rule as WebhookBotService.authenticate).
        from sqlalchemy import select
        from sqlalchemy.orm import defer

        bot = (
            await session.execute(
                select(m.Bot)
                .options(defer(m.Bot.api_key_enc), defer(m.Bot.secret_enc))
                .where(m.Bot.id == str(delivery.bot_id))
            )
        ).scalar_one_or_none()
        if bot is None:
            delivery.status = "failed"
            delivery.error = "bot no longer registered"
            await session.commit()
            return {"status": "failed", "error": "bot missing"}

        messages = [
            WebhookMessage(
                content=item.get("content", ""),
                topic=item.get("topic"),
                extra=item.get("extra") or {},
            )
            for item in (payload.get("messages") or [])
        ]

        try:
            posted = await deliver_webhook_messages(
                session,
                None,  # worker has no channels plugin — see module docstring
                bot,
                messages,
                stream_param=payload.get("stream_param"),
                topic_param=payload.get("topic_param"),
            )
            delivery.status = "delivered"
            delivery.error = None
            delivery.delivered_at = datetime.now(UTC)
            delivery.summary = f"{len(posted)} message(s) posted"
            await session.commit()
            await logger.ainfo(
                "webhook.outbox.delivered",
                delivery_id=str(delivery.id),
                attempts=delivery.attempts,
            )
            return {"status": "delivered", "messages": len(posted)}
        except Exception as exc:  # noqa: BLE001 — retry path below
            await session.rollback()
            error = f"{type(exc).__name__}: {exc}"[:2000]
            if delivery.attempts < MAX_ATTEMPTS:
                delay = BACKOFF_SECONDS[min(delivery.attempts - 1, len(BACKOFF_SECONDS) - 1)]
                delivery.status = "received"
                delivery.error = error
                await session.commit()
                await _reschedule(delivery_id, delay)
                await logger.awarning(
                    "webhook.outbox.retry",
                    delivery_id=str(delivery.id),
                    attempts=delivery.attempts,
                    delay_s=delay,
                    error=error[:200],
                )
                return {"status": "retry_scheduled", "delay_s": delay}
            delivery.status = "failed"
            delivery.error = error
            await session.commit()
            await logger.aerror(
                "webhook.outbox.failed",
                delivery_id=str(delivery.id),
                attempts=delivery.attempts,
                error=error[:200],
            )
            return {"status": "failed", "error": error[:200]}


async def _reschedule(delivery_id: str, delay_seconds: int) -> None:
    """Re-enqueue the delivery after a backoff delay (never crashes the worker)."""
    try:
        from saq.queue import Queue

        from app.lib.settings import get_settings

        queue = Queue.from_url(get_settings().saq.REDIS_URL)
        await queue.connect()
        await queue.enqueue(
            TASK_NAME,
            delivery_id=delivery_id,
            scheduled_at=datetime.now(UTC) + timedelta(seconds=delay_seconds),
        )
        await queue.disconnect()
    except Exception as exc:  # noqa: BLE001 — vendor redelivery remains the backstop
        await logger.aerror(
            "webhook.outbox.reschedule_failed",
            delivery_id=delivery_id,
            error=f"{type(exc).__name__}: {exc}"[:200],
        )
