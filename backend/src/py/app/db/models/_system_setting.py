"""System setting model — superuser-managed runtime configuration.

Settings are a small key/value store (JSONB payloads) for org-wide policy
switches that must change at runtime without a redeploy — currently the
direct-messaging policy. Reads are cached per request scope by callers;
writes go through ``app.lib.system_settings`` which stamps the acting
superuser and emits an audit-friendly log line.
"""

from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column


class SystemSetting(UUIDv7AuditBase):
    """A single org-wide configuration entry (``key`` -> JSONB ``value``)."""

    __tablename__ = "system_setting"
    __table_args__ = {"comment": "Superuser-managed org-wide settings"}

    key: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    value: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    description: Mapped[str | None] = mapped_column(String(255), nullable=True, default=None)
    updated_by_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    """Superuser who last changed the value (NULL when seeded by a migration)."""
