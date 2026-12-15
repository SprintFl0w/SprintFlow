"""StreamTeam join table for many-to-many relationship between streams and teams."""

from __future__ import annotations

from advanced_alchemy.base import orm_registry
from sqlalchemy import UUID, Boolean, Column, ForeignKey, Table

stream_team = Table(
    "stream_team",
    orm_registry.metadata,
    Column(
        "stream_id",
        UUID(as_uuid=True),
        ForeignKey("stream.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column(
        "team_id",
        UUID(as_uuid=True),
        ForeignKey("team.id", ondelete="CASCADE"),
        primary_key=True,
    ),
    Column("is_default", Boolean, default=False, nullable=False),
)
