"""Sprinty stream (project) CRUD tools.

create/update run for EVERY tier since 2026-11 with the requester's
authority (update = the REST access guard's rule; team re-scoping stays
admin-only); delete stays admin-only (irreversible).
"""

from __future__ import annotations

from typing import cast
from uuid import UUID

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _as_pk
from app.domain.bots.agent.tools._shared import _ensure_visible_stream, _publish_event, _resolve_stream

# ── tool: create_stream (every tier) / update_stream / delete_stream ───


async def tool_create_stream(
    ctx: AgentContext,
    name: str,
    description: str | None = None,
    is_private: bool = False,
    team_ids: list[str] | None = None,
    mode: str | None = None,
    lobby_enabled: bool | None = None,
    lobby_read_only: bool | None = None,
    allow_simple_topics: bool | None = None,
) -> str:
    """Create a project stream (auto-creates its lobby topic + subscription)
    — every tier; the requester becomes the owner.

    ``team_ids`` is ADMIN-ONLY (re-scoping stream visibility to teams is a
    team-admin lever) — members create public/private streams and ask an
    admin for team assignment. Stream Options (2026-10): ``mode``
    ('project' | 'simple' — simple streams are chat-only),
    ``lobby_enabled`` (soft-hide), ``lobby_read_only`` (activity flows,
    human chat disabled) and ``allow_simple_topics``. Validation + the
    simple-mode flag forcing live in ``StreamService.create``.
    """
    from app.domain.streams.schemas import StreamCreate
    from app.domain.streams.services import StreamService

    if team_ids and not ctx.is_admin:
        return "Assigning teams at stream creation is admin-only. Create the stream public or private instead, then ask an administrator to assign teams (they can run the same request from their own Sprinty session)."

    stream_service = StreamService(session=ctx.session)
    teams: list[m.Team] = []
    for tid in team_ids or []:
        team = await ctx.session.get(m.Team, _as_pk(tid))
        if team is None:
            return f"Team `{tid}` not found. Nothing was created."
        teams.append(team)

    try:
        stream = await stream_service.create(
            StreamCreate(
                name=name.strip()[:120],
                description=description,
                is_private=bool(is_private),
                team_ids=[team.id for team in teams] if teams else None,
                # Stream Options (defaults mirror the schema; mode validation
                # and the simple-mode flag forcing happen in the service).
                mode=mode or "project",
                lobby_enabled=True if lobby_enabled is None else bool(lobby_enabled),
                lobby_read_only=bool(lobby_read_only) if lobby_read_only is not None else False,
                allow_simple_topics=bool(allow_simple_topics) if allow_simple_topics is not None else False,
            ),
            # cast: requester ids are server-issued UUID strings (see _sprint_tools)
            cast("UUID", _as_pk(ctx.requester_id)),
        )
    except Exception as exc:  # noqa: BLE001 — surface errors to the model
        await ctx.session.rollback()
        return f"Stream creation failed: {exc}"

    event = {
        "type": "stream.created",
        "stream_id": str(stream.id),
        "name": stream.name,
        "owner_id": str(ctx.requester_id),
    }
    await _publish_event(ctx.channels, event, f"stream:{stream.id}", f"user:{ctx.requester_id}")

    visibility = "team-restricted" if teams else "public"
    mode_note = (
        " SIMPLE mode — chat-only: tasks/sprints/task commands are refused, use create_simple_topic."
        if stream.mode == "simple"
        else ""
    )
    lobby_note = " The lobby is soft-hidden (row kept, hidden from lists)." if not stream.lobby_enabled else ""
    return (
        f"Stream created: **{stream.name}** — id `{stream.id}` ({visibility}), "
        f"mode `{stream.mode}`, lobby topic auto-created, you are subscribed as owner."
        + (f" Teams assigned: {', '.join(team.name for team in teams)}." if teams else "")
        + mode_note
        + lobby_note
    )


