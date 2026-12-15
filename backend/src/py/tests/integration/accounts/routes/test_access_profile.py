"""Access-route tests: profile + password change (split from the former test_access.py monolith)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
from _access_helpers import _login_user
from litestar_email import InMemoryBackend

from app.db import models as m
from app.lib.crypt import get_password_hash
from tests.factories import UserFactory

if TYPE_CHECKING:
    from httpx import AsyncClient
    from litestar.testing import AsyncTestClient
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = [pytest.mark.anyio, pytest.mark.integration, pytest.mark.auth, pytest.mark.endpoints]


@pytest.fixture(autouse=True)
def clear_email_outbox() -> None:
    """Clear email outbox before each test."""
    InMemoryBackend.clear()


# =============================================================================
# Profile Tests
# =============================================================================


async def test_get_profile_authenticated(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test getting user profile when authenticated."""
    unique_email = f"profile-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("testPassword123!"),
        is_active=True,
        is_verified=True,
        name="Profile User",
        username=f"profileuser{uuid4().hex[:8]}",
    )
    session.add(user)
    await session.commit()

    token = await _login_user(client, user)

    response = await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["email"] == unique_email
    assert response_data["name"] == "Profile User"


async def test_get_profile_unauthenticated(
    client: AsyncClient,
) -> None:
    """Test getting user profile without authentication."""
    response = await client.get("/api/me")

    assert response.status_code == 401


async def test_get_current_user_fixture(authenticated_client: AsyncTestClient, test_user: m.User) -> None:
    """Test getting current user profile with fixture."""
    response = await authenticated_client.get("/api/me")

    assert response.status_code == 200
    user_data = response.json()
    assert user_data["id"] == str(test_user.id)
    assert user_data["email"] == test_user.email
    assert user_data["name"] == test_user.name
    assert "hashedPassword" not in user_data


async def test_update_profile_success(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test successful profile update."""
    unique_email = f"update-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("testPassword123!"),
        is_active=True,
        is_verified=True,
        name="Original Name",
        username=f"originaluser{uuid4().hex[:8]}",
    )
    session.add(user)
    await session.commit()

    token = await _login_user(client, user)

    new_username = f"updateduser{uuid4().hex[:8]}"
    response = await client.patch(
        "/api/me",
        json={"name": "Updated Name", "username": new_username, "phone": "+1234567890"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["name"] == "Updated Name"
    assert response_data["username"] == new_username
    assert response_data["phone"] == "+1234567890"

    await session.refresh(user)
    assert user.name == "Updated Name"
    assert user.username == new_username
    assert user.phone == "+1234567890"


async def test_update_profile_fixture(authenticated_client: AsyncTestClient, test_user: m.User) -> None:
    """Test updating user profile with fixture."""
    update_data = {
        "name": "Updated Name",
    }

    response = await authenticated_client.patch("/api/me", json=update_data)

    assert response.status_code == 200
    user_data = response.json()
    assert user_data["name"] == "Updated Name"
    assert user_data["email"] == test_user.email


async def test_update_profile_unauthenticated(client: AsyncTestClient) -> None:
    """Test updating profile without authentication fails."""
    update_data = {"name": "Updated Name"}

    response = await client.patch("/api/me", json=update_data)

    assert response.status_code == 401


# =============================================================================
# Password Change Tests
# =============================================================================


async def test_update_password_success(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test successful password update."""
    unique_email = f"password-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("oldPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.commit()

    token = await _login_user(client, user, "oldPassword123!")

    response = await client.patch(
        "/api/me/password",
        json={"currentPassword": "oldPassword123!", "newPassword": "newPassword123!"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["message"] == "Your password was successfully modified."


async def test_update_password_wrong_current(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test password update with wrong current password."""
    unique_email = f"password-wrong-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("correctPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.commit()

    token = await _login_user(client, user, "correctPassword123!")

    response = await client.patch(
        "/api/me/password",
        json={"currentPassword": "wrongPassword123!", "newPassword": "newPassword123!"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 403


async def test_change_password_fixture(authenticated_client: AsyncTestClient, test_user: m.User) -> None:
    """Test successful password change with fixture."""
    password_data = {
        "currentPassword": "TestPassword123!",
        "newPassword": "NewPassword123!",
    }

    response = await authenticated_client.patch("/api/me/password", json=password_data)

    assert response.status_code == 200
    data = response.json()
    assert "message" in data
    assert "password" in data["message"].lower()


async def test_change_password_wrong_current_fixture(authenticated_client: AsyncTestClient) -> None:
    """Test password change with wrong current password fails."""
    password_data = {
        "currentPassword": "WrongPassword123!",
        "newPassword": "NewPassword123!",
    }

    response = await authenticated_client.patch("/api/me/password", json=password_data)

    assert response.status_code == 403


async def test_change_password_weak_new(authenticated_client: AsyncTestClient) -> None:
    """Test password change with weak new password fails."""
    password_data = {
        "currentPassword": "TestPassword123!",
        "newPassword": "weak",
    }

    response = await authenticated_client.patch("/api/me/password", json=password_data)

    assert response.status_code == 400
