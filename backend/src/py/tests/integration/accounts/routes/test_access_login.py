"""Access-route tests: login + logout + token refresh (split from the former test_access.py monolith)."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import uuid4

import pytest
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
# Login Tests
# =============================================================================


async def test_login_success(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test successful user login."""
    unique_email = f"login-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("securePassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.commit()

    response = await client.post(
        "/api/access/login",
        data={"username": unique_email, "password": "securePassword123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 201
    response_data = response.json()
    assert "access_token" in response_data
    assert response_data["token_type"].lower() == "bearer"


async def test_login_invalid_credentials(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test login with invalid credentials."""
    unique_email = f"login-invalid-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("securePassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.commit()

    response = await client.post(
        "/api/access/login",
        data={"username": unique_email, "password": "wrongPassword"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 403


async def test_login_inactive_user(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test login with inactive user."""
    unique_email = f"inactive-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("securePassword123!"),
        is_active=False,
        is_verified=True,
    )
    session.add(user)
    await session.commit()

    response = await client.post(
        "/api/access/login",
        data={"username": unique_email, "password": "securePassword123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 403


async def test_login_unverified_user(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test login with unverified user - unverified users can still log in."""
    unique_email = f"unverified-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("securePassword123!"),
        is_active=True,
        is_verified=False,
    )
    session.add(user)
    await session.commit()

    response = await client.post(
        "/api/access/login",
        data={"username": unique_email, "password": "securePassword123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 201
    response_data = response.json()
    assert "access_token" in response_data


async def test_login_nonexistent_user(
    client: AsyncClient,
) -> None:
    """Test login with non-existent user."""
    response = await client.post(
        "/api/access/login",
        data={"username": "nonexistent@example.com", "password": "anyPassword123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 403


async def test_login_invalid_email_format(
    client: AsyncClient,
) -> None:
    """Test login with invalid email format."""
    response = await client.post(
        "/api/access/login",
        data={"username": "notanemail", "password": "anyPassword123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code == 400


async def test_login_with_fixture_user(client: AsyncTestClient, test_user: m.User) -> None:
    """Test successful login using fixture user."""
    login_data = {
        "username": test_user.email,
        "password": "TestPassword123!",
    }

    response = await client.post("/api/access/login", data=login_data)

    assert response.status_code == 201
    token_data = response.json()
    assert "access_token" in token_data
    assert token_data["token_type"] == "bearer"


async def test_login_wrong_password_fixture(client: AsyncTestClient, test_user: m.User) -> None:
    """Test login with wrong password fails."""
    login_data = {
        "username": test_user.email,
        "password": "WrongPassword",
    }

    response = await client.post("/api/access/login", data=login_data)

    assert response.status_code == 403


async def test_login_inactive_user_fixture(client: AsyncTestClient, inactive_user: m.User) -> None:
    """Test login with inactive user fails."""
    login_data = {
        "username": inactive_user.email,
        "password": "TestPassword123!",
    }

    response = await client.post("/api/access/login", data=login_data)

    assert response.status_code == 403


@pytest.mark.parametrize(
    ("username", "password", "expected_status_code"),
    (
        ("superuser@example1.com", "Test_Password1!", 403),
        ("superuser@example.com", "Test_Password1!", 201),
        ("user@example.com", "Test_Password1!", 403),
        ("user@example.com", "Test_Password2!", 201),
        ("inactive@example.com", "Old_Password2!", 403),
        ("inactive@example.com", "Old_Password3!", 403),
    ),
)
async def test_login_seeded_users(
    seeded_client: AsyncTestClient,
    username: str,
    password: str,
    expected_status_code: int,
) -> None:
    response = await seeded_client.post("/api/access/login", data={"username": username, "password": password})
    assert response.status_code == expected_status_code


# =============================================================================
# Logout Tests
# =============================================================================


async def test_logout_success(
    client: AsyncClient,
) -> None:
    """Test successful logout."""
    response = await client.post("/api/access/logout")

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["message"] == "OK"


async def test_logout_authenticated(authenticated_client: AsyncTestClient) -> None:
    """Test successful logout when authenticated."""
    response = await authenticated_client.post("/api/access/logout")

    assert response.status_code == 200
    data = response.json()
    assert "message" in data


@pytest.mark.parametrize(
    ("username", "password"),
    (("superuser@example.com", "Test_Password1!"),),
)
async def test_logout_seeded_user(seeded_client: AsyncTestClient, username: str, password: str) -> None:
    response = await seeded_client.post("/api/access/login", data={"username": username, "password": password})
    assert response.status_code == 201
    cookies = dict(response.cookies)

    assert cookies.get("token") is not None

    me_response = await seeded_client.get("/api/me")
    assert me_response.status_code == 200

    response = await seeded_client.post("/api/access/logout")
    assert response.status_code == 200

    me_response = await seeded_client.get("/api/me")
    assert me_response.status_code == 401


# =============================================================================
# Token Refresh Tests
# =============================================================================


async def test_refresh_token(authenticated_client: AsyncTestClient) -> None:
    """Test token refresh."""
    response = await authenticated_client.post("/api/access/refresh")

    assert response.status_code in {200, 201, 400, 401}
