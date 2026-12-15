"""Scheduling services — scheduled chat messages + scheduled agent jobs.

Two tables, one sweep:

- :class:`app.db.models.ScheduledMessage` — a chat line queued for a
  topic (chat topic, DM thread or lobby) at ``scheduled_at``. Delivery
  mirrors the live send path exactly: persist the message, bump topic
  activity, broadcast ``message.created`` (topic + stream channels, DM
  side-channel for private threads), then fan out mention/participant
  notifications. A scheduled send is indistinguishable from one typed at
  that moment.
- :class:`app.db.models.AgentScheduledJob` — work for Sprinty: run a
  prompt through the agent in a stored topic (the reply posts there as
  usual) or execute one of the agent's tools with fixed arguments (the
  result is posted as a short Sprinty status line). Jobs run with the
  STORED requester's LIVE authority (``is_superuser`` re-checked at run
  time) and today's tool governance — scheduling never widens what the
  asking user could do themselves.

``parse_when`` accepts everything humans and the LLM naturally write:
ISO 8601, ``in 2h``, ``tomorrow 09:00``, ``14:30``, ``2026-12-01`` …
``next_occurrence`` re-arms recurring rows (daily / weekly / weekdays /
monthly).

All datetimes are UTC (naive columns — asyncpg converts aware → UTC,
matching the sprint jobs pattern).
"""

from __future__ import annotations

import calendar as _calendar
import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.db.models._agent_scheduled_job import (
    KIND_PROMPT,
    KIND_TOOL,
    MAX_JOB_RUNS,
    STATUS_CANCELLED,
    STATUS_COMPLETED,
    STATUS_FAILED,
    STATUS_PENDING,
    STATUS_RUNNING,
    AgentScheduledJob,
)
from app.db.models._scheduled_message import (
    MAX_HORIZON_DAYS,
    RECURRENCES,
    STATUS_PENDING,
    ScheduledMessage,
)

logger = __import__("structlog").get_logger()

#: Rows stuck in ``running`` longer than this are re-queued by the sweep.
RUNNING_STALL_S = 600

_ISO_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{1,2}):(\d{2})(?::(\d{2})(?:\.(\d{1,6}))?)?(Z|[+-]\d{2}:?\d{2})?)?$"
)
_RELATIVE_RE = re.compile(
    r"^in\s+(\d+)\s*(s|sec|secs|seconds?|m|min|mins|minutes?|h|hr|hrs|hours?|d|days?|w|weeks?)\s*$",
    re.IGNORECASE,
)
_CLOCK_RE = re.compile(r"^(?:today|tomorrow)?\s*(\d{1,2}):(\d{2})\s*$", re.IGNORECASE)

_UNIT_SECONDS = {
    "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1,
    "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
    "h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
    "d": 86400, "day": 86400, "days": 86400,
    "w": 604800, "week": 604800, "weeks": 604800,
}


# ── time parsing ───────────────────────────────────────────────────────


