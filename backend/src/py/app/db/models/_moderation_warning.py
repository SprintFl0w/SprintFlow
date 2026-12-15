"""ModerationWarning model — a recorded warning issued to a user.

Warnings are the lightest rung of the moderation ladder (L0): they do not
change anyone's access, they only record that a moderator told a user to
stop. A warning is scoped — it names WHERE it was issued (a team, a stream,
or the whole org) so the same user can carry warnings from different
places without them collapsing into one pile.

The moderated user receives a private bell + Sprinty DM with the reason
(decision D4 — no public shaming). Superusers see every warning; the
moderator who issued it and the target's team/stream admins can see it in
context. Warnings are immutable records (never edited); lifting/reversing
is a new audit entry, not a deletion here.
"""

from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column

# Scope vocabulary for ``scope_type``.
SCOPE_ORG = "org"
SCOPE_STREAM = "stream"
SCOPE_TEAM = "team"


class ModerationWarning(UUIDv7AuditBase):
    """One warning issued by a moderator to a user, scoped to a place."""

    __tablename__ = "moderation_warning"
    __table_args__ = (
        Index("ix_moderation_warning_target", "target_user_id", "created_at"),
        {"comment": "Recorded moderation warnings (L0), scoped to team/stream/org"},
    )

    target_user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    issuer_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    # "org" | "stream" | "team" — where the warning was issued.
    scope_type: Mapped[str] = mapped_column(nullable=False, default=SCOPE_ORG, index=True)
    # The stream/team id the warning belongs to (NULL for org scope).
    scope_id: Mapped[UUID | None] = mapped_column(nullable=True, default=None, index=True)
    reason: Mapped[str | None] = mapped_column(nullable=True, default=None)