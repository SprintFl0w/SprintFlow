"""TopicRelation model — PM-style links between topics (Linear-style).

``relation`` semantics (directed, stored as written):
- ``blocks``      — source blocks target (target cannot proceed)
- ``blocked_by``  — source is blocked by target (stored as written;
                    UI may also traverse the inverse of ``blocks``)
- ``relates_to``  — general association
- ``duplicates``  — source duplicates target
"""

from __future__ import annotations

from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

RELATION_TYPES = ("blocks", "blocked_by", "relates_to", "duplicates")


class TopicRelation(UUIDv7AuditBase):
    """A directed link between two topics."""

    __tablename__ = "topic_relation"
    __table_args__ = (UniqueConstraint("source_topic_id", "target_topic_id", "relation"),)

    source_topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    target_topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    relation: Mapped[str] = mapped_column(String(20), nullable=False)
    created_by: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
    )
