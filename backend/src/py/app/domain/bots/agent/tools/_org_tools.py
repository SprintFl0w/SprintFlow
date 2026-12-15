"""Sprinty org-administration tools (manage_settings, send_announcement)."""

from __future__ import annotations

import uuid as _uuid_mod
from typing import cast
from uuid import UUID

import structlog

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _as_pk
from app.domain.bots.agent.tools._shared import _resolve_stream, _resolve_user

logger = structlog.get_logger()


# ════════════════════════════════════════════════════════════════════════
# Org administration (2026-10, superuser-only) — the Admin-UI switches and
# broadcast announcements Sprinty can now perform for a superuser.
# ════════════════════════════════════════════════════════════════════════


async def tool_manage_settings(
    ctx: AgentContext,
    action: str = "get",
    allow_dms: bool | None = None,
    features: dict | None = None,
) -> str:
    """Org-wide settings: DM policy switch + enterprise feature flags.

    Mirrors ``GET/PATCH /api/admin/settings`` (superuser, audited as
    ``admin.settings.update``). ``features`` accepts the enterprise registry
    names only: timesheet, points, payroll.
    """
    from app.domain.dms.policy import get_dm_policy_value, set_global_allow_dms
    from app.lib.feature_flags import ENTERPRISE_FEATURES, get_feature_flags, set_feature_flags

    action = (action or "").strip().lower()

    if action == "get":
        policy = await get_dm_policy_value(ctx.session)
        flags = (await get_feature_flags(ctx.session)).as_dict()
        env_note = ""
        from app.lib.feature_flags import env_enterprise_master

        if not env_enterprise_master():
            env_note = " (env master switch SPRINTFLOW_ENTERPRISE_FEATURES is OFF — flags cannot be enabled)"
        return (
            "Org settings:\n"
            f"- allow_dms (direct messages): {bool(policy.get('allow_dms', True))}\n"
            f"- feature flags: {flags}{env_note}"
        )

    if action == "update":
        changes: list[str] = []
        skip_note = ""
        if allow_dms is not None:
            await set_global_allow_dms(ctx.session, bool(allow_dms), actor_id=ctx.requester_id)
            changes.append(f"allow_dms={bool(allow_dms)}")
        if features:
            clean = {
                str(k).strip().lower(): bool(v)
                for k, v in dict(features).items()
                if str(k).strip().lower() in ENTERPRISE_FEATURES
            }
            unknown = sorted({str(k).strip().lower() for k in features} - set(ENTERPRISE_FEATURES))
            if not clean and unknown:
                return (
                    f"Unknown feature name(s): {', '.join(unknown)} — valid names: "
                    f"{', '.join(ENTERPRISE_FEATURES)}. Nothing was changed."
                )
            if clean:
                await set_feature_flags(ctx.session, clean, actor_id=ctx.requester_id)
                changes.append(f"features={clean}")
            skip_note = f" Unknown feature name(s) skipped: {', '.join(unknown)}." if unknown else ""
        if not changes:
            return (
                "Nothing to update — pass allow_dms (true/false) and/or features "
                f"(a map over {', '.join(ENTERPRISE_FEATURES)})."
            )

        # Audit exactly like the admin controller (admin.settings.update).
        try:
            from app.domain.admin.services import AuditLogService

            actor = await ctx.session.get(m.User, _as_pk(ctx.requester_id))
            audit_service = AuditLogService(session=ctx.session)
            await audit_service.log_action(
                action="admin.settings.update",
                # cast: requester ids are server-issued UUID strings (see _sprint_tools)
                actor_id=cast("UUID | None", _as_pk(ctx.requester_id)),
                actor_email=getattr(actor, "email", None),
                target_type="system_setting",
                target_label="dm_policy,features",
                details={"changes": changes, "via": "sprinty"},
            )
        except Exception:  # noqa: BLE001 — audit must not break the update
            logger.warning("sprinty.tool.settings_audit_failed")
        try:
            await ctx.session.commit()
        except Exception as exc:  # noqa: BLE001
            await ctx.session.rollback()
            return f"Settings update failed: {exc}"
        return f"Updated org settings: {'; '.join(changes)}.{skip_note}"

    return f"Unknown action `{action}` — use get or update."


