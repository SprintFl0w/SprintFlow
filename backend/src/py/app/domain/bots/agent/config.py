"""Sprinty agent configuration — LLM provider settings from the environment.

All settings come from environment variables (``backend/.env`` works — the
app loads it at startup). Nothing is hard-coded; with no key configured the
agent falls back to a deterministic offline mode (slash commands + search)
instead of failing.

Supported providers:

- ``openai``            — OpenAI Chat Completions (also works with any
                          OpenAI-compatible server: Groq, DeepSeek, Together,
                          LM Studio, Ollama's OpenAI shim, vLLM, …)
- ``anthropic``         — Anthropic Messages API (Claude)
- ``none`` (implicit)   — no key found → offline fallback agent

Environment variables:

=================================  ==============================================
Variable                           Meaning
=================================  ==============================================
SPRINTY_LLM_PROVIDER               ``openai`` | ``anthropic`` | ``none``
SPRINTY_LLM_BASE_URL               API base (OpenAI-compatible servers)
SPRINTY_LLM_API_KEY                API key (or OPENAI_API_KEY / ANTHROPIC_API_KEY)
SPRINTY_LLM_MODEL                  Model id, e.g. ``gpt-4o-mini`` / ``claude-sonnet``
SPRINTY_LLM_TEMPERATURE            Sampling temperature (default 0.3)
SPRINTY_LLM_MAX_ITERATIONS         Tool-calling rounds per request (default 12)
SPRINTY_LLM_MAX_OUTPUT_TOKENS      Max completion tokens per LLM call (default
                                   40960 = 10× the original 4096). ``0`` omits
                                   the field on OpenAI-compatible calls (the
                                   server default applies); Anthropic always
                                   needs a number and falls back to 40960.
SPRINTY_LLM_TIMEOUT_S              Per-LLM-request HTTP timeout in seconds
                                   (default 0 = **no limit** — long generations
                                   and slow local vLLM endpoints are fine)
SPRINTY_AGENT_TIMEOUT_S            Whole-run cap in seconds (default 0 = **no
                                   limit**; set e.g. ``300`` to restore a cap)
SPRINTY_SQL_ROLE                   Non-superuser Postgres role the
                                   ``query_database`` tool switches to with
                                   ``SET LOCAL ROLE`` before running SQL
                                   (default ``sprinty_readonly``; empty string
                                   disables the guard). Provision it with
                                   ``backend/scripts/create_sprinty_readonly_role.py``.
SPRINTY_AGENT_ENABLED              Set ``false`` to disable the agent entirely

NOTE (2026-12-07, user mandate): the agent ALWAYS runs as an SAQ background
job on the ``background-tasks`` queue — there is NO in-process option. If
redis/the queue is unreachable at dispatch time the run degrades to the
legacy in-process task so a redis blip cannot silently kill replies, but
that is failure handling, not a configuration choice.
=================================  ==============================================
"""

from __future__ import annotations

import os
from dataclasses import dataclass


def _env(*names: str, default: str = "") -> str:
    """First non-empty value among ``names`` (``.env`` is loaded by the app)."""
    for name in names:
        value = os.getenv(name)
        if value:
            return value.strip()
    return default


@dataclass(frozen=True, slots=True)
class AgentConfig:
    """Runtime configuration for the Sprinty agent."""

    enabled: bool
    provider: str  # "openai" | "anthropic" | "none"
    base_url: str
    api_key: str
    model: str
    temperature: float
    max_iterations: int
    max_output_tokens: int  # per-LLM-call completion cap; 0 = omit (OpenAI) / 40960 fallback (Anthropic)
    timeout_s: float  # whole-run cap; 0 = unlimited
    llm_timeout_s: float  # per-LLM-request HTTP timeout; 0 = unlimited
    sql_role: str  # non-superuser role for query_database ("SET LOCAL ROLE"); "" disables

    @property
    def llm_configured(self) -> bool:
        """True when a real LLM backend can be called."""
        return self.provider in ("openai", "anthropic") and bool(self.api_key)

    @property
    def has_run_cap(self) -> bool:
        """True when a whole-run timeout cap is configured."""
        return self.timeout_s > 0


def load_agent_config() -> AgentConfig:
    """Resolve agent settings from the environment."""
    enabled = _env("SPRINTY_AGENT_ENABLED", default="true").lower() not in (
        "0",
        "false",
        "no",
        "off",
    )

    anthropic_key = _env("SPRINTY_LLM_API_KEY", "ANTHROPIC_API_KEY")
    openai_key = _env("SPRINTY_LLM_API_KEY", "OPENAI_API_KEY")

    provider = _env("SPRINTY_LLM_PROVIDER", default="").lower()
    if provider in ("none", "off", "disabled"):
        provider = "none"
    elif not provider:
        # Auto-detect from whichever key is present.
        if anthropic_key:
            provider = "anthropic"
        elif openai_key:
            provider = "openai"
        else:
            provider = "none"

    if provider == "anthropic":
        api_key = anthropic_key
        base_url = _env("SPRINTY_LLM_BASE_URL", default="https://api.anthropic.com")
        model = _env("SPRINTY_LLM_MODEL", default="claude-3-5-sonnet-latest")
    elif provider == "openai":
        api_key = openai_key
        base_url = _env("SPRINTY_LLM_BASE_URL", default="https://api.openai.com/v1")
        model = _env("SPRINTY_LLM_MODEL", default="gpt-4o-mini")
    else:
        api_key = ""
        base_url = ""
        model = ""

    try:
        temperature = float(_env("SPRINTY_LLM_TEMPERATURE", default="0.3"))
    except ValueError:
        temperature = 0.3
    try:
        max_iterations = max(1, int(_env("SPRINTY_LLM_MAX_ITERATIONS", default="12")))
    except ValueError:
        max_iterations = 12

    # 10× output budget (2026-10): default 40960 completion tokens per LLM
    # call; 0 omits the field on OpenAI-compatible calls (server default).
    try:
        max_output_tokens = int(_env("SPRINTY_LLM_MAX_OUTPUT_TOKENS", default="40960"))
    except ValueError:
        max_output_tokens = 40960

    # 0 = NO LIMIT (the default): LLM calls and whole agent runs are allowed
    # to take as long as the model needs — big prompts, slow local vLLM
    # endpoints and long tool loops are all fine. Set the env vars to a
    # positive number of seconds to restore a cap.
    try:
        llm_timeout_s = float(_env("SPRINTY_LLM_TIMEOUT_S", default="0"))
    except ValueError:
        llm_timeout_s = 0.0
    try:
        timeout_s = float(_env("SPRINTY_AGENT_TIMEOUT_S", default="0"))
    except ValueError:
        timeout_s = 0.0

    sql_role = _env("SPRINTY_SQL_ROLE", default="sprinty_readonly")

    return AgentConfig(
        enabled=enabled,
        provider=provider,
        base_url=base_url.rstrip("/"),
        api_key=api_key,
        model=model,
        temperature=temperature,
        max_iterations=max_iterations,
        max_output_tokens=max_output_tokens,
        timeout_s=timeout_s,
        llm_timeout_s=llm_timeout_s,
        sql_role=sql_role,
    )
