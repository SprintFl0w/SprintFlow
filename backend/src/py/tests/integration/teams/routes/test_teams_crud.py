"""Teams-route tests: team CRUD + lifecycle (split from the former test_teams.py monolith)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from litestar_email import InMemoryBackend
from sqlalchemy import select

from app.db import models as m
from app.lib.crypt import get_password_hash
from tests.factories import TeamFactory, TeamMemberFactory, UserFactory, create_user_with_team
from tests.integration.teams.routes._teams_helpers import _login_user

if TYPE_CHECKING:
    from httpx import AsyncClient
    from litestar.testing import AsyncTestClient
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = [pytest.mark.anyio, pytest.mark.integration, pytest.mark.teams, pytest.mark.endpoints]


@pytest.fixture(autouse=True)
def clear_email_outbox() -> None:
    """Clear email outbox before each test."""
    InMemoryBackend.clear()


# =============================================================================
# Team CRUD Tests
# =============================================================================


async def test_create_team_success(authenticated_client: AsyncTestClient) -> None:
    """Test successful team creation."""
    team_data = {
        "name": "Test Team",
        "description": "A test team for integration testing",
    }

    response = await authenticated_client.post("/api/teams", json=team_data)

    assert response.status_code == 201
    team = response.json()
    assert team["name"] == "Test Team"
    assert team["description"] == "A test team for integration testing"
    assert team["slug"] is not None
    assert team["isActive"] is True


async def test_create_team_with_session(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test successful team creation with database verification."""
    user = UserFactory.build(
        email="teamcreator@example.com",
        hashed_password=await get_password_hash("testPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.commit()

    token = await _login_user(client, user)

    response = await client.post(
        "/api/teams",
        json={"name": "My New Test Team", "description": "A test team", "tags": ["development", "testing"]},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 201
    response_data = response.json()
    assert response_data["name"] == "My New Test Team"
    assert response_data["description"] == "A test team"
    assert len(response_data["members"]) == 1
    assert response_data["members"][0]["email"] == user.email
    assert response_data["members"][0]["isOwner"] is True
    assert response_data["members"][0]["role"] == m.TeamRoles.ADMIN.value

    result = await session.execute(select(m.Team).where(m.Team.name == "My New Test Team"))
    team = result.scalar_one_or_none()
    assert team is not None
    membership_result = await session.execute(
        select(m.TeamMember).where(m.TeamMember.team_id == team.id, m.TeamMember.user_id == user.id)
    )
    membership = membership_result.scalar_one_or_none()
    assert membership is not None
    assert membership.is_owner is True
    assert membership.role == m.TeamRoles.ADMIN


async def test_create_team_unauthenticated(client: AsyncTestClient) -> None:
    """Test team creation without authentication fails."""
    team_data = {
        "name": "Test Team",
        "description": "A test team",
    }

    response = await client.post("/api/teams", json=team_data)

    assert response.status_code == 401


async def test_create_team_invalid_data(authenticated_client: AsyncTestClient) -> None:
    """Test team creation with invalid data."""
    team_data = {
        "description": "A test team without name",
    }

    response = await authenticated_client.post("/api/teams", json=team_data)

    assert response.status_code == 400


async def test_get_user_teams(
    authenticated_client: AsyncTestClient,
    test_user: m.User,
    test_team: m.Team,
) -> None:
    """Test getting user's teams."""
    response = await authenticated_client.get("/api/teams")

    assert response.status_code == 200
    teams_response = response.json()
    teams = teams_response["items"]
    assert len(teams) >= 1
    team_ids = [team["id"] for team in teams]
    assert str(test_team.id) in team_ids


async def test_get_user_teams_unauthenticated(client: AsyncTestClient) -> None:
    """Test getting teams without authentication fails."""
    response = await client.get("/api/teams")

    assert response.status_code == 401


async def test_list_teams_as_member(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test listing teams where user is a member."""
    user, team1 = await create_user_with_team(session)

    other_user = UserFactory.build()
    other_team = TeamFactory.build()
    session.add_all([other_user, other_team])
    await session.flush()

    other_membership = TeamMemberFactory.build(
        team_id=other_team.id, user_id=other_user.id, role=m.TeamRoles.ADMIN, is_owner=True
    )
    session.add(other_membership)

    user.hashed_password = await get_password_hash("testPassword123!")
    await session.commit()

    token = await _login_user(client, user)

    response = await client.get("/api/teams", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    response_data = response.json()

    team_ids = [team["id"] for team in response_data["items"]]
    assert str(team1.id) in team_ids
    assert str(other_team.id) not in team_ids


async def test_get_team_details(
    authenticated_client: AsyncTestClient,
    test_team: m.Team,
) -> None:
    """Test getting team details."""
    response = await authenticated_client.get(f"/api/teams/{test_team.id}")

    assert response.status_code == 200
    team = response.json()
    assert team["id"] == str(test_team.id)
    assert team["name"] == test_team.name
    assert team["description"] == test_team.description


async def test_get_team_details_not_member(
    client: AsyncTestClient,
    test_team: m.Team,
    session: AsyncSession,
) -> None:
    """Test getting team details when not a member."""
    other_user = m.User(
        id=uuid4(),
        email="other@example.com",
        name="Other User",
        hashed_password=await get_password_hash("TestPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(other_user)
    await session.commit()

    login_response = await client.post(
        "/api/access/login", data={"username": other_user.email, "password": "TestPassword123!"}
    )

    if login_response.status_code == 201:
        token = login_response.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        response = await client.get(f"/api/teams/{test_team.id}", headers=headers)

        assert response.status_code in [403, 404]


async def test_get_team_details_nonexistent(authenticated_client: AsyncTestClient) -> None:
    """Test getting details for non-existent team."""
    response = await authenticated_client.get(f"/api/teams/{uuid4()}")

    assert response.status_code == 403


async def test_update_team(
    authenticated_client: AsyncTestClient,
    test_team: m.Team,
) -> None:
    """Test updating team information."""
    update_data = {
        "name": "Updated Team Name",
        "description": "Updated description",
    }

    response = await authenticated_client.patch(f"/api/teams/{test_team.id}", json=update_data)

    assert response.status_code == 200
    team = response.json()
    assert team["name"] == "Updated Team Name"
    assert team["description"] == "Updated description"


async def test_update_team_as_admin(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test updating team as admin with database verification."""
    user, team = await create_user_with_team(session)
    user.hashed_password = await get_password_hash("testPassword123!")
    await session.commit()

    token = await _login_user(client, user)

    response = await client.patch(
        f"/api/teams/{team.id}",
        json={"name": "Updated Team Name", "description": "Updated description"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["name"] == "Updated Team Name"
    assert response_data["description"] == "Updated description"

    await session.refresh(team)
    assert team.name == "Updated Team Name"
    assert team.description == "Updated description"


async def test_update_team_as_member(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test updating team as regular member (should fail)."""
    _owner, team = await create_user_with_team(session)

    member = UserFactory.build(
        hashed_password=await get_password_hash("testPassword123!"), is_active=True, is_verified=True
    )
    session.add(member)
    await session.flush()

    membership = TeamMemberFactory.build(team_id=team.id, user_id=member.id, role=m.TeamRoles.MEMBER, is_owner=False)
    session.add(membership)
    await session.commit()

    token = await _login_user(client, member)

    response = await client.patch(
        f"/api/teams/{team.id}",
        json={"name": "Should Not Update"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


async def test_update_team_not_authorized(
    client: AsyncTestClient,
    test_team: m.Team,
    session: AsyncSession,
) -> None:
    """Test updating team when not authorized."""
    other_user = m.User(
        id=uuid4(),
        email="unauthorized@example.com",
        name="Unauthorized User",
        hashed_password=await get_password_hash("TestPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(other_user)
    await session.commit()

    login_response = await client.post(
        "/api/access/login", data={"username": other_user.email, "password": "TestPassword123!"}
    )

    if login_response.status_code == 201:
        token = login_response.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        update_data = {"name": "Unauthorized Update"}

        response = await client.patch(f"/api/teams/{test_team.id}", json=update_data, headers=headers)

        assert response.status_code in [403, 404]


async def test_delete_team(
    authenticated_client: AsyncTestClient,
    test_team: m.Team,
) -> None:
    """Test deleting a team."""
    response = await authenticated_client.delete(f"/api/teams/{test_team.id}")

    assert response.status_code in [200, 204]


async def test_delete_team_as_admin(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test deleting team as admin with database verification."""
    user, team = await create_user_with_team(session)
    user.hashed_password = await get_password_hash("testPassword123!")
    team_id = team.id
    await session.commit()

    token = await _login_user(client, user)

    response = await client.delete(f"/api/teams/{team_id}", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 204

    result = await session.execute(select(m.Team).where(m.Team.id == team_id))
    deleted_team = result.scalar_one_or_none()
    assert deleted_team is None


async def test_delete_team_not_owner(
    client: AsyncTestClient,
    test_team: m.Team,
    session: AsyncSession,
) -> None:
    """Test deleting team when not owner."""
    member_user = m.User(
        id=uuid4(),
        email="member@example.com",
        name="Member User",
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

    login_response = await client.post(
        "/api/access/login", data={"username": member_user.email, "password": "TestPassword123!"}
    )

    if login_response.status_code == 201:
        token = login_response.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        response = await client.delete(f"/api/teams/{test_team.id}", headers=headers)

        assert response.status_code == 403


# =============================================================================
# Lifecycle Tests
# =============================================================================


async def test_complete_team_lifecycle(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test complete team creation, management, and deletion workflow."""
    owner = UserFactory.build(
        email="owner@example.com",
        hashed_password=await get_password_hash("testPassword123!"),
        is_active=True,
        is_verified=True,
    )
    member1 = UserFactory.build(email="member1@example.com", is_active=True, is_verified=True)
    member2 = UserFactory.build(email="member2@example.com", is_active=True, is_verified=True)
    session.add_all([owner, member1, member2])
    await session.commit()

    token = await _login_user(client, owner)

    response = await client.post(
        "/api/teams",
        json={"name": "Full Lifecycle Team", "description": "Test team for complete workflow"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 201
    team_data = response.json()
    team_id = team_data["id"]

    response = await client.post(
        f"/api/teams/{team_id}/members",
        json={"userName": "member1@example.com"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 201

    response = await client.post(
        f"/api/teams/{team_id}/members",
        json={"userName": "member2@example.com"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 201

    response = await client.get(f"/api/teams/{team_id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    team_data = response.json()
    assert len(team_data["members"]) == 3

    response = await client.patch(
        f"/api/teams/{team_id}",
        json={"name": "Updated Lifecycle Team", "description": "Updated description"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 200

    response = await client.request(
        "DELETE",
        f"/api/teams/{team_id}/members",
        json={"userName": "member2@example.com"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 202

    response = await client.get(f"/api/teams/{team_id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    team_data = response.json()
    assert len(team_data["members"]) == 2
    member_emails = [member.get("user", {}).get("email") or member.get("email") for member in team_data["members"]]
    assert "member2@example.com" not in member_emails

    response = await client.delete(f"/api/teams/{team_id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 204

    response = await client.get(f"/api/teams/{team_id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code in {403, 404}


async def test_team_security_isolation(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test that team data is properly isolated between teams."""
    owner1, team1 = await create_user_with_team(session)
    owner2, team2 = await create_user_with_team(session)

    owner1.hashed_password = await get_password_hash("testPassword123!")
    owner2.hashed_password = await get_password_hash("testPassword123!")
    await session.commit()

    token1 = await _login_user(client, owner1)
    token2 = await _login_user(client, owner2)

    response = await client.get("/api/teams", headers={"Authorization": f"Bearer {token1}"})
    assert response.status_code == 200
    teams_data = response.json()
    team_ids = [team["id"] for team in teams_data["items"]]
    assert str(team1.id) in team_ids
    assert str(team2.id) not in team_ids

    response = await client.get("/api/teams", headers={"Authorization": f"Bearer {token2}"})
    assert response.status_code == 200
    teams_data = response.json()
    team_ids = [team["id"] for team in teams_data["items"]]
    assert str(team2.id) in team_ids
    assert str(team1.id) not in team_ids

    response = await client.get(f"/api/teams/{team2.id}", headers={"Authorization": f"Bearer {token1}"})
    assert response.status_code == 403

    response = await client.get(f"/api/teams/{team1.id}", headers={"Authorization": f"Bearer {token2}"})
    assert response.status_code == 403
