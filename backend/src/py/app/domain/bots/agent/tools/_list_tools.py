"""Sprinty user-scoped read-only listing tools (streams, tasks, sprints, teams)."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _as_pk, _visible_stream_ids
from app.domain.bots.agent.tools._doc_tools import _attachment_line
from app.domain.bots.agent.tools._shared import _resolve_stream, _resolve_user, _stream_name_map, _user_name_map

# ════════════════════════════════════════════════════════════════════════
# User-scoped READ-ONLY tools — available to everyone, always filtered to
# the requester's visible streams and own DMs.
# ════════════════════════════════════════════════════════════════════════


async def tool_list_streams(ctx: AgentContext) -> str:
    """Projects (streams) visible to the requester, with task counts."""
    from sqlalchemy import func, select

    visible = await _visible_stream_ids(ctx)
    stmt = select(m.Stream)
    if visible is not None:
        if not visible:
            return "You are not a participant of any project yet — ask an admin to add you to a team or stream."
        stmt = stmt.where(m.Stream.id.in_(visible))
    streams = (await ctx.session.execute(stmt.order_by(m.Stream.name))).scalars().all()
    if not streams:
        return "No projects found."

    counts: dict = {}
    with contextlib.suppress(Exception):  # counts are decorative
        rows = await ctx.session.execute(
            select(m.Topic.stream_id, m.Topic.status, func.count())
            .where(m.Topic.topic_type == "task")
            .group_by(m.Topic.stream_id, m.Topic.status)
        )
        for sid, status, n in rows.all():
            counts.setdefault(str(sid), {})[status] = int(n)

    lines = []
    for stream in streams:
        by_status = counts.get(str(stream.id), {})
        total = sum(by_status.values())
        parts = ", ".join(f"{status}={n}" for status, n in sorted(by_status.items())) or "no tasks"
        lines.append(
            f"- **{stream.name}** — id `{stream.id}`, {total} task(s) ({parts})"
            + (", private" if stream.is_private else "")
            # Stream Options (2026-10): a terse marker is all a list needs —
            # lobby/simple flags live in get_stream_detail.
            + (" — 💬 simple" if getattr(stream, "mode", "project") == "simple" else "")
        )
    return "\n".join(lines)


async def tool_list_tasks(
    ctx: AgentContext,
    stream_id: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    assignee: str | None = None,
    overdue: bool = False,
    limit: int = 150,
) -> str:
    """Structured task listing with filters — scoped to visible streams."""
    from sqlalchemy import select

    limit = max(1, min(int(limit or 150), 500))
    visible = await _visible_stream_ids(ctx)

    stmt = select(m.Topic).where(m.Topic.topic_type.in_(["task", "doc"]))
    if visible is not None:
        if not visible:
            return "You are not a participant of any project yet."
        stmt = stmt.where(m.Topic.stream_id.in_(visible))
    if stream_id:
        resolved = await _resolve_stream(ctx.session, stream_id)
        if resolved is None:
            return f"Stream `{stream_id}` not found."
        if visible is not None and str(resolved.id) not in visible:
            return "That project is not visible to you (team-restricted)."
        stmt = stmt.where(m.Topic.stream_id == resolved.id)
    if status:
        stmt = stmt.where(m.Topic.status == status.strip().lower())
    if priority:
        stmt = stmt.where(m.Topic.priority == priority.strip().lower())
    if assignee:
        if str(assignee).strip().lower() == "me":
            user = await ctx.session.get(m.User, _as_pk(ctx.requester_id))
            if user is None:
                return "Requester account not found."
            stmt = stmt.where(m.Topic.assignee_id == user.id)
        else:
            resolved_user = await _resolve_user(ctx.session, assignee)
            if resolved_user is None:
                return f"Assignee `{assignee}` not found."
            stmt = stmt.where(m.Topic.assignee_id == resolved_user.id)
    if overdue:
        now = datetime.now(UTC)
        stmt = stmt.where(
            m.Topic.due_date.is_not(None),
            m.Topic.due_date < now,
            m.Topic.status.notin_(["completed", "cancelled"]),
        )
    stmt = stmt.order_by(m.Topic.last_activity_at.desc().nullslast()).limit(limit)

    rows = (await ctx.session.execute(stmt)).scalars().all()
    if not rows:
        return "No matching tasks."
    stream_names = await _stream_name_map(ctx.session, [t.stream_id for t in rows])
    user_names = await _user_name_map(ctx.session, [t.assignee_id for t in rows])
    lines = []
    for t in rows:
        assignee_label = user_names.get(str(t.assignee_id), "unassigned") if t.assignee_id else "unassigned"
        due = f", due {t.due_date:%Y-%m-%d}" if t.due_date else ""
        lines.append(
            f"- **{t.subject}** — `{t.task_id or t.id}` in `{stream_names.get(str(t.stream_id), t.stream_id)}`, "
            f"status `{t.status}`, priority `{t.priority}`, assignee {assignee_label}{due}"
        )
    return "\n".join(lines)


async def tool_my_tasks(ctx: AgentContext, include_reported: bool = False) -> str:
    """Tasks assigned to the requester (optionally also reported by them)."""
    from sqlalchemy import and_, or_, select

    user = await ctx.session.get(m.User, _as_pk(ctx.requester_id))
    if user is None:
        return "Requester account not found."
    visible = await _visible_stream_ids(ctx)
    if visible is not None and not visible:
        return "You are not a participant of any project yet."

    own_dm = and_(
        m.Topic.topic_type == "dm",
        or_(
            m.Topic.reporter_id == user.id,
            m.Topic.assignee_id == user.id,
        ),
    )
    conditions = [m.Topic.assignee_id == user.id]
    if include_reported:
        conditions.append(m.Topic.reporter_id == user.id)
    conditions.append(m.Topic.topic_type.in_(["task", "doc"]))

    stmt = select(m.Topic).where(or_(*conditions))
    if visible is not None:
        stmt = stmt.where(or_(m.Topic.stream_id.in_(visible), own_dm))
    stmt = stmt.order_by(m.Topic.last_activity_at.desc().nullslast()).limit(30)

    rows = (await ctx.session.execute(stmt)).scalars().all()
    if not rows:
        return "No tasks assigned to you" + (" (or reported by you)." if include_reported else ".")
    stream_names = await _stream_name_map(ctx.session, [t.stream_id for t in rows])
    lines = []
    for t in rows:
        relation = "assigned to you" if str(t.assignee_id) == str(user.id) else "reported by you"
        due = f", due {t.due_date:%Y-%m-%d}" if t.due_date else ""
        lines.append(
            f"- **{t.subject}** — `{t.task_id or t.id}` in `{stream_names.get(str(t.stream_id), t.stream_id)}`, "
            f"status `{t.status}`, priority `{t.priority}`, {relation}{due}"
        )
    return "\n".join(lines)


async def tool_get_stream_detail(ctx: AgentContext, stream_id: str | None = None) -> str:
    """One project's full picture: teams, subscribers, sprint, status rollup."""
    from sqlalchemy import func, select

    resolved = await _resolve_stream(ctx.session, stream_id or ctx.stream_id)
    if resolved is None:
        return "Stream not found — pass a stream_id (or name)."
    visible = await _visible_stream_ids(ctx)
    if visible is not None and str(resolved.id) not in visible:
        return "That project is not visible to you (team-restricted)."

    lines = [
        f"Stream: **{resolved.name}** (`{resolved.id}`)",
        f"Description: {resolved.description or '—'}",
        f"Visibility: {'private' if resolved.is_private else 'public'}"
        + (", team-restricted" if resolved.teams else ", no teams assigned (public)"),
        f"Owner: {(await _user_name_map(ctx.session, [resolved.owner_id])).get(str(resolved.owner_id), '—')}",
    ]
    # Stream Options (2026-10): mode + lobby soft-hide + the simple-topic
    # opt-in (members only reach this line through the visibility check).
    stream_mode = getattr(resolved, "mode", "project")
    if stream_mode == "simple":
        lines.append("Mode: **simple** (chat-only — no tasks/sprints; simple topics only)")
    else:
        lines.append("Mode: project (tasks + sprints)")
    lines.append("Lobby: " + ("enabled" if getattr(resolved, "lobby_enabled", True) else "hidden (soft)"))
    if getattr(resolved, "lobby_read_only", False):
        lines.append("Lobby chat: READ-ONLY (activity flows; owner/team-admins/bots post)")
    lines.append(
        "Simple topics: "
        + ("allowed" if stream_mode == "simple" or getattr(resolved, "allow_simple_topics", False) else "refused")
    )
    if resolved.teams:
        lines.append("Teams: " + ", ".join(team.name for team in resolved.teams))

    subscriber_count = (
        await ctx.session.execute(select(func.count()).where(m.StreamSubscription.stream_id == resolved.id))
    ).scalar_one()
    lines.append(f"Subscribers: {subscriber_count}")

    sprint = (
        (
            await ctx.session.execute(
                select(m.Sprint)
                .where(m.Sprint.stream_id == resolved.id, m.Sprint.status == "active")
                .order_by(m.Sprint.starts_at.desc())
                .limit(1)
            )
        )
        .scalars()
        .first()
    )
    if sprint is not None:
        lines.append(
            f"Active sprint: **{sprint.name}** (`{sprint.id}`), {sprint.starts_at:%Y-%m-%d} → {sprint.ends_at:%Y-%m-%d}"
        )
    else:
        lines.append("Active sprint: none")

    counts = (
        await ctx.session.execute(
            select(m.Topic.status, func.count())
            .where(m.Topic.stream_id == resolved.id, m.Topic.topic_type == "task")
            .group_by(m.Topic.status)
        )
    ).all()
    total = sum(n for _, n in counts)
    lines.append(
        "Tasks: " + (", ".join(f"{status}={n}" for status, n in counts) + f" (total {total})" if counts else "none")
    )

    # document inventory (xberg): stream-description files + reading-room shelf
    stream_files = (
        (
            await ctx.session.execute(
                select(m.Attachment)
                .where(m.Attachment.stream_id == resolved.id)
                .order_by(m.Attachment.created_at)
                .limit(20)
            )
        )
        .scalars()
        .all()
    )
    if stream_files:
        lines.append("Stream documents (read with `read_attachment`):")
        lines.extend(
            _attachment_line(
                att,
                context="reading-room library file" if att.kind == "library" else "stream description",
            )
            for att in stream_files
        )
    return "\n".join(lines)


