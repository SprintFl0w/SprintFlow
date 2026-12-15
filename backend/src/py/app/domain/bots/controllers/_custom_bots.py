"""Custom GenAI bots — CRUD controller (2026-10).

Superusers and team admins manage org bots on ``/api/bots/custom``:
create (config + chat identity in one shot), edit, enable/disable,
delete. The API key is write-only (masked hint on read). Enabled bots
also ride ``GET /api/bots`` so @mention autocomplete and DM surfaces
see them like the system bot.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from litestar import Controller, delete, get, patch, post

from app.db import models as m
from app.lib import constants

if TYPE_CHECKING:
    from litestar.connection import ASGIConnection
    from litestar.handlers.base import BaseRouteHandler
    from sqlalchemy.ext.asyncio import AsyncSession


def requires_bot_admin(connection: ASGIConnection[Any, m.User, Token, Any], _: BaseRouteHandler) -> None:
    """Superuser OR system SUPERUSER_ACCESS_ROLE OR any team admin.

    Custom bots are an admin-managed capability: the system role grants
    ops staff access without superuser, and any team's admin may bring
    their own agent (matches ``requires_team_admin``'s basis).
    """
    if connection.user.is_superuser:
        return
    if any(r.role_name == constants.SUPERUSER_ACCESS_ROLE for r in connection.user.roles):
        return
    if any(mem.role == m.TeamRoles.ADMIN for mem in connection.user.teams):
        return
    from litestar.exceptions import PermissionDeniedException

    raise PermissionDeniedException(detail="Only admins can manage custom bots.")


def _clean_tool_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [v.strip() for v in value if isinstance(v, str) and v.strip()]


class CustomBotController(Controller):
    """Manage the org's custom GenAI bots."""

    tags = ["Bots"]
    path = "/api/bots/custom"
    guards = [requires_bot_admin]

    @get(operation_id="ListCustomBots", path="")
    async def list_bots(self, db_session: AsyncSession) -> list[dict[str, Any]]:
        """Every custom bot (management shape — api_key masked)."""
        from app.domain.bots.custom_bots import list_custom_bots, to_management_dict

        return [to_management_dict(b) for b in await list_custom_bots(db_session)]

    @post(operation_id="CreateCustomBot", path="")
    async def create_bot(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        """Create a bot: config row + its chat identity."""
        from app.domain.bots.custom_bots import create_custom_bot, to_management_dict

        name = str(data.get("name") or "").strip()
        base_url = str(data.get("base_url") or "").strip()
        api_key = str(data.get("api_key") or "").strip()
        model = str(data.get("model") or "").strip()
        if not name or not base_url or not api_key or not model:
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="name, base_url, api_key and model are required.")
        bot = await create_custom_bot(
            db_session,
            name=name,
            slug=str(data.get("slug") or "").strip() or None,
            description=data.get("description"),
            base_url=base_url,
            api_key=api_key,
            model=model,
            system_prompt=str(data.get("system_prompt") or ""),
            temperature=data.get("temperature", 0.3),
            max_iterations=data.get("max_iterations", 12),
            allowed_tools=_clean_tool_list(data.get("allowed_tools")),
            denied_tools=_clean_tool_list(data.get("denied_tools")),
            enabled=bool(data.get("enabled", True)),
            created_by_id=current_user.id,
        )
        await db_session.commit()
        return to_management_dict(bot)

    @patch(operation_id="UpdateCustomBot", path="/{bot_id:uuid}")
    async def update_bot(
        self,
        db_session: AsyncSession,
        bot_id: Any,
        data: dict[str, Any],
    ) -> dict[str, Any]:
        """Partial update (api_key write-only — omitted keeps the stored one)."""
        from app.domain.bots.custom_bots import (
            get_custom_bot,
            to_management_dict,
            update_custom_bot,
        )

        bot = await get_custom_bot(db_session, str(bot_id))
        if bot is None:
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=404, detail="Bot not found")
        patch = {k: v for k, v in (data or {}).items() if k in (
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
        )}
        if "allowed_tools" in patch:
            patch["allowed_tools"] = _clean_tool_list(patch["allowed_tools"])
        if "denied_tools" in patch:
            patch["denied_tools"] = _clean_tool_list(patch["denied_tools"])
        await update_custom_bot(db_session, bot, patch)
        await db_session.commit()
        await db_session.refresh(bot)
        return to_management_dict(bot)

    @delete(operation_id="DeleteCustomBot", path="/{bot_id:uuid}", status_code=204)
    async def delete_bot(self, db_session: AsyncSession, bot_id: Any) -> None:
        """Remove the bot (its user row stays for message history, deactivated)."""
        from app.domain.bots.custom_bots import delete_custom_bot, get_custom_bot

        bot = await get_custom_bot(db_session, str(bot_id))
        if bot is None:
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=404, detail="Bot not found")
        await delete_custom_bot(db_session, bot)
        await db_session.commit()
