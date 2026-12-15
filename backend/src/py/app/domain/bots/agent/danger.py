"""Sprinty danger-zone configuration (2026-11).

The capabilities that let the agent reach OUTSIDE SprintFlow — external
web requests (curl-style), a real browser (agent-browser) and the
scheduler (future sends, queued tool/prompt runs) — are OFF by default
and governed here. A superuser flips them at runtime in
Admin → Settings → Sprinty danger zone (stored in the same
``sprinty_agent`` system_setting payload); unset fields fall back to the
environment so a deploy can pre-position them.

Precedence: DB setting > environment > built-in default (same rule as
the model configuration in ``settings.py``).

Fields
------
``web_access``
    ``off`` (default) — no external HTTP from tools at all;
    ``read`` — GET/HEAD only (fetch pages/APIs);
    ``full`` — every method (POST/PUT/PATCH/DELETE — the curl power).
``web_allowed_domains`` / ``web_denied_domains``
    Host suffix allow/deny lists (empty allow-list = every public host);
    deny wins. Matching is case-insensitive on registrable suffixes, so
    ``api.example.com`` allows ``api.example.com`` and its subdomains.
``web_allow_private_addresses``
    SSRF guard: private/loopback/link-local targets are refused unless
    this is set (a superuser intentionally pointing Sprinty at an
    internal host).
``allow_browser``
    Enables the ``browser_run`` tool (vercel-labs/agent-browser CLI).
    The CLI itself must be installed on the host
    (``npm install -g agent-browser && agent-browser install``).
``browser_allowed_commands``
    Subcommand allow-list for ``browser_run`` — defaults to the
    interaction set (open/read/snapshot/click/fill/get/…); the powerful
    ones (``eval``, ``connect``, ``stream``, ``webmcp``, ``mcp``,
    ``trace``, ``profiler``, ``network``, ``install``, ``upgrade``,
    ``chat``) are NOT in the default.
``browser_bin``
    Binary to invoke (default ``agent-browser``; override for npx/pnpm
    installs, e.g. ``npx agent-browser`` needs a list — use a wrapper).
``allow_scheduling``
    Master switch for the scheduler (``schedule_message`` /
    ``schedule_agent_job`` tools + the /api/schedule routes).
``active_skills`` (derived)
    The skill packs currently injected into the system prompt
    (``skills.py``): web access ⇒ ``web-curl``, browser ⇒
    ``web-browser``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

# NOTE: no module-level import of agent.settings here — settings.py imports
# this module (WEB_LEVELS/_clean_list/load_danger_config), so the settings
# lookup is done lazily inside resolve_danger_config to avoid a cycle.

#: web_access levels.
WEB_OFF = "off"
WEB_READ = "read"
WEB_FULL = "full"
WEB_LEVELS = (WEB_OFF, WEB_READ, WEB_FULL)

#: Methods permitted at each level.
WEB_READ_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
WEB_FULL_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"})

#: Default ``browser_run`` subcommand allow-list (interaction set).
DEFAULT_BROWSER_COMMANDS: tuple[str, ...] = (
    "open",
    "goto",
    "navigate",
    "read",
    "snapshot",
    "click",
    "dblclick",
    "fill",
    "type",
    "press",
    "key",
    "keyboard",
    "hover",
    "select",
    "check",
    "uncheck",
    "scroll",
    "scrollintoview",
    "scrollinto",
    "drag",
    "wait",
    "get",
    "find",
    "is",
    "screenshot",
    "tab",
    "frame",
    "dialog",
    "set",
    "cookies",
    "storage",
    "close",
    "batch",
    "diff",
    "mouse",
)

def _env_bool(*names: str, default: bool = False) -> bool:
    for name in names:
        value = os.getenv(name)
        if value is not None and value.strip():
            return value.strip().lower() not in ("0", "false", "no", "off")
    return default


def _env_str(*names: str, default: str = "") -> str:
    for name in names:
        value = os.getenv(name)
        if value and value.strip():
            return value.strip()
    return default


def _clean_list(value: Any) -> list[str]:
    """Lower-cased, de-duplicated domain/command list from any input."""
    if not isinstance(value, (list, tuple)):
        if isinstance(value, str) and value.strip():
            value = [part.strip() for part in value.replace(",", " ").split()]
        else:
            return []
    out: list[str] = []
    for item in value:
        if not isinstance(item, str):
            continue
        name = item.strip().lower().lstrip(".")
        if name and name not in out:
            out.append(name)
    return out


@dataclass(frozen=True, slots=True)
class DangerConfig:
    """Effective danger-zone capabilities for one agent run."""

    web_access: str = WEB_OFF
    web_allowed_domains: list[str] = field(default_factory=list)
    web_denied_domains: list[str] = field(default_factory=list)
    web_allow_private_addresses: bool = False
    web_max_response_chars: int = 20000
    web_timeout_s: float = 20.0
    allow_browser: bool = False
    browser_bin: str = "agent-browser"
    browser_allowed_commands: list[str] = field(
        default_factory=lambda: list(DEFAULT_BROWSER_COMMANDS)
    )
    allow_scheduling: bool = True

    @property
    def web_enabled(self) -> bool:
        return self.web_access in (WEB_READ, WEB_FULL)

    def web_method_allowed(self, method: str) -> bool:
        method = (method or "GET").upper()
        if self.web_access == WEB_FULL:
            return method in WEB_FULL_METHODS
        if self.web_access == WEB_READ:
            return method in WEB_READ_METHODS
        return False

    def domain_allowed(self, host: str) -> bool:
        """Deny-list then allow-list on registrable suffixes (case-insensitive).

        ``api.example.com`` matches an allow entry of ``example.com`` and an
        exact ``api.example.com``; an entry ``bad.com`` denies
        ``sub.bad.com`` too. An empty allow-list means every host passes
        (the deny-list still wins).
        """
        host = (host or "").strip().lower().rstrip(".")
        if not host:
            return False
        for denied in self.web_denied_domains:
            if host == denied or host.endswith(f".{denied}"):
                return False
        if not self.web_allowed_domains:
            return True
        return any(host == allowed or host.endswith(f".{allowed}") for allowed in self.web_allowed_domains)


def load_danger_config() -> DangerConfig:
    """Env-only danger-zone defaults (no DB session needed)."""
    web_access = _env_str("SPRINTY_WEB_ACCESS", default=WEB_OFF).lower()
    if web_access not in WEB_LEVELS:
        web_access = WEB_OFF
    try:
        max_chars = max(1000, int(_env_str("SPRINTY_WEB_MAX_CHARS", default="20000")))
    except ValueError:
        max_chars = 20000
    try:
        timeout_s = min(120.0, max(2.0, float(_env_str("SPRINTY_WEB_TIMEOUT_S", default="20"))))
    except ValueError:
        timeout_s = 20.0
    browser_commands = _clean_list(_env_str("SPRINTY_BROWSER_COMMANDS", default="").split(",")) if _env_str(
        "SPRINTY_BROWSER_COMMANDS", default=""
    ) else list(DEFAULT_BROWSER_COMMANDS)
    return DangerConfig(
        web_access=web_access,
        web_allowed_domains=_clean_list(_env_str("SPRINTY_WEB_ALLOWED_DOMAINS", default="").split(",")),
        web_denied_domains=_clean_list(_env_str("SPRINTY_WEB_DENIED_DOMAINS", default="").split(",")),
        web_allow_private_addresses=_env_bool("SPRINTY_WEB_ALLOW_PRIVATE"),
        web_max_response_chars=max_chars,
        web_timeout_s=timeout_s,
        allow_browser=_env_bool("SPRINTY_ALLOW_BROWSER"),
        browser_bin=_env_str("AGENT_BROWSER_BIN", default="agent-browser"),
        browser_allowed_commands=browser_commands,
        allow_scheduling=_env_bool("SPRINTY_ALLOW_SCHEDULING", default=True),
    )


def _payload_get(payload: dict[str, Any], key: str, env_name: str, default: Any) -> Any:
    """DB value when the key is present, else the env value."""
    if key in payload and payload[key] not in (None, ""):
        return payload[key]
    return os.getenv(env_name, default)


async def resolve_danger_config(session: Any) -> DangerConfig:
    """Effective danger zone = env overlaid with the sprinty_agent payload."""
    env = load_danger_config()
    try:
        from app.domain.bots.agent.settings import get_sprinty_agent_setting

        payload = await get_sprinty_agent_setting(session)
    except Exception:  # noqa: BLE001 — config must never kill a run
        return env
    if not payload:
        return env

    web_access = str(_payload_get(payload, "web_access", "SPRINTY_WEB_ACCESS", env.web_access)).lower()
    if web_access not in WEB_LEVELS:
        web_access = env.web_access

    try:
        max_chars = max(1000, int(_payload_get(payload, "web_max_response_chars", "SPRINTY_WEB_MAX_CHARS", env.web_max_response_chars)))
    except (TypeError, ValueError):
        max_chars = env.web_max_response_chars
    try:
        timeout_s = min(120.0, max(2.0, float(_payload_get(payload, "web_timeout_s", "SPRINTY_WEB_TIMEOUT_S", env.web_timeout_s))))
    except (TypeError, ValueError):
        timeout_s = env.web_timeout_s

    allowed = payload.get("web_allowed_domains")
    if allowed is None:
        allowed = env.web_allowed_domains
    denied = payload.get("web_denied_domains")
    if denied is None:
        denied = env.web_denied_domains

    browser_commands = payload.get("browser_allowed_commands")
    if browser_commands is None:
        browser_commands = env.browser_allowed_commands

    return DangerConfig(
        web_access=web_access,
        web_allowed_domains=_clean_list(allowed),
        web_denied_domains=_clean_list(denied),
        web_allow_private_addresses=bool(
            _payload_get(payload, "web_allow_private_addresses", "SPRINTY_WEB_ALLOW_PRIVATE", env.web_allow_private_addresses)
        ),
        web_max_response_chars=max_chars,
        web_timeout_s=timeout_s,
        allow_browser=bool(_payload_get(payload, "allow_browser", "SPRINTY_ALLOW_BROWSER", env.allow_browser)),
        browser_bin=str(_payload_get(payload, "browser_bin", "AGENT_BROWSER_BIN", env.browser_bin)) or "agent-browser",
        browser_allowed_commands=_clean_list(browser_commands) or list(DEFAULT_BROWSER_COMMANDS),
        allow_scheduling=bool(
            _payload_get(payload, "allow_scheduling", "SPRINTY_ALLOW_SCHEDULING", env.allow_scheduling)
        ),
    )
