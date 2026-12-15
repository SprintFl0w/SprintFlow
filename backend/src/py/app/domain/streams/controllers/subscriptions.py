"""Stream subscription controllers — join/leave/invite/participants.

Routes (all under ``/api/streams/{stream_id}``):

- ``POST   /join``            current user joins (auto-subscribed)
- ``POST   /leave``           current user leaves (subscription removed)
- ``GET    /subscription``    the current user's subscription state
- ``GET    /subscribers``     all subscribers + assigned teams
- ``POST   /subscriptions``   invite teams and/or users (body: team_ids, user_ids)
- ``DELETE /subscriptions/{user_id}``  remove a subscriber
"""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

import msgspec
from litestar import Controller, Response, delete, get, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException
from litestar.params import Parameter

from app.db import models as m
from app.domain.streams.deps import provide_stream_subscription_service
from app.domain.streams.guards import requires_stream_team_membership
from app.domain.streams.services.subscriptions import (
    StreamAccessError,
    StreamSubscriptionService,
)


class StreamInvitePayload(msgspec.Struct):
    """Invite teams and/or users to a stream."""

    team_ids: list[UUID] | None = None
    user_ids: list[UUID] | None = None


def _subscriber_dict(sub: m.StreamSubscription) -> dict:
    user = sub.user
    return {
        "subscription_id": str(sub.id),
        "user_id": str(sub.user_id),
        "name": user.name or user.email if user is not None else None,
        "email": user.email if user is not None else None,
        "avatar_url": user.avatar_url if user is not None else None,
        # Powers the SUPERUSER role badge in the subscriber list.
        "is_superuser": bool(getattr(user, "is_superuser", False)) if user is not None else False,
        "is_muted": sub.is_muted,
        "created_at": sub.created_at.isoformat() if sub.created_at else None,
    }


def _team_member_dict(member: m.TeamMember) -> dict:
    """One assigned-team member for the sidebar's grouped user list.

    Team members ARE stream participants (subscribers ∪ team members is
    the participant set), so their identity is already visible to anyone
    who can open this stream — no new exposure. Inactive accounts are
    skipped (the invite flow skips them too).
    """
    user = member.user
    if user is None or not user.is_active:
        return {}
    return {
        "user_id": str(member.user_id),
        "name": user.name or user.email,
        "email": user.email,
        "avatar_url": user.avatar_url,
        "is_superuser": bool(getattr(user, "is_superuser", False)),
        "is_bot": bool(getattr(user, "is_bot", False)),
        "role": getattr(member.role, "value", str(member.role)) if member.role else None,
    }


async def _team_admin_ids(subscription_service: StreamSubscriptionService, stream: m.Stream) -> list[str]:
    """User ids holding the ADMIN role on any team assigned to the stream.

    ONE query powers the admin role badges in the roster.
    """
    if not stream.teams:
        return []
    from sqlalchemy import select

    from app.db.models import TeamRoles

    session = subscription_service.repository.session
    rows = await session.execute(
        select(m.TeamMember.user_id).where(
            m.TeamMember.team_id.in_([team.id for team in stream.teams]),
            m.TeamMember.role == TeamRoles.ADMIN,
        )
    )
    return sorted({str(row) for row in rows.scalars()})


async def build_subscribers_payload(subscription_service: StreamSubscriptionService, stream_id: UUID) -> dict:
    """The full subscribers response: direct subscribers + assigned teams.

    Every team carries its ACTIVE ``members`` (names/emails/avatars) so
    the sidebar can group the roster by team name with live presence.
    Members come from the service's explicit ``stream_team_members``
    query (never the ``Team.members`` relationship — it reads stale-empty
    when rows were written earlier in the same session). Gated upstream
    by stream access — the rows carry names/emails, so a caller who
    cannot open the stream must not enumerate its members.
    """
    stream = await subscription_service.get_stream_shallow(stream_id)
    subscribers = await subscription_service.list_subscribers(stream_id)

    # Grouped roster: active members per assigned team (TeamMember.user is
    # joined-loaded by the query, so this is one extra SELECT total).
    members_by_team: dict[str, list[dict]] = {}
    member_user_ids: list[UUID] = []
    for mem in await subscription_service.stream_team_members(stream_id):
        row = _team_member_dict(mem)
        member_user_ids.append(mem.user_id)
        if row:
            members_by_team.setdefault(str(mem.team_id), []).append(row)

    # participants = subscribers ∪ team members — computed from the rows
    # already in hand (perf 2026-10-25: the old participant_ids() call
    # re-queried subscriber_ids + stream_team_members just for a count).
    _seen: set[UUID] = set()
    _participant_count = 0
    for uid in [*(sub.user_id for sub in subscribers), *member_user_ids]:
        if uid not in _seen:
            _seen.add(uid)
            _participant_count += 1

    return {
        "stream_id": str(stream_id),
        "is_public": await subscription_service.is_public_stream(stream),
        # Powers the OWNER role badge in the subscriber list.
        "owner_id": str(stream.owner_id) if stream.owner_id else None,
        "team_admin_ids": await _team_admin_ids(subscription_service, stream),
        "subscribers": [_subscriber_dict(sub) for sub in subscribers],
        "subscriber_count": len(subscribers),
        "participant_count": _participant_count,
        "teams": [
            {
                "id": str(team.id),
                "name": team.name,
                "slug": team.slug,
                "members": members_by_team.get(str(team.id), []),
            }
            for team in (stream.teams or [])
        ],
    }


