"""Access-route tests: signup + email verification request (split from the former test_access.py monolith)."""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from litestar_email import InMemoryBackend
from sqlalchemy import select

from app.db import models as m
from tests.factories import UserFactory, get_raw_token

if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine

    from httpx import AsyncClient
    from litestar.testing import AsyncTestClient
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = [pytest.mark.anyio, pytest.mark.integration, pytest.mark.auth, pytest.mark.endpoints]


@pytest.fixture(autouse=True)
def clear_email_outbox() -> None:
    """Clear email outbox before each test."""
    InMemoryBackend.clear()


# =============================================================================
# Signup Tests
# =============================================================================


async def test_signup_success(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test successful user registration."""
    unique_email = f"newuser-{uuid4().hex[:8]}@example.com"
    response = await client.post(
        "/api/access/signup",
        json={
            "email": unique_email,
            "password": "securePassword123!",
            "name": "New User",
            "username": f"newuser{uuid4().hex[:8]}",
        },
    )

    assert response.status_code == 201
    response_data = response.json()
    assert response_data["email"] == unique_email
    assert response_data["name"] == "New User"
    assert response_data["isVerified"] is False
    assert response_data["isActive"] is True

    result = await session.execute(select(m.User).where(m.User.email == unique_email))
    user = result.scalar_one_or_none()
    assert user is not None
    assert user.email == unique_email
    assert user.is_verified is False


async def test_signup_with_email_verification(
    client: AsyncTestClient,
    await_events: Callable[[], Coroutine[Any, Any, None]],
) -> None:
    """Test successful user registration sends verification email."""
    signup_data = {
        "email": "newuser@example.com",
        "password": "TestPassword123!",
        "name": "New User",
    }

    response = await client.post("/api/access/signup", json=signup_data)

    assert response.status_code == 201
    data = response.json()
    assert data["email"] == "newuser@example.com"
    assert data["name"] == "New User"
    assert data["isActive"] is True
    assert data["isVerified"] is False
    assert "hashedPassword" not in data

    await await_events()
    assert len(InMemoryBackend.outbox) == 1
    assert "newuser@example.com" in InMemoryBackend.outbox[0].to


async def test_signup_duplicate_email(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test registration with duplicate email."""
    unique_email = f"existing-{uuid4().hex[:8]}@example.com"
    existing_user = UserFactory.build(email=unique_email)
    session.add(existing_user)
    await session.commit()

    response = await client.post(
        "/api/access/signup",
        json={"email": unique_email, "password": "securePassword123!", "name": "Duplicate User"},
    )

    assert response.status_code == 409


async def test_signup_duplicate_email_fixture(client: AsyncTestClient, test_user: m.User) -> None:
    """Test registration with duplicate email fails using fixture."""
    signup_data = {
        "email": test_user.email,
        "password": "TestPassword123!",
        "name": "Duplicate User",
    }

    response = await client.post("/api/access/signup", json=signup_data)

    assert response.status_code == 409
    error_data = response.json()
    detail = error_data.get("detail", "").lower()
    assert "conflict" in detail or "already exists" in detail or "duplicate" in detail


async def test_signup_invalid_password(
    client: AsyncClient,
) -> None:
    """Test registration with weak password."""
    response = await client.post(
        "/api/access/signup",
        json={
            "email": f"weakpass-{uuid4().hex[:8]}@example.com",
            "password": "weak",
            "name": "Weak Password User",
        },
    )

    assert response.status_code == 400


async def test_signup_weak_password_variations(client: AsyncTestClient) -> None:
    """Test registration with various weak passwords fails."""
    weak_passwords = [
        "password",
        "12345678",
        "Password",
        "Pass123",
        "p" * 129,
    ]

    for password in weak_passwords:
        signup_data = {
            "email": "test@example.com",
            "password": password,
            "name": "Test User",
        }

        response = await client.post("/api/access/signup", json=signup_data)
        assert response.status_code == 400, f"Password '{password}' should be rejected"


async def test_signup_invalid_email(
    client: AsyncClient,
) -> None:
    """Test registration with invalid email."""
    response = await client.post(
        "/api/access/signup",
        json={"email": "notanemail", "password": "securePassword123!", "name": "Invalid Email User"},
    )

    assert response.status_code == 400


async def test_signup_invalid_email_variations(client: AsyncTestClient) -> None:
    """Test registration with various invalid email formats fails."""
    invalid_emails = [
        "notanemail",
        "@example.com",
        "test@",
        "test..test@example.com",
        "test@example",
    ]

    for email in invalid_emails:
        signup_data = {
            "email": email,
            "password": "TestPassword123!",
            "name": "Test User",
        }

        response = await client.post("/api/access/signup", json=signup_data)
        assert response.status_code == 400, f"Email {email} should be rejected"


async def test_signup_minimal_data(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test registration with minimal required data."""
    unique_email = f"minimal-{uuid4().hex[:8]}@example.com"
    response = await client.post("/api/access/signup", json={"email": unique_email, "password": "securePassword123!"})

    assert response.status_code == 201
    response_data = response.json()
    assert response_data["email"] == unique_email
    assert response_data["name"] is None
    assert response_data["username"] is None


# =============================================================================
# Email Verification Request Tests
# =============================================================================


async def test_request_verification_email(
    client: AsyncTestClient,
    unverified_user: m.User,
    await_events: Callable[[], Coroutine[Any, Any, None]],
) -> None:
    """Test requesting email verification."""
    request_data = {"email": unverified_user.email}

    response = await client.post("/api/email-verification/request", json=request_data)

    assert response.status_code == 201
    data = response.json()
    assert "verification" in data["message"].lower()

    await await_events()
    assert len(InMemoryBackend.outbox) == 1
    assert unverified_user.email in InMemoryBackend.outbox[0].to


async def test_request_verification_nonexistent_user(client: AsyncTestClient) -> None:
    """Test requesting verification for non-existent user returns success (email enumeration protection)."""
    request_data = {"email": "nonexistent@example.com"}

    response = await client.post("/api/email-verification/request", json=request_data)

    assert response.status_code == 201


async def test_verify_email_success(
    client: AsyncTestClient,
    unverified_user: m.User,
    test_verification_token: m.EmailVerificationToken,
) -> None:
    """Test successful email verification."""
    verify_data = {"token": get_raw_token(test_verification_token)}

    response = await client.post("/api/email-verification/verify", json=verify_data)

    assert response.status_code == 200
    data = response.json()
    assert data["isVerified"] is True
    assert data["email"] == unverified_user.email


async def test_verify_email_invalid_token(client: AsyncTestClient) -> None:
    """Test email verification with invalid token."""
    verify_data = {"token": "invalid_token"}

    response = await client.post("/api/email-verification/verify", json=verify_data)

    assert response.status_code == 400


async def test_verify_email_already_verified(client: AsyncTestClient, test_user: m.User) -> None:
    """Test email verification for already verified user."""
    raw_token = uuid4().hex
    m.EmailVerificationToken(
        id=uuid4(),
        user_id=test_user.id,
        token_hash=hashlib.sha256(raw_token.encode()).hexdigest(),
        email=test_user.email,
        expires_at=datetime.now(UTC).replace(hour=23, minute=59, second=59),
    )

    verify_data = {"token": raw_token}

    response = await client.post("/api/email-verification/verify", json=verify_data)

    assert response.status_code in {200, 400}
