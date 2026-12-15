"""Webhook bot model for SprintFlow.

A registered integration bot (GitHub, Gitea/Forgejo, GitLab, generic…) that
posts messages into streams/topics via the Zulip-style external webhook
endpoint (``/api/external/{service}``, alias ``/v1/external/{service}``).

Each bot is backed by a real ``user_account`` row (``is_bot=True``) so the
existing ``Message.sender_id`` foreign keys and chat rendering keep working
unchanged — exactly like the system bots in ``app.domain.bots``.

Authentication follows the Zulip incoming-webhook convention:
- HTTP Basic auth (username = bot email/slug, password = API key), or
- ``api_key`` query/form parameter.

The API key is stored hashed (``api_key_hash`` — used for constant-time
lookup) and encrypted (``api_key_enc`` — displayable to admins). An optional
``secret`` enables HMAC-SHA256 payload verification (``X-Hub-Signature-256``
for GitHub, ``X-Gitea-Signature`` for Gitea/Forgejo).
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.types import EncryptedString
from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.lib.settings import get_settings

if TYPE_CHECKING:
    from app.db.models._stream import Stream
    from app.db.models._user import User


_settings = get_settings()


class Bot(UUIDv7AuditBase):
    """A registered webhook bot (external service integration)."""

    __tablename__ = "bot"

    name: Mapped[str] = mapped_column(String(100), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    """URL-safe identifier; drives the bot's email/username on user_account."""
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)

    service: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    """Integration type: github, gitea, forgejo, gitlab, generic, …"""

    api_key_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    """SHA-256 hex digest of the API key — lookup + constant-time compare."""
    api_key_enc: Mapped[str] = mapped_column(
        EncryptedString(key=_settings.app.SECRET_KEY),
        nullable=False,
        comment="Encrypted API key (admin display / Zulip-style URL)",
    )
    secret_enc: Mapped[str | None] = mapped_column(
        EncryptedString(key=_settings.app.SECRET_KEY),
        nullable=True,
        comment="Optional webhook signing secret for HMAC verification",
    )

    # Backing identity in chat (is_bot=True user_account row)
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    owner_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Delivery defaults (Zulip-style query params can override per request)
    default_stream_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("stream.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    default_topic_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # Relationships
    user: Mapped[User] = relationship(foreign_keys=[user_id], lazy="selectin")
    owner: Mapped[User] = relationship(foreign_keys=[owner_id], lazy="noload")
    stream: Mapped[Stream | None] = relationship(foreign_keys=[default_stream_id], lazy="noload")

    def __repr__(self) -> str:
        return f"<Bot slug={self.slug!r} service={self.service!r}>"
