"""Sprinty task-linking tools (PM-style topic relations)."""

from __future__ import annotations

from app.db import models as m
from app.domain.bots.agent.tools._context import AgentContext, _can_see_topic
from app.domain.bots.agent.tools._shared import _publish_event, _resolve_topic

# ════════════════════════════════════════════════════════════════════════
# Task linking (2026-10) — PM-style relations between topics, mirroring
# ``/api/topics/{id}/relations`` and the UI's Relations panel. Available to
# EVERYONE: any member who can see both tasks may link them, exactly like
# the HTTP endpoint allows. DM threads and the (lobby) chat are refused on
# both ends; realtime ``topic.relation_added``/``topic.relation_removed``
# events keep every open Relations panel in sync.
# ════════════════════════════════════════════════════════════════════════

_RELATION_LABELS = {
    "blocks": "blocks",
    "blocked_by": "is blocked by",
    "relates_to": "relates to",
    "duplicates": "duplicates",
}


def _is_untouchable_topic(topic: m.Topic) -> str | None:
    """Reason a topic cannot take task relations (DM / lobby), else None."""
    kind = getattr(topic, "topic_type", "task")
    if kind == "dm":
        return "DM threads are private conversations — they cannot be linked as tasks."
    if kind == "lobby":
        return "The (lobby) topic is stream chat — it cannot be linked as a task."
    return None


