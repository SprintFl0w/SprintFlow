"""Team schemas."""

from uuid import UUID

import msgspec

from app.domain.teams.schemas._member import TeamMember
from app.lib.schema import CamelizedBaseStruct


class TeamTag(CamelizedBaseStruct):
    id: UUID
    slug: str
    name: str


class Team(CamelizedBaseStruct):
    id: UUID
    name: str
    slug: str
    description: str | None = None
    is_active: bool = True
    # uploaded team logo (admin-managed, /api/media/{key})
    logo_url: str | None = None
    allow_dms: bool = True
    """Team-admin switch — False turns direct messaging off for this team."""
    members: list[TeamMember] = []
    tags: list[TeamTag] = []


class TeamCreate(CamelizedBaseStruct):
    name: str
    description: str | None = None
    tags: list[str] = []
    # Detached uploads claimed onto the team — the description composer
    # uploads images/files before the team exists and the description
    # markdown references their raw URLs. (camelCase on the wire:
    # ``attachmentIds`` — CamelizedBaseStruct.)
    attachment_ids: list[str] = []


class TeamUpdate(CamelizedBaseStruct, omit_defaults=True):
    name: str | msgspec.UnsetType | None = msgspec.UNSET
    description: str | msgspec.UnsetType | None = msgspec.UNSET
    tags: list[str] | msgspec.UnsetType | None = msgspec.UNSET
    allow_dms: bool | msgspec.UnsetType = msgspec.UNSET
