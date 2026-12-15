"""Agent settings schemas (Sprinty model configuration + tool governance)."""

from __future__ import annotations

import msgspec

from app.lib.schema import CamelizedBaseStruct


class SprintyAgentSettings(CamelizedBaseStruct, kw_only=True):
    """Effective Sprinty model configuration (masked) — camelCase on the wire.

    ``source`` reports where the effective values come from ("database"
    when a superuser saved overrides, "environment" otherwise); ``apiKey``
    is write-only — the read carries ``hasApiKey``/``apiKeyHint`` instead.
    """

    enabled: bool = True
    provider: str = "openai"
    base_url: str = ""
    model: str = ""
    temperature: float = 0.3
    max_iterations: int = 12
    allowed_tools: list[str] = msgspec.field(default_factory=list)
    denied_tools: list[str] = msgspec.field(default_factory=list)
    # danger zone (2026-11) — external web / browser / scheduling switches
    web_access: str = "off"
    web_allowed_domains: list[str] = msgspec.field(default_factory=list)
    web_denied_domains: list[str] = msgspec.field(default_factory=list)
    web_allow_private_addresses: bool = False
    web_max_response_chars: int = 20000
    web_timeout_s: float = 20.0
    allow_browser: bool = False
    browser_bin: str = "agent-browser"
    browser_allowed_commands: list[str] = msgspec.field(default_factory=list)
    allow_scheduling: bool = True
    # skills currently injected into the prompt (derived from the switches)
    active_skills: list[str] = msgspec.field(default_factory=list)
    has_api_key: bool = False
    api_key_hint: str | None = None
    source: str = "environment"


class SprintyAgentSettingsUpdate(CamelizedBaseStruct, omit_defaults=True):
    """Partial Sprinty model configuration update (camelCase).

    Omitted fields keep their stored value; ``api_key: null`` clears the
    stored key (falling back to the environment's).
    """

    enabled: bool | msgspec.UnsetType = msgspec.UNSET
    provider: str | msgspec.UnsetType = msgspec.UNSET
    base_url: str | msgspec.UnsetType = msgspec.UNSET
    api_key: str | None | msgspec.UnsetType = msgspec.UNSET
    model: str | msgspec.UnsetType = msgspec.UNSET
    temperature: float | msgspec.UnsetType = msgspec.UNSET
    max_iterations: int | msgspec.UnsetType = msgspec.UNSET
    allowed_tools: list[str] | msgspec.UnsetType = msgspec.UNSET
    denied_tools: list[str] | msgspec.UnsetType = msgspec.UNSET
    # danger zone (2026-11)
    web_access: str | msgspec.UnsetType = msgspec.UNSET
    web_allowed_domains: list[str] | msgspec.UnsetType = msgspec.UNSET
    web_denied_domains: list[str] | msgspec.UnsetType = msgspec.UNSET
    web_allow_private_addresses: bool | msgspec.UnsetType = msgspec.UNSET
    web_max_response_chars: int | msgspec.UnsetType = msgspec.UNSET
    web_timeout_s: float | msgspec.UnsetType = msgspec.UNSET
    allow_browser: bool | msgspec.UnsetType = msgspec.UNSET
    browser_bin: str | msgspec.UnsetType = msgspec.UNSET
    browser_allowed_commands: list[str] | msgspec.UnsetType = msgspec.UNSET
    allow_scheduling: bool | msgspec.UnsetType = msgspec.UNSET


class AgentToolInfo(CamelizedBaseStruct, kw_only=True):
    """One agent tool in the governance catalog."""

    name: str
    description: str
    admin_only: bool = False


class AgentSkillInfo(CamelizedBaseStruct, kw_only=True):
    """One installed agent skill pack (admin UI listing)."""

    name: str
    title: str
    description: str = ""
    requires: str = ""
    active: bool = False
