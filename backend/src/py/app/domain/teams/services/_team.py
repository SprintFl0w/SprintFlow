from __future__ import annotations

from typing import TYPE_CHECKING, Any
from uuid import UUID

from advanced_alchemy.exceptions import RepositoryError
from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import select

from app.db import models as m
from app.domain.tags.services import TagService
from app.lib import constants
from app.lib.deps import CompositeServiceMixin
from app.lib.service import AutoSlugServiceMixin

if TYPE_CHECKING:
    from advanced_alchemy.service import ModelDictT

    from app.domain.streams.services import StreamService


class TeamService(
    CompositeServiceMixin, AutoSlugServiceMixin[m.Team], service.SQLAlchemyAsyncRepositoryService[m.Team]
):
    """Handles CRUD operations on Team resources."""

    class Repo(repository.SQLAlchemyAsyncSlugRepository[m.Team]):
        """Team Repository."""

        model_type = m.Team

    repository_type = Repo
    match_fields = ["name"]

    @property
    def tags(self) -> TagService:
        """Lazy-loaded tag service sharing this session.

        Returns:
            The tag service instance.
        """
        return self._get_service(TagService)

    @property
    def streams(self) -> StreamService:
        """Lazy-loaded stream service sharing this session.

        Returns:
            The stream service instance.
        """
        from app.domain.streams.services import StreamService

        return self._get_service(StreamService)

    async def get_or_create_core_team(self, owner_id: UUID | None = None) -> m.Team:
        """Get or create the default 'Core' team.

        Args:
            owner_id: Optional owner ID. If not provided, will use the first admin user found.

        Returns:
            The 'Core' team, creating it if it doesn't exist.
        """
        core_team = await self.get_one_or_none(slug="core")
        if core_team is None:
            # If no owner_id provided, we need to find one or use a default
            # For now, we'll require owner_id to be passed
            if owner_id is None:
                # Fallback: get any active user as owner
                result = await self.repository.session.execute(select(m.User).where(m.User.is_active).limit(1))
                fallback_owner = result.scalar_one_or_none()
                if fallback_owner:
                    owner_id = fallback_owner.id
                else:
                    # Last resort: create with a placeholder (will fail validation)
                    msg = "Cannot create Core team without an owner_id"
                    raise ValueError(msg)

            core_team = await self.create(
                {
                    "name": "Core",
                    "description": "Default team for all streams",
                    "slug": "core",
                    "owner_id": owner_id,
                },
            )
        return core_team

    async def to_model_on_create(self, data: ModelDictT[m.Team]) -> ModelDictT[m.Team]:
        data = service.schema_dump(data)
        data = await self._populate_slug(data)
        return await self._populate_with_owner_and_tags(data, "create")

    async def to_model_on_update(self, data: ModelDictT[m.Team]) -> ModelDictT[m.Team]:
        data = service.schema_dump(data)
        data = await self._populate_slug(data)
        return await self._populate_with_owner_and_tags(data, "update")

    async def to_model_on_upsert(self, data: ModelDictT[m.Team]) -> ModelDictT[m.Team]:
        data = service.schema_dump(data)
        data = await self._populate_slug(data)
        return await self._populate_with_owner_and_tags(data, "upsert")

    @staticmethod
    def can_view_all(user: m.User) -> bool:
        return bool(
            user.is_superuser
            or any(
                assigned_role.role.name
                for assigned_role in user.roles
                if assigned_role.role.name == constants.SUPERUSER_ACCESS_ROLE
            ),
        )

    async def _populate_with_owner_and_tags(
        self,
        data: ModelDictT[m.Team],
        operation: str | None,
    ) -> ModelDictT[m.Team]:
        if not service.is_dict(data):
            return data

        owner_id: UUID | None = data.pop("owner_id", None)
        owner: m.User | None = data.pop("owner", None)
        input_tags: list[str] | None = data.pop("tags", None)
        if operation == "create" and owner_id is None and owner is None:
            msg = "'owner_id' is required to create a team."
            raise RepositoryError(msg)
        data = await super().to_model(data)
        if operation == "create":
            owner_data: dict[str, Any] = {"user": owner} if owner else {"user_id": owner_id}
            data.members.append(m.TeamMember(**owner_data, role=m.TeamRoles.ADMIN, is_owner=True))
        if input_tags is not None:
            data.tags = list(await self.tags.upsert_many([{"name": tag_text} for tag_text in input_tags]))
        return data

    async def update(self, data: ModelDictT[m.Team], item_id: Any | None = None, **kwargs: Any) -> m.Team:
        """Update team with owner change support.

        Handles owner changes by updating member records after the base update.

        Returns:
            The updated team object.
        """
        pending_owner_id: UUID | None = None
        if service.is_dict_with_field(data, "owner_id"):
            pending_owner_id = data.get("owner_id")
        team = await super().update(data, item_id=item_id, **kwargs)
        if pending_owner_id is not None:
            await self._transfer_ownership(team, pending_owner_id)
        return team

    async def _transfer_ownership(self, team: m.Team, new_owner_id: UUID) -> None:
        """Transfer team ownership to a new member."""
        await self.repository.session.refresh(team, ["members"])
        for member in team.members:
            if member.user_id == new_owner_id:
                member.is_owner = True
                member.role = m.TeamRoles.ADMIN
            elif member.is_owner:
                member.is_owner = False
