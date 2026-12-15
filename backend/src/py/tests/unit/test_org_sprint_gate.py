"""Org sprint gate + edition templates (2026-12).

Covers the four behaviors shipped together:

1. **Org gate** — ``system_setting['sprints']['disabled']`` dominates every
   stream: ``sprints_disabled_for_stream`` returns True when the gate is ON
   even if the stream row says enabled, and False again after the gate is
   flipped OFF (the bulk mirror resets the rows).
2. **Bulk mirror** — toggling the gate flips ``stream.sprints_disabled`` on
   EVERY stream row in BOTH directions.
3. **Templates** — applying a preset writes the template record, the
   feature flags AND the sprints gate; the Vanilla edition refuses project
   streams at create/update and non-simple topics at create.
4. **close_all_sprints** — every ACTIVE sprint closes (one commit each),
   planned sprints stay frozen, already-closed sprints are skipped, and
   unfinished tasks ride to the backlog while the gate keeps streams
   disabled.

The template row / system_setting table is shared — every test writes its
own keys, and the session fixture truncates between tests.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.db import models as m
from app.domain.sprints.policy import (
    get_org_sprints_disabled,
    set_org_sprints_disabled,
    sprints_disabled_effective,
)
from app.domain.sprints.services import SprintService, sprints_disabled_for_stream
from app.lib.templates import apply_template, get_template, template_is_vanilla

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
        name="Org Gate Tester",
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


# ── 1. the org gate dominates ────────────────────────────────────────────


async def test_org_gate_defaults_off(session: AsyncSession) -> None:
    assert await get_org_sprints_disabled(session) is False
    stream = await _stream(session)
    assert await sprints_disabled_for_stream(session, stream.id) is False


async def test_org_gate_dominates_stream_switch(session: AsyncSession) -> None:
    stream = await _stream(session)  # row says enabled
    await set_org_sprints_disabled(session, True)
    assert await get_org_sprints_disabled(session) is True
    # the ROW is untouched by the read — the gate wins at evaluation time
    assert await sprints_disabled_for_stream(session, stream.id) is True
    assert await sprints_disabled_effective(session, stream.id) is True


async def test_org_gate_off_resets_stream_rows(session: AsyncSession) -> None:
    disabled = await _stream(session, sprints_disabled=True)
    enabled = await _stream(session)
    await set_org_sprints_disabled(session, True)
    await set_org_sprints_disabled(session, False)
    # symmetric mirror: flipping OFF resets every row to a clean slate
    await session.refresh(disabled)
    await session.refresh(enabled)
    assert disabled.sprints_disabled is False
    assert enabled.sprints_disabled is False
    assert await get_org_sprints_disabled(session) is False


# ── 2. the bulk mirror ───────────────────────────────────────────────────


async def test_bulk_mirror_flips_every_row(session: AsyncSession) -> None:
    rows = [await _stream(session) for _ in range(3)]
    await set_org_sprints_disabled(session, True)
    for row in rows:
        await session.refresh(row)
        assert row.sprints_disabled is True
    await set_org_sprints_disabled(session, False)
    for row in rows:
        await session.refresh(row)
        assert row.sprints_disabled is False


# ── 3. templates ─────────────────────────────────────────────────────────


async def test_default_template_when_unset(session: AsyncSession) -> None:
    assert await get_template(session) == "default"
    assert await template_is_vanilla(session) is False


async def test_apply_vanilla_preset(session: AsyncSession) -> None:
    result = await apply_template(session, "vanilla")
    assert result["template"] == "vanilla"
    assert result["sprints_disabled"] is True
    assert await get_template(session) == "vanilla"
    assert await template_is_vanilla(session) is True
    # the sprints gate is ON — the sprint surface is closed org-wide
    stream = await _stream(session)
    assert await sprints_disabled_for_stream(session, stream.id) is True


async def test_apply_enterprise_preset(session: AsyncSession) -> None:
    # start from vanilla so the flip is observable
    await apply_template(session, "vanilla")
    result = await apply_template(session, "enterprise")
    assert result["sprints_disabled"] is False
    assert result["features"] == {"timesheet": False, "points": False, "payroll": False}
    assert await get_template(session) == "enterprise"
    assert await template_is_vanilla(session) is False


async def test_apply_unknown_template_raises(session: AsyncSession) -> None:
    with pytest.raises(ValueError, match="Unknown template"):
        await apply_template(session, "turbocollab")


# ── 4. close-all ─────────────────────────────────────────────────────────


async def test_close_all_closes_active_keeps_planned(session: AsyncSession) -> None:
    user = await _user(session)
    svc = SprintService(session=session)
    active_a = await _started_sprint(session, (await _stream(session)).id, user.id)
    active_b = await _started_sprint(session, (await _stream(session)).id, user.id)
    # a planned sprint on stream A must stay FROZEN
    planned = await svc.plan_sprint(
        stream_id=active_a.stream_id,
        name="",
        starts_at=datetime.now(UTC) + timedelta(days=14),
        ends_at=datetime.now(UTC) + timedelta(days=28),
        creator_id=user.id,
    )

    result = await svc.close_all_sprints(actor_id=user.id)

    assert result["closed"] == 2
    assert result["skipped"] == 0
    assert result["planned_remaining"] >= 1
    closed_ids = {row["sprint_id"] for row in result["sprints"]}
    assert str(active_a.id) in closed_ids
    assert str(active_b.id) in closed_ids
    await session.refresh(active_a)
    await session.refresh(active_b)
    await session.refresh(planned)
    assert active_a.status == "closed"
    assert active_b.status == "closed"
    assert planned.status == "planned"


async def test_close_all_is_idempotent(session: AsyncSession) -> None:
    user = await _user(session)
    svc = SprintService(session=session)
    await _started_sprint(session, (await _stream(session)).id, user.id)

    first = await svc.close_all_sprints(actor_id=user.id)
    assert first["closed"] == 1
    # a second sweep has nothing active left to close
    second = await svc.close_all_sprints(actor_id=user.id)
    assert second["closed"] == 0


async def test_close_all_carries_to_backlog_when_gate_on(session: AsyncSession) -> None:
    user = await _user(session)
    svc = SprintService(session=session)
    stream = await _stream(session)
    sprint = await _started_sprint(session, stream.id, user.id)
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

    # the gate ON ⇒ every stream disabled ⇒ unfinished work CANNOT ride a
    # planned sprint — close-all parks it in the backlog
    await set_org_sprints_disabled(session, True)
    result = await svc.close_all_sprints(actor_id=user.id)
    assert result["closed"] == 1
    assert result["carried"] == 1

    await session.refresh(topic)
    assert topic.sprint_id is None
    # and nothing was planned or activated anywhere
    remaining = (
        (await session.execute(select(m.Sprint).where(m.Sprint.stream_id == stream.id))).scalars().all()
    )
    assert [s.status for s in remaining] == ["closed"]


# ── 5. vanilla edition enforcement ───────────────────────────────────────


async def test_vanilla_refuses_project_stream_create(session: AsyncSession) -> None:
    from litestar.exceptions import HTTPException

    from app.domain.streams.schemas import StreamCreate
    from app.domain.streams.services import StreamService

    await apply_template(session, "vanilla")
    owner = await _user(session)
    svc = StreamService(session=session)
    with pytest.raises(HTTPException, match="Vanilla"):
        await svc.create(StreamCreate(name="nope"), owner.id)
    # simple mode sails through
    simple = await svc.create(StreamCreate(name="ok", mode="simple"), owner.id)
    assert simple.mode == "simple"
    assert simple.sprints_disabled is True  # born with the gate mirrored


async def test_vanilla_refuses_project_stream_update(session: AsyncSession) -> None:
    from litestar.exceptions import HTTPException

    from app.domain.streams.services import StreamService

    await apply_template(session, "vanilla")
    svc = StreamService(session=session)
    simple = await svc.create(
        __import__("app.domain.streams.schemas", fromlist=["StreamCreate"]).StreamCreate(
            name="simple one", mode="simple"
        ),
        (await _user(session)).id,
    )
    with pytest.raises(HTTPException, match="Vanilla"):
        await svc.update(simple.id, {"mode": "project"})


async def test_vanilla_refuses_non_simple_topic(session: AsyncSession) -> None:
    from app.domain.topics.schemas import TopicCreate
    from app.domain.topics.services import TopicService

    await apply_template(session, "vanilla")
    owner = await _user(session)
    stream = await _stream(session)  # pre-existing project stream
    svc = TopicService(session=session)
    with pytest.raises(ValueError, match="Vanilla"):
        await svc.create(
            TopicCreate(stream_id=stream.id, subject="a task", topic_type="task"),
            owner.id,
        )
