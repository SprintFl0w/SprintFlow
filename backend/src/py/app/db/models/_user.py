from __future__ import annotations

from datetime import UTC, date, datetime
from typing import TYPE_CHECKING

from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.types import DateTimeUTC, EncryptedString
from sqlalchemy import String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.hybrid import hybrid_property
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.lib.settings import get_settings

if TYPE_CHECKING:
    from app.db.models._email_verification_token import EmailVerificationToken
    from app.db.models._message import Message
    from app.db.models._message_reaction import MessageReaction
    from app.db.models._oauth_account import UserOAuthAccount
    from app.db.models._password_reset_token import PasswordResetToken
    from app.db.models._refresh_token import RefreshToken
    from app.db.models._stream_subscription import StreamSubscription
    from app.db.models._task_activity import TaskActivity
    from app.db.models._team_member import TeamMember
    from app.db.models._user_role import UserRole


settings = get_settings()


class User(UUIDv7AuditBase):
    __tablename__ = "user_account"
    __table_args__ = {"comment": "User accounts for application access"}
    __pii_columns__ = {"name", "email", "username", "phone", "avatar_url", "totp_secret"}

    email: Mapped[str] = mapped_column(unique=True, index=True, nullable=False)
    name: Mapped[str | None] = mapped_column(nullable=True, default=None)
    username: Mapped[str | None] = mapped_column(
        String(length=30), unique=True, index=True, nullable=True, default=None
    )
    phone: Mapped[str | None] = mapped_column(String(length=20), nullable=True, default=None)
    hashed_password: Mapped[str | None] = mapped_column(
        String(length=255),
        nullable=True,
        default=None,
        deferred=True,
        deferred_group="security_sensitive",
    )
    avatar_url: Mapped[str | None] = mapped_column(String(length=500), nullable=True, default=None)
    is_bot: Mapped[bool] = mapped_column(default=False, nullable=False, index=True)
    """True for automated system actors (e.g. the Sprinty bot) — they never log in."""
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(default=False, nullable=False)
    is_verified: Mapped[bool] = mapped_column(default=False, nullable=False)
    verified_at: Mapped[date] = mapped_column(nullable=True, default=None)
    joined_at: Mapped[date] = mapped_column(default=lambda: datetime.now(UTC).date())
    login_count: Mapped[int] = mapped_column(default=0, nullable=False)
    # User presence (Online / Away / Offline):
    # - last_seen_at is refreshed by the omni socket ping loop (client pings
    #   every 15s; writes coalesced to >=45s per user).
    # - presence_status holds the client-declared "online"/"away" state
    #   (away = 15 min without user input, decided client-side).
    # - "offline" is DERIVED (snapshot: last_seen_at older than 5 min or NULL).
    last_seen_at: Mapped[datetime | None] = mapped_column(
        DateTimeUTC(timezone=True),
        nullable=True,
        default=None,
        index=True,
    )
    presence_status: Mapped[str] = mapped_column(
        String(length=10),
        nullable=False,
        default="online",
        server_default="online",
    )
    # Custom profile fields (2026-12 user profile cards): a free-form list
    # of {"label": ..., "value": ...} rows the USER curates about
    # themselves (role blurb, timezone, links…). None = never edited.
    profile_fields: Mapped[list[dict[str, str]] | None] = mapped_column(
        JSONB,
        nullable=True,
        default=None,
    )
    # Note: SprintFlow topic relationships (assigned_topics, reported_topics) are defined on Topic model
    failed_reset_attempts: Mapped[int] = mapped_column(default=0, nullable=False)
    reset_locked_until: Mapped[datetime | None] = mapped_column(nullable=True, default=None)

    totp_secret: Mapped[str | None] = mapped_column(
        EncryptedString(key=settings.app.SECRET_KEY),
        nullable=True,
        default=None,
        deferred=True,
        deferred_group="security_sensitive",
    )
    """Encrypted TOTP secret for authenticator apps."""
    is_two_factor_enabled: Mapped[bool] = mapped_column(default=False, nullable=False)
    """Whether two-factor authentication is enabled for this user."""
    two_factor_confirmed_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
    """When MFA was confirmed/enabled."""
    backup_codes: Mapped[list[str | None] | None] = mapped_column(
        JSONB,
        nullable=True,
        default=None,
        deferred=True,
        deferred_group="security_sensitive",
    )
    """Hashed backup codes for MFA recovery."""

    roles: Mapped[list[UserRole]] = relationship(
        back_populates="user",
        lazy="selectin",
        uselist=True,
        cascade="all, delete",
    )
    stream_subscriptions: Mapped[list[StreamSubscription]] = relationship(
        back_populates="user",
        # perf(2026-09): eager-loading every user's full subscription list on
        # ANY user query cascaded the whole user graph (61 queries for the
        # participants endpoint alone). Nothing accesses this attribute —
        # raise loudly if that changes instead of silently dragging rows.
        lazy="raise",
        uselist=True,
        cascade="all, delete",
        passive_deletes=True,
    )
    teams: Mapped[list[TeamMember]] = relationship(
        back_populates="user",
        lazy="selectin",
        uselist=True,
        cascade="all, delete",
        viewonly=True,
    )
    oauth_accounts: Mapped[list[UserOAuthAccount]] = relationship(
        back_populates="user",
        lazy="noload",
        cascade="all, delete",
        uselist=True,
    )
    # SprintFlow relationships
    reactions: Mapped[list[MessageReaction]] = relationship(
        back_populates="user",
        # perf(2026-09): never accessed; a user's full reaction history was
        # being SELECTIN-loaded with every user entity (see stream_subscriptions).
        lazy="raise",
        cascade="all, delete",
        passive_deletes=True,
        uselist=True,
    )
    activity_logs: Mapped[list[TaskActivity]] = relationship(
        back_populates="user",
        lazy="noload",
        cascade="all, delete",
        uselist=True,
    )
    verification_tokens: Mapped[list[EmailVerificationToken]] = relationship(
        back_populates="user",
        lazy="noload",
        cascade="all, delete",
        uselist=True,
    )
    reset_tokens: Mapped[list[PasswordResetToken]] = relationship(
        back_populates="user",
        lazy="noload",
        cascade="all, delete",
        uselist=True,
    )
    refresh_tokens: Mapped[list[RefreshToken]] = relationship(
        back_populates="user",
        lazy="noload",
        cascade="all, delete-orphan",
        uselist=True,
    )
    messages: Mapped[list[Message]] = relationship(
        back_populates="sender",
        # perf(2026-09): THE cascade — loading any User eagerly pulled their
        # ENTIRE message history (and each message's own selectins: 95+
        # queries just to list a 50-message page, growing with history).
        # Nothing iterates user.messages; raise if that ever changes.
        # DB FK ondelete=CASCADE handles deletes.
        lazy="raise",
        uselist=True,
        passive_deletes=True,
    )

    @hybrid_property
    def has_password(self) -> bool:
        return self.hashed_password is not None

    @hybrid_property
    def has_mfa(self) -> bool:
        return self.is_two_factor_enabled