class StreamSubscriptionController(Controller):
    """Join/leave/invite endpoints for stream membership."""

    tags = ["Streams"]
    dependencies = {
        "subscription_service": provide_stream_subscription_service,
    }

    @post(
        operation_id="JoinStream",
        path="/api/streams/{stream_id:uuid}/join",
    )
    async def join_stream(
        self,
        subscription_service: StreamSubscriptionService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """Join a stream — membership is created automatically (subscribe)."""
        try:
            _subscription, created = await subscription_service.join(stream_id, current_user, channels=channels)
        except StreamAccessError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e
        return {
            "success": True,
            "created": created,
            "already_subscribed": not created,
            "stream_id": str(stream_id),
            "user_id": str(current_user.id),
        }

    @post(
        operation_id="LeaveStream",
        path="/api/streams/{stream_id:uuid}/leave",
    )
    async def leave_stream(
        self,
        subscription_service: StreamSubscriptionService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """Leave a stream — removes the current user's subscription."""
        try:
            removed = await subscription_service.leave(stream_id, current_user, channels=channels)
        except StreamAccessError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        return {
            "success": True,
            "removed": removed,
            "stream_id": str(stream_id),
        }

    @get(
        operation_id="GetMyStreamSubscription",
        path="/api/streams/{stream_id:uuid}/subscription",
        guards=[requires_stream_team_membership],
    )
    async def my_subscription(
        self,
        subscription_service: StreamSubscriptionService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """The current user's state on a stream (joined/subscribed/teams)."""
        try:
            stream = await subscription_service.get_stream(stream_id)
        except StreamAccessError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

        subscription = await subscription_service.get_subscription(stream_id, current_user.id)
        user_team_ids = await subscription_service.user_team_ids_for_stream(stream, current_user.id)
        is_public = await subscription_service.is_public_stream(stream)
        return {
            "stream_id": str(stream_id),
            "is_public": is_public,
            "is_subscribed": subscription is not None,
            "is_participant": await subscription_service.is_participant(stream, current_user.id),
            "can_join": await subscription_service.can_join(stream, current_user),
            "can_manage": await subscription_service.can_manage(stream, current_user),
            "team_ids": [str(tid) for tid in user_team_ids],
            "is_muted": subscription.is_muted if subscription else False,
            "subscription_id": str(subscription.id) if subscription else None,
        }

    @get(
        operation_id="ListMyStreamSubscriptions",
        path="/api/streams/subscriptions/mine",
    )
    async def my_subscriptions(
        self,
        subscription_service: StreamSubscriptionService,
        current_user: m.User,
    ) -> dict:
        """Every stream where the current user is a notification participant.

        Direct subscriptions plus team-reached streams (streams whose
        assigned teams include one of the user's teams — no subscription
        row, so ``subscription_id`` is null there). Clients extend the
        omni WebSocket path with a ``stream/{id}`` segment per row so
        realtime message events (and their notification sounds) arrive
        for every stream the user can hear, not just the ones they
        explicitly joined.
        """
        rows = await subscription_service.participant_streams_for_user(current_user.id)
        return {
            "streams": rows,
            "count": len(rows),
        }

    @get(
        operation_id="ListStreamSubscribers",
        path="/api/streams/{stream_id:uuid}/subscribers",
        guards=[requires_stream_team_membership],
    )
    async def list_subscribers(
        self,
        subscription_service: StreamSubscriptionService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """All subscribers plus the stream's assigned teams.

        Gated by stream access — the rows carry names/emails, so a caller
        who cannot open the stream must not be able to enumerate its
        members (and for the DM host container only its participants,
        owner or a superuser pass at all). Join/leave stay unguarded by
        route on purpose: join is the open-join entry point and enforces
        ``can_join`` itself, and leave is self-service so a user dropped
        from a team can still remove a stale subscription.
        """
        try:
            return await build_subscribers_payload(subscription_service, stream_id)
        except StreamAccessError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    @post(
        operation_id="InviteToStream",
        path="/api/streams/{stream_id:uuid}/subscriptions",
    )
    async def invite(
        self,
        subscription_service: StreamSubscriptionService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: StreamInvitePayload,
    ) -> dict:
        """Invite teams and/or users to the stream (auto-subscribes them)."""
        if not (data.team_ids or data.user_ids):
            raise HTTPException(status_code=400, detail="Provide team_ids and/or user_ids to invite.")
        try:
            return await subscription_service.invite(
                stream_id,
                current_user,
                team_ids=data.team_ids,
                user_ids=data.user_ids,
                channels=channels,
            )
        except StreamAccessError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e

    @delete(
        operation_id="RemoveStreamSubscriber",
        path="/api/streams/{stream_id:uuid}/subscriptions/{user_id:uuid}",
        status_code=200,
    )
    async def remove_subscriber(
        self,
        subscription_service: StreamSubscriptionService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        user_id: Annotated[UUID, Parameter(title="User ID")],
    ) -> dict | Response[dict[str, object]]:
        """Remove a user's subscription from the stream."""
        try:
            removed = await subscription_service.remove_subscriber(stream_id, current_user, user_id, channels=channels)
        except StreamAccessError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e
        if not removed:
            return Response(
                {"success": False, "detail": "User was not subscribed"},
                status_code=404,
            )
        return {"success": True, "removed_user_id": str(user_id)}
