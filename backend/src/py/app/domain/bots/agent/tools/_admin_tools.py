"""Sprinty admin tools (teams, users) + tag management.

``manage_tags`` attach/detach runs for EVERY tier since 2026-11 (it rides
the same topic PATCH any member can call) — scoped to visible tasks;
``create``/``rename``/``delete`` mutate the GLOBAL tag vocabulary and
stay superuser-only, matching the REST guard. Teams/users are
superuser-only throughout.
"""

from __future__ import annotations

import uuid as _uuid_mod

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _as_pk
from app.domain.bots.agent.tools._shared import (
    _attach_tags,
    _detach_tags,
    _ensure_visible_topic,
    _publish_event,
    _resolve_stream,
    _resolve_topic,
    _resolve_user,
)

# ── tool: manage_tags (tier-split) / manage_team / manage_user ─────────


async def tool_manage_tags(
    ctx: AgentContext,
    action: str,
    topic_id: str | None = None,
    names: list[str] | None = None,
    rename_to: str | None = None,
) -> str:
    """Tag management: ``attach``/``detach`` on a task (every tier,
    visibility-scoped); ``create``/``rename``/``delete`` of the GLOBAL
    tag vocabulary stay admin-only (mirrors the REST superuser guard).
    """
    from app.domain.tags.services import TagService

    action = (action or "").strip().lower()
    if action in ("create", "rename", "delete", "destroy") and not ctx.is_admin:
        return "Creating, renaming or deleting tags is admin-only (they are the org's global tag vocabulary). Ask an administrator, or attach one of the existing tags with action='attach'."
    names = [n for n in (names or []) if str(n).strip()]
    if action in ("attach", "detach") or action in ("add", "remove"):
        topic = await _resolve_topic(ctx.session, topic_id)
        gate = await _ensure_visible_topic(ctx, topic)
        if gate is not None:
            return gate
        if not names:
            return "No tag names given."
        if action in ("attach", "add"):
            attached = await _attach_tags(ctx.session, topic, names)
            await ctx.session.commit()
            event = {
                "type": "topic.updated",
                "topic_id": str(topic.id),
                "stream_id": str(topic.stream_id),
                "field": "tags",
                "new_value": ", ".join(attached),
                "updated_by": str(ctx.requester_id),
            }
            await _publish_event(ctx.channels, event, f"topic:{topic.id}", f"stream:{topic.stream_id}")
            return f"Attached to **{topic.subject}**: {', '.join(attached) or '(already present)'}"
        detached = await _detach_tags(ctx.session, topic, names)
        await ctx.session.commit()
        event = {
            "type": "topic.updated",
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
            "field": "tags",
            "old_value": ", ".join(detached),
            "updated_by": str(ctx.requester_id),
        }
        await _publish_event(ctx.channels, event, f"topic:{topic.id}", f"stream:{topic.stream_id}")
        return f"Detached from **{topic.subject}**: {', '.join(detached) or '(none matched)'}"

    tag_service = TagService(session=ctx.session)
    if action == "create":
        if not names:
            return "No tag names given."
        created: list[str] = []
        for name in names:
            try:
                new_tag = await tag_service.create({"name": str(name).strip()})
                created.append(new_tag.name)
            except Exception:  # noqa: BLE001 — duplicate slug
                created.append(f"{name} (already exists)")
        await ctx.session.commit()
        return f"Tags ready: {', '.join(created)}."
    if action == "rename":
        if not names or not rename_to:
            return "Pass the tag in `names` and the new name in `rename_to`."
        tag = await _resolve_tag(ctx.session, names[0])
        if tag is None:
            return f"Tag `{names[0]}` not found."
        tag.name = rename_to.strip()
        await ctx.session.commit()
        return f"Tag renamed to `{tag.name}`."
    if action == "delete":
        if not names:
            return "No tag names given."
        deleted: list[str] = []
        for name in names:
            tag = await _resolve_tag(ctx.session, name)
            if tag is not None:
                await tag_service.delete(tag.id)
                deleted.append(tag.name)
        await ctx.session.commit()
        return f"Deleted tags: {', '.join(deleted) or '(none found)'}."
    return f"Unknown action `{action}` — use create, attach, detach, rename or delete."


async def _resolve_tag(session: AsyncSession, identifier: str) -> m.Tag | None:
    from sqlalchemy import func, select

    text = str(identifier).strip()
    try:
        pk = _uuid_mod.UUID(text)
    except ValueError:
        return (await session.execute(select(m.Tag).where(func.lower(m.Tag.name) == text.lower()))).scalars().first()
    return await session.get(m.Tag, pk)


