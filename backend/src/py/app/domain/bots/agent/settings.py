"""Sprinty agent runtime settings — DB-backed model configuration (2026-10).

Superusers configure Sprinty's LLM at runtime (no redeploy) through
`/api/admin/agent/sprinty`: an OpenAI-compatible endpoint (base URL +
API key + model) plus tool governance (allow / deny lists). Values live
in the `system_setting` store under ``sprinty_agent``; ANY unset field
falls back to the environment (``SPRINTY_LLM_*``), so the env remains a
working zero-config default and the UI only overrides what it sets.

Precedence: DB setting > environment > built-in default.

The `api_key` is stored in the setting payload (the system_setting table
is superuser-managed and audited) and NEVER returned by the GET — the
masked form (`has_api_key` + last-4) is what the UI sees; an omitted
api_key on PUT keeps the stored one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.domain.bots.agent.config import AgentConfig, load_agent_config
from app.domain.bots.agent.danger import (
    WEB_LEVELS,
    _clean_list,
    load_danger_config,
)
from app.domain.bots.agent.skills import active_skill_names

SPRINTY_AGENT_SETTING_KEY = "sprinty_agent"

#: Fields the PUT accepts (api_key write-only; masked on read).
EDITABLE_FIELDS = (
    "enabled",
    "provider",
    "base_url",
    "api_key",
    "model",
    "temperature",
    "max_iterations",
    "allowed_tools",
    "denied_tools",
    # danger zone (2026-11)
    "web_access",
    "web_allowed_domains",
    "web_denied_domains",
    "web_allow_private_addresses",
    "web_max_response_chars",
    "web_timeout_s",
    "allow_browser",
    "browser_bin",
    "browser_allowed_commands",
    "allow_scheduling",
)

#: Danger-zone list fields (domain allow/deny, browser commands).
_DANGER_LIST_FIELDS = ("web_allowed_domains", "web_denied_domains", "browser_allowed_commands")

KNOWN_PROVIDERS = ("openai", "anthropic", "none")


@dataclass(slots=True)
class ToolFilter:
    """Tool governance resolved from the setting payload."""

    allowed_tools: list[str] = field(default_factory=list)
    denied_tools: list[str] = field(default_factory=list)


async def get_sprinty_agent_setting(session: AsyncSession) -> dict[str, Any]:
    """The stored sprinty agent payload (``{}`` when unset)."""
    row = await session.scalar(
        select(m.SystemSetting.value).where(m.SystemSetting.key == SPRINTY_AGENT_SETTING_KEY)
    )
    return row if isinstance(row, dict) else {}


def _clean_tool_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    out: list[str] = []
    for v in value:
        if isinstance(v, str) and v.strip():
            name = v.strip()
            if name not in out:
                out.append(name)
    return out


def _mask_key(key: str) -> str:
    return f"••••{key[-4:]}" if len(key) >= 4 else "••••"


async def resolve_sprinty_config(
    session: AsyncSession,
    base_config: AgentConfig | None = None,
) -> tuple[AgentConfig, ToolFilter]:
    """Effective agent config = env overlaid with the DB setting.

    Called inside the run path (a session is already open). The DB wins
    for every field it actually carries; ``enabled: false`` disables the
    agent entirely regardless of the env.
    """
    env = base_config or load_agent_config()
    payload = await get_sprinty_agent_setting(session)
    if not payload:
        return env, ToolFilter()

    provider = payload.get("provider") or env.provider
    if provider not in KNOWN_PROVIDERS:
        provider = env.provider
    api_key = payload.get("api_key") or env.api_key
    base_url = payload.get("base_url") or env.base_url
    model = payload.get("model") or env.model
    if provider == "openai" and not base_url:
        base_url = "https://api.openai.com/v1"

    try:
        temperature = float(payload["temperature"])
    except (KeyError, TypeError, ValueError):
        temperature = env.temperature
    try:
        max_iterations = max(1, int(payload["max_iterations"]))
    except (KeyError, TypeError, ValueError):
        max_iterations = env.max_iterations

    enabled = bool(payload.get("enabled", env.enabled))

    config = AgentConfig(
        enabled=enabled,
        provider=provider,
        base_url=str(base_url).rstrip("/"),
        api_key=str(api_key),
        model=str(model or ""),
        temperature=temperature,
        max_iterations=max_iterations,
        max_output_tokens=env.max_output_tokens,
        timeout_s=env.timeout_s,
        llm_timeout_s=env.llm_timeout_s,
        sql_role=env.sql_role,
    )
    tool_filter = ToolFilter(
        allowed_tools=_clean_tool_list(payload.get("allowed_tools")),
        denied_tools=_clean_tool_list(payload.get("denied_tools")),
    )
    return config, tool_filter


async def get_sprinty_settings_masked(session: AsyncSession) -> dict[str, Any]:
    """What the settings UI sees — the payload with the api_key masked."""
    payload = await get_sprinty_agent_setting(session)
    env = load_agent_config()
    env_danger = load_danger_config()

    def _danger_field(key: str, env_value: Any) -> Any:
        return payload[key] if payload.get(key) not in (None, "") else env_value

    try:
        web_max_chars = max(1000, int(_danger_field("web_max_response_chars", env_danger.web_max_response_chars)))
    except (TypeError, ValueError):
        web_max_chars = env_danger.web_max_response_chars
    try:
        web_timeout = min(120.0, max(2.0, float(_danger_field("web_timeout_s", env_danger.web_timeout_s))))
    except (TypeError, ValueError):
        web_timeout = env_danger.web_timeout_s

    web_access = payload.get("web_access") or env_danger.web_access
    if web_access not in WEB_LEVELS:
        web_access = env_danger.web_access
    danger_view = {
        "web_access": web_access,
        "web_allowed_domains": _clean_list(_danger_field("web_allowed_domains", env_danger.web_allowed_domains)),
        "web_denied_domains": _clean_list(_danger_field("web_denied_domains", env_danger.web_denied_domains)),
        "web_allow_private_addresses": bool(_danger_field("web_allow_private_addresses", env_danger.web_allow_private_addresses)),
        "web_max_response_chars": web_max_chars,
        "web_timeout_s": web_timeout,
        "allow_browser": bool(_danger_field("allow_browser", env_danger.allow_browser)),
        "browser_bin": str(_danger_field("browser_bin", env_danger.browser_bin)),
        "browser_allowed_commands": _clean_list(
            _danger_field("browser_allowed_commands", env_danger.browser_allowed_commands)
        )
        or list(_clean_list(env_danger.browser_allowed_commands)),
        "allow_scheduling": bool(_danger_field("allow_scheduling", env_danger.allow_scheduling)),
    }

    masked = {
        "enabled": bool(payload.get("enabled", env.enabled)),
        "provider": payload.get("provider") or env.provider,
        "base_url": payload.get("base_url") or env.base_url,
        "model": payload.get("model") or env.model,
        "temperature": payload.get("temperature", env.temperature),
        "max_iterations": payload.get("max_iterations", env.max_iterations),
        "allowed_tools": _clean_tool_list(payload.get("allowed_tools")),
        "denied_tools": _clean_tool_list(payload.get("denied_tools")),
        # danger zone (2026-11) — same DB > env precedence
        **danger_view,
        # skills currently injected into the prompt (derived from the switches)
        "active_skills": active_skill_names(danger_view),
        # secrets are write-only — the UI shows presence + a hint
        "has_api_key": bool(payload.get("api_key")) or bool(env.api_key),
        "api_key_hint": _mask_key(payload["api_key"]) if payload.get("api_key") else None,
        "source": "database" if payload else "environment",
    }
    return masked


async def set_sprinty_settings(
    session: AsyncSession,
    patch: dict[str, Any],
    *,
    actor_id: object | None = None,
) -> dict[str, Any]:
    """Upsert the sprinty agent setting (fields absent from the patch keep
    their stored value; ``api_key: null`` clears it). Returns the masked view.
    """
    stored = dict(await get_sprinty_agent_setting(session))
    for field_name in EDITABLE_FIELDS:
        if field_name not in patch:
            continue
        value = patch[field_name]
        if field_name == "temperature":
            try:
                value = float(value)
            except (TypeError, ValueError):
                continue
        elif field_name == "max_iterations":
            try:
                value = max(1, int(value))
            except (TypeError, ValueError):
                continue
        elif field_name in ("allowed_tools", "denied_tools"):
            value = _clean_tool_list(value)
        elif field_name in _DANGER_LIST_FIELDS:
            value = _clean_list(value)
        elif field_name == "web_access":
            value = value if value in WEB_LEVELS else None
        elif field_name in ("web_allow_private_addresses", "allow_browser", "allow_scheduling"):
            value = bool(value)
        elif field_name in ("web_max_response_chars", "web_timeout_s"):
            try:
                value = max(1, int(float(value)))
            except (TypeError, ValueError):
                continue
        elif field_name == "provider":
            value = value if value in KNOWN_PROVIDERS else None
        elif field_name == "enabled":
            value = bool(value)
        elif field_name == "api_key":
            value = (str(value).strip() if value else None) or None
        else:
            value = (str(value).strip() if value else None) or None
        if value in (None, [], "") and field_name not in ("api_key", "enabled"):
            stored.pop(field_name, None)  # empty → fall back to env
        else:
            stored[field_name] = value

    setting = await session.scalar(
        select(m.SystemSetting).where(m.SystemSetting.key == SPRINTY_AGENT_SETTING_KEY)
    )
    if setting is None:
        setting = m.SystemSetting(
            key=SPRINTY_AGENT_SETTING_KEY,
            value=stored,
            description="Sprinty agent model configuration + tool governance (superuser managed).",
        )
        session.add(setting)
    else:
        setting.value = stored
    if actor_id is not None:
        setting.updated_by_id = actor_id  # type: ignore[assignment]
    await session.commit()
    return await get_sprinty_settings_masked(session)
