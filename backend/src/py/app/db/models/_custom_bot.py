"""Custom GenAI bot model (2026-10) — admin-configured OpenAI-compatible agents.

A custom bot is a real ``user_account`` row (``is_bot=True``) + this config
row: any OpenAI-compatible endpoint, a custom system prompt, and its own
tool allow/deny governance. Mentioning the bot (or DMing it) dispatches an
agent run that thinks with the configured model, speaks with the custom
prompt, and is restricted to the configured tool set.

The API key is Fernet-encrypted at rest with the app SECRET_KEY (same
scheme as the webhook ``Bot`` rows) and never returned by the API.
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.types import EncryptedString
from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.lib.settings import get_settings

if TYPE_CHECKING:
    from app.db.models._user import User

_settings = get_settings()


class CustomBot(UUIDv7AuditBase):
    """An admin-created GenAI bot (OpenAI-compatible + custom prompt)."""

    __tablename__ = "custom_bot"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    """URL-safe identifier — drives the bot's username/email on user_account."""
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)

    # ── OpenAI-compatible model configuration ───────────────────────────
    base_url: Mapped[str] = mapped_column(String(500), nullable=False)
    api_key_enc: Mapped[str] = mapped_column(
        EncryptedString(key=_settings.app.SECRET_KEY),
        nullable=False,
        comment="Encrypted API key (never returned by the API).",
    )
    model: Mapped[str] = mapped_column(String(200), nullable=False)
    temperature: Mapped[float] = mapped_column(Float, nullable=False, default=0.3)
    max_iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=12)

    # ── persona + tool governance ───────────────────────────────────────
    system_prompt: Mapped[str] = mapped_column(Text, nullable=False, default="")
    allowed_tools: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    """Non-empty → ONLY these tools run."""
    denied_tools: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    """Always removed (deny wins over allow)."""

    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # ── identity + ownership ────────────────────────────────────────────
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    """The bot's chat identity (is_bot user row)."""
    created_by_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )

    user: Mapped[User] = relationship(foreign_keys=[user_id], lazy="selectin")
