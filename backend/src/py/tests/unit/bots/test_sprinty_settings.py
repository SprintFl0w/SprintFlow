"""Sprinty agent settings persistence (2026-11-21 regression).

The admin wire contract is camelCase (``CamelizedBaseStruct``), and msgspec
silently DROPS unknown keys — so the settings UI's snake_case body returned
200 while ``api_key``/``base_url``/``max_iterations`` never persisted
(Sprinty came up keyless on multi-host instances). The PATCH now normalizes
BOTH casings; these tests pin that both reach the store and the masked read
never leaks the key.

Sessions are opened INSIDE each test (house style) so connection lifecycle
never crosses event loops.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from app.domain.admin.controllers._agent_settings import _normalize_patch_keys
from app.domain.bots.agent.settings import (
    get_sprinty_agent_setting,
    get_sprinty_settings_masked,
    set_sprinty_settings,
)

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.anyio


async def _save(session: AsyncSession, patch: dict[str, Any]) -> None:
    await set_sprinty_settings(session, patch, actor_id=None)


async def _stored(session: AsyncSession) -> dict[str, Any]:
    return await get_sprinty_agent_setting(session)


async def test_snake_case_patch_stores_api_key(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """The exact body the settings UI used to send — every field persists."""
    async with sessionmaker() as session:
        patch = _normalize_patch_keys(
            {
                "enabled": True,
                "provider": "openai",
                "base_url": "https://vllm.example/v1",
                "api_key": "0xc0d3-api-k3y",
                "model": "qwen3.8-27b",
                "max_iterations": 9,
            }
        )
        await _save(session, patch)
        stored = await _stored(session)
        assert stored["api_key"] == "0xc0d3-api-k3y"
        assert stored["base_url"] == "https://vllm.example/v1"
        assert stored["model"] == "qwen3.8-27b"
        assert stored["max_iterations"] == 9


async def test_camel_case_patch_stores_api_key(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """The documented contract casing must keep working."""
    async with sessionmaker() as session:
        patch = _normalize_patch_keys(
            {
                "enabled": True,
                "provider": "openai",
                "baseUrl": "https://vllm.example/v1",
                "apiKey": "sk-camel",
                "model": "qwen3.8-27b",
                "maxIterations": 7,
            }
        )
        await _save(session, patch)
        stored = await _stored(session)
        assert stored["api_key"] == "sk-camel"
        assert stored["base_url"] == "https://vllm.example/v1"
        assert stored["max_iterations"] == 7


async def test_unknown_keys_are_dropped(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        patch = _normalize_patch_keys({"api_key": "k", "hax": "x", "apiKeyHint": "f"})
        assert "hax" not in patch
        assert "apiKeyHint" not in patch


async def test_masked_read_never_leaks_key(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        await _save(session, {"api_key": "supersecret-key"})
        masked = await get_sprinty_settings_masked(session)
        assert masked["has_api_key"] is True
        assert masked["api_key_hint"] == "••••-key"
        assert "supersecret-key" not in str(masked)


async def test_omitted_key_keeps_stored_value(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        await _save(session, {"api_key": "keep-me", "model": "m1"})
        await _save(session, {"model": "m2"})
        stored = await _stored(session)
        assert stored["api_key"] == "keep-me"
        assert stored["model"] == "m2"


async def test_null_key_clears_to_env_fallback(
    db_cleanup: None, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    async with sessionmaker() as session:
        await _save(session, {"api_key": "clear-me"})
        await _save(session, {"api_key": None})
        # stored key is gone; has_api_key then depends on the LOCAL test env's
        # SPRINTY_LLM_API_KEY (masked read falls back to it) — pin the payload.
        assert (await _stored(session)).get("api_key") is None
        masked = await get_sprinty_settings_masked(session)
        assert masked["api_key_hint"] is None
