"""StreamBan model — a user permanently barred from one stream.

Stronger than a restriction: a banned user cannot join, subscribe, be
invited, or post — and (with ``dm_blocked`` on the restriction row, or by
policy) cannot DM the stream's members. Bans are owner/SU actions (stream
STRUCTURE stays owner+SU per decision D1); team admins of assigned teams
moderate MEMBERS (warn/mute/remove) but do not ban.

Unbanning deletes the row. Every ban/unban is recorded in ``audit_log``.
"""

from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class StreamBan(UUIDv7AuditBase):
    """One user's ban from one stream. Unique per (user, stream)."""

    __tablename__ = "stream_ban"
    __table_args__ = (
        UniqueConstraint("user_id", "stream_id", name="uq_stream_ban_user_stream"),
        {"comment": "Per-user stream bans (owner/superuser action)"},
    )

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
    banned_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    reason: Mapped[str | None] = mapped_column(nullable=True, default=None)