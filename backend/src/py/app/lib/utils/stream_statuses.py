"""Custom per-stream status vocabularies.

A stream MAY override the global status vocabulary with a JSONB ``statuses``
list on the ``stream`` row:

    [
        {"value": "backlog",     "label": "Backlog",   "color": "#8B8FA3",
         "emoji": "🗃️", "semantic": "not_started"},
        {"value": "in_review",   "label": "In Review", "color": "#F59E0B",
         "emoji": "🔍", "semantic": "checked-in"},
        {"value": "shipped",     "label": "Shipped",   "color": "#34D399",
         "emoji": "✅", "semantic": "done"},
        {"value": "dropped",     "label": "Dropped",   "color": "#F87171",
         "emoji": "🗑️", "semantic": "cancelled"}
    ]

Rules:
- When a stream defines statuses, topic status values in that stream must be
  one of the custom ``value``s.
- ``semantic`` maps the global slash-command shortcuts (/done, /working,
  /block, /checkin, /cancel, /reopen and aliases) onto the custom workflow;
  when omitted, a custom value equal to the global value matches directly.
- ``null``/empty statuses ⇒ global vocabulary (``emoji_parser``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import select

from app.db import models as m

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy.ext.asyncio import AsyncSession


async def load_stream_statuses(session: AsyncSession, stream_id: str | UUID | None) -> list[dict] | None:
    """The stream's custom status definitions, or None for the global set."""
    if stream_id is None:
        return None
    row = await session.execute(select(m.Stream.statuses).where(m.Stream.id == str(stream_id)))
    statuses = row.scalar_one_or_none()
    return statuses or None


def status_values(statuses: list[dict] | None) -> set[str]:
    """The set of valid status values for a (possibly custom) vocabulary."""
    if not statuses:
        return set()
    return {str(s.get("value", "")).strip() for s in statuses if str(s.get("value", "")).strip()}


def semantic_of(statuses: list[dict] | None, value: str) -> str:
    """The workflow semantic of a resolved status value (itself when unknown).

    The inverse of ``resolve_semantic``: a custom "🔍 In review" entry with
    ``semantic: "checked-in"`` reports ``checked-in`` for that value, so
    feature code can ask "did the task enter a WORKING state?" without
    knowing the stream's vocabulary.
    """
    wanted = str(value or "").strip().lower()
    for entry in statuses or []:
        if str(entry.get("value", "")).strip().lower() == wanted:
            semantic = str(entry.get("semantic", "")).strip()
            return semantic or wanted
    return wanted


def resolve_semantic(statuses: list[dict] | None, semantic: str) -> str | None:
    """Map a global semantic ("done", "blocked", …) to the custom value.

    Match order: an entry whose ``semantic`` equals the requested semantic,
    then an entry whose ``value`` equals it directly.
    """
    if not statuses:
        return None
    for entry in statuses:
        if str(entry.get("semantic", "")).strip() == semantic:
            return str(entry.get("value", "")).strip() or None
    for entry in statuses:
        if str(entry.get("value", "")).strip() == semantic:
            return semantic
    return None


async def validate_status(session: AsyncSession, stream_id: str | UUID | None, status: str) -> str:
    """Validate ``status`` against the stream's vocabulary.

    Returns the resolved value; raises ``ValueError`` when the stream defines
    a custom workflow and the value is not part of it.
    """
    statuses = await load_stream_statuses(session, stream_id)
    if statuses is None:
        # Global vocabulary — normalization already handled aliases; accept
        # anything that survived normalization (callers normalize first).
        return status
    values = status_values(statuses)
    if not values:
        return status
    if status in values:
        return status
    msg = f"status '{status}' is not valid for this project — allowed: {', '.join(sorted(values))}"
    raise ValueError(msg)


async def resolve_status_input(session: AsyncSession, stream_id: str | UUID | None, status: str | None) -> str:
    """Normalize + validate a user-supplied status for a stream.

    Custom vocabulary values are accepted verbatim BEFORE global alias
    normalization runs (``normalize_status`` would otherwise coerce unknown
    values to ``not_started``, erasing custom workflows). Global aliases
    (emoji/words) map next; the custom vocabulary is then enforced.
    Raises ``ValueError`` when the custom vocabulary rejects the value.
    """
    from app.lib.utils.emoji_parser import normalize_status

    statuses = await load_stream_statuses(session, stream_id)
    raw = str(status or "").strip().lower()
    if statuses and raw in status_values(statuses):
        return raw
    resolved = normalize_status(status)
    return await validate_status(session, stream_id, resolved)


async def default_status_for_stream(session: AsyncSession, stream_id: str | UUID | None) -> str:
    """The default status for a NEW topic in a stream.

    Custom workflow ⇒ its first value; otherwise the global default.
    """
    statuses = await load_stream_statuses(session, stream_id)
    if statuses:
        first = str(statuses[0].get("value", "")).strip()
        if first:
            return first
    return "not_started"
