"""Sprint surface switches (2026-11-16): stream-level disable + no auto-pin.

Covers the three behaviors shipped together:

1. `stream.sprints_disabled` — `start_sprint` / `plan_sprint` refuse on a
   disabled stream, `set_automation` round-trips the switch, and
   `auto_close` closes a running sprint WITHOUT planning/activating the
   next one (unfinished tasks ride to the backlog).
2. NO automatic pinning — starting or activating a sprint never creates a
   `StreamPin` (the stream bar is the user's to curate), and closing no
   longer unpins a manually pinned doc.
3. `auto_add_sprint_id` — the shared resolver honors the flag: ON + active
   sprint ⇒ the sprint id; flag off, sprints disabled, or no active
   sprint ⇒ None.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db import models as m
from app.domain.sprints.services import (
    SprintError,
    SprintService,
    auto_add_sprint_id,
    sprints_disabled_for_stream,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.anyio


async def _stream(session: AsyncSession, **kw) -> m.Stream:
    stream = m.Stream(
        id=str(uuid4()),
        name=f"stream-{uuid4().hex[:8]}",
        slug=f"stream-{uuid4().hex[:8]}",
        mode="project",
        **kw,
    )
    session.add(stream)
    await session.commit()
    return stream


async def _user(session: AsyncSession) -> m.User:
    now = datetime.now(UTC)
    user = m.User(
        id=str(uuid4()),
        email=f"user{uuid4().hex[:8]}@example.com",
        name="Sprint Switches Tester",
        username=f"user{uuid4().hex[:8]}",
        hashed_password="x",
        is_active=True,
        is_verified=True,
        verified_at=now.date(),
        joined_at=now.date(),
        last_seen_at=now,
    )
    session.add(user)
    await session.commit()
    return user


async def _started_sprint(session: AsyncSession, stream_id, creator_id) -> m.Sprint:
    svc = SprintService(session=session)
    return await svc.start_sprint(
        stream_id=stream_id,
        name="",
        starts_at=datetime.now(UTC) - timedelta(days=1),
        ends_at=datetime.now(UTC) + timedelta(days=13),
        creator_id=creator_id,
    )


# ── 1. the kill switch ───────────────────────────────────────────────────


async def test_stream_defaults_to_sprints_enabled(session: AsyncSession) -> None:
    stream = await _stream(session)
    assert await sprints_disabled_for_stream(session, stream.id) is False
    assert stream.sprints_disabled is False


async def test_set_automation_round_trips_disable(session: AsyncSession) -> None:
    stream = await _stream(session)
    svc = SprintService(session=session)
    result = await svc.set_automation(stream.id, sprints_disabled=True)
    assert result["sprints_disabled"] is True
    assert await sprints_disabled_for_stream(session, stream.id) is True
    # re-enable
    result = await svc.set_automation(stream.id, sprints_disabled=False)
    assert result["sprints_disabled"] is False


async def test_start_sprint_refused_when_disabled(session: AsyncSession) -> None:
    stream = await _stream(session, sprints_disabled=True)
    user = await _user(session)
    svc = SprintService(session=session)
    with pytest.raises(SprintError, match="disabled"):
        await _started_sprint(session, stream.id, user.id)
    # nothing created — not even the hub doc
    sprints = (await session.execute(select(m.Sprint).where(m.Sprint.stream_id == stream.id))).scalars().all()
    assert sprints == []


async def test_plan_sprint_refused_when_disabled(session: AsyncSession) -> None:
    stream = await _stream(session, sprints_disabled=True)
    user = await _user(session)
    svc = SprintService(session=session)
    with pytest.raises(SprintError, match="disabled"):
        await svc.plan_sprint(
            stream_id=stream.id,
            name="",
            starts_at=datetime.now(UTC),
            ends_at=datetime.now(UTC) + timedelta(days=14),
            creator_id=user.id,
        )


async def test_start_and_plan_ok_when_enabled(session: AsyncSession) -> None:
    stream = await _stream(session)
    user = await _user(session)
    sprint = await _started_sprint(session, stream.id, user.id)
    assert sprint.status == "active"
    planned = await SprintService(session=session).plan_sprint(
        stream_id=stream.id,
        name="",
        starts_at=datetime.now(UTC) + timedelta(days=14),
        ends_at=datetime.now(UTC) + timedelta(days=28),
        creator_id=user.id,
    )
    assert planned.status == "planned"


# ── 2. no automatic pinning ──────────────────────────────────────────────


async def _pins(session: AsyncSession, stream_id) -> list[m.StreamPin]:
    return list(
        (await session.execute(select(m.StreamPin).where(m.StreamPin.stream_id == str(stream_id)))).scalars().all()
    )


async def test_start_sprint_never_pins(session: AsyncSession) -> None:
    stream = await _stream(session)
    user = await _user(session)
    await _started_sprint(session, stream.id, user.id)
    assert await _pins(session, stream.id) == []


async def test_activate_sprint_never_pins(session: AsyncSession) -> None:
    stream = await _stream(session)
    user = await _user(session)
    svc = SprintService(session=session)
    planned = await svc.plan_sprint(
        stream_id=stream.id,
        name="",
        starts_at=datetime.now(UTC),
        ends_at=datetime.now(UTC) + timedelta(days=14),
        creator_id=user.id,
    )
    await svc.activate_sprint(planned.id, actor_id=user.id)
    assert await _pins(session, stream.id) == []


# ── 3. shared auto-add resolver ──────────────────────────────────────────


async def test_auto_add_resolver_honors_switch(session: AsyncSession) -> None:
    stream = await _stream(session, sprint_auto_add_tasks=True)
    user = await _user(session)

    # flag ON but no active sprint ⇒ None
    assert await auto_add_sprint_id(session, stream.id) is None

    sprint = await _started_sprint(session, stream.id, user.id)
    assert await auto_add_sprint_id(session, stream.id) == sprint.id

    # flag OFF ⇒ None (even with an active sprint)
    stream.sprint_auto_add_tasks = False
    await session.commit()
    assert await auto_add_sprint_id(session, stream.id) is None
    stream.sprint_auto_add_tasks = True
    await session.commit()

    # sprints DISABLED ⇒ None, even with an active sprint running
    stream.sprints_disabled = True
    await session.commit()
    assert await auto_add_sprint_id(session, stream.id) is None


# ── 4. auto-close on a disabled stream: close WITHOUT rollover ───────────


async def test_auto_close_disabled_plans_nothing(session: AsyncSession) -> None:
    stream = await _stream(session)
    user = await _user(session)
    svc = SprintService(session=session)
    sprint = await _started_sprint(session, stream.id, user.id)

    # the kill switch flips AFTER the sprint started (the real sequence:
    # a team opts out while a sprint is running)
    stream.sprints_disabled = True
    await session.commit()

    # one incomplete task in the sprint — it must ride to the BACKLOG
    topic = m.Topic(
        id=str(uuid4()),
        stream_id=str(stream.id),
        subject="carried task",
        topic_type="task",
        status="not_started",
        priority="normal",
        progress="empty",
        reporter_id=str(user.id),
        sprint_id=str(sprint.id),
        last_activity_at=datetime.now(UTC),
    )
    session.add(topic)
    await session.commit()

    await svc.auto_close(sprint, actor_id=user.id, channels=None)

    refreshed = await session.get(m.Sprint, sprint.id)
    assert refreshed.status == "closed"
    # NO next sprint was planned or activated
    remaining = (
        (await session.execute(select(m.Sprint).where(m.Sprint.stream_id == stream.id))).scalars().all()
    )
    assert len(remaining) == 1
    await session.refresh(topic)
    assert topic.sprint_id is None  # backlog, not a next sprint


async def test_auto_close_disabled_leaves_planned_sprints_frozen(session: AsyncSession) -> None:
    """A queued PLANNED sprint never receives the carried tasks when the
    stream disabled sprints — the switch means "no more sprints", so
    unfinished work goes to the backlog and the queue stays frozen."""
    stream = await _stream(session)
    user = await _user(session)
    svc = SprintService(session=session)
    sprint = await _started_sprint(session, stream.id, user.id)
    # planned sprint QUEUED before the stream disabled sprints
    queued = await svc.plan_sprint(
        stream_id=stream.id,
        name="",
        starts_at=datetime.now(UTC) + timedelta(days=14),
        ends_at=datetime.now(UTC) + timedelta(days=28),
        creator_id=user.id,
    )
    topic = m.Topic(
        id=str(uuid4()),
        stream_id=str(stream.id),
        subject="carried task",
        topic_type="task",
        status="not_started",
        priority="normal",
        progress="empty",
        reporter_id=str(user.id),
        sprint_id=str(sprint.id),
        last_activity_at=datetime.now(UTC),
    )
    session.add(topic)
    await session.commit()

    stream.sprints_disabled = True
    await session.commit()

    await svc.auto_close(sprint, actor_id=user.id, channels=None)

    await session.refresh(topic)
    assert topic.sprint_id is None  # backlog — NOT the frozen queued sprint
    await session.refresh(queued)
    assert queued.status == "planned"  # untouched, still frozen


async def test_auto_close_enabled_rolls_over(session: AsyncSession) -> None:
    stream = await _stream(session, sprint_auto_add_tasks=False)
    user = await _user(session)
    svc = SprintService(session=session)
    sprint = await _started_sprint(session, stream.id, user.id)

    await svc.auto_close(sprint, actor_id=user.id, channels=None)

    remaining = (
        (await session.execute(select(m.Sprint).where(m.Sprint.stream_id == stream.id)))
        .scalars()
        .all()
    )
    assert len(remaining) == 2
    statuses = {s.status for s in remaining}
    assert statuses == {"closed", "active"}  # the rollover happened
