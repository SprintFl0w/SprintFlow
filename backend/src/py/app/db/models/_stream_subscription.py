"""Stream subscription model for SprintFlow."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._stream import Stream
    from app.db.models._user import User


class StreamSubscription(UUIDv7AuditBase):
    """User subscription to a stream."""

    __tablename__ = "stream_subscription"
    __table_args__ = (UniqueConstraint("user_id", "stream_id"),)

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stream_id: Mapped[UUID] = mapped_column(
        ForeignKey("stream.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    is_muted: Mapped[bool] = mapped_column(default=False, nullable=False)
    is_topically_unsubscribed: Mapped[bool] = mapped_column(default=False, nullable=False)

    # Relationships
    user: Mapped[User] = relationship(
        back_populates="stream_subscriptions",
        lazy="selectin",
    )
    stream: Mapped[Stream] = relationship(
        back_populates="subscriptions",
        lazy="selectin",
    )
