"""Stream subscription service — the membership layer for streams.

Terminology (matches the product spec):

- A stream may have **teams** assigned (``stream_team`` join table).
  A stream with **no** assigned teams is a **public stream**.
- **Subscribed** means having a ``stream_subscription`` row. Whoever
  joins a stream is automatically subscribed; users invited directly
  and members of assigned teams are subscribed too.
- **Participants** of a stream = direct subscribers ∪ members of the
  stream's assigned teams. This is the audience for stream-wide
  notifications (e.g. sprint started).
"""

from __future__ import annotations

import contextlib
from typing import Any
from uuid import UUID

from advanced_alchemy.extensions.litestar import repository, service
from litestar.channels import ChannelsPlugin
from sqlalchemy import select
from sqlalchemy.orm import joinedload, noload, selectinload

from app.db import models as m
from app.domain.dms.services import is_dm_host_stream

SUBSCRIBE_BATCH_LIMIT = 500


class StreamAccessError(Exception):
    """Raised when an actor may not perform a subscription action."""


class StreamSubscriptionService(
    service.SQLAlchemyAsyncRepositoryService[m.StreamSubscription],
):
    """Create/read/remove stream subscriptions and stream invitations."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.StreamSubscription]):
        """StreamSubscription SQLAlchemy Repository."""

        model_type = m.StreamSubscription

    repository_type = Repo

    # ── core queries ──────────────────────────────────────────────────

    async def get_subscription(self, stream_id: UUID, user_id: UUID) -> m.StreamSubscription | None:
        """One user's subscription row for a stream (or ``None``)."""
        # the AA repository attribute is untyped to mypy — pin the row type here
        sub: m.StreamSubscription | None = await self.repository.get_one_or_none(
            m.StreamSubscription.stream_id == stream_id,
            m.StreamSubscription.user_id == user_id,
        )
        return sub

    async def is_subscribed(self, stream_id: UUID, user_id: UUID) -> bool:
        return await self.get_subscription(stream_id, user_id) is not None

    async def list_subscribers(self, stream_id: UUID) -> list[m.StreamSubscription]:
        """All subscriptions for a stream, oldest first.

        perf(2026-10-25): pin the loader graph — the model-level
        ``lazy="selectin"`` on ``StreamSubscription.stream`` dragged the
        WHOLE stream (its 189 topics included) and each user's roles
        selectin fired per batch (67 statements for a 6-subscriber roster).
        The roster serializer reads user COLUMNS only.
        """
        stmt = (
            self.repository.statement.where(m.StreamSubscription.stream_id == stream_id)
            .options(
                noload(m.StreamSubscription.stream),
                selectinload(m.StreamSubscription.user).options(noload(m.User.roles)),
            )
            .order_by(m.StreamSubscription.created_at)
        )
        return list((await self.repository.session.execute(stmt)).scalars().all())

    async def subscriber_ids(self, stream_id: UUID) -> list[UUID]:
        rows = await self.repository.session.execute(
            select(m.StreamSubscription.user_id).where(m.StreamSubscription.stream_id == stream_id)
        )
        return list(rows.scalars().all())

    async def list_for_user(self, user_id: UUID) -> list[m.StreamSubscription]:
        """All of a user's subscriptions to **active** streams, oldest first.

        Used by clients to subscribe the omni WebSocket to every stream
        channel they care about (message sounds for subscribed streams).
        """
        stmt = (
            self.repository.statement.where(m.StreamSubscription.user_id == user_id)
            .join(m.Stream, m.Stream.id == m.StreamSubscription.stream_id)
            .where(m.Stream.is_active == True)  # noqa: E712
            .order_by(m.StreamSubscription.created_at)
        )
        return list((await self.repository.session.execute(stmt)).scalars().all())

    async def stream_team_members(self, stream_id: UUID) -> list[m.TeamMember]:
        """Team memberships of every team assigned to the stream.

        perf(2026-10-25): the user rides `lazy="joined"` (kept — the roster
        needs names); `User.roles` selectin is pinned off (columns only) and
        the `team` relationship is skipped (`member.team_id` is a column).
        """
        rows = await self.repository.session.execute(
            select(m.TeamMember)
            .join(m.stream_team, m.stream_team.c.team_id == m.TeamMember.team_id)
            .where(m.stream_team.c.stream_id == stream_id)
            .options(
                joinedload(m.TeamMember.user).options(noload(m.User.roles)),
                noload(m.TeamMember.team),
            )
        )
        return list(rows.scalars().all())

    async def participant_ids(self, stream_id: UUID) -> list[UUID]:
        """Direct subscribers ∪ members of assigned teams (deduplicated)."""
        subscribers = await self.subscriber_ids(stream_id)
        members = await self.stream_team_members(stream_id)
        seen: set[UUID] = set()
        ordered: list[UUID] = []
        for user_id in [*subscribers, *(mem.user_id for mem in members)]:
            if user_id not in seen:
                seen.add(user_id)
                ordered.append(user_id)
        return ordered

    async def participant_streams_for_user(self, user_id: UUID) -> list[dict]:
        """Every stream where the user is a notification PARTICIPANT.

        Direct subscriptions ∪ active streams whose assigned teams include
        one of the user's teams. This is the audience the omni WebSocket
        path must cover: a user who reaches a stream only through an
        assigned team (never clicked Join) has no subscription row, and
        without their `stream/{id}` channel `message.created` for that
        stream's topics would never reach them — no sounds, no badges.

        Returns rows `{stream_id, is_muted, subscription_id}` in a stable
        order (direct subs first, oldest first); subscription fields are
        ``None`` for team-reached streams (there is no subscription row).
        """
        direct = await self.list_for_user(user_id)
        rows: list[dict] = [
            {
                "stream_id": str(sub.stream_id),
                "is_muted": sub.is_muted,
                "subscription_id": str(sub.id),
            }
            for sub in direct
        ]
        seen = {r["stream_id"] for r in rows}
        from app.db.models._stream_team import stream_team

        team_stream_ids = (
            (
                await self.repository.session.execute(
                    select(m.Stream.id)
                    .join(stream_team, stream_team.c.stream_id == m.Stream.id)
                    .join(m.TeamMember, m.TeamMember.team_id == stream_team.c.team_id)
                    .where(m.TeamMember.user_id == user_id)
                    .where(m.Stream.is_active == True)  # noqa: E712
                )
            )
            .scalars()
            .all()
        )
        for sid in team_stream_ids:
            key = str(sid)
            if key not in seen:
                seen.add(key)
                rows.append({"stream_id": key, "is_muted": False, "subscription_id": None})
        return rows

    async def get_stream(self, stream_id: UUID) -> m.Stream:
        stream: m.Stream | None = await self.repository.session.get(m.Stream, stream_id)
        if stream is None:
            msg = "Stream not found"
            raise StreamAccessError(msg)
        return stream

    async def get_stream_shallow(self, stream_id: UUID) -> m.Stream:
        """Stream row WITHOUT the model-level to-many cascades.

        perf(2026-10-25): `Stream.topics` / `Stream.subscriptions` are
        model-level `lazy="selectin"` — a plain `get_stream` dragged the
        stream's WHOLE topic list plus every subscription's user graph
        (67 statements for a 6-subscriber roster payload; the roster
        endpoint alone was ~290ms on a warm dev DB and ~1s at production
        scale). Callers that only need identity / policy / team columns
        use this. Accessed-unloaded collections return `[]` (noload
        semantics), never a lazy-load error.
        """
        stmt = (
            select(m.Stream)
            .where(m.Stream.id == stream_id)
            .options(
                noload(m.Stream.topics),
                noload(m.Stream.subscriptions),
                selectinload(m.Stream.teams).options(noload(m.Team.members)),
            )
        )
        stream = (await self.repository.session.execute(stmt)).scalar_one_or_none()
        if stream is None:
            msg = "Stream not found"
            raise StreamAccessError(msg)
        return stream

    # ── visibility / access rules ─────────────────────────────────────

    async def is_public_stream(self, stream: m.Stream) -> bool:
        """No assigned teams → public stream (per spec).

        The hidden DM host container is NEVER public: it has no teams by
        design, but there "no teams" means "system container", not "open
        for anyone". Reporting it public made every DM thread advertise a
        🌐 Public badge and a Join button for the container that holds
        every private conversation.
        """
        if is_dm_host_stream(stream):
            return False
        return len(stream.teams or []) == 0

    async def user_team_ids_for_stream(self, stream: m.Stream, user_id: UUID) -> set[UUID]:
        """The user's team ids that intersect with the stream's teams."""
        if not stream.teams:
            return set()
        rows = await self.repository.session.execute(
            select(m.TeamMember.team_id).where(
                m.TeamMember.user_id == user_id,
                m.TeamMember.team_id.in_([team.id for team in stream.teams]),
            )
        )
        return set(rows.scalars().all())

    async def can_join(self, stream: m.Stream, user: m.User) -> bool:
        """Joining is open on public streams; team streams need membership.

        The DM host container is never joinable — not even for superusers.
        DM membership is decided exclusively by the threads themselves
        (reporter/assignee); a subscription row on the container grants
        nothing and only pollutes the member surfaces.
        """
        if is_dm_host_stream(stream):
            return False
        if user.is_superuser:
            return True
        if await self.is_public_stream(stream):
            return True
        return bool(await self.user_team_ids_for_stream(stream, user.id))

    async def is_participant(self, stream: m.Stream, user_id: UUID) -> bool:
        """A participant is subscribed or on an assigned team (or owner)."""
        if stream.owner_id == user_id:
            return True
        if await self.is_subscribed(stream.id, user_id):
            return True
        return bool(await self.user_team_ids_for_stream(stream, user_id))

    async def can_manage(self, stream: m.Stream, user: m.User) -> bool:
        """Invite/manage members: superuser, stream owner or participant.

        The DM host container is managed by NOBODY: its membership IS the
        set of DM participants, resolved per thread. Inviting users/teams
        into it would silently subscribe strangers to the container that
        holds every private conversation.
        """
        if is_dm_host_stream(stream):
            return False
        if user.is_superuser or stream.owner_id == user.id:
            return True
        return await self.is_participant(stream, user.id)

    # ── subscribe / unsubscribe ────────────────────────────────────────

    async def subscribe(self, stream_id: UUID, user_id: UUID) -> tuple[m.StreamSubscription, bool]:
        """Idempotently subscribe a user. Returns (row, created)."""
        existing = await self.get_subscription(stream_id, user_id)
        if existing is not None:
            return existing, False
        subscription = m.StreamSubscription(
            user_id=user_id,
            stream_id=stream_id,
            is_muted=False,
            is_topically_unsubscribed=False,
        )
        self.repository.session.add(subscription)
        await self.repository.session.commit()
        await self.repository.session.refresh(subscription)
        return subscription, True

    async def unsubscribe(self, stream_id: UUID, user_id: UUID) -> bool:
        """Remove a subscription. Returns ``True`` if a row was removed."""
        existing = await self.get_subscription(stream_id, user_id)
        if existing is None:
            return False
        await self.repository.delete(existing.id)
        return True

    # ── join / leave ───────────────────────────────────────────────────

    async def join(
        self,
        stream_id: UUID,
        user: m.User,
        *,
        channels: ChannelsPlugin | None = None,
    ) -> tuple[m.StreamSubscription, bool]:
        """Join a stream — whoever joins is automatically subscribed.

        The DM host container refuses everyone with a specific reason: the
        "Join" offer it used to show came from the generic no-teams-public
        rule, and accepting it subscribed people to the hidden container
        that holds every private conversation.
        """
        stream = await self.get_stream(stream_id)
        if is_dm_host_stream(stream):
            msg = "Direct messages are private — the DM container cannot be joined."
            raise StreamAccessError(msg)
        # Stream moderation (2026-12): a banned user cannot (re)join. The
        # join controller surfaces StreamAccessError as a 403.
        from app.domain.moderation import policy as moderation_policy

        if await moderation_policy.is_banned(self.repository.session, user.id, stream_id):
            msg = "You have been removed from this stream."
            raise StreamAccessError(msg)
        if not await self.can_join(stream, user):
            msg = "This stream is limited to its assigned teams. Ask a member to invite you."
            raise StreamAccessError(msg)
        subscription, created = await self.subscribe(stream_id, user.id)
        if created and channels is not None:
            await self._publish(
                channels,
                stream_id,
                {
                    "type": "stream.joined",
                    "stream_id": str(stream_id),
                    "user_id": str(user.id),
                    "user_name": user.name or user.email,
                },
            )
        return subscription, created

    async def leave(
        self,
        stream_id: UUID,
        user: m.User,
        *,
        channels: ChannelsPlugin | None = None,
    ) -> bool:
        """Leave a stream: drop the subscription row."""
        removed = await self.unsubscribe(stream_id, user.id)
        if removed and channels is not None:
            await self._publish(
                channels,
                stream_id,
                {
                    "type": "stream.left",
                    "stream_id": str(stream_id),
                    "user_id": str(user.id),
                },
            )
        return removed

    # ── invitations ────────────────────────────────────────────────────

    async def invite(
        self,
        stream_id: UUID,
        inviter: m.User,
        *,
        team_ids: list[UUID] | None = None,
        user_ids: list[UUID] | None = None,
        channels: ChannelsPlugin | None = None,
    ) -> dict[str, Any]:
        """Invite teams and/or users to a stream.

        - Invited **users** are subscribed immediately and notified.
        - Invited **teams** are assigned to the stream; every active team
          member is subscribed (joining via team ⇒ auto-subscribed) and
          notified.

        Permission: superuser, stream owner or any stream participant
        (admins may use the admin endpoints for direct assignment).
        """
        stream = await self.get_stream(stream_id)
        if not await self.can_manage(stream, inviter):
            msg = "You cannot invite to this stream."
            raise StreamAccessError(msg)

        invited_users: list[dict[str, Any]] = []
        invited_teams: list[dict[str, Any]] = []
        recipients: list[UUID] = []

        # ── users ─────────────────────────────────────────────────────
        for user_id in user_ids or []:
            user = await self.repository.session.get(m.User, user_id)
            if user is None or not user.is_active:
                invited_users.append({"user_id": str(user_id), "status": "not_found"})
                continue
            _, created = await self.subscribe(stream_id, user.id)
            invited_users.append(
                {
                    "user_id": str(user.id),
                    "name": user.name or user.email,
                    "status": "invited" if created else "already_member",
                }
            )
            if created:
                recipients.append(user.id)

        # ── teams ─────────────────────────────────────────────────────
        for team_id in team_ids or []:
            team = await self.repository.session.get(m.Team, team_id)
            if team is None:
                invited_teams.append({"team_id": str(team_id), "status": "not_found"})
                continue
            if team not in stream.teams:
                stream.teams.append(team)
                await self.repository.session.commit()
            member_rows = await self.repository.session.execute(
                select(m.TeamMember).where(m.TeamMember.team_id == team.id)
            )
            new_members = 0
            for member in member_rows.scalars().all():
                user = await self.repository.session.get(m.User, member.user_id)
                if user is None or not user.is_active:
                    continue
                _, created = await self.subscribe(stream_id, member.user_id)
                if created:
                    new_members += 1
                    recipients.append(member.user_id)
            invited_teams.append(
                {
                    "team_id": str(team.id),
                    "name": team.name,
                    "status": "invited",
                    "members_subscribed": new_members,
                }
            )

        # notify everyone newly added
        if recipients:
            await self._notify_added(
                stream=stream,
                inviter=inviter,
                recipient_ids=recipients,
            )

        if channels is not None and (invited_users or invited_teams):
            event = {
                "type": "stream.subscription_added",
                "stream_id": str(stream_id),
                "stream_name": stream.name,
                "invited_by": str(inviter.id),
                "users": [u["user_id"] for u in invited_users],
                "teams": [t["team_id"] for t in invited_teams],
            }
            await self._publish(channels, stream_id, event)

            # Realtime for the RECIPIENTS: a freshly-invited user is not
            # subscribed to `stream:{id}` on their omni socket yet (their
            # channel list predates this invite), so the event above never
            # reaches them. Ride each recipient's personal `user:{id}`
            # channel (always subscribed via omni-path) so their sidebar
            # refreshes the moment they are added.
            for recipient_id in recipients:
                await channels.wait_published(event, f"user:{recipient_id}")

        return {
            "stream_id": str(stream_id),
            "invited_by": str(inviter.id),
            "users": invited_users,
            "teams": invited_teams,
        }

    async def remove_subscriber(
        self,
        stream_id: UUID,
        actor: m.User,
        user_id: UUID,
        *,
        channels: ChannelsPlugin | None = None,
    ) -> bool:
        """Remove a user's subscription (owner/superuser/participant)."""
        stream = await self.get_stream(stream_id)
        if not await self.can_manage(stream, actor):
            msg = "You cannot remove members from this stream."
            raise StreamAccessError(msg)
        removed = await self.unsubscribe(stream_id, user_id)
        if removed and channels is not None:
            await self._publish(
                channels,
                stream_id,
                {
                    "type": "stream.subscription_removed",
                    "stream_id": str(stream_id),
                    "user_id": str(user_id),
                    "removed_by": str(actor.id),
                },
            )
        return removed

    # ── admin direct assignment ────────────────────────────────────────

    async def admin_assign_teams(
        self,
        stream_id: UUID,
        team_ids: list[UUID],
        *,
        subscribe_members: bool = True,
    ) -> dict[str, Any]:
        """Assign teams to a stream directly (admin action)."""
        stream = await self.get_stream(stream_id)
        assigned: list[dict[str, Any]] = []
        for team_id in team_ids:
            team = await self.repository.session.get(m.Team, team_id)
            if team is None:
                assigned.append({"team_id": str(team_id), "status": "not_found"})
                continue
            if team not in stream.teams:
                stream.teams.append(team)
                await self.repository.session.commit()
            subscribed = 0
            if subscribe_members:
                members = await self.repository.session.execute(
                    select(m.TeamMember).where(m.TeamMember.team_id == team.id)
                )
                for member in members.scalars().all():
                    user = await self.repository.session.get(m.User, member.user_id)
                    if user is None or not user.is_active:
                        continue
                    _, created = await self.subscribe(stream_id, member.user_id)
                    if created:
                        subscribed += 1
            assigned.append(
                {
                    "team_id": str(team.id),
                    "name": team.name,
                    "status": "assigned",
                    "members_subscribed": subscribed,
                }
            )
        return {"stream_id": str(stream_id), "teams": assigned}

    async def admin_remove_team(self, stream_id: UUID, team_id: UUID) -> bool:
        """Unassign a team from a stream (keeps existing subscriptions)."""
        stream = await self.get_stream(stream_id)
        team = await self.repository.session.get(m.Team, team_id)
        if team is None or team not in stream.teams:
            return False
        stream.teams.remove(team)
        await self.repository.session.commit()
        return True

    async def admin_assign_users(self, stream_id: UUID, user_ids: list[UUID]) -> dict[str, Any]:
        """Subscribe users to a stream directly (admin action)."""
        assigned: list[dict[str, Any]] = []
        for user_id in user_ids:
            user = await self.repository.session.get(m.User, user_id)
            if user is None or not user.is_active:
                assigned.append({"user_id": str(user_id), "status": "not_found"})
                continue
            _, created = await self.subscribe(stream_id, user.id)
            assigned.append(
                {
                    "user_id": str(user.id),
                    "name": user.name or user.email,
                    "status": "subscribed" if created else "already_subscribed",
                }
            )
        return {"stream_id": str(stream_id), "users": assigned}

    async def admin_remove_user(self, stream_id: UUID, user_id: UUID) -> bool:
        return await self.unsubscribe(stream_id, user_id)

    # ── helpers ────────────────────────────────────────────────────────

    async def _notify_added(
        self,
        *,
        stream: m.Stream,
        inviter: m.User,
        recipient_ids: list[UUID],
    ) -> None:
        """Notify newly-added users that they were subscribed to a stream."""
        from app.domain.notifications.services import NotificationService

        with contextlib.suppress(Exception):  # notifications must never break invites
            notification_service = NotificationService(session=self.repository.session)
            # notify declares the wider union; a copy satisfies list invariance
            recipients: list[UUID | str | None] = list(recipient_ids)
            await notification_service.notify(
                channels=None,
                recipient_ids=recipients,
                actor_id=inviter.id,
                type="stream_added",
                title=f"You were added to {stream.name}",
                body=stream.description or None,
                resource_type="stream",
                resource_id=stream.id,
                stream_id=stream.id,
            )

    async def _publish(
        self,
        channels: ChannelsPlugin,
        stream_id: UUID,
        payload: dict[str, Any],
    ) -> None:
        with contextlib.suppress(Exception):  # events must never break requests
            await channels.wait_published(payload, f"stream:{stream_id}")
