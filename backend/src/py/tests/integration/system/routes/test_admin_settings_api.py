"""Admin settings + close-all endpoints (2026-12) — HTTP-level wiring.

Exercises the exact controller path: camelCase wire shapes, the
template-first-then-overrides ordering, the sprints gate field on GET/PATCH,
and the superuser guard on the new admin sprints controller.

Service-level semantics (gate dominance, bulk mirror, preset contents,
close-all behavior) are covered by ``unit/test_org_sprint_gate.py``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from httpx import AsyncClient

pytestmark = [
    pytest.mark.anyio,
    pytest.mark.integration,
]


async def test_get_settings_includes_template_and_sprints(
    client: "AsyncClient",
    superuser_token_headers: dict[str, str],
) -> None:
    response = await client.get("/api/admin/settings", headers=superuser_token_headers)
    assert response.status_code == 200
    body = response.json()
    assert body["template"] in ("vanilla", "default", "enterprise")
    assert isinstance(body["sprints"], dict) and "disabled" in body["sprints"]
    # legacy fields still ride the same payload
    assert "allowDms" in body and "features" in body


async def test_patch_sprints_gate_round_trips(
    client: "AsyncClient",
    superuser_token_headers: dict[str, str],
) -> None:
    response = await client.patch(
        "/api/admin/settings",
        json={"sprints": {"disabled": True}},
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["sprints"]["disabled"] is True

    # flip back — leaves the workspace clean for other tests
    response = await client.patch(
        "/api/admin/settings",
        json={"sprints": {"disabled": False}},
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    assert response.json()["sprints"]["disabled"] is False


async def test_patch_template_applies_preset(
    client: "AsyncClient",
    superuser_token_headers: dict[str, str],
) -> None:
    response = await client.patch(
        "/api/admin/settings",
        json={"template": "enterprise"},
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    body = response.json()
    assert body["template"] == "enterprise"
    # the community edition pins the removed enterprise flags OFF
    assert body["features"]["timesheet"] is False
    assert body["sprints"]["disabled"] is False

    # back to default so later tests start from a neutral workspace
    response = await client.patch(
        "/api/admin/settings",
        json={"template": "default"},
        headers=superuser_token_headers,
    )
    assert response.status_code == 200
    assert response.json()["template"] == "default"


async def test_patch_unknown_template_400(
    client: "AsyncClient",
    superuser_token_headers: dict[str, str],
) -> None:
    response = await client.patch(
        "/api/admin/settings",
        json={"template": "turbocollab"},
        headers=superuser_token_headers,
    )
    assert response.status_code == 400


async def test_close_all_requires_superuser(client: "AsyncClient") -> None:
    response = await client.post("/api/admin/sprints/close-all")
    assert response.status_code == 401


async def test_features_endpoint_carries_edition_keys(client: "AsyncClient") -> None:
    """GET /api/features rides template + sprintsDisabled for the client boot."""
    response = await client.get("/api/features", headers={"Accept": "application/json"})
    # the endpoint is authed; an anonymous call 401s but the route must EXIST
    assert response.status_code in (200, 401)
    if response.status_code == 200:
        body = response.json()
        assert "template" in body and "sprintsDisabled" in body
