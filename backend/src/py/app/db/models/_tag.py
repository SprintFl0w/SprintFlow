from __future__ import annotations

from typing import TYPE_CHECKING

from advanced_alchemy.base import UUIDv7AuditBase
from advanced_alchemy.mixins import SlugKey, UniqueMixin
from advanced_alchemy.utils.text import slugify
from sqlalchemy import (
    ColumnElement,
    String,
    Table,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from collections.abc import Hashable

    from app.db.models._team import Team
    from app.db.models._topic import Topic


class Tag(UUIDv7AuditBase, SlugKey, UniqueMixin):
    """Tag."""

    __tablename__ = "tag"
    name: Mapped[str] = mapped_column(index=False)
    description: Mapped[str | None] = mapped_column(String(length=255), index=False, nullable=True)

    teams: Mapped[list[Team]] = relationship(secondary=lambda: _team_tag(), back_populates="tags", viewonly=True)
    topics: Mapped[list[Topic]] = relationship(secondary=lambda: _topic_tag(), back_populates="tag_objs", viewonly=True)

    @classmethod
    def unique_hash(cls, name: str, slug: str | None = None) -> Hashable:
        return slugify(name)

    @classmethod
    def unique_filter(
        cls,
        name: str,
        slug: str | None = None,
    ) -> ColumnElement[bool]:
        return cls.slug == slugify(name)


def _team_tag() -> Table:
    from app.db.models._team_tag import team_tag

    return team_tag


def _topic_tag() -> Table:
    from app.db.models._topic import topic_tags

    return topic_tags
