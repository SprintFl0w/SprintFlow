"""The DM host container must never be subscribable or look public.

Regression tests for the "DM session can be subscribed / shows as public"
bug: every DM lives in ONE hidden host stream (``slug="direct-messages"``,
private, no assigned teams). The subscription service's generic "no teams
→ public" rule used to classify that container as a public stream, so

- ``GET /api/streams/{host}/subscription`` reported ``is_public: true`` and
  ``can_join: true`` (the right panel showed 🌐 Public + a Join button on
  every DM thread), and
- ``POST /api/streams/{host}/join`` actually SUCCEEDED, subscribing people
  to the container that holds every private conversation.

The container's membership is decided exclusively by its DM threads
(reporter/assignee); nobody joins, nobody invites.
"""

from __future__ import annotations

from uuid import uuid4

import pytest

from app.db import models as m
from app.domain.dms.services import DM_STREAM_SLUG, DirectMessageService
from app.domain.streams.services.subscriptions import (
    StreamAccessError,
    StreamSubscriptionService,
)

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.integration,
    pytest.mark.streams,
]


async def _make_user(session, *, superuser: bool = False) -> m.User:
    user = m.User(
        email=f"dm-sub-{uuid4().hex[:8]}@example.com",
        name=f"DM Sub User {uuid4().hex[:8]}",
        hashed_password="hashed_password",
        is_active=True,
        is_verified=True,
        is_superuser=superuser,
    )
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user


async def _host(session) -> m.Stream:
    """The DM host stream, created through a real DM thread."""
    alice = await _make_user(session)
    bob = await _make_user(session)
    topic, _created = await DirectMessageService(session).find_or_create(alice.id, bob.id)
    stream = await session.get(m.Stream, topic.stream_id)
    assert stream is not None
    assert stream.slug == DM_STREAM_SLUG
    return stream


async def _public_stream(session, owner: m.User) -> m.Stream:
    stream = m.Stream(
        name=f"Public {uuid4().hex[:8]}",
        slug=f"public-{uuid4().hex[:8]}",
        description="control stream",
        is_private=False,
        owner_id=str(owner.id),
    )
    session.add(stream)
    await session.commit()
    await session.refresh(stream)
    return stream


# ── visibility ───────────────────────────────────────────────────────────


async def test_dm_host_stream_is_not_public(session):
    """No teams ≠ public for the DM container — it must never advertise 🌐."""
    service = StreamSubscriptionService(session=session)
    host = await _host(session)
    owner = await session.get(m.User, host.owner_id)

    assert await service.is_public_stream(host) is False

    # Control: an ordinary team-less stream IS public.
    control = await _public_stream(session, owner)
    assert await service.is_public_stream(control) is True


async def test_dm_host_stream_state_is_private_and_unjoinable(session):
    """The subscription-state verdict for the container: private, closed."""
    service = StreamSubscriptionService(session=session)
    host = await _host(session)
    alice = await _make_user(session)

    assert await service.is_public_stream(host) is False
    assert await service.can_join(host, alice) is False
    assert await service.can_manage(host, alice) is False


# ── join / invite refusals ───────────────────────────────────────────────


async def test_dm_host_stream_join_refused(session):
    """POST /join on the DM container must fail for everyone."""
    service = StreamSubscriptionService(session=session)
    host = await _host(session)
    outsider = await _make_user(session)
    superuser = await _make_user(session, superuser=True)
    host_owner = await session.get(m.User, host.owner_id)

    for user in (outsider, superuser, host_owner):
        with pytest.raises(StreamAccessError):
            await service.join(host.id, user)

    # No subscription row was left behind.
    assert await service.get_subscription(host.id, outsider.id) is None
    assert await service.get_subscription(host.id, superuser.id) is None
    assert await service.get_subscription(host.id, host_owner.id) is None


async def test_dm_host_stream_invite_refused(session):
    """Nobody invites users/teams into the DM container."""
    service = StreamSubscriptionService(session=session)
    host = await _host(session)
    host_owner = await session.get(m.User, host.owner_id)
    outsider = await _make_user(session)

    with pytest.raises(StreamAccessError):
        await service.invite(host.id, host_owner, user_ids=[outsider.id])
    # The invitee was NOT subscribed.
    assert await service.get_subscription(host.id, outsider.id) is None


# ── normal streams keep working (regression control) ─────────────────────


async def test_public_stream_join_still_works(session):
    """The DM-container refusal must not touch ordinary streams."""
    service = StreamSubscriptionService(session=session)
    owner = await _make_user(session)
    joiner = await _make_user(session)
    stream = await _public_stream(session, owner)

    subscription, created = await service.join(stream.id, joiner)
    assert created is True
    assert subscription.user_id == joiner.id


# ── stray subscriptions are still removable ──────────────────────────────


async def test_stray_dm_host_subscription_can_be_left(session):
    """A subscription created before the fix can still be dropped.

    ``leave`` only ever REDUCES access, so it stays open — this is the
    cleanup path for anyone who clicked the (now removed) Join button.
    """
    service = StreamSubscriptionService(session=session)
    host = await _host(session)
    stray = await _make_user(session)

    await service.subscribe(host.id, stray.id)
    assert await service.get_subscription(host.id, stray.id) is not None

    removed = await service.leave(host.id, stray)
    assert removed is True
    assert await service.get_subscription(host.id, stray.id) is None
