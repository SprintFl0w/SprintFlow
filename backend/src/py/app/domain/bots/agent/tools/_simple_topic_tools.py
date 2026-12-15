"""Sprinty simple-topic tool — plain chat threads for Stream Options (2026-10).

A simple topic is ``Topic.topic_type == "simple"``: a non-task conversation
thread with NO task semantics (no status/priority/assignee/sprint, no
subject parsing) that NEVER converts to a task. Creation is gated by the
backend (``TopicService.create``): allowed on streams whose ``mode`` is
``simple`` or that opted in via ``allow_simple_topics`` — refused elsewhere
with the service's verbatim message. Available to EVERY capability tier,
visibility-scoped like the other member tools.
"""

from __future__ import annotations

from typing import cast

from app.domain.bots.agent.tools._context import AgentContext, _as_pk, _can_see_stream
from app.domain.bots.agent.tools._shared import _publish_event, _resolve_stream


async def tool_create_simple_topic(
    ctx: AgentContext,
    subject: str,
    stream_id: str | None = None,
    description: str | None = None,
) -> str:
    """Create a simple (chat-only) topic in a stream. Every capability tier.

    The backend refuses streams that don't allow simple topics — the
    ValueError message is returned verbatim (it already reads well).
    """
    from app.domain.topics.schemas import TopicCreate
    from app.domain.topics.services import TopicService

    resolved_stream = await _resolve_stream(ctx.session, stream_id or ctx.stream_id)
    if resolved_stream is None:
        return "Stream not found — pass a stream_id (or stream name), or ask from within a project topic."
    if not await _can_see_stream(ctx, resolved_stream):
        return "That project is not visible to you (team-restricted)."

    data = TopicCreate(
        stream_id=_as_pk(resolved_stream.id),
        subject=subject.strip()[:1024],
        content=description or None,
        topic_type="simple",
    )
    topic_service = TopicService(session=ctx.session)
    try:
        # cast: requester ids are server-issued UUID strings (see _sprint_tools)
        topic = await topic_service.create(data, cast("UUID", _as_pk(ctx.requester_id)))
    except ValueError as exc:
        return str(exc)
    except Exception as exc:  # noqa: BLE001 — surface errors to the model
        await ctx.session.rollback()
        return f"Simple topic creation failed: {exc}"
    await ctx.session.commit()

    # Realtime: the stream channel re-slots the new chat thread (same
    # event shape as tool_create_task, minus the task fields).
    event = {
        "type": "topic.created",
        "topic_id": str(topic.id),
        "stream_id": str(topic.stream_id),
        "subject": topic.subject,
        "topic_type": "simple",
        "reporter_id": str(ctx.requester_id),
    }
    await _publish_event(ctx.channels, event, f"stream:{topic.stream_id}")
    return (
        f"Simple topic created: **{topic.subject}** — id `{topic.id}` in stream "
        f"`{resolved_stream.name}` (chat-only — task commands do not apply)."
    )
