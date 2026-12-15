"""WebhookDelivery model — outbox + audit trail for webhook deliveries.

Receipt of an external webhook persists a ``received`` delivery row and
enqueues an SAQ job; the job posts the messages with retries. Every delivery
attempt is auditable (status/attempts/error), so vendor timeouts never
silently lose events.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class WebhookDelivery(UUIDv7AuditBase):
    """One received external webhook event and its delivery lifecycle."""

    __tablename__ = "webhook_delivery"

    bot_id: Mapped[UUID] = mapped_column(
        ForeignKey("bot.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    service: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    event_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # received → processing → delivered | failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="received", index=True)
    attempts: Mapped[int] = mapped_column(default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    summary: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # Serialized WebhookMessage list + routing params (truncated payload).
    payload: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(nullable=True)
