"""Sprinty run-state store — cross-process progress for status polling.

Every agent run (SAQ job or in-process fallback) records its lifecycle in a
small redis hash so the web app can answer ``GET /api/bots/sprinty/runs``
without touching the SAQ queue internals:

- ``sprinty:run:{job_id}``         — hash of run fields (TTL 24h)
- ``sprinty:topic-run:{topic_id}`` — pointer to the topic's latest job id

The worker updates ``stage``/``detail``/``progress`` as the agent loop runs
(thinking → tool → replying), so a client polling the endpoint sees live
progress; the final ``status`` (``completed``/``failed``) is the completion
signal. SAQ's own job record is also kept (``ttl=86400``) for the SAQ web
UI, but this hash is the stable, queue-independent source of truth.

Best-effort by design: every function swallows connection errors so a redis
outage can never break an agent run — the reply itself does not depend on
this state existing.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from redis.asyncio import Redis

logger = logging.getLogger(__name__)

RUN_TTL_S = 86400  # 24h — completion status stays pollable for a day
QUEUE_NAME = "background-tasks"
TASK_NAME = "sprinty_agent_task"

#: Cooperative-cancellation flags live for an hour — long enough for any
#: run to observe them, short enough not to litter redis.
STOP_FLAG_TTL_S = 3600

_client: Redis | None = None


def _redis() -> Redis | None:
    """Lazy redis client (``None`` when unavailable)."""
    global _client  # noqa: PLW0603 — module-level lazy cache; retried until redis is reachable
    if _client is not None:
        return _client
    try:
        from redis.asyncio import Redis

        from app.lib.settings import get_settings

        _client = Redis.from_url(get_settings().saq.REDIS_URL)
    except Exception as exc:  # noqa: BLE001 — state is best-effort
        logger.warning("sprinty.runstate.redis_unavailable: %r", exc)
        return None
    else:
        return _client


def _run_key(job_id: str) -> str:
    return f"sprinty:run:{job_id}"


def _topic_key(topic_id: str) -> str:
    return f"sprinty:topic-run:{topic_id}"


def _stop_key(job_id: str) -> str:
    return f"sprinty:cancel:{job_id}"


def _stamp() -> str:
    return datetime.now(UTC).isoformat()


async def _resolve_job_id(client: Any, *, topic_id: str | None, job_id: str | None) -> str | None:
    """The run to act on: an explicit job id, else the topic's latest run."""
    resolved = job_id
    if resolved is None and topic_id:
        raw = await client.get(_topic_key(topic_id))
        if raw is None:
            return None
        resolved = raw.decode() if isinstance(raw, bytes) else str(raw)
    return resolved or None


async def create_run(
    job_id: str,
    *,
    topic_id: str,
    requester_id: str,
    requester_name: str,
    status: str = "queued",
    stage: str = "queued",
    content: str | None = None,
    message_id: str | None = None,
    context_stream_id: str | None = None,
    custom_bot_id: str | None = None,
) -> None:
    """Seed the run hash + topic pointer before/at enqueue time.

    ``content``/``message_id``/``context_stream_id``/``custom_bot_id`` are
    stored so ``POST /api/bots/sprinty/runs/resend`` can re-dispatch the
    SAME request later (flow control, 2026-12) — the run record is visible
    to its requester and superusers only (mirrors the status endpoint).
    """
    # redis-py stubs type commands as ``Awaitable[..] | sync``; the asyncio
    # client is always awaited, so keep the local untyped like the stubs do.
    client: Any = _redis()
    if client is None:
        return
    try:
        mapping: dict[str, str] = {
            "job_id": job_id,
            "topic_id": topic_id,
            "requester_id": requester_id,
            "requester_name": requester_name,
            "status": status,
            "stage": stage,
            "progress": "0.0",
            "created_at": _stamp(),
            "updated_at": _stamp(),
        }
        if content is not None:
            mapping["content"] = content[:4000]
        if message_id is not None:
            mapping["message_id"] = message_id
        if context_stream_id is not None:
            mapping["context_stream_id"] = context_stream_id
        if custom_bot_id is not None:
            mapping["custom_bot_id"] = custom_bot_id
        await client.hset(_run_key(job_id), mapping=mapping)
        await client.expire(_run_key(job_id), RUN_TTL_S)
        await client.set(_topic_key(topic_id), job_id, ex=RUN_TTL_S)
    except Exception as exc:  # noqa: BLE001
        logger.warning("sprinty.runstate.create_failed: %r", exc)


