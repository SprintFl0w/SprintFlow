"""PointsAward model (EnterpriseFlow) — the mild-gamification ledger.

Every scoring event is a ledger row (never a mutable total): sprint
completions award ``count_of_completed_tasks * points_per_task`` to each
assignee when their sprint closes. ``idempotency_key`` makes the award
safe to re-run — a sprint can only ever pay a user once for one reason
(the unique index is partial: manual awards may omit the key).
"""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._sprint import Sprint
    from app.db.models._user import User


class PointsAward(UUIDv7AuditBase):
    """One scoring event for one user."""

    __tablename__ = "points_award"
    __table_args__ = (
        Index("ix_points_award_user_created", "user_id", "created_at"),
        Index("ix_points_award_reason", "reason"),
        # One payout per (reason, ref) — sprint completions are re-runnable
        # (close → reopen cycles in migrations/tools) without double-paying.
        Index(
            "ux_points_award_idempotency",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )

    user_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    points: Mapped[int] = mapped_column(Integer, nullable=False)
    #: ``sprint_completion`` | ``manual`` | future reasons.
    reason: Mapped[str] = mapped_column(String(50), nullable=False)
    sprint_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("sprint.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: Number of completed tasks that produced this award (display).
    topic_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    #: Idempotency guard (e.g. ``sprint_completion:<sprint>:<user>``).
    idempotency_key: Mapped[str | None] = mapped_column(String(140), nullable=True)
    awarded_by_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
    )

    sprint: Mapped[Sprint | None] = relationship(foreign_keys=[sprint_id], lazy="raise")
    user: Mapped[User] = relationship(foreign_keys=[user_id], lazy="raise")
