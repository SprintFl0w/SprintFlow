"""Sprinty agent SAQ job — runs the agentic loop in the background worker.

Registered on the ``background-tasks`` queue (``app/lib/settings.py``). The
worker process has no Litestar ChannelsPlugin, so all realtime output rides
the worker bridge (``agent/realtime.py``) — direct publishes to the same
redis streams the web app's plugin reads, plus redis run-state updates for
``GET /api/bots/sprinty/runs`` polling.

NO TIME LIMIT: enqueued with ``timeout=0`` (SAQ's stuck-job sweep disabled
for this job — the default is a 10s abort!) and ``SPRINTY_AGENT_TIMEOUT_S``
defaults to 0 (no whole-run cap) — LLM calls may take as long as they need.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING, Any

from structlog import get_logger

from app.domain.bots.agent.realtime import build_channels_bridge
from app.domain.bots.agent.runs import update_run
from app.domain.bots.agent.service import (
    _execute_agent_run,
    emit_typing,
)
from app.domain.bots.agent.agent import SprintyCancelled

if TYPE_CHECKING:
    from saq.types import Context

logger = get_logger()


async def sprinty_agent_task(
    ctx: Context,
    *,
    topic_id: str,
    requester_id: str,
    requester_name: str,
    requester_is_admin: bool = False,
    content: str | None = None,
    job_id: str | None = None,
    message_id: str | None = None,
    context_stream_id: str | None = None,
    custom_bot_id: str | None = None,
) -> dict:
    """Run one Sprinty agent turn on the worker process.

    Progress is written to the redis run hash + SAQ's own job record and
    published as ``sprinty.progress`` events on the topic channel. The
    final reply is posted as a bot message (broadcasts ``message.created``
    through the bridge).
    """
    from app.domain.bots.agent.config import load_agent_config
    from app.domain.bots.agent.service import _progress_recorder

    saq_job = ctx.get("job") if isinstance(ctx, dict) else None
    resolved_job_id = job_id or getattr(saq_job, "id", None) or "sprinty-unknown"

    config = load_agent_config()
    if custom_bot_id is None and not config.enabled:
        await update_run(resolved_job_id, status="failed", error="agent disabled")
        return {"status": "disabled"}

    bridge = build_channels_bridge()
    base_progress = _progress_recorder(bridge, resolved_job_id, topic_id)

    async def progress(stage: str, detail: str | None = None, fraction: float | None = None) -> None:
        await base_progress(stage, detail, fraction)
        if fraction is not None:
            await _sync_saq_progress(saq_job, fraction)

    try:
        await update_run(resolved_job_id, status="running", stage="starting", progress=0.02)
        await _sync_saq_progress(saq_job, 0.02)
        await emit_typing(bridge, topic_id, True)

        await _execute_agent_run(
            topic_id=topic_id,
            requester_id=requester_id,
            requester_name=requester_name,
            requester_is_admin=bool(requester_is_admin),
            content=content,
            channels=bridge,
            config=config,
            progress=progress,
            job_id=resolved_job_id,
            message_id=message_id,
            context_stream_id=context_stream_id,
            custom_bot_id=custom_bot_id,
        )
        status = "completed"
    except SprintyCancelled:
        # Flow control (2026-12): the user stopped this run — a distinct
        # terminal state (NOT failed) so the client offers Resend.
        logger.info("sprinty.job.stopped_by_user: %s", topic_id)
        await update_run(
            resolved_job_id,
            status="stopped",
            stage="stopped",
            detail="stopped by user",
            progress=1.0,
        )
        return {"status": "stopped", "topic_id": topic_id}
    except Exception as exc:
        logger.exception("sprinty.job.failed: %s", topic_id)
        await update_run(resolved_job_id, status="failed", error=f"{type(exc).__name__}: {exc}"[:500])
        status = "failed"
        return {"status": status, "topic_id": topic_id}
    else:
        return {"status": status, "topic_id": topic_id}
    finally:
        await emit_typing(bridge, topic_id, False)


async def _sync_saq_progress(saq_job: Any, fraction: float) -> None:
    """Mirror progress into SAQ's own job record (SAQ web UI)."""
    if saq_job is None:
        return
    with contextlib.suppress(Exception):  # SAQ UI progress is best-effort
        await saq_job.update(progress=max(0.0, min(fraction, 1.0)))


__all__ = ["sprinty_agent_task"]
