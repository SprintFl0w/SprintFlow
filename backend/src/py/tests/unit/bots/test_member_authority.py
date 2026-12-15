"""Member authority for the tier-split CRUD tools (2026-11).

create/update task, stream, sprint and tag attach/detach run for EVERY
tier — mirroring what a member can already do through the REST API — but
every handler gates on REQUESTER VISIBILITY: a member touching an
invisible stream/topic gets a plain "not found" (existence is a leak).
Destructive/administrative tools (delete_*, manage_user/team/settings,
send_announcement, query_database) never reach a member's toolset, and
team re-scoping + global tag vocabulary changes are refused inside the
handlers for non-admins.

Sessions are opened INSIDE each test (uuid-unique rows, like the rest of
the bot suites) so connection lifecycle never crosses event loops.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING

import pytest

from app.db import models as m
from app.domain.bots.agent.tools._admin_tools import tool_manage_tags
from app.domain.bots.agent.tools._context import AgentContext
from app.domain.bots.agent.tools._registry import MEMBER_SAFE_TOOLS, build_tools
from app.domain.bots.agent.tools._sprint_tools import tool_create_sprint
from app.domain.bots.agent.tools._stream_tools import tool_create_stream, tool_update_stream
from app.domain.bots.agent.tools._task_tools import tool_create_task, tool_update_task

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.anyio


# ── harness ────────────────────────────────────────────────────────────


def _ctx(session: AsyncSession, user: m.User) -> AgentContext:
    return AgentContext(
        session=session,
        requester_id=str(user.id),
        requester_name=user.name or "user",
        is_admin=bool(user.is_superuser),
    )


async def _mk_user(session: AsyncSession, name: str, *, superuser: bool = False) -> m.User:
    suffix = uuid.uuid4().hex[:8]
    user = m.User(
        email=f"{name}-{suffix}@tools.test",
        name=name,
        username=f"{name}-{suffix}",
        is_superuser=superuser,
    )
    session.add(user)
    await session.flush()
    return user


async def _mk_stream(session: AsyncSession, name: str, owner: m.User, *, private: bool = False) -> m.Stream:
    stream = m.Stream(name=f"{name}-{uuid.uuid4().hex[:8]}", is_private=private, owner_id=owner.id)
    session.add(stream)
    await session.flush()
    return stream


async def _mk_topic(session: AsyncSession, stream: m.Stream, subject: str, reporter: m.User) -> m.Topic:
    topic = m.Topic(stream_id=stream.id, subject=f"{subject} {uuid.uuid4().hex[:6]}", reporter_id=reporter.id)
    session.add(topic)
    await session.flush()
    return topic


# ── registry partition ─────────────────────────────────────────────────


def test_member_toolset_excludes_admin_only_tools() -> None:
    member = {t.name for t in build_tools(is_admin=False)}
    admin = {t.name for t in build_tools(is_admin=True)}

    assert member >= MEMBER_SAFE_TOOLS, "member-safe CRUD must ride for every tier"
    assert (
        not {
            "delete_task",
            "delete_stream",
            "manage_team",
            "manage_user",
            "manage_settings",
            "send_announcement",
            "query_database",
        }
        & member
    )
    assert admin >= member, "admin toolset must be a superset of the member toolset"


# ── create_task / update_task visibility ───────────────────────────────


async def test_member_create_task_in_invisible_stream_refused(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        member = await _mk_user(session, "member")
        hidden = await _mk_stream(session, "secret", owner, private=True)
        await session.commit()

        result = await tool_create_task(_ctx(session, member), "Sneaky task", stream_id=str(hidden.id))
        assert result == "Stream not found."


async def test_member_create_task_in_visible_stream_works(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        member = await _mk_user(session, "member")
        public = await _mk_stream(session, "proj", owner)  # public → visible to everyone
        await session.commit()

        result = await tool_create_task(_ctx(session, member), "Member task", stream_id=str(public.id))
        assert "Task created" in result
        assert "Member task" in result


async def test_member_update_task_invisible_topic_refused(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        member = await _mk_user(session, "member")
        hidden = await _mk_stream(session, "secret", owner, private=True)
        topic = await _mk_topic(session, hidden, "Hidden task", owner)
        await session.commit()

        result = await tool_update_task(_ctx(session, member), str(topic.id), subject="hijack")
        assert result == "Topic not found."


async def test_member_update_task_visible_topic_passes_gate(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        member = await _mk_user(session, "member")
        public = await _mk_stream(session, "proj", owner)
        topic = await _mk_topic(session, public, "Shared task", owner)
        await session.commit()

        result = await tool_update_task(_ctx(session, member), str(topic.id))
        assert "Nothing to change" in result


# ── streams: create team-scoping + update access ───────────────────────


async def test_member_create_stream_with_teams_refused(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        member = await _mk_user(session, "member")
        await session.commit()

        result = await tool_create_stream(_ctx(session, member), "Team stream", team_ids=[str(uuid.uuid4())])
        assert "admin-only" in result


async def test_member_update_invisible_stream_refused(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        member = await _mk_user(session, "member")
        hidden = await _mk_stream(session, "secret", owner, private=True)
        await session.commit()

        result = await tool_update_stream(_ctx(session, member), str(hidden.id), name="renamed")
        assert result == "Stream not found."


async def test_member_update_stream_team_changes_refused(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        member = await _mk_user(session, "member")
        public = await _mk_stream(session, "proj", owner)  # visible: access gate passes
        await session.commit()

        result = await tool_update_stream(_ctx(session, member), str(public.id), add_team_ids=[str(uuid.uuid4())])
        assert "admin-only" in result


# ── sprints + tags ─────────────────────────────────────────────────────


async def test_member_create_sprint_in_invisible_stream_refused(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        member = await _mk_user(session, "member")
        hidden = await _mk_stream(session, "secret", owner, private=True)
        await session.commit()

        result = await tool_create_sprint(_ctx(session, member), "Sneaky sprint", stream_id=str(hidden.id))
        assert result == "Stream not found."


async def test_member_manage_tags_create_refused_attach_visible_works(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        member = await _mk_user(session, "member")
        public = await _mk_stream(session, "proj", owner)
        topic = await _mk_topic(session, public, "Shared task", owner)
        await session.commit()

        refused = await tool_manage_tags(_ctx(session, member), "create", names=["frontend"])
        assert "admin-only" in refused

        attached = await tool_manage_tags(_ctx(session, member), "attach", topic_id=str(topic.id), names=["frontend"])
        assert "attach" in attached.lower() or "frontend" in attached


async def test_member_manage_tags_attach_invisible_topic_refused(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        member = await _mk_user(session, "member")
        hidden = await _mk_stream(session, "secret", owner, private=True)
        topic = await _mk_topic(session, hidden, "Hidden task", owner)
        await session.commit()

        result = await tool_manage_tags(_ctx(session, member), "attach", topic_id=str(topic.id), names=["x"])
        assert result == "Topic not found."


async def test_admin_bypasses_visibility_gates(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        owner = await _mk_user(session, "owner")
        admin = await _mk_user(session, "admin", superuser=True)
        hidden = await _mk_stream(session, "secret", owner, private=True)
        topic = await _mk_topic(session, hidden, "Hidden task", owner)
        await session.commit()

        result = await tool_update_task(_ctx(session, admin), str(topic.id))
        assert "Nothing to change" in result
