"""Shared helpers for the access-route test modules."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import pytest

from app.db import models as m

if TYPE_CHECKING:
    from httpx import AsyncClient

pytestmark = [pytest.mark.anyio, pytest.mark.integration, pytest.mark.auth, pytest.mark.endpoints]


async def _login_user(client: AsyncClient, user: m.User, password: str = "testPassword123!") -> str:
    """Helper to login user and return auth token."""
    response = await client.post(
        "/api/access/login",
        data={"username": user.email, "password": password},
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 201
    return cast("str", response.json()["access_token"])
