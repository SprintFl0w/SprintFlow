"""MessageReaction model for SprintFlow."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._message import Message
    from app.db.models._user import User


class MessageReaction(UUIDv7AuditBase):
    """Emoji reaction on a message."""

    __tablename__ = "message_reaction"
    __table_args__ = (UniqueConstraint("message_id", "user_id", "emoji"),)

    message_id: Mapped[UUID] = mapped_column(
        ForeignKey("message.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
    )
    emoji: Mapped[str] = mapped_column(String(50), nullable=False)

    # Relationships
    message: Mapped[Message] = relationship(
        back_populates="reactions",
        lazy="selectin",
    )
    user: Mapped[User] = relationship(
        back_populates="reactions",
        foreign_keys=[user_id],
        lazy="selectin",
    )
