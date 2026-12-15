"""Access-route tests: password reset (split from the former test_access.py monolith)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import pytest
from litestar_email import InMemoryBackend
from sqlalchemy import select

from app.db import models as m
from app.lib.crypt import get_password_hash
from tests.factories import PasswordResetTokenFactory, UserFactory, get_raw_token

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
# Password Reset Tests
# =============================================================================


async def test_forgot_password_success(
    client: AsyncClient,
    session: AsyncSession,
    await_events: Callable[[], Coroutine[Any, Any, None]],
) -> None:
    """Test successful forgot password request."""
    unique_email = f"reset-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(email=unique_email, is_active=True, is_verified=True)
    session.add(user)
    await session.commit()

    response = await client.post("/api/access/forgot-password", json={"email": unique_email})

    assert response.status_code == 201
    response_data = response.json()
    assert "password reset link has been sent" in response_data["message"]
    assert response_data["expiresInMinutes"] == 60

    await await_events()

    # Refresh the session to see the committed token from the listener
    await session.commit()  # End current transaction
    result = await session.execute(select(m.PasswordResetToken).where(m.PasswordResetToken.user_id == user.id))
    token = result.scalar_one_or_none()
    assert token is not None
    assert token.is_valid is True


async def test_forgot_password_nonexistent_user(
    client: AsyncClient,
) -> None:
    """Test forgot password for non-existent user."""
    response = await client.post("/api/access/forgot-password", json={"email": "nonexistent@example.com"})

    assert response.status_code == 201
    response_data = response.json()
    assert "password reset link has been sent" in response_data["message"]


async def test_forgot_password_inactive_user(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test forgot password for inactive user."""
    unique_email = f"inactive-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(email=unique_email, is_active=False, is_verified=True)
    session.add(user)
    await session.commit()

    response = await client.post("/api/access/forgot-password", json={"email": unique_email})

    assert response.status_code == 201


async def test_request_password_reset_fixture(
    client: AsyncTestClient,
    test_user: m.User,
    await_events: Callable[[], Coroutine[Any, Any, None]],
) -> None:
    """Test requesting password reset with fixture."""
    request_data = {"email": test_user.email}

    response = await client.post("/api/access/forgot-password", json=request_data)

    assert response.status_code in {200, 201}
    await await_events()
    assert len(InMemoryBackend.outbox) == 1
    assert test_user.email in InMemoryBackend.outbox[0].to


async def test_validate_reset_token_success(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test successful reset token validation."""
    user = UserFactory.build()
    session.add(user)
    await session.commit()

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
    response_data = response.json()
    assert response_data["valid"] is True
    assert response_data["userId"] == str(user.id)


async def test_validate_reset_token_invalid(
    client: AsyncClient,
) -> None:
    """Test validation of invalid reset token."""
    response = await client.get(
        "/api/access/reset-password",
        params={"token": "invalid_token_that_is_at_least_32_chars_long"},
    )

    assert response.status_code == 200
    response_data = response.json()
    assert response_data["valid"] is False


async def test_reset_password_success(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test successful password reset."""
    unique_email = f"reset-{uuid4().hex[:8]}@example.com"
    user = UserFactory.build(email=unique_email, hashed_password=await get_password_hash("oldPassword123!"))
    session.add(user)
    await session.commit()

    raw_token = uuid4().hex + uuid4().hex
    reset_token = PasswordResetTokenFactory.build(
        user_id=user.id,
        raw_token=raw_token,
        expires_at=datetime.now(UTC).replace(hour=23, minute=59, second=59),
    )
    session.add(reset_token)
    await session.commit()

    response = await client.post(
        "/api/access/reset-password",
        json={"token": raw_token, "password": "newPassword123!", "password_confirm": "newPassword123!"},
    )

    assert response.status_code == 201
    response_data = response.json()
    assert "successfully reset" in response_data["message"]
    assert response_data["userId"] == str(user.id)

    await session.refresh(reset_token)
    assert reset_token.is_used is True


async def test_reset_password_fixture(
    client: AsyncTestClient,
    test_password_reset_token: m.PasswordResetToken,
) -> None:
    """Test successful password reset with fixture."""
    new_password = "NewSecurePassword123!"
    reset_data = {
        "token": get_raw_token(test_password_reset_token),
        "password": new_password,
        "password_confirm": new_password,
    }

    response = await client.post("/api/access/reset-password", json=reset_data)

    assert response.status_code in {200, 201}
    data = response.json()
    assert data is not None


async def test_reset_password_passwords_mismatch(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test password reset with mismatched passwords."""
    user = UserFactory.build()
    session.add(user)
    await session.commit()

    raw_token = uuid4().hex + uuid4().hex
    reset_token = PasswordResetTokenFactory.build(
        user_id=user.id,
        raw_token=raw_token,
        expires_at=datetime.now(UTC).replace(hour=23, minute=59, second=59),
    )
    session.add(reset_token)
    await session.commit()

    response = await client.post(
        "/api/access/reset-password",
        json={
            "token": raw_token,
            "password": "newPassword123!",
            "password_confirm": "differentPassword123!",
        },
    )

    assert response.status_code == 400
    assert "do not match" in response.text


async def test_reset_password_weak_password(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test password reset with weak password."""
    user = UserFactory.build()
    session.add(user)
    await session.commit()

    raw_token = uuid4().hex + uuid4().hex
    reset_token = PasswordResetTokenFactory.build(
        user_id=user.id,
        raw_token=raw_token,
        expires_at=datetime.now(UTC).replace(hour=23, minute=59, second=59),
    )
    session.add(reset_token)
    await session.commit()

    response = await client.post(
        "/api/access/reset-password",
        json={"token": raw_token, "password": "weak", "password_confirm": "weak"},
    )

    assert response.status_code == 400


async def test_reset_password_invalid_token(
    client: AsyncClient,
) -> None:
    """Test password reset with invalid token."""
    response = await client.post(
        "/api/access/reset-password",
        json={
            "token": "invalid_token_that_is_at_least_32_chars_long",
            "password": "newPassword123!",
            "password_confirm": "newPassword123!",
        },
    )

    assert response.status_code == 400
    assert "Invalid reset token" in response.text


async def test_password_reset_token_single_use(
    client: AsyncClient,
    session: AsyncSession,
) -> None:
    """Test that reset tokens can only be used once."""
    user = UserFactory.build()
    session.add(user)
    await session.commit()

    raw_token = uuid4().hex + uuid4().hex
    reset_token = PasswordResetTokenFactory.build(
        user_id=user.id,
        raw_token=raw_token,
        expires_at=datetime.now(UTC).replace(hour=23, minute=59, second=59),
    )
    session.add(reset_token)
    await session.commit()

    response = await client.post(
        "/api/access/reset-password",
        json={"token": raw_token, "password": "newPassword123!", "password_confirm": "newPassword123!"},
    )
    assert response.status_code == 201

    response = await client.post(
        "/api/access/reset-password",
        json={
            "token": raw_token,
            "password": "anotherPassword123!",
            "password_confirm": "anotherPassword123!",
        },
    )
    assert response.status_code == 400
    assert "already been used" in response.text
