"""Public user schemas for SprintFlow.

Follows the litestar-fullstack DTO convention: msgspec structs deriving
``CamelizedBaseStruct`` so responses are always camelCase (``isSuperuser``,
``isActive``) regardless of the model's snake_case attributes.
"""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from app.lib.schema import CamelizedBaseStruct


class PublicUserSummary(CamelizedBaseStruct, kw_only=True):
    """Basic user info for public (non-admin) user lists."""

    id: UUID
    email: str
    name: str | None = None
    username: str | None = None
    avatar_url: str | None = None
    is_active: bool = True
    is_superuser: bool = False
    created_at: datetime | None = None
    # Custom profile fields (2026-12 user profile cards) — camelized on
    # the wire as `profileFields`.
    profile_fields: list[dict[str, str]] | None = None
