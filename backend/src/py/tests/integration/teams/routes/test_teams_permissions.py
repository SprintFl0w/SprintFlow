"""Teams-route tests: permissions + seeded data (split from the former test_teams.py monolith)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from litestar_email import InMemoryBackend

from app.db import models as m
from app.lib.crypt import get_password_hash
from tests.factories import TeamMemberFactory, UserFactory, create_user_with_team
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
# Permission Tests
# =============================================================================


async def test_team_owner_permissions(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test that team owners have all permissions."""
    owner, team = await create_user_with_team(session)
    owner.hashed_password = await get_password_hash("testPassword123!")
    await session.commit()

    token = await _login_user(client, owner)

    response = await client.get(f"/api/teams/{team.id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200

    response = await client.patch(
        f"/api/teams/{team.id}", json={"name": "Updated by Owner"}, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200

    response = await client.delete(f"/api/teams/{team.id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 204


async def test_team_admin_permissions(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test that team admins have appropriate permissions."""
    _owner, team = await create_user_with_team(session)

    admin = UserFactory.build(
        hashed_password=await get_password_hash("testPassword123!"), is_active=True, is_verified=True
    )
    session.add(admin)
    await session.flush()

    admin_membership = TeamMemberFactory.build(
        team_id=team.id, user_id=admin.id, role=m.TeamRoles.ADMIN, is_owner=False
    )
    session.add(admin_membership)
    await session.commit()

    token = await _login_user(client, admin)

    response = await client.get(f"/api/teams/{team.id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200

    response = await client.patch(
        f"/api/teams/{team.id}", json={"name": "Updated by Admin"}, headers={"Authorization": f"Bearer {token}"}
    )
    assert response.status_code == 200

    response = await client.delete(f"/api/teams/{team.id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403


async def test_team_member_permissions(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test that team members have limited permissions."""
    _owner, team = await create_user_with_team(session)

    member = UserFactory.build(
        hashed_password=await get_password_hash("testPassword123!"), is_active=True, is_verified=True
    )
    session.add(member)
    await session.flush()

    member_membership = TeamMemberFactory.build(
        team_id=team.id, user_id=member.id, role=m.TeamRoles.MEMBER, is_owner=False
    )
    session.add(member_membership)
    await session.commit()

    token = await _login_user(client, member)

    response = await client.get(f"/api/teams/{team.id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200

    response = await client.patch(
        f"/api/teams/{team.id}",
        json={"name": "Unauthorized Update"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403

    response = await client.delete(f"/api/teams/{team.id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403


async def test_non_member_permissions(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test that non-members have no access to team."""
    _owner, team = await create_user_with_team(session)

    non_member = UserFactory.build(
        hashed_password=await get_password_hash("testPassword123!"), is_active=True, is_verified=True
    )
    session.add(non_member)
    await session.commit()

    token = await _login_user(client, non_member)

    response = await client.get(f"/api/teams/{team.id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403

    response = await client.patch(
        f"/api/teams/{team.id}",
        json={"name": "Unauthorized Update"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 403

    response = await client.delete(f"/api/teams/{team.id}", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403


# =============================================================================
# Seeded Data Tests
# =============================================================================


async def test_teams_with_no_auth(client: AsyncTestClient) -> None:
    response = await client.patch("/api/teams/97108ac1-ffcb-411d-8b1e-d9183399f63b", json={"name": "TEST UPDATE"})
    assert response.status_code == 401
    response = await client.post(
        "/api/teams/",
        json={"name": "A User", "email": "new-user@example.com", "password": "S3cret!"},
    )
    assert response.status_code == 401
    response = await client.get("/api/teams/97108ac1-ffcb-411d-8b1e-d9183399f63b")
    assert response.status_code == 401
    response = await client.get("/api/teams")
    assert response.status_code == 401
    response = await client.delete("/api/teams/97108ac1-ffcb-411d-8b1e-d9183399f63b")
    assert response.status_code == 401


async def test_teams_with_incorrect_role(
    client: AsyncTestClient,
    user_token_headers: dict[str, str],
    seeded_db: None,
) -> None:
    response = await client.patch(
        "/api/teams/81108ac1-ffcb-411d-8b1e-d91833999999",
        json={"name": "TEST UPDATE"},
        headers=user_token_headers,
    )
    assert response.status_code == 403
    response = await client.post(
        "/api/teams/",
        json={"name": "A new team."},
        headers=user_token_headers,
    )
    assert response.status_code == 201
    response = await client.get("/api/teams/81108ac1-ffcb-411d-8b1e-d91833999999", headers=user_token_headers)
    assert response.status_code == 403
    response = await client.get("/api/teams", headers=user_token_headers)
    assert response.status_code == 200
    response = await client.delete("/api/teams/81108ac1-ffcb-411d-8b1e-d91833999999", headers=user_token_headers)
    assert response.status_code == 403


async def test_teams_list(
    client: AsyncTestClient,
    superuser_token_headers: dict[str, str],
    seeded_db: None,
) -> None:
    response = await client.get("/api/teams", headers=superuser_token_headers)
    assert response.status_code == 200
    assert int(response.json()["total"]) > 0


async def test_teams_get(
    client: AsyncTestClient,
    superuser_token_headers: dict[str, str],
    seeded_db: None,
) -> None:
    response = await client.get("/api/teams/97108ac1-ffcb-411d-8b1e-d9183399f63b", headers=superuser_token_headers)
    assert response.status_code == 200
    assert response.json()["name"] == "Test Team"


async def test_teams_create(
    client: AsyncTestClient,
    superuser_token_headers: dict[str, str],
    seeded_db: None,
) -> None:
    response = await client.post(
        "/api/teams/",
        json={"name": "My First Team", "tags": ["cool tag"]},
        headers=superuser_token_headers,
    )
    assert response.status_code == 201


async def test_teams_update(
    client: AsyncTestClient,
    superuser_token_headers: dict[str, str],
    seeded_db: None,
) -> None:
    response = await client.patch(
        "/api/teams/97108ac1-ffcb-411d-8b1e-d9183399f63b",
        json={"name": "Name Changed"},
        headers=superuser_token_headers,
    )
    assert response.status_code == 200


async def test_teams_delete(
    client: AsyncTestClient,
    superuser_token_headers: dict[str, str],
    seeded_db: None,
) -> None:
    response = await client.delete(
        "/api/teams/81108ac1-ffcb-411d-8b1e-d91833999999",
        headers=superuser_token_headers,
    )
    assert response.status_code == 204
    response = await client.get(
        "/api/users/5ef29f3c-3560-4d15-ba6b-a2e5c721e999",
        headers=superuser_token_headers,
    )
    assert response.status_code == 200


async def test_teams_add_remove_member(
    client: AsyncTestClient,
    superuser_token_headers: dict[str, str],
    seeded_db: None,
) -> None:
    response = await client.post(
        "/api/teams/81108ac1-ffcb-411d-8b1e-d91833999999/members",
        headers=superuser_token_headers,
        json={"userName": "user@example.com"},
    )
    assert response.status_code == 201
    assert "user@example.com" in [e["email"] for e in response.json()["members"]]

    response = await client.request(
        "DELETE",
        "/api/teams/81108ac1-ffcb-411d-8b1e-d91833999999/members",
        headers=superuser_token_headers,
        json={"userName": "user@example.com"},
    )
    assert response.status_code == 202
    assert "user@example.com" not in [e["email"] for e in response.json()["members"]]


async def test_tags_list(
    client: AsyncTestClient,
    superuser_token_headers: dict[str, str],
    seeded_db: None,
) -> None:
    response = await client.get("/api/tags", headers=superuser_token_headers)
    resj = response.json()
    assert response.status_code == 200
    assert int(resj["total"]) >= 3