async def tool_send_announcement(
    ctx: AgentContext,
    title: str,
    message: str,
    stream_id: str | None = None,
    users: list[str] | None = None,
    teams: list[str] | None = None,
) -> str:
    """Announce to a stream's subscribers, specific users and/or whole teams.

    Bell notifications for every recipient (the requester is excluded) plus
    a chat line in the target stream's lobby topic. Superuser only.
    """
    from sqlalchemy import select

    from app.domain.bots.services import BotService

    recipient_ids: list[str] = []
    resolved_stream: m.Stream | None = None

    if stream_id:
        resolved_stream = await _resolve_stream(ctx.session, stream_id)
        if resolved_stream is None:
            return f"Stream `{stream_id}` not found."
        bot_service = BotService(session=ctx.session)
        recipient_ids.extend(await bot_service.stream_subscriber_ids(str(resolved_stream.id)))

    unknown_users: list[str] = []
    for identifier in users or []:
        user = await _resolve_user(ctx.session, identifier)
        if user is None:
            unknown_users.append(str(identifier))
        else:
            recipient_ids.append(str(user.id))

    unknown_teams: list[str] = []
    for identifier in teams or []:
        team: m.Team | None = None
        try:
            pk = _uuid_mod.UUID(str(identifier))
        except ValueError:
            from sqlalchemy import func as _func

            team = (
                (
                    await ctx.session.execute(
                        select(m.Team).where(_func.lower(m.Team.name) == str(identifier).strip().lower())
                    )
                )
                .scalars()
                .first()
            )
        else:
            team = await ctx.session.get(m.Team, pk)
        if team is None:
            unknown_teams.append(str(identifier))
            continue
        member_rows = await ctx.session.execute(select(m.TeamMember.user_id).where(m.TeamMember.team_id == team.id))
        recipient_ids.extend(str(uid) for uid in member_rows.scalars().all())

    # dedupe, drop the requester (you never ping yourself)
    excluded = {str(ctx.requester_id)}
    seen: set[str] = set()
    unique: list[UUID | str | None] = []
    for rid in recipient_ids:
        if rid in seen or rid in excluded:
            continue
        seen.add(rid)
        unique.append(rid)

    if not unique:
        return "No recipients resolved — pass stream_id (its subscribers), users and/or teams. Nothing was sent."

    # The chat line lands in the stream's lobby topic (stream announcements).
    lobby: m.Topic | None = None
    if resolved_stream is not None:
        lobby = (
            (
                await ctx.session.execute(
                    select(m.Topic)
                    .where(m.Topic.stream_id == resolved_stream.id)
                    .where(m.Topic.topic_type == "lobby")
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )

    bot_service = BotService(session=ctx.session)
    try:
        await bot_service.post_alert(
            message,
            title=title,
            topic=lobby,
            stream_id=str(resolved_stream.id) if resolved_stream is not None else None,
            recipient_ids=unique,
            notif_type="bot_alert",
            channels=ctx.channels,
            exclude_user_ids=[str(ctx.requester_id)],
            commit=False,
        )
        await ctx.session.commit()
    except Exception as exc:  # noqa: BLE001 — surface errors to the model
        await ctx.session.rollback()
        return f"Announcement failed: {exc}"

    parts = [f"Announcement **{title}** sent to {len(unique)} recipient(s)."]
    if resolved_stream is not None:
        parts.append(f"Chat line posted in `{resolved_stream.name}`'s lobby.")
    if unknown_users:
        parts.append(f"Unknown users skipped: {', '.join(unknown_users)}.")
    if unknown_teams:
        parts.append(f"Unknown teams skipped: {', '.join(unknown_teams)}.")
    return " ".join(parts)