def _to_utc(value: datetime) -> datetime:
    """Normalize any datetime to a tz-aware UTC datetime."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def parse_when(text: str | None, *, now: datetime | None = None) -> datetime:
    """Parse a human/LLM ``when`` into a UTC datetime.

    Accepted: ISO 8601 (``2026-11-20T09:00``, ``…Z``, ``…+02:00``,
    date-only → 09:00 UTC), ``in <N><unit>`` (s/m/h/d/w), ``today 09:30``,
    ``tomorrow 14:00``, bare ``HH:MM`` (next occurrence). Raises
    ``ValueError`` with a human-readable message otherwise.
    """
    now = _to_utc(now or datetime.now(UTC))
    raw = (text or "").strip()
    if not raw:
        raise ValueError("A time is required — e.g. 'in 2h', 'tomorrow 09:00' or 2026-11-20T09:00.")

    lowered = raw.lower()

    relative = _RELATIVE_RE.match(lowered)
    if relative:
        amount = int(relative.group(1))
        unit = _UNIT_SECONDS.get(relative.group(2).lower())
        if unit is None:  # pragma: no cover — the regex restricts units
            raise ValueError(f"Unknown relative unit in {raw!r}.")
        return now + timedelta(seconds=amount * unit)

    iso = _ISO_RE.match(raw)
    if iso:
        year, month, day = int(iso.group(1)), int(iso.group(2)), int(iso.group(3))
        hour = int(iso.group(4) or 9)
        minute = int(iso.group(5) or 0)
        second = int(iso.group(6) or 0)
        micro = int((iso.group(7) or "0").ljust(6, "0")[:6])
        tz_raw = iso.group(8)
        try:
            value = datetime(year, month, day, hour, minute, second, micro, tzinfo=UTC)
        except ValueError as exc:
            raise ValueError(f"{raw!r} is not a valid date/time.") from exc
        if tz_raw and tz_raw != "Z":
            sign = 1 if tz_raw[0] == "+" else -1
            digits = tz_raw[1:].replace(":", "")
            offset = timedelta(hours=int(digits[:2]), minutes=int(digits[2:4] or 0))
            value = (value - sign * offset).replace(tzinfo=UTC)
        return value

    clock = _CLOCK_RE.match(lowered)
    if clock:
        hour, minute = int(clock.group(1)), int(clock.group(2))
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError(f"{raw!r} is not a valid time (use HH:MM, 0-23:0-59).")
        candidate = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if lowered.startswith("tomorrow") or candidate <= now:
            candidate += timedelta(days=1)
        return candidate

    raise ValueError(
        f"Couldn't understand the time {raw!r}. Try 'in 2h', 'tomorrow 09:00', "
        "'14:30', or an ISO date like 2026-11-20T09:00."
    )


def validate_horizon(when: datetime, *, now: datetime | None = None) -> datetime:
    """Reject schedules further than ``MAX_HORIZON_DAYS`` out (or in the past)."""
    now = _to_utc(now or datetime.now(UTC))
    when = _to_utc(when)
    if when <= now:
        raise ValueError("Scheduled time must be in the future.")
    if when > now + timedelta(days=MAX_HORIZON_DAYS):
        raise ValueError(f"Schedules can target at most {MAX_HORIZON_DAYS} days ahead.")
    return when


def normalize_recurrence(value: str | None) -> str | None:
    """Validate a recurrence name (``None``/"" → one-shot)."""
    if value is None:
        return None
    cleaned = str(value).strip().lower() or None
    if cleaned is None:
        return None
    if cleaned not in RECURRENCES:
        raise ValueError(f"Unknown recurrence {value!r} — supported: {', '.join(RECURRENCES)}.")
    return cleaned


def next_occurrence(when: datetime, recurrence: str | None) -> datetime | None:
    """The next run after ``when`` for a recurrence (``None`` = one-shot)."""
    if not recurrence:
        return None
    when = _to_utc(when)
    if recurrence == "daily":
        return when + timedelta(days=1)
    if recurrence == "weekly":
        return when + timedelta(weeks=1)
    if recurrence == "weekdays":
        candidate = when + timedelta(days=1)
        while candidate.weekday() >= 5:  # 5=Sat, 6=Sun
            candidate += timedelta(days=1)
        return candidate
    if recurrence == "monthly":
        year, month = (when.year + 1, 1) if when.month == 12 else (when.year, when.month + 1)
        day = min(when.day, _calendar.monthrange(year, month)[1])
        return when.replace(year=year, month=month, day=day)
    return None


# ── row shaping ────────────────────────────────────────────────────────


def message_row(row: ScheduledMessage) -> dict:
    """Wire shape of one scheduled message (snake_case like bots endpoints)."""
    return {
        "id": str(row.id),
        "topic_id": str(row.topic_id),
        "author_id": str(row.author_id),
        "created_by_id": str(row.created_by_id) if row.created_by_id else None,
        "sender_type": row.sender_type,
        "content": row.content,
        "scheduled_at": row.scheduled_at.isoformat() if row.scheduled_at else None,
        "recurrence": row.recurrence,
        "status": row.status,
        "sent_message_id": str(row.sent_message_id) if row.sent_message_id else None,
        "sent_at": row.sent_at.isoformat() if row.sent_at else None,
        "error": row.error,
        "run_count": row.run_count,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def job_row(row: AgentScheduledJob) -> dict:
    """Wire shape of one scheduled agent job."""
    return {
        "id": str(row.id),
        "topic_id": str(row.topic_id),
        "requester_id": str(row.requester_id),
        "created_by_id": str(row.created_by_id) if row.created_by_id else None,
        "kind": row.kind,
        "prompt": row.prompt,
        "tool_name": row.tool_name,
        "tool_args": row.tool_args or {},
        "scheduled_at": row.scheduled_at.isoformat() if row.scheduled_at else None,
        "recurrence": row.recurrence,
        "status": row.status,
        "result": (row.result[:500] if row.result else None),
        "error": (row.error[:500] if row.error else None),
        "last_run_at": row.last_run_at.isoformat() if row.last_run_at else None,
        "run_count": row.run_count,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


# ── scheduled messages ─────────────────────────────────────────────────


async def create_scheduled_message(
    session: AsyncSession,
    *,
    topic: m.Topic,
    author_id: str,
    content: str,
    when: datetime,
    recurrence: str | None = None,
    created_by_id: str | None = None,
    sender_type: str = "user",
    channels: Any | None = None,
) -> ScheduledMessage:
    """Queue one message for future delivery (caller has validated access)."""
    when = validate_horizon(when)
    recurrence = normalize_recurrence(recurrence)
    content = (content or "").strip()
    if not content:
        raise ValueError("Message content is required.")
    author = await session.get(m.User, str(author_id))
    if author is None:
        raise ValueError("Author account not found.")
    if author.is_bot:
        sender_type = "bot"
    row = ScheduledMessage(
        topic_id=str(topic.id),
        author_id=author.id,
        created_by_id=created_by_id,
        sender_type=sender_type or ("bot" if author.is_bot else "user"),
        content=content,
        scheduled_at=when,
        recurrence=recurrence,
        status=STATUS_PENDING,
    )
    session.add(row)
    await session.commit()
    logger.info(
        "schedule.message_created: id=%s topic=%s at=%s recurrence=%s author=%s",
        row.id, topic.id, when.isoformat(), recurrence, author_id,
    )
    return row


async def reschedule_scheduled_message(
    session: AsyncSession,
    row: ScheduledMessage,
    *,
    when: datetime | None = None,
    recurrence: str | None = None,
) -> ScheduledMessage:
    """Move a pending scheduled message to a new time/recurrence."""
    if row.status not in (STATUS_PENDING, STATUS_FAILED):
        raise ValueError(f"Only pending schedules can be changed (this one is {row.status}).")
    if when is not None:
        row.scheduled_at = validate_horizon(when)
    if recurrence is not None:
        row.recurrence = normalize_recurrence(recurrence or None)
    row.status = STATUS_PENDING
    row.error = None
    await session.commit()
    return row


async def cancel_scheduled_message(session: AsyncSession, row: ScheduledMessage) -> ScheduledMessage:
    if row.status != STATUS_PENDING:
        raise ValueError(f"Only pending schedules can be cancelled (this one is {row.status}).")
    row.status = "cancelled"
    await session.commit()
    return row


async def list_scheduled_messages(
    session: AsyncSession,
    *,
    topic_id: str | None = None,
    author_id: str | None = None,
    include_terminal: bool = False,
    limit: int = 100,
) -> list[ScheduledMessage]:
    """Scheduled messages newest-targeted first, optionally filtered."""
    stmt = select(ScheduledMessage).order_by(ScheduledMessage.scheduled_at.asc()).limit(min(limit, 500))
    if topic_id:
        stmt = stmt.where(ScheduledMessage.topic_id == str(topic_id))
    if author_id:
        stmt = stmt.where(ScheduledMessage.author_id == str(author_id))
    if not include_terminal:
        stmt = stmt.where(ScheduledMessage.status.in_((STATUS_PENDING, "running")))
    return list((await session.execute(stmt)).scalars().all())


# ── scheduled agent jobs ───────────────────────────────────────────────


async def create_agent_job(
    session: AsyncSession,
    *,
    topic: m.Topic,
    requester_id: str,
    kind: str,
    when: datetime,
    recurrence: str | None = None,
    prompt: str | None = None,
    tool_name: str | None = None,
    tool_args: dict | None = None,
    created_by_id: str | None = None,
) -> AgentScheduledJob:
    """Queue one agent run (a prompt) or tool execution for the future.

    Caller has validated topic access + the ``allow_scheduling`` switch.
    """
    when = validate_horizon(when)
    recurrence = normalize_recurrence(recurrence)
    kind = (kind or KIND_PROMPT).strip().lower()
    if kind not in (KIND_PROMPT, KIND_TOOL):
        raise ValueError("kind must be 'prompt' or 'tool'.")

    requester = await session.get(m.User, str(requester_id))
    if requester is None:
        raise ValueError("Requester account not found.")

    if kind == KIND_PROMPT:
        prompt = (prompt or "").strip()
        if not prompt:
            raise ValueError("A prompt is required for kind='prompt'.")
        tool_name = None
        tool_args = {}
    else:
        tool_name = (tool_name or "").strip()
        if not tool_name:
            raise ValueError("tool_name is required for kind='tool'.")
        tool_args = dict(tool_args or {})
        prompt = None

    row = AgentScheduledJob(
        topic_id=str(topic.id),
        requester_id=requester.id,
        created_by_id=created_by_id,
        kind=kind,
        prompt=prompt,
        tool_name=tool_name,
        tool_args=tool_args,
        scheduled_at=when,
        recurrence=recurrence,
        status=STATUS_PENDING,
    )
    session.add(row)
    await session.commit()
    logger.info(
        "schedule.job_created: id=%s kind=%s topic=%s at=%s recurrence=%s requester=%s tool=%s",
        row.id, kind, topic.id, when.isoformat(), recurrence, requester_id, tool_name,
    )
    return row


async def reschedule_agent_job(
    session: AsyncSession,
    row: AgentScheduledJob,
    *,
    when: datetime | None = None,
    recurrence: str | None = None,
) -> AgentScheduledJob:
    if row.status not in (STATUS_PENDING, STATUS_FAILED):
        raise ValueError(f"Only pending jobs can be rescheduled (this one is {row.status}).")
    if when is not None:
        row.scheduled_at = validate_horizon(when)
    if recurrence is not None:
        row.recurrence = normalize_recurrence(recurrence or None)
    row.status = STATUS_PENDING
    row.error = None
    await session.commit()
    return row


async def cancel_agent_job(session: AsyncSession, row: AgentScheduledJob) -> AgentScheduledJob:
    if row.status not in (STATUS_PENDING, STATUS_FAILED):
        raise ValueError(f"Only pending jobs can be cancelled (this one is {row.status}).")
    row.status = STATUS_CANCELLED
    await session.commit()
    return row


async def list_agent_jobs(
    session: AsyncSession,
    *,
    topic_id: str | None = None,
    requester_id: str | None = None,
    include_terminal: bool = False,
    limit: int = 100,
) -> list[AgentScheduledJob]:
    stmt = select(AgentScheduledJob).order_by(AgentScheduledJob.scheduled_at.asc()).limit(min(limit, 500))
    if topic_id:
        stmt = stmt.where(AgentScheduledJob.topic_id == str(topic_id))
    if requester_id:
        stmt = stmt.where(AgentScheduledJob.requester_id == str(requester_id))
    if not include_terminal:
        stmt = stmt.where(AgentScheduledJob.status.in_((STATUS_PENDING, STATUS_RUNNING)))
    return list((await session.execute(stmt)).scalars().all())