async def tool_link_tasks(ctx: AgentContext, source: str, target: str, relation: str = "blocks") -> str:
    """Link two tasks (blocks / blocked_by / relates_to / duplicates)."""
    from sqlalchemy import select

    from app.db.models._topic_relation import RELATION_TYPES

    relation = (relation or "").strip().lower()
    if relation not in RELATION_TYPES:
        return f"Invalid relation `{relation}` — use one of: {', '.join(RELATION_TYPES)}."

    source_topic = await _resolve_topic(ctx.session, source)
    if source_topic is None:
        return f"Source task `{source}` not found (use a topic id, short task id like S6-1, or exact subject)."
    target_topic = await _resolve_topic(ctx.session, target)
    if target_topic is None:
        return f"Target task `{target}` not found (use a topic id, short task id like S6-1, or exact subject)."

    for label, topic in (("Source", source_topic), ("Target", target_topic)):
        blocked = _is_untouchable_topic(topic)
        if blocked:
            return f"{label} task rejected: {blocked}"
    if str(source_topic.id) == str(target_topic.id):
        return "A task cannot be linked to itself."

    if not await _can_see_topic(ctx, source_topic) or not await _can_see_topic(ctx, target_topic):
        return "Both tasks must be visible to you — one of them is in a team-restricted project or someone else's DM."

    existing = (
        await ctx.session.execute(
            select(m.TopicRelation).where(
                m.TopicRelation.source_topic_id == str(source_topic.id),
                m.TopicRelation.target_topic_id == str(target_topic.id),
                m.TopicRelation.relation == relation,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return (
            f"Already linked: **{source_topic.subject}** {_RELATION_LABELS[relation]} "
            f"**{target_topic.subject}** (relation `{existing.id}`)."
        )

    rel = m.TopicRelation(
        source_topic_id=str(source_topic.id),
        target_topic_id=str(target_topic.id),
        relation=relation,
        created_by=str(ctx.requester_id),
    )
    ctx.session.add(rel)
    try:
        await ctx.session.commit()
    except Exception as exc:  # noqa: BLE001 — surface errors to the model
        await ctx.session.rollback()
        return f"Link failed: {exc}"

    event = {
        "type": "topic.relation_added",
        "topic_id": str(source_topic.id),
        "target_id": str(target_topic.id),
        "relation": relation,
    }
    await _publish_event(
        ctx.channels,
        event,
        f"topic:{source_topic.id}",
        f"stream:{source_topic.stream_id}" if source_topic.stream_id else None,
        f"topic:{target_topic.id}",
        f"stream:{target_topic.stream_id}" if target_topic.stream_id else None,
    )
    return (
        f"Linked: **{source_topic.subject}** (`{source_topic.task_id or source_topic.id}`) "
        f"{_RELATION_LABELS[relation]} **{target_topic.subject}** "
        f"(`{target_topic.task_id or target_topic.id}`) — relation `{rel.id}`."
    )


async def tool_list_task_links(ctx: AgentContext, topic_id: str | None = None) -> str:
    """A task's links in both directions, with relation ids for unlinking."""
    from sqlalchemy import select

    resolved = str(topic_id or ctx.topic_id or "").strip()
    if not resolved:
        return "No task given — pass topic_id or ask from inside the task."
    topic = await _resolve_topic(ctx.session, resolved)
    if topic is None:
        return f"Task `{resolved}` not found."
    if not await _can_see_topic(ctx, topic):
        return "That task is outside your access (team-restricted or someone else's DM)."

    out_rows = (
        await ctx.session.execute(
            select(m.TopicRelation, m.Topic)
            .join(m.Topic, m.Topic.id == m.TopicRelation.target_topic_id)
            .where(m.TopicRelation.source_topic_id == str(topic.id))
        )
    ).all()
    in_rows = (
        await ctx.session.execute(
            select(m.TopicRelation, m.Topic)
            .join(m.Topic, m.Topic.id == m.TopicRelation.source_topic_id)
            .where(m.TopicRelation.target_topic_id == str(topic.id))
        )
    ).all()
    if not out_rows and not in_rows:
        return (
            f"**{topic.subject}** has no links yet. Create one with link_tasks "
            "(blocks / blocked_by / relates_to / duplicates)."
        )

    lines = [f"Links for **{topic.subject}** (`{topic.task_id or topic.id}`):"]
    if out_rows:
        lines.append("Outgoing:")
        for rel, other in out_rows:
            lines.append(
                f"  - {rel.relation} → **{other.subject}** (`{other.task_id or other.id}`, "
                f"status `{other.status}`) — relation `{rel.id}`"
            )
    if in_rows:
        lines.append("Incoming:")
        for rel, other in in_rows:
            lines.append(
                f"  - **{other.subject}** (`{other.task_id or other.id}`, "
                f"status `{other.status}`) {rel.relation} → this task — relation `{rel.id}` "
                f"(it starts from the other task)"
            )
    return "\n".join(lines)


async def tool_unlink_tasks(ctx: AgentContext, topic_id: str, relation_id: str) -> str:
    """Remove one relation (source task + relation id)."""
    from sqlalchemy import select

    topic = await _resolve_topic(ctx.session, topic_id)
    if topic is None:
        return f"Task `{topic_id}` not found."
    rel = (
        await ctx.session.execute(select(m.TopicRelation).where(m.TopicRelation.id == str(relation_id).strip()))
    ).scalar_one_or_none()
    if rel is None or str(rel.source_topic_id) != str(topic.id):
        return (
            f"Relation `{relation_id}` was not found starting from "
            f"**{topic.subject}** — list_task_links shows the exact ids."
        )
    if not ctx.is_admin and not await _can_see_topic(ctx, topic):
        return "That task is outside your access (team-restricted or someone else's DM)."

    target = await ctx.session.get(m.Topic, rel.target_topic_id)
    target_label = f"**{target.subject}**" if target else "the linked task"
    relation_kind = rel.relation
    target_id = str(rel.target_topic_id)
    await ctx.session.delete(rel)
    try:
        await ctx.session.commit()
    except Exception as exc:  # noqa: BLE001
        await ctx.session.rollback()
        return f"Unlink failed: {exc}"

    event = {
        "type": "topic.relation_removed",
        "topic_id": str(topic.id),
        "target_id": target_id,
        "relation": relation_kind,
    }
    await _publish_event(
        ctx.channels,
        event,
        f"topic:{topic.id}",
        f"stream:{topic.stream_id}" if topic.stream_id else None,
        f"topic:{target_id}",
        f"stream:{target.stream_id}" if target is not None and target.stream_id else None,
    )
    return (
        f"Unlinked: **{topic.subject}** no longer {relation_kind.replace('_', ' ')} "
        f"{target_label} (relation `{relation_id}` removed)."
    )