async def tool_manage_team(
    ctx: AgentContext,
    action: str,
    name: str | None = None,
    team_id: str | None = None,
    description: str | None = None,
    members: list[str] | None = None,
    stream_id: str | None = None,
) -> str:
    """Team management: ``create``, ``add_members``, ``remove_members``,
    ``assign_stream``, ``unassign_stream``. Superuser only.
    """
    from sqlalchemy import select

    from app.domain.teams.services import TeamService

    action = (action or "").strip().lower()
    team: m.Team | None = None
    if team_id:
        try:
            pk = _uuid_mod.UUID(str(team_id))
        except ValueError:
            team = (await ctx.session.execute(select(m.Team).where(m.Team.name == team_id))).scalars().first()
        else:
            team = await ctx.session.get(m.Team, pk)
        if team is None:
            return f"Team `{team_id}` not found."

    team_service = TeamService(session=ctx.session)

    async def _resolve_members() -> tuple[list[m.User], list[str]]:
        found, missing = [], []
        for identifier in members or []:
            user = await _resolve_user(ctx.session, identifier)
            if user is None:
                missing.append(str(identifier))
            else:
                found.append(user)
        return found, missing

    if action == "create":
        if not name:
            return "Pass a team `name`."
        try:
            team = await team_service.create({"name": name.strip(), "description": description})
            await ctx.session.commit()
        except Exception as exc:  # noqa: BLE001 — duplicate name/slug
            await ctx.session.rollback()
            return f"Team creation failed: {exc}"
        found, missing = await _resolve_members()
        for user in found:
            ctx.session.add(m.TeamMember(user_id=user.id, team_id=team.id, is_owner=False))
        await ctx.session.commit()
        out = f"Team created: **{team.name}** (`{team.id}`)."
        if found:
            out += f" Members added: {', '.join(u.name or u.email for u in found)}."
        if missing:
            out += f" Unknown members skipped: {', '.join(missing)}."
        return out

    if team is None:
        return "Pass team_id (or use action=create)."
    if action == "add_members":
        found, missing = await _resolve_members()
        added = 0
        for user in found:
            exists = (
                await ctx.session.execute(
                    select(m.TeamMember.id).where(m.TeamMember.team_id == team.id, m.TeamMember.user_id == user.id)
                )
            ).first()
            if exists is None:
                ctx.session.add(m.TeamMember(user_id=user.id, team_id=team.id, is_owner=False))
                added += 1
        await ctx.session.commit()
        out = f"Added {added} member(s) to **{team.name}**."
        if missing:
            out += f" Unknown users skipped: {', '.join(missing)}."
        return out
    if action == "remove_members":
        found, missing = await _resolve_members()
        removed = 0
        for user in found:
            row = (
                (
                    await ctx.session.execute(
                        select(m.TeamMember).where(m.TeamMember.team_id == team.id, m.TeamMember.user_id == user.id)
                    )
                )
                .scalars()
                .first()
            )
            if row is not None:
                await ctx.session.delete(row)
                removed += 1
        await ctx.session.commit()
        out = f"Removed {removed} member(s) from **{team.name}**."
        if missing:
            out += f" Unknown users skipped: {', '.join(missing)}."
        return out
    if action in ("assign_stream", "unassign_stream"):
        stream = await _resolve_stream(ctx.session, stream_id)
        if stream is None:
            return f"Stream `{stream_id}` not found."
        if action == "assign_stream":
            if team not in stream.teams:
                stream.teams.append(team)
                await ctx.session.commit()
                event = {
                    "type": "stream.teams_assigned",
                    "stream_id": str(stream.id),
                    "team_ids": [str(team.id)],
                    "team_names": [team.name],
                }
                await _publish_event(ctx.channels, event, f"stream:{stream.id}")
            return f"Team **{team.name}** assigned to stream **{stream.name}** (members now participate)."
        if team in stream.teams:
            stream.teams.remove(team)
            await ctx.session.commit()
        return f"Team **{team.name}** unassigned from stream **{stream.name}**."
    if action == "rename":
        if not name:
            return "Pass the new `name`."
        team.name = name.strip()
        await ctx.session.commit()
        return f"Team renamed to **{team.name}**."
    return "Unknown action — use create, add_members, remove_members, assign_stream, unassign_stream or rename."


async def tool_manage_user(
    ctx: AgentContext,
    action: str,
    user: str | None = None,
    name: str | None = None,
    username: str | None = None,
    is_active: bool | None = None,
    is_superuser: bool | None = None,
    is_verified: bool | None = None,
) -> str:
    """User administration: ``update`` (fields incl. activate/deactivate and
    superuser grant/revoke). Create/delete stay in the Admin UI. Superuser only.
    """
    from app.domain.accounts.services import UserService

    action = (action or "").strip().lower()
    if action != "update":
        return "Unknown action — only `update` is available here (account creation/deletion stays in the Admin UI)."
    target = await _resolve_user(ctx.session, user)
    if target is None:
        return f"User `{user}` not found (use a username, email or user id)."

    updates: dict = {}
    if name is not None and name.strip():
        updates["name"] = name.strip()
    if username is not None and username.strip():
        updates["username"] = username.strip()
    if is_active is not None:
        updates["is_active"] = bool(is_active)
    if is_superuser is not None:
        updates["is_superuser"] = bool(is_superuser)
    if is_verified is not None:
        updates["is_verified"] = bool(is_verified)
    if not updates:
        return "Nothing to update."

    if str(target.id) == str(ctx.requester_id) and updates.get("is_superuser") is False:
        return "Refusing to revoke your own superuser flag — use the Admin UI."

    user_service = UserService(session=ctx.session)
    try:
        await user_service.update(item_id=_as_pk(target.id), data=updates, auto_commit=True)
    except Exception as exc:  # noqa: BLE001
        await ctx.session.rollback()
        return f"User update failed: {exc}"

    applied = ", ".join(f"{k}={v}" for k, v in updates.items())
    return f"Updated user **{target.name or target.email}** (`{target.id}`): {applied}."
