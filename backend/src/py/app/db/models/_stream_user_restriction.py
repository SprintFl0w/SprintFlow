"""StreamUserRestriction model — per-user, per-stream moderation restrictions.

A moderator (stream owner, a team ADMIN of an assigned team, or a superuser)
applies a restriction to ONE user in ONE stream. The row is the user's ACTIVE
standing in that stream:

- ``can_post`` False (or ``muted_until`` in the future) ⇒ the user may still
  READ everything (house rule: reading is never revoked) but every write —
  lobby message, topic message, topic creation — is refused (403 with the
  reason). Bots and superusers are never restricted.
- ``dm_blocked`` ⇒ the user cannot DM anyone who is a member/subscriber of
  this stream (decision D5). Enforced by the DM policy evaluator.

Restrictions are temporary by default (``muted_until``) or permanent until
lifted (``muted_until`` NULL + ``can_post`` False). Lifting deletes the row
(or flips the flags back) — the audit trail lives in ``audit_log``, never
here. Every mutation is recorded there by the moderation service.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.types import DateTimeUTC
from sqlalchemy import ForeignKey, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column


class StreamUserRestriction(UUIDv7AuditBase):
    """One user's active moderation restriction in one stream."""

    __tablename__ = "stream_user_restriction"
    __table_args__ = (
        UniqueConstraint("user_id", "stream_id", name="uq_stream_restriction_user_stream"),
        {"comment": "Per-user stream moderation restrictions (mute/timeout/DM-block)"},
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
    # False = the user cannot post in this stream (read stays open).
    can_post: Mapped[bool] = mapped_column(default=True, nullable=False, server_default="true")
    # Expiry of the post block. NULL + can_post False = permanent until
    # lifted. A future timestamp = timed-out (auto-expires at evaluation).
    muted_until: Mapped[datetime | None] = mapped_column(DateTimeUTC(timezone=True), nullable=True, default=None)
    # D5: the user cannot DM members/subscribers of this stream.
    dm_blocked: Mapped[bool] = mapped_column(default=False, nullable=False, server_default="false")
    reason: Mapped[str | None] = mapped_column(nullable=True, default=None)
    imposed_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    imposed_at: Mapped[datetime | None] = mapped_column(DateTimeUTC(timezone=True), nullable=True, default=None)