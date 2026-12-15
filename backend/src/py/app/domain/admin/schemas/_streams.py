"""Admin stream schemas."""

from datetime import datetime
from uuid import UUID

from app.lib.schema import CamelizedBaseStruct


class AdminStreamTeam(CamelizedBaseStruct, kw_only=True):
    """A team assigned to a stream (admin list)."""

    id: UUID
    name: str
    slug: str


class AdminStreamSummary(CamelizedBaseStruct, kw_only=True):
    """One stream row for the admin streams management table.

    Aggregates the management-relevant numbers (teams, direct subscribers,
    non-DM topics) so the table renders without per-row follow-up calls.
    The DM host container is NEVER listed — it is a system container, not
    a manageable stream (matching ``filter_visible_streams``).
    """

    id: UUID
    name: str
    slug: str
    description: str | None = None
    icon: str | None = None
    is_private: bool = False
    is_active: bool = True
    has_custom_workflow: bool = False
    logo_url: str | None = None
    owner_id: UUID | None = None
    owner_name: str | None = None
    teams: list[AdminStreamTeam] = []
    subscriber_count: int = 0
    topic_count: int = 0
    created_at: datetime | None = None
    updated_at: datetime | None = None


class AdminStreamUpdate(CamelizedBaseStruct, gc=False, omit_defaults=True):
    """Admin partial stream update (name/description/identity/access)."""

    name: str | None = None
    description: str | None = None
    icon: str | None = None
    is_private: bool | None = None
    is_active: bool | None = None
    statuses: list[dict] | None = None