async def tool_update_stream(
    ctx: AgentContext,
    stream_id: str,
    name: str | None = None,
    description: str | None = None,
    is_private: bool | None = None,
    add_team_ids: list[str] | None = None,
    remove_team_ids: list[str] | None = None,
    mode: str | None = None,
    lobby_enabled: bool | None = None,
    lobby_read_only: bool | None = None,
    allow_simple_topics: bool | None = None,
) -> str:
    """Update a stream's fields — every tier, access-scoped.

    Members may update a stream they can ACCESS (the same rule the REST
    ``PUT /api/streams/{id}`` guard enforces — owner/superuser/team
    member/subscriber); team add/remove stays ADMIN-ONLY (re-scoping who
    can see a stream is a team-admin lever). Stream Options (2026-10):
    ``mode`` ('project' | 'simple' — validation and the simple-mode
    ``allow_simple_topics`` forcing live in ``StreamService.update``),
    ``lobby_enabled`` (soft-hide), ``lobby_read_only`` (activity flows,
    human chat disabled) and ``allow_simple_topics``. Omitted keys stay
    untouched.
    """
    from app.domain.streams.services import StreamService

    stream = await _resolve_stream(ctx.session, stream_id)
    gate = await _ensure_visible_stream(ctx, stream)
    if gate is not None:
        return gate
    if not ctx.is_admin and (add_team_ids or remove_team_ids):
        return (
            "Assigning or removing teams is admin-only — a stream's visibility scope is a "
            "team-admin lever. Ask an administrator (they can run the same request from "
            "their own Sprinty session)."
        )

    stream_service = StreamService(session=ctx.session)
    updates: dict = {}
    old = {"name": stream.name, "description": stream.description, "is_private": stream.is_private}
    if name is not None and name.strip() and name.strip() != stream.name:
        updates["name"] = name.strip()
    if description is not None and description != stream.description:
        updates["description"] = description
    if is_private is not None and bool(is_private) != stream.is_private:
        updates["is_private"] = bool(is_private)
    # Stream Options — only explicit changes ride the update dict (omitted
    # = untouched); the service validates mode and forces the simple flag.
    option_notes: list[str] = []
    if mode is not None and mode != getattr(stream, "mode", "project"):
        updates["mode"] = mode
        option_notes.append(
            "mode is now `simple` — chat-only: tasks/sprints/task commands are refused, use create_simple_topic"
            if mode == "simple"
            else f"mode is now `{mode}`"
        )
    if lobby_enabled is not None and bool(lobby_enabled) != getattr(stream, "lobby_enabled", True):
        updates["lobby_enabled"] = bool(lobby_enabled)
        option_notes.append(
            "lobby soft-hidden (the lobby row and its history are kept, it only disappears from lists)"
            if not lobby_enabled
            else "lobby re-enabled"
        )
    if lobby_read_only is not None and bool(lobby_read_only) != getattr(stream, "lobby_read_only", False):
        updates["lobby_read_only"] = bool(lobby_read_only)
        option_notes.append(
            "lobby is now READ-ONLY (topic/status updates keep flowing; only the owner, team admins and bots can post)"
            if lobby_read_only
            else "lobby chat re-opened for everyone"
        )
    if allow_simple_topics is not None and bool(allow_simple_topics) != getattr(stream, "allow_simple_topics", False):
        updates["allow_simple_topics"] = bool(allow_simple_topics)
        option_notes.append("simple topics allowed" if allow_simple_topics else "simple topics refused")
    if updates:
        try:
            await stream_service.update(item_id=stream.id, data=updates)
        except Exception as exc:  # noqa: BLE001
            await ctx.session.rollback()
            return f"Stream update failed: {exc}"
        fresh = await stream_service.get_one(id=stream.id)
        field_changed = next((k for k, v in old.items() if updates.get(k) is not None and v != getattr(fresh, k)), None)
        event = {
            "type": "stream.updated",
            "stream_id": str(stream.id),
            "name": fresh.name,
            "description": fresh.description,
            "is_private": fresh.is_private,
            "field_changed": field_changed,
            "old_value": old.get(field_changed) if field_changed else None,
            "new_value": updates.get(field_changed) if field_changed else None,
            # Stream Options (2026-10): open sidebars re-render without a
            # refetch — same fields the controller's event carries.
            "mode": getattr(fresh, "mode", "project"),
            "lobby_enabled": bool(getattr(fresh, "lobby_enabled", True)),
            "allow_simple_topics": bool(getattr(fresh, "allow_simple_topics", False)),
        }
        await _publish_event(ctx.channels, event, f"stream:{stream.id}", f"user:{fresh.owner_id}")
        await ctx.session.refresh(stream)

    team_notes: list[str] = []
    for tid in add_team_ids or []:
        team = await ctx.session.get(m.Team, _as_pk(tid))
        if team is None:
            team_notes.append(f"team `{tid}` not found")
        elif team not in stream.teams:
            stream.teams.append(team)
            team_notes.append(f"assigned team `{team.name}`")
            team_event = {
                "type": "stream.teams_assigned",
                "stream_id": str(stream.id),
                "team_ids": [str(team.id)],
                "team_names": [team.name],
            }
            await _publish_event(ctx.channels, team_event, f"stream:{stream.id}")
    for tid in remove_team_ids or []:
        team = await ctx.session.get(m.Team, _as_pk(tid))
        if team is not None and team in stream.teams:
            stream.teams.remove(team)
            team_notes.append(f"unassigned team `{team.name}`")
    await ctx.session.commit()

    if not updates and not team_notes:
        return "Nothing to change — every provided field already has that value."
    changed = ", ".join([*updates.keys(), *team_notes]) or "team assignments"
    result = f"Updated stream **{stream.name}** (`{stream.id}`): {changed}."
    if option_notes:
        result += " " + "; ".join(option_notes) + "."
    return result


async def tool_delete_stream(ctx: AgentContext, stream_id: str, confirm: bool = False) -> str:
    """Delete a project stream and ALL its content. Superuser only."""
    stream = await _resolve_stream(ctx.session, stream_id)
    if stream is None:
        return f"Stream `{stream_id}` not found."
    if not confirm:
        return (
            f"CONFIRMATION REQUIRED — deleting stream **{stream.name}** (`{stream.id}`) "
            "removes every task, doc, sprint and message in it PERMANENTLY. Ask the "
            "requester to confirm, then call again with confirm=true."
        )

    from app.domain.streams.services import StreamService

    stream_service = StreamService(session=ctx.session)
    owner_id = str(stream.owner_id) if stream.owner_id else None
    name = stream.name
    await stream_service.delete(stream.id)
    await ctx.session.commit()

    event = {"type": "stream.deleted", "stream_id": str(stream.id), "name": name}
    await _publish_event(ctx.channels, event, f"stream:{stream.id}", *([f"user:{owner_id}"] if owner_id else []))
    return f"Deleted stream **{name}** (`{stream.id}`) and all of its content."
