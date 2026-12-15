"""Teams-route tests: members + invitations (split from the former test_teams.py monolith)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from litestar_email import InMemoryBackend
from sqlalchemy import select

from app.db import models as m
from app.lib.crypt import get_password_hash
from tests.factories import UserFactory, create_team_with_members, create_user_with_team
from tests.integration.teams.routes._teams_helpers import _login_user

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from httpx import AsyncClient
    from litestar.testing import AsyncTestClient
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = [pytest.mark.anyio, pytest.mark.integration, pytest.mark.teams, pytest.mark.endpoints]


@pytest.fixture(autouse=True)
def clear_email_outbox() -> None:
    """Clear email outbox before each test."""
    InMemoryBackend.clear()


# =============================================================================
# Team Member Tests
# =============================================================================


async def test_get_team_members(
    authenticated_client: AsyncTestClient,
    test_team: m.Team,
) -> None:
    """Test getting team members via team detail response."""
    response = await authenticated_client.get(f"/api/teams/{test_team.id}")

    assert response.status_code == 200
    team = response.json()
    members = team.get("members", [])
    assert len(members) >= 1


async def test_add_team_member(
    authenticated_client: AsyncTestClient,
    test_team: m.Team,
    session: AsyncSession,
) -> None:
    """Test adding a team member."""
    new_member = m.User(
        id=uuid4(),
        email="newmember@example.com",
        name="New Member",
        hashed_password=await get_password_hash("TestPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(new_member)
    await session.commit()

    member_data = {
        "userName": new_member.email,
    }

    response = await authenticated_client.post(f"/api/teams/{test_team.id}/members", json=member_data)

    assert response.status_code == 201
    team = response.json()
    assert "id" in team
    member_emails = [member.get("email") or member.get("user", {}).get("email") for member in team.get("members", [])]
    assert new_member.email in member_emails


async def test_add_member_to_team_success(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test successfully adding a member to a team with database verification."""
    owner, team = await create_user_with_team(session)
    owner.hashed_password = await get_password_hash("testPassword123!")

    new_member = UserFactory.build(email="newmember@example.com", is_active=True, is_verified=True)
    session.add(new_member)
    await session.commit()

    token = await _login_user(client, owner)

    response = await client.post(
        f"/api/teams/{team.id}/members",
        json={"userName": "newmember@example.com"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 201
    response_data = response.json()

    member_emails = [
        member.get("user", {}).get("email") or member.get("email") for member in response_data.get("members", [])
    ]
    assert "newmember@example.com" in member_emails

    result = await session.execute(
        select(m.TeamMember).where(m.TeamMember.team_id == team.id, m.TeamMember.user_id == new_member.id)
    )
    membership = result.scalar_one_or_none()
    assert membership is not None
    assert membership.role == m.TeamRoles.MEMBER


async def test_add_member_already_exists(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test adding a member who is already in the team."""
    team, members = await create_team_with_members(session, member_count=2)
    owner = members[0]
    existing_member = members[1]

    owner.hashed_password = await get_password_hash("testPassword123!")
    await session.commit()

    token = await _login_user(client, owner)

    response = await client.post(
        f"/api/teams/{team.id}/members",
        json={"userName": existing_member.email},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code in {409, 500}


async def test_add_member_nonexistent_user(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test adding a non-existent user to a team."""
    owner, team = await create_user_with_team(session)
    owner.hashed_password = await get_password_hash("testPassword123!")
    await session.commit()

    token = await _login_user(client, owner)

    response = await client.post(
        f"/api/teams/{team.id}/members",
        json={"userName": "nonexistent@example.com"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code in {404, 500}


async def test_remove_team_member(
    authenticated_client: AsyncTestClient,
    test_team: m.Team,
    session: AsyncSession,
) -> None:
    """Test removing a team member."""
    member_to_remove = m.User(
        id=uuid4(),
        email="removeme@example.com",
        name="Remove Me",
        hashed_password=await get_password_hash("TestPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(member_to_remove)
    await session.commit()

    membership = m.TeamMember(
        team_id=test_team.id,
        user_id=member_to_remove.id,
        role=m.TeamRoles.MEMBER,
        is_owner=False,
    )
    session.add(membership)
    await session.commit()

    response = await authenticated_client.request(
        "DELETE",
        f"/api/teams/{test_team.id}/members",
        json={"userName": member_to_remove.email},
    )

    assert response.status_code == 202


async def test_remove_member_from_team_success(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test successfully removing a member from a team with database verification."""
    team, members = await create_team_with_members(session, member_count=3)
    owner = members[0]
    member_to_remove = members[1]

    owner.hashed_password = await get_password_hash("testPassword123!")
    await session.commit()

    token = await _login_user(client, owner)

    response = await client.request(
        "DELETE",
        f"/api/teams/{team.id}/members",
        json={"userName": member_to_remove.email},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 202
    response_data = response.json()

    member_emails = [member["email"] for member in response_data["members"]]
    assert member_to_remove.email not in member_emails

    result = await session.execute(
        select(m.TeamMember).where(m.TeamMember.team_id == team.id, m.TeamMember.user_id == member_to_remove.id)
    )
    membership = result.scalar_one_or_none()
    assert membership is None


async def test_update_member_role(
    authenticated_client: AsyncTestClient,
    test_team: m.Team,
    session: AsyncSession,
) -> None:
    """Test updating a team member's role."""
    member_user = m.User(
        id=uuid4(),
        email="promoteme@example.com",
        name="Promote Me",
        hashed_password=await get_password_hash("TestPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(member_user)
    await session.commit()

    membership = m.TeamMember(
        team_id=test_team.id,
        user_id=member_user.id,
        role=m.TeamRoles.MEMBER,
        is_owner=False,
    )
    session.add(membership)
    await session.commit()

    update_data = {"role": m.TeamRoles.ADMIN.value}

    response = await authenticated_client.patch(f"/api/teams/{test_team.id}/members/{member_user.id}", json=update_data)

    assert response.status_code == 200
    membership = response.json()
    assert membership["role"] == m.TeamRoles.ADMIN.value


# =============================================================================
# Team Invitation Tests
# =============================================================================


async def test_invite_team_member(
    authenticated_client: AsyncTestClient,
    test_team: m.Team,
    await_events: Callable[[], Coroutine[Any, Any, None]],
) -> None:
    """Test inviting a team member."""
    invitation_data = {
        "email": "newmember@example.com",
        "role": m.TeamRoles.MEMBER.value,
    }

    response = await authenticated_client.post(
        f"/api/teams/{test_team.id}/invitations",
        json=invitation_data,
    )

    assert response.status_code == 201
    invitation = response.json()
    assert invitation["email"] == "newmember@example.com"
    assert invitation["role"] == m.TeamRoles.MEMBER.value
    assert invitation["isAccepted"] is False

    await await_events()
    assert len(InMemoryBackend.outbox) == 1
    assert "newmember@example.com" in InMemoryBackend.outbox[0].to


async def test_invite_existing_member(
    authenticated_client: AsyncTestClient,
    test_team: m.Team,
    test_user: m.User,
) -> None:
    """Test inviting someone who is already a member."""
    invitation_data = {
        "email": test_user.email,
        "role": m.TeamRoles.MEMBER.value,
    }

    response = await authenticated_client.post(f"/api/teams/{test_team.id}/invitations", json=invitation_data)

    assert response.status_code == 400


async def test_get_team_invitations(
    authenticated_client: AsyncTestClient,
    test_team: m.Team,
    test_team_invitation: m.TeamInvitation,
) -> None:
    """Test getting team invitations."""
    response = await authenticated_client.get(f"/api/teams/{test_team.id}/invitations")

    assert response.status_code == 200
    response_data = response.json()
    invitations = response_data["items"]
    assert len(invitations) >= 1
    invitation_emails = [inv["email"] for inv in invitations]
    assert test_team_invitation.email in invitation_emails


async def test_accept_team_invitation(
    client: AsyncTestClient,
    test_team_invitation: m.TeamInvitation,
    session: AsyncSession,
) -> None:
    """Test accepting a team invitation."""
    invited_user = m.User(
        id=uuid4(),
        email=test_team_invitation.email,
        name="Invited User",
        hashed_password=await get_password_hash("TestPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(invited_user)
    await session.commit()

    login_response = await client.post(
        "/api/access/login", data={"username": invited_user.email, "password": "TestPassword123!"}
    )
    assert login_response.status_code == 201
    token = login_response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    response = await client.post(
        f"/api/teams/{test_team_invitation.team_id}/invitations/{test_team_invitation.id}/accept",
        headers=headers,
    )

    assert response.status_code == 201
    result = response.json()
    assert "accepted" in result["message"].lower() or "joined" in result["message"].lower()


async def test_reject_team_invitation(
    client: AsyncTestClient,
    test_team_invitation: m.TeamInvitation,
    session: AsyncSession,
) -> None:
    """Test rejecting a team invitation."""
    invited_user = m.User(
        id=uuid4(),
        email=test_team_invitation.email,
        name="Invited User",
        hashed_password=await get_password_hash("TestPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(invited_user)
    await session.commit()

    login_response = await client.post(
        "/api/access/login",
        data={"username": invited_user.email, "password": "TestPassword123!"},
    )
    assert login_response.status_code == 201
    token = login_response.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    response = await client.post(
        f"/api/teams/{test_team_invitation.team_id}/invitations/{test_team_invitation.id}/reject",
        headers=headers,
    )

    assert response.status_code == 201
    result = response.json()
    assert "rejected" in result["message"].lower() or "declined" in result["message"].lower()


async def test_cancel_team_invitation(
    authenticated_client: AsyncTestClient,
    test_team_invitation: m.TeamInvitation,
) -> None:
    """Test canceling a team invitation."""
    response = await authenticated_client.delete(
        f"/api/teams/{test_team_invitation.team_id}/invitations/{test_team_invitation.id}"
    )

    assert response.status_code in [200, 204]
