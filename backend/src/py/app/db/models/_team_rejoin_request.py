"""TeamRejoinRequest model — the D3 rejoin-approval flow.

When a team admin/owner KICKS a member, the membership row is removed (the
kicked user instantly loses team access, exactly as before). The difference
from a hard removal: the kicked user is not silently locked out — they can
file a request to rejoin, and a team admin/owner approves or denies it.

Lifecycle: ``pending`` → ``approved`` (membership recreated as MEMBER) or
``denied``. A user may hold at most ONE pending request per team (partial
unique index); a denied request does not block a new one (circumstances
change), but the audit trail keeps every attempt.

Approving re-adds the membership at the MEMBER role — never restores a
prior ADMIN role or ownership (those were the admin's to give, and the kick
removed them; re-granting is a fresh decision).
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.types import DateTimeUTC
from sqlalchemy import ForeignKey, Index, text
from sqlalchemy.orm import Mapped, mapped_column

# Request states.
REJOIN_PENDING = "pending"
REJOIN_APPROVED = "approved"
REJOIN_DENIED = "denied"


class TeamRejoinRequest(UUIDv7AuditBase):
    """One user's request to rejoin a team they were removed from."""

    __tablename__ = "team_rejoin_request"
    __table_args__ = (
        # At most one PENDING request per (user, team); approved/denied rows
        # accumulate as history so repeat kick→rejoin cycles never collide.
        Index(
            "uq_team_rejoin_pending",
            "user_id",
            "team_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
        ),
        Index("ix_team_rejoin_team_status", "team_id", "status"),
        {"comment": "Rejoin-approval requests after a team kick (D3)"},
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    team_id: Mapped[UUID] = mapped_column(
        ForeignKey("team.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status: Mapped[str] = mapped_column(nullable=False, default=REJOIN_PENDING, index=True)
    # Optional note the kicked user attaches to the request.
    message: Mapped[str | None] = mapped_column(nullable=True, default=None)
    requested_at: Mapped[datetime | None] = mapped_column(DateTimeUTC(timezone=True), nullable=True, default=None)
    decided_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTimeUTC(timezone=True), nullable=True, default=None)
    decision_note: Mapped[str | None] = mapped_column(nullable=True, default=None)