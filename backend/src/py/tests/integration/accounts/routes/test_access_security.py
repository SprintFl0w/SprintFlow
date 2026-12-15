"""Access-route tests: security + validation (split from the former test_access.py monolith)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from _access_helpers import _login_user
from litestar_email import InMemoryBackend
from sqlalchemy import select

from app.db import models as m
from app.lib.crypt import get_password_hash
from tests.factories import PasswordResetTokenFactory, UserFactory

if TYPE_CHECKING:
    from collections.abc import Callable

    from httpx import AsyncClient
    from litestar.testing import AsyncTestClient
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = [pytest.mark.anyio, pytest.mark.integration, pytest.mark.auth, pytest.mark.endpoints]


@pytest.fixture(autouse=True)
def clear_email_outbox() -> None:
    """Clear email outbox before each test."""
    InMemoryBackend.clear()


# =============================================================================
# Security Tests
# =============================================================================


async def test_sql_injection_protection(client: AsyncTestClient) -> None:
    """Test that SQL injection attempts are blocked."""
    sql_injection_attempts = [
        "test'; DROP TABLE users; --@example.com",
        "test@example.com'; INSERT INTO users VALUES ('hacker'); --",
        "test@example.com' OR '1'='1",
    ]

    for malicious_email in sql_injection_attempts:
        signup_data = {
            "email": malicious_email,
            "password": "TestPassword123!",
            "name": "Test User",
        }

        response = await client.post("/api/access/signup", json=signup_data)
        assert response.status_code in {400, 409}, f"SQL injection attempt should be blocked: {malicious_email}"


async def test_sql_injection_in_login(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test SQL injection attempts in login endpoint."""
    unique_email = f"valid-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("testPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.commit()

    sql_injection_attempts = [
        "admin@example.com' OR '1'='1",
        "admin@example.com'; DROP TABLE user_account; --",
        "admin@example.com' UNION SELECT * FROM user_account --",
        "admin@example.com' OR 1=1 --",
        "admin'; EXEC master..xp_cmdshell 'ping google.com'--",
    ]

    for injection_attempt in sql_injection_attempts:
        response = await client.post(
            "/api/access/login",
            data={"username": injection_attempt, "password": "anyPassword"},
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert response.status_code in [400, 403], (
            f"SQL injection attempt should be safely handled: {injection_attempt}"
        )


async def test_xss_protection(client: AsyncTestClient) -> None:
    """Test XSS protection in user inputs."""
    xss_attempts = [
        "<script>alert('xss')</script>",
        "javascript:alert('xss')",
        "<img src=x onerror=alert('xss')>",
        "' OR 1=1 --",
    ]

    for xss_payload in xss_attempts:
        signup_data = {
            "email": "test@example.com",
            "password": "TestPassword123!",
            "name": xss_payload,
        }

        response = await client.post("/api/access/signup", json=signup_data)

        if response.status_code == 201:
            user_data = response.json()
            assert xss_payload not in user_data["name"] or response.status_code == 400


async def test_jwt_token_validation(
    client: AsyncClient,
) -> None:
    """Test JWT token validation and security."""
    response = await client.get("/api/me", headers={"Authorization": "Bearer invalid-token"})
    assert response.status_code == 401

    response = await client.get("/api/me", headers={"Authorization": "Bearer not.a.jwt"})
    assert response.status_code == 401

    response = await client.get("/api/me")
    assert response.status_code == 401

    response = await client.get("/api/me", headers={"Authorization": "Basic dGVzdDp0ZXN0"})
    assert response.status_code == 401


async def test_sensitive_data_exposure(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test that sensitive data is not exposed in responses."""
    unique_email = f"sensitive-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("testPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.commit()

    token = await _login_user(client, user)

    response = await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200

    response_data = response.json()
    response_text = response.text.lower()

    assert "password" not in response_data
    assert "hashed_password" not in response_data
    assert "hashedpassword" not in response_text
    assert "secret" not in response_text


async def test_error_message_security(
    client: AsyncClient,
) -> None:
    """Test that error messages don't leak sensitive information."""
    response = await client.post(
        "/api/access/login",
        data={"username": "nonexistent@example.com", "password": "anyPassword"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )

    assert response.status_code in [401, 403]
    error_text = response.text.lower()
    assert "does not exist" not in error_text
    assert "invalid" in error_text or "forbidden" in error_text or "not found" in error_text

    response = await client.post("/api/access/forgot-password", json={"email": "nonexistent@example.com"})

    assert response.status_code == 201
    response_data = response.json()
    assert "if the email exists" in response_data["message"].lower()


async def test_unauthorized_access_prevention(
    client: AsyncClient,
) -> None:
    """Test that unauthorized access is properly prevented."""
    protected_endpoints = [
        ("GET", "/api/me"),
        ("PATCH", "/api/me"),
        ("PATCH", "/api/me/password"),
        ("GET", "/api/teams"),
        ("POST", "/api/teams"),
    ]

    for method, endpoint in protected_endpoints:
        payload: dict[str, Any] | None = {} if method in {"POST", "PATCH"} else None
        if payload is None:
            response = await client.request(method, endpoint)
        else:
            response = await client.request(method, endpoint, json=payload)

        assert response.status_code in [401, 403], f"{method} {endpoint} should require authentication"


async def test_inactive_user_access_denial(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test that inactive users cannot access protected resources."""
    unique_email = f"inactive-{uuid4().hex[:8]}@example.com"
    inactive_user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("testPassword123!"),
        is_active=False,
        is_verified=True,
    )
    session.add(inactive_user)
    await session.commit()

    response = await client.post(
        "/api/access/login",
        data={"username": unique_email, "password": "testPassword123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code in [401, 403]


async def test_superuser_access_control(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test superuser-only endpoint access control."""
    regular_email = f"regular-{uuid4().hex[:8]}@example.com"
    regular_user = UserFactory.build(
        email=regular_email,
        hashed_password=await get_password_hash("testPassword123!"),
        is_active=True,
        is_verified=True,
        is_superuser=False,
    )

    super_email = f"super-{uuid4().hex[:8]}@example.com"
    super_user = UserFactory.build(
        email=super_email,
        hashed_password=await get_password_hash("testPassword123!"),
        is_active=True,
        is_verified=True,
        is_superuser=True,
    )

    session.add_all([regular_user, super_user])
    await session.commit()

    regular_token = await _login_user(client, regular_user)
    response = await client.get(
        "/api/users",
        headers={"Authorization": f"Bearer {regular_token}"},
    )
    assert response.status_code == 403

    super_token = await _login_user(client, super_user)
    response = await client.get("/api/users", headers={"Authorization": f"Bearer {super_token}"})
    assert response.status_code == 200


async def test_security_headers_present(
    client: AsyncClient,
) -> None:
    """Test that important security headers are present."""
    response = await client.get("/api/access/logout")

    headers = response.headers

    security_header_checks: list[Callable[[Any], bool]] = [
        lambda h: "content-type" in h,
        lambda h: "access-control-allow-origin" not in h or h["access-control-allow-origin"] != "*",
    ]

    for check in security_header_checks:
        assert check(headers), f"Security header check failed for headers: {dict(headers)}"


# =============================================================================
# Validation Tests
# =============================================================================


async def test_email_validation_registration(
    client: AsyncClient,
) -> None:
    """Test email validation in user registration."""
    invalid_emails = [
        "notanemail",
        "missing@domain",
        "@missinglocal.com",
        "spaces in@email.com",
        "double..dot@email.com",
        "toolong" + "x" * 250 + "@example.com",
    ]

    for invalid_email in invalid_emails:
        response = await client.post(
            "/api/access/signup",
            json={"email": invalid_email, "password": "securePassword123!", "name": "Test User"},
        )
        assert response.status_code == 400, f"Email {invalid_email} should be invalid"


async def test_password_strength_validation(
    client: AsyncClient,
) -> None:
    """Test password strength validation."""
    weak_passwords = [
        "weak",
        "password",
        "PASSWORD",
        "12345678",
        "Password123",
        "p@ssw0rd",
        "",
        "   ",
    ]

    for weak_password in weak_passwords:
        response = await client.post(
            "/api/access/signup",
            json={"email": f"user-{uuid4().hex[:8]}@example.com", "password": weak_password, "name": "Test User"},
        )
        assert response.status_code == 400, f"Password '{weak_password}' should be invalid"


async def test_username_validation(
    client: AsyncClient,
) -> None:
    """Test username validation."""
    invalid_usernames = [
        "us",
        "a" * 31,
        "user name",
        "user@name",
        "user.name",
        ".username",
        "-user",
        "_user",
    ]

    for invalid_username in invalid_usernames:
        response = await client.post(
            "/api/access/signup",
            json={
                "email": f"user-{uuid4().hex[:8]}@example.com",
                "password": "securePassword123!",
                "name": "Test User",
                "username": invalid_username,
            },
        )
        assert response.status_code == 400, f"Username '{invalid_username}' should be invalid"


async def test_name_validation(
    client: AsyncClient,
) -> None:
    """Test name validation."""
    invalid_names = [
        "",
        "A" * 101,
        "Name123",
        "Name@User",
        "   ",
        "Name<script>",
    ]

    for invalid_name in invalid_names:
        response = await client.post(
            "/api/access/signup",
            json={
                "email": f"user-{uuid4().hex[:8]}@example.com",
                "password": "securePassword123!",
                "name": invalid_name,
            },
        )
        assert response.status_code == 400, f"Name '{invalid_name}' should be invalid"


async def test_json_payload_validation(
    client: AsyncClient,
) -> None:
    """Test JSON payload validation."""
    response = await client.post(
        "/api/access/signup", content="not-json-data", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 400

    response = await client.post(
        "/api/access/signup",
        json={"email": f"user-{uuid4().hex[:8]}@example.com"},
    )
    assert response.status_code == 400

    response = await client.post(
        "/api/access/signup",
        json={
            "email": f"user-{uuid4().hex[:8]}@example.com",
            "password": "securePassword123!",
            "unexpected_field": "should_be_ignored",
        },
    )
    assert response.status_code in [201, 400, 422]


# =============================================================================
# Complete Flow Tests
# =============================================================================


async def test_complete_registration_and_login_flow(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test complete user registration and login workflow."""
    unique_email = f"complete-{uuid4().hex[:8]}@example.com"
    response = await client.post(
        "/api/access/signup",
        json={"email": unique_email, "password": "securePassword123!", "name": "Complete User"},
    )
    assert response.status_code == 201
    user_data = response.json()
    assert user_data["isVerified"] is False

    result = await session.execute(select(m.User).where(m.User.email == unique_email))
    user = result.scalar_one()

    user.is_verified = True
    await session.commit()

    response = await client.post(
        "/api/access/login",
        data={"username": unique_email, "password": "securePassword123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 201
    token_data = response.json()
    token = token_data["access_token"]

    response = await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    profile_data = response.json()
    assert profile_data["email"] == unique_email
    assert profile_data["name"] == "Complete User"


async def test_complete_password_reset_flow(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test complete password reset workflow."""
    unique_email = f"resetflow-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(
        email=unique_email,
        hashed_password=await get_password_hash("oldPassword123!"),
        is_active=True,
        is_verified=True,
    )
    session.add(user)
    await session.commit()

    response = await client.post(
        "/api/access/login",
        data={"username": unique_email, "password": "oldPassword123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 201

    raw_token = uuid4().hex + uuid4().hex
    reset_token = PasswordResetTokenFactory.build(
        user_id=user.id,
        raw_token=raw_token,
        expires_at=datetime.now(UTC).replace(hour=23, minute=59, second=59),
    )
    session.add(reset_token)
    await session.commit()

    response = await client.get("/api/access/reset-password", params={"token": raw_token})
    assert response.status_code == 200
    assert response.json()["valid"] is True

    response = await client.post(
        "/api/access/reset-password",
        json={
            "token": raw_token,
            "password": "newPassword123!",
            "password_confirm": "newPassword123!",
        },
    )
    assert response.status_code == 201

    response = await client.post(
        "/api/access/login",
        data={"username": unique_email, "password": "newPassword123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 201

    response = await client.post(
        "/api/access/login",
        data={"username": unique_email, "password": "oldPassword123!"},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 403
