"""Custom GenAI bots — service layer (2026-10).

Superusers and team admins create their own OpenAI-compatible bots: a
`CustomBot` config row (endpoint, encrypted API key, model, system
prompt, tool allow/deny) plus the bot's chat identity — a real
``user_account`` row (``is_bot=True``) that @mentions and DMs resolve
through the normal message paths.

Dispatch lives in `app.domain.bots.agent.service`
(`dispatch_custom_bot_mention`); this module owns CRUD + config build.
"""

from __future__ import annotations

import contextlib
import logging
from typing import Any
from uuid import UUID

from advanced_alchemy.utils.text import slugify
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.domain.bots.agent.config import AgentConfig, load_agent_config

logger = logging.getLogger(__name__)

#: Field names a PATCH may carry (api_key write-only).
EDITABLE_FIELDS = (
    "name",
    "description",
    "base_url",
    "api_key",
    "model",
    "system_prompt",
    "temperature",
    "max_iterations",
    "allowed_tools",
    "denied_tools",
    "enabled",
)


def bot_email(slug: str) -> str:
    """The identity email convention for custom bots."""
    return f"{slug}@bots.sprintflow.app"


async def get_custom_bot(session: AsyncSession, bot_id: UUID | str) -> m.CustomBot | None:
    """One config row (user identity selectinloaded)."""
    return await session.get(m.CustomBot, str(bot_id))


async def get_custom_bot_by_slug(session: AsyncSession, slug: str) -> m.CustomBot | None:
    return (
        await session.execute(select(m.CustomBot).where(m.CustomBot.slug == slug))
    ).scalar_one_or_none()


async def list_custom_bots(session: AsyncSession, *, enabled_only: bool = False) -> list[m.CustomBot]:
    stmt = select(m.CustomBot).order_by(m.CustomBot.created_at)
    if enabled_only:
        stmt = stmt.where(m.CustomBot.enabled.is_(True))
    return list((await session.execute(stmt)).scalars().all())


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


async def _ensure_bot_user(session: AsyncSession, *, slug: str, name: str) -> m.User:
    """Get-or-create the bot's chat identity (is_bot user row)."""
    email = bot_email(slug)
    existing = (await session.execute(select(m.User).where(m.User.email == email))).scalar_one_or_none()
    if existing is not None:
        return existing
    user = m.User(
        email=email,
        name=name,
        username=slug,
        is_bot=True,
        # bots never authenticate and are not real people
        is_active=False,
        is_verified=False,
        is_superuser=False,
    )
    session.add(user)
    await session.flush([user])
    logger.info("custom_bot.user_created: %s (user %s)", slug, user.id)
    return user


async def create_custom_bot(
    session: AsyncSession,
    *,
    name: str,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str = "",
    slug: str | None = None,
    description: str | None = None,
    temperature: float = 0.3,
    max_iterations: int = 12,
    allowed_tools: list[str] | None = None,
    denied_tools: list[str] | None = None,
    enabled: bool = True,
    created_by_id: UUID | str | None = None,
) -> m.CustomBot:
    """Create a custom bot: config row + chat identity.

    The slug defaults to the name; if it collides, a numeric suffix is
    appended (a bot's slug IS its mention handle).
    """
    clean_slug = slugify(slug or name)
    if not clean_slug:
        from app.lib.exceptions import ApplicationError

        raise ApplicationError(msg="Bot name needs at least one letter or digit.")
    if await get_custom_bot_by_slug(session, clean_slug) is not None:
        base = clean_slug
        n = 2
        while await get_custom_bot_by_slug(session, f"{base}-{n}") is not None:
            n += 1
        clean_slug = f"{base}-{n}"

    user = await _ensure_bot_user(session, slug=clean_slug, name=name)
    bot = m.CustomBot(
        name=name,
        slug=clean_slug,
        description=description,
        base_url=base_url.rstrip("/"),
        api_key_enc=api_key,
        model=model,
        system_prompt=system_prompt or "",
        temperature=temperature,
        max_iterations=max(1, int(max_iterations)),
        allowed_tools=_clean_tool_list(allowed_tools),
        denied_tools=_clean_tool_list(denied_tools),
        enabled=bool(enabled),
        user_id=user.id,
        created_by_id=created_by_id,
    )
    bot.user = user  # populate the relationship without a lazy load
    session.add(bot)
    await session.flush([bot])
    logger.info("custom_bot.created: %s (id %s)", clean_slug, bot.id)
    return bot


