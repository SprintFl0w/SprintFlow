"""Moderation schemas — camelCase request bodies (admin house style)."""

from __future__ import annotations

from app.lib.schema import CamelizedBaseStruct


class WarnRequest(CamelizedBaseStruct, kw_only=True):
    """Issue a moderation warning (L0)."""

    user_id: str
    # "org" | "stream" | "team"
    scope_type: str = "org"
    scope_id: str | None = None
    reason: str | None = None


class RestrictRequest(CamelizedBaseStruct, kw_only=True):
    """Mute/timeout and/or DM-block a user in a stream."""

    user_id: str
    # Mute duration in minutes; None = no post-block (DM-block only).
    mute_minutes: int | None = None
    block_dm: bool = False
    reason: str | None = None


class BanRequest(CamelizedBaseStruct, kw_only=True):
    """Ban a user from a stream (owner/SU)."""

    user_id: str
    reason: str | None = None


class RemoveSubscriberRequest(CamelizedBaseStruct, kw_only=True):
    """Remove a user's direct subscription from a stream."""

    user_id: str


class KickRequest(CamelizedBaseStruct, kw_only=True):
    """Kick a member from a team (D3 rejoin-approval flow)."""

    user_id: str
    reason: str | None = None


class RoleRequest(CamelizedBaseStruct, kw_only=True):
    """Change a team member's role (D2 rules enforced in the service)."""

    role: str  # "ADMIN" | "MEMBER"


class RejoinRequestRequest(CamelizedBaseStruct, kw_only=True):
    """A kicked user's request to rejoin a team."""

    message: str | None = None


class RejoinDecision(CamelizedBaseStruct, kw_only=True):
    """Admin decision on a rejoin request."""

    approve: bool
    note: str | None = None


class SuspendRequest(CamelizedBaseStruct, kw_only=True):
    """Superuser suspend (reason recorded + audited)."""

    reason: str | None = None


__all__ = (
    "BanRequest",
    "KickRequest",
    "RemoveSubscriberRequest",
    "RestrictRequest",
    "RejoinDecision",
    "RejoinRequestRequest",
    "RoleRequest",
    "SuspendRequest",
    "WarnRequest",
)