async def tool_list_sprints(ctx: AgentContext, stream_id: str | None = None) -> str:
    """All sprints of a visible stream, active first."""
    from sqlalchemy import select

    resolved = await _resolve_stream(ctx.session, stream_id or ctx.stream_id)
    if resolved is None:
        return "Stream not found — pass a stream_id (or name)."
    visible = await _visible_stream_ids(ctx)
    if visible is not None and str(resolved.id) not in visible:
        return "That project is not visible to you (team-restricted)."

    sprints = (
        (
            await ctx.session.execute(
                select(m.Sprint)
                .where(m.Sprint.stream_id == resolved.id)
                .order_by(m.Sprint.status.asc(), m.Sprint.starts_at.desc())
            )
        )
        .scalars()
        .all()
    )
    if not sprints:
        return f"No sprints in **{resolved.name}** yet."
    lines = [
        f"- **{sprint.name}** (`{sprint.id}`) — {sprint.status}, "
        f"{sprint.starts_at:%Y-%m-%d} → {sprint.ends_at:%Y-%m-%d}, hub doc `{sprint.doc_topic_id}`"
        for sprint in sprints
    ]
    return "\n".join(lines)


async def tool_get_sprint_detail(ctx: AgentContext, sprint_id: str) -> str:
    """One sprint's stats: scope rollup, velocity, status counts (read-only)."""
    from app.domain.sprints.services import SprintService

    sprint = await ctx.session.get(m.Sprint, _as_pk(sprint_id))
    if sprint is None:
        return f"Sprint `{sprint_id}` not found."
    visible = await _visible_stream_ids(ctx)
    if visible is not None and str(sprint.stream_id) not in visible:
        return "That sprint's project is not visible to you (team-restricted)."

    sprint_service = SprintService(session=ctx.session)
    try:
        stats = await sprint_service.sprint_stats(sprint.id)
    except Exception as exc:  # noqa: BLE001
        return f"SprintStats failed: {exc}"

    lines = [
        f"Sprint: **{sprint.name}** (`{sprint.id}`) — {sprint.status}, "
        f"{sprint.starts_at:%Y-%m-%d} → {sprint.ends_at:%Y-%m-%d}",
    ]
    for key, value in stats.items():
        if key in ("sprint_id", "name"):
            continue
        lines.append(f"- {key}: {value}")
    return "\n".join(lines)


