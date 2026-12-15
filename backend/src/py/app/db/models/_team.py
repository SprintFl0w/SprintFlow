from __future__ import annotations

from typing import TYPE_CHECKING

from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.mixins import SlugKey
from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models._team_tag import team_tag

if TYPE_CHECKING:
    from app.db.models._stream import Stream
    from app.db.models._tag import Tag
    from app.db.models._team_invitation import TeamInvitation
    from app.db.models._team_member import TeamMember


class Team(UUIDv7AuditBase, SlugKey):
    """A group of users with common permissions.
    Users can create and invite users to a team.
    """

    __tablename__ = "team"
    __pii_columns__ = {"name", "description"}
    name: Mapped[str] = mapped_column(nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(String(length=500), nullable=True, default=None)
    # Uploaded team logo (PNG/SVG) — served from /api/media/{key}
    logo_url: Mapped[str | None] = mapped_column(String(length=500), nullable=True, default=None)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    allow_dms: Mapped[bool] = mapped_column(default=True, server_default="true", nullable=False)
    """Team-admin switch. When False, direct messaging is OFF for this team:
    its members cannot open or post in one-to-one threads with anyone (and
    nobody can open a DM with them). Enforced by ``app.domain.dms.policy``;
    superusers are exempt."""
    members: Mapped[list[TeamMember]] = relationship(
        back_populates="team",
        cascade="all, delete",
        passive_deletes=True,
        lazy="selectin",
    )
    invitations: Mapped[list[TeamInvitation]] = relationship(
        back_populates="team",
        cascade="all, delete",
    )
    pending_invitations: Mapped[list[TeamInvitation]] = relationship(
        primaryjoin="and_(TeamInvitation.team_id==Team.id, TeamInvitation.is_accepted == False)",
        viewonly=True,
    )
    tags: Mapped[list[Tag]] = relationship(
        secondary=lambda: team_tag,
        back_populates="teams",
        cascade="all, delete",
        passive_deletes=True,
    )
    # Many-to-many relationship with streams via stream_team join table
    streams: Mapped[list[Stream]] = relationship(
        secondary="stream_team",
        back_populates="teams",
        lazy="selectin",
    )
