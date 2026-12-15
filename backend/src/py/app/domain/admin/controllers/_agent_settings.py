"""Agent settings controller — Sprinty's runtime model configuration.

Superuser-only surface (2026-10): configure the OpenAI-compatible LLM
endpoint Sprinty runs on (base URL / API key / model / temperature) and
govern its tools with allow / deny lists. Stored in the
``system_setting`` store (audited like every admin settings change);
unset fields keep falling back to the environment.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from advanced_alchemy.utils.text import camelize
from litestar import Controller, get, patch
from litestar.di import Provide

from app.db import models as m
from app.domain.accounts.guards import requires_superuser
from app.domain.admin.deps import provide_audit_log_service
from app.domain.admin.schemas._agent import (
    AgentSkillInfo,
    AgentToolInfo,
    SprintyAgentSettings,
)
from app.domain.bots.agent.settings import (
    get_sprinty_settings_masked,
    set_sprinty_settings,
)

if TYPE_CHECKING:
    from litestar import Request
    from litestar.security.jwt import Token
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.domain.admin.services import AuditLogService


def _masked_to_schema(masked: dict[str, Any]) -> SprintyAgentSettings:
    return SprintyAgentSettings(**masked)


#: Every field the PATCH accepts (snake_case attribute names).
_PATCH_FIELDS = (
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


def _normalize_patch_keys(payload: dict[str, Any]) -> dict[str, Any]:
    """Accept BOTH snake_case and camelCase keys (2026-11-21 bug).

    The admin wire contract is camelCase (``CamelizedBaseStruct``), and
    msgspec silently DROPS unknown keys — so a snake_case body (which the
    settings UI was sending) returned 200 while storing none of the
    multi-word fields: ``api_key``/``baseUrl`` vanished on every save and
    Sprinty came up keyless. Normalize here so either casing persists;
    ``set_sprinty_settings`` remains the validator/cleaner.
    """
    out: dict[str, Any] = {}
    for field in _PATCH_FIELDS:
        for alias in (field, camelize(field)):
            if alias in payload:
                out[field] = payload[alias]
                break
    return out


class AgentSettingsController(Controller):
    """Sprinty runtime configuration (superuser)."""

    tags = ["Admin"]
    path = "/api/admin/agent"
    guards = [requires_superuser]
    dependencies = {
        "audit_service": Provide(provide_audit_log_service),
    }

    @get(operation_id="AdminGetAgentSettings", path="/sprinty")
    async def get_sprinty_settings(
        self,
        db_session: AsyncSession,
    ) -> SprintyAgentSettings:
        """Effective Sprinty model configuration (api_key masked)."""
        return _masked_to_schema(await get_sprinty_settings_masked(db_session))

    @patch(operation_id="AdminUpdateAgentSettings", path="/sprinty")
    async def update_sprinty_settings(
        self,
        request: Request[m.User, Token, Any],
        audit_service: AuditLogService,
        db_session: AsyncSession,
        data: dict[str, Any],
    ) -> SprintyAgentSettings:
        """Update Sprinty's model configuration + tool governance (audited).

        Accepts a raw JSON body so BOTH snake_case and camelCase keys
        persist (see ``_normalize_patch_keys``).
        """
        patch = _normalize_patch_keys(data or {})
        masked = await set_sprinty_settings(db_session, patch, actor_id=request.user.id)

        changed = sorted(patch.keys())
        with contextlib.suppress(Exception):  # audit must never break the save
            await audit_service.log_action(
                action="admin.settings.update",
                actor_id=request.user.id,
                actor_email=request.user.email,
                target_type="system_setting",
                target_label="sprinty_agent",
                details={"changes": changed},
                request=request,
            )
        return _masked_to_schema(masked)

    @get(operation_id="AdminGetAgentToolCatalog", path="/tools")
    async def tool_catalog(self, db_session: AsyncSession) -> list[AgentToolInfo]:
        """Every agent tool with its description — the governance checklist.

        Danger-gated tools (web/browser/scheduling) appear only when their
        danger-zone switch is on, matching what the agent actually runs.
        """
        from app.domain.bots.agent.danger import resolve_danger_config
        from app.domain.bots.agent.tools._registry import tool_catalog

        danger = await resolve_danger_config(db_session)
        return [
            AgentToolInfo(**row)
            for row in sorted(tool_catalog(danger), key=lambda r: r["name"])
        ]

    @get(operation_id="AdminGetAgentSkills", path="/skills")
    async def skill_catalog(self, db_session: AsyncSession) -> list[AgentSkillInfo]:
        """Installed agent skill packs + whether each is currently active."""
        from app.domain.bots.agent.danger import resolve_danger_config
        from app.domain.bots.agent.skills import active_skills_for, skill_catalog

        danger = await resolve_danger_config(db_session)
        active = {skill.name for skill in active_skills_for({"web": danger.web_enabled, "browser": danger.allow_browser})}
        return [
            AgentSkillInfo(
                name=skill.name,
                title=skill.title,
                description=skill.description,
                requires=skill.requires,
                active=skill.name in active,
            )
            for skill in sorted(skill_catalog(), key=lambda s: s.name)
        ]