async def tool_list_teams(ctx: AgentContext) -> str:
    """The requester's teams plus teams behind their visible streams."""
    from sqlalchemy import func, select

    user = await ctx.session.get(m.User, _as_pk(ctx.requester_id))
    if user is None:
        return "Requester account not found."

    my_teams = (
        (
            await ctx.session.execute(
                select(m.Team)
                .join(m.TeamMember, m.TeamMember.team_id == m.Team.id)
                .where(m.TeamMember.user_id == user.id)
            )
        )
        .scalars()
        .all()
    )

    visible = await _visible_stream_ids(ctx)
    stream_teams: list[m.Team] = []
    if visible:
        rows = await ctx.session.execute(select(m.Team).join(m.Stream, m.Stream.teams).where(m.Stream.id.in_(visible)))
        stream_teams = [team for team in rows.scalars().all() if team not in my_teams]

    lines = []
    if my_teams:
        for team in my_teams:
            member_count = (
                await ctx.session.execute(select(func.count()).where(m.TeamMember.team_id == team.id))
            ).scalar_one()
            lines.append(f"- **{team.name}** (`{team.id}`) — your team, {member_count} member(s)")
    if stream_teams:
        lines.extend(f"- **{team.name}** (`{team.id}`) — team on one of your projects" for team in stream_teams)
    if not lines:
        return "You are not in any teams, and your visible projects have no assigned teams."
    return "\n".join(lines)