async def update_custom_bot(
    session: AsyncSession,
    bot: m.CustomBot,
    patch: dict[str, Any],
) -> m.CustomBot:
    """Apply a partial update (api_key re-encrypts through EncryptedString)."""
    if "name" in patch and patch["name"]:
        bot.name = str(patch["name"]).strip()
    if "description" in patch:
        bot.description = (str(patch["description"]).strip() if patch["description"] else None)
    if "base_url" in patch and patch["base_url"]:
        bot.base_url = str(patch["base_url"]).strip().rstrip("/")
    if patch.get("api_key"):
        bot.api_key_enc = str(patch["api_key"]).strip()
    if "model" in patch and patch["model"]:
        bot.model = str(patch["model"]).strip()
    if "system_prompt" in patch:
        bot.system_prompt = str(patch["system_prompt"] or "")
    if "temperature" in patch:
        with contextlib.suppress(TypeError, ValueError):
            bot.temperature = float(patch["temperature"])
    if "max_iterations" in patch:
        with contextlib.suppress(TypeError, ValueError):
            bot.max_iterations = max(1, int(patch["max_iterations"]))
    if "allowed_tools" in patch:
        bot.allowed_tools = _clean_tool_list(patch["allowed_tools"])
    if "denied_tools" in patch:
        bot.denied_tools = _clean_tool_list(patch["denied_tools"])
    if "enabled" in patch:
        bot.enabled = bool(patch["enabled"])
        # a disabled bot stops being reachable as a chat identity too
        bot.user.is_active = bool(bot.enabled)
    await session.flush([bot])
    return bot


async def delete_custom_bot(session: AsyncSession, bot: m.CustomBot) -> None:
    """Remove the config row; the chat identity stays (message history
    keeps its author) but is deactivated so it stops being mentionable."""
    user = bot.user
    await session.delete(bot)
    if user is not None:
        user.is_active = False
    await session.flush()


def config_from_bot(bot: m.CustomBot, *, env_defaults: "AgentConfig | None" = None) -> AgentConfig:
    """The agent run config for a custom bot (OpenAI-compatible)."""
    env = env_defaults or load_agent_config()
    return AgentConfig(
        enabled=bool(bot.enabled),
        provider="openai",
        base_url=bot.base_url,
        api_key=str(bot.api_key_enc),  # EncryptedString decrypts on read
        model=bot.model,
        temperature=float(bot.temperature),
        max_iterations=int(bot.max_iterations),
        max_output_tokens=env.max_output_tokens,
        timeout_s=env.timeout_s,
        llm_timeout_s=env.llm_timeout_s,
        sql_role=env.sql_role,
    )


def mask_key(key: str) -> str:
    return f"••••{key[-4:]}" if len(key) >= 4 else "••••"


def to_management_dict(bot: m.CustomBot) -> dict[str, Any]:
    """The management-page shape (api_key masked — write-only over the wire)."""
    return {
        "id": str(bot.id),
        "name": bot.name,
        "slug": bot.slug,
        "description": bot.description,
        "base_url": bot.base_url,
        "model": bot.model,
        "system_prompt": bot.system_prompt,
        "temperature": bot.temperature,
        "max_iterations": bot.max_iterations,
        "allowed_tools": list(bot.allowed_tools or []),
        "denied_tools": list(bot.denied_tools or []),
        "enabled": bool(bot.enabled),
        "user_id": str(bot.user_id),
        "created_by_id": str(bot.created_by_id) if bot.created_by_id else None,
        "has_api_key": bool(bot.api_key_enc),
        "api_key_hint": mask_key(str(bot.api_key_enc)) if bot.api_key_enc else None,
        "created_at": bot.created_at.isoformat() if bot.created_at else None,
    }