async def update_run(
    job_id: str,
    *,
    status: str | None = None,
    stage: str | None = None,
    detail: str | None = None,
    progress: float | None = None,
    error: str | None = None,
    reply_message_id: str | None = None,
    session_id: str | None = None,
) -> None:
    """Best-effort partial update of the run hash."""
    client: Any = _redis()
    if client is None:
        return
    try:
        mapping: dict[str, str] = {"updated_at": _stamp()}
        if status is not None:
            mapping["status"] = status
        if stage is not None:
            mapping["stage"] = stage
        if detail is not None:
            mapping["detail"] = detail[:500]
        if progress is not None:
            mapping["progress"] = f"{max(0.0, min(progress, 1.0)):.3f}"
        if error is not None:
            mapping["error"] = error[:1000]
        if reply_message_id is not None:
            mapping["reply_message_id"] = reply_message_id
        if session_id is not None:
            mapping["session_id"] = session_id
        await client.hset(_run_key(job_id), mapping=mapping)
        await client.expire(_run_key(job_id), RUN_TTL_S)
    except Exception as exc:  # noqa: BLE001
        logger.warning("sprinty.runstate.update_failed: %r", exc)


async def get_run(
    *,
    topic_id: str | None = None,
    job_id: str | None = None,
) -> dict[str, Any] | None:
    """The latest run for a topic (or an exact job), as a plain dict."""
    client: Any = _redis()
    if client is None:
        return None
    try:
        resolved_job_id = job_id
        if resolved_job_id is None and topic_id:
            resolved_job_id = await client.get(_topic_key(topic_id))
            if resolved_job_id is None:
                return None
            resolved_job_id = resolved_job_id.decode() if isinstance(resolved_job_id, bytes) else str(resolved_job_id)
        if not resolved_job_id:
            return None
        raw = await client.hgetall(_run_key(resolved_job_id))
        if not raw:
            return None
        run: dict[str, Any] = {}
        for key, value in raw.items():
            name = key.decode() if isinstance(key, bytes) else str(key)
            val = value.decode() if isinstance(value, bytes) else str(value)
            run[name] = val
        try:
            run["progress"] = float(run.get("progress") or 0.0)
        except ValueError:
            run["progress"] = 0.0
    except Exception as exc:  # noqa: BLE001
        logger.warning("sprinty.runstate.get_failed: %r", exc)
        return None
    else:
        return run


async def request_stop(
    *,
    topic_id: str | None = None,
    job_id: str | None = None,
) -> dict[str, Any] | None:
    """Ask a run to stop (flow control, 2026-12).

    Sets the cooperative-cancellation flag the agent loop polls between
    LLM rounds and tool calls (cross-process safe: works for both the SAQ
    worker path and the in-process fallback) and marks the run
    ``stopping`` so pollers see the state change immediately.

    Returns the run record (with the resolved ``job_id``), or ``None``
    when there is no such run.
    """
    client: Any = _redis()
    if client is None:
        return None
    try:
        resolved = await _resolve_job_id(client, topic_id=topic_id, job_id=job_id)
        if not resolved:
            return None
        run = await get_run(job_id=resolved)
        if run is None:
            return None
        # A terminal run cannot be stopped — and its recorded status must
        # not be corrupted back into "stopping" (the worker loop already
        # exited, nothing would ever move it out again).
        if run.get("status") in {"completed", "failed", "stopped"}:
            return run
        await client.set(_stop_key(resolved), "1", ex=STOP_FLAG_TTL_S)
        await update_run(resolved, status="stopping", stage="stopping", detail="stop requested")
        return await get_run(job_id=resolved)
    except Exception as exc:  # noqa: BLE001
        logger.warning("sprinty.runstate.stop_failed: %r", exc)
        return None


async def is_stop_requested(job_id: str) -> bool:
    """Whether the cancellation flag is set for this run (best-effort)."""
    client: Any = _redis()
    if client is None or not job_id:
        return False
    try:
        return bool(await client.exists(_stop_key(job_id)))
    except Exception as exc:  # noqa: BLE001
        logger.warning("sprinty.runstate.stopcheck_failed: %r", exc)
        return False


async def clear_stop(job_id: str) -> None:
    """Drop the cancellation flag (a resend reuses the flag namespace)."""
    client: Any = _redis()
    if client is None or not job_id:
        return
    try:
        await client.delete(_stop_key(job_id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("sprinty.runstate.stopclear_failed: %r", exc)
