from __future__ import annotations

from typing import TYPE_CHECKING, Any

from advanced_alchemy import repository, service

from app.db import models as m
from app.lib.service import AutoSlugServiceMixin

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


class TagService(AutoSlugServiceMixin[m.Tag], service.SQLAlchemyAsyncRepositoryService[m.Tag]):
    """Handles basic lookup operations for an Tag."""

    class Repo(repository.SQLAlchemyAsyncSlugRepository[m.Tag]):
        """Tag Repository."""

        model_type = m.Tag

    repository_type = Repo
    match_fields = ["name"]


async def resolve_tag_rows(session: "AsyncSession", names: list[str]) -> "list[m.Tag]":
    """Get-or-create Tag rows by slug (≤10 names, deduped).

    The ONE tag-name→row resolver (topic create/update, quick capture,
    the /tags command, the agent's task tools all ride this) so tag
    identity stays slug-canonical across every writer.
    """
    from advanced_alchemy.utils.text import slugify

    from sqlalchemy import select as _select

    resolved: list[m.Tag] = []
    seen: set[str] = set()
    for name in names[:10]:
        clean = (name or "").strip().lstrip("#")
        slug = slugify(clean)
        if not slug or slug in seen:
            continue
        seen.add(slug)
        existing = (
            await session.execute(_select(m.Tag).where(m.Tag.slug == slug))
        ).scalar_one_or_none()
        if existing is None:
            existing = m.Tag(name=clean[:60], slug=slug)
            session.add(existing)
        resolved.append(existing)
    return resolved
