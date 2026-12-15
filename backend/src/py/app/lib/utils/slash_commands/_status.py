from __future__ import annotations

import re
from typing import cast

from app.lib.utils.emoji_parser import (
    PRIORITY_EMOJIS,
    PROGRESS_EMOJIS,
    STATUS_EMOJIS,
    percent_to_progress,
)
from app.lib.utils.slash_commands._data import StatusUpdateCommand
from app.lib.utils.slash_commands._tables import (
    PRIORITY_ALIASES,
    PROGRESS_ALIASES,
    STATUS_ALIASES,
    PriorityType,
    ProgressType,
    StatusType,
)


def parse_status_command(text: str) -> StatusUpdateCommand | None:
    """Parse status update slash command.

    Supports:
    - /status S6-4_3 in_progress
    - /status S6-4_3 --to completed
    - /status S6-4_3 ✅
    - /s S6-4_3 done (short)
    """
    text = text.strip()

    # Check for /status or /s
    if not (text.startswith(("/status", "/s "))):
        return None

    # Remove prefix
    text = text[7:].strip() if text.startswith("/status") else text[3:].strip()

    if not text:
        return None

    # Handle --to syntax
    if "--to" in text:
        to_match = re.search(r'--to\s+(?:"([^"]*)"|(\S+))', text)
        if to_match:
            status_value = to_match.group(1) or to_match.group(2)
            # unknown tokens pass through untouched — the executor's
            # normalize_status has the final say
            status = cast("StatusType", STATUS_ALIASES.get(status_value.lower(), status_value.lower()))
            remaining = text[: to_match.start()]
        else:
            status = None
            remaining = text
    else:
        status = None
        remaining = text

    # Extract task ID (first token)
    parts = remaining.split()
    if not parts:
        return None

    task_id = parts[0]

    # Get status from remaining text if not already found
    if not status and len(parts) > 1:
        status_value = parts[1]
        status = cast("StatusType", STATUS_ALIASES.get(status_value.lower(), status_value.lower()))

    # Check if remaining text is emoji
    if not status and len(parts) > 1:
        potential_emoji = parts[1]
        if potential_emoji in STATUS_EMOJIS:
            status = STATUS_EMOJIS[potential_emoji]

    return StatusUpdateCommand(
        task_id=task_id,
        status=status,
    )


def _resolve_progress_token(token: str) -> ProgressType:
    """Map one progress token (canonical word, alias, emoji or percentage)
    to its value. Unknown tokens pass through untouched — the executor's
    ``normalize_progress`` has the final say.
    """
    if "%" in token:
        try:
            return percent_to_progress(int(token.replace("%", "").strip()))
        except ValueError:
            pass
    if token in PROGRESS_EMOJIS:
        return PROGRESS_EMOJIS[token]
    lowered = token.lower()
    # unknown tokens pass through untouched — the executor's
    # normalize_progress has the final say
    return cast("ProgressType", PROGRESS_ALIASES.get(lowered, lowered))


def parse_progress_command(text: str) -> StatusUpdateCommand | None:
    """Parse progress update slash command.

    Supports:
    - /progress S6-4_3 50%
    - /progress S6-4_3 --to ready
    - /progress S6-4_3 🟨
    - /progress (context-based, no task_id)
    - /p S6-4_3 75% (short)
    """
    text = text.strip()

    # Check for /progress or /p
    if not (text.startswith(("/progress", "/prog ", "/p "))):
        return None

    # Remove prefix
    if text.startswith("/progress"):
        text = text[9:].strip()
    elif text.startswith("/prog"):
        text = text[5:].strip()
    else:
        text = text[3:].strip()

    # Allow empty text for context-based commands (uses topic from request)
    if not text:
        return StatusUpdateCommand(task_id="", status=None)

    # Handle --to syntax
    if "--to" in text:
        to_match = re.search(r'--to\s+(?:"([^"]*)"|(\S+))', text)
        if to_match:
            progress_value = to_match.group(1) or to_match.group(2)
            progress = _resolve_progress_token(progress_value)
            remaining = text[: to_match.start()]
        else:
            progress = None
            remaining = text
    else:
        progress = None
        remaining = text

    # Extract task ID and progress value
    parts = remaining.split()
    if not parts:
        # --to with no task id: keep the already-parsed value — dropping it
        # here made "/progress --to 50%" silently reset progress to empty.
        return StatusUpdateCommand(task_id="", status=progress)

    first_part = parts[0]

    if first_part in PROGRESS_ALIASES or "%" in first_part or first_part in PROGRESS_EMOJIS:
        # A bare value — applies to the current topic, no task id.
        progress = _resolve_progress_token(first_part)
        return StatusUpdateCommand(task_id="", status=progress)

    task_id = first_part
    if len(parts) > 1 and not progress:
        progress = _resolve_progress_token(parts[1])

    return StatusUpdateCommand(
        task_id=task_id,
        status=progress,
    )


def parse_priority_command(text: str) -> tuple[str, PriorityType] | None:
    """Parse priority update slash command.

    Supports:
    - /priority urgent            (current topic — chat-first form)
    - /priority S6-4_3 high
    - /priority S6-4_3 --to urgent
    - /priority S6-4_3 🔴
    - /p S6-4_3 normal (short)

    Returns: (task_id, priority) or None. ``task_id`` is "" when the value
    applies to the current topic.
    """
    text = text.strip()

    # Check for /priority or /p but not /progress or /p followed by progress syntax
    if not text.startswith("/priority") and not text.startswith("/p "):
        return None

    # Remove prefix
    text = (text[9:] if text.startswith("/priority") else text[3:]).strip()
    if not text:
        return None

    task_id = ""
    # --to syntax: "/priority [task_id] --to urgent"
    if "--to" in text:
        to_match = re.search(r'--to\s+(?:"([^"]*)"|(\S+))', text)
        if to_match is None:
            return None
        priority_value = to_match.group(1) or to_match.group(2)
        task_id = text[: to_match.start()].strip()
    else:
        parts = text.split()
        if not parts:
            return None
        priority_value = parts[0]
        if len(parts) > 1:
            task_id, priority_value = parts[0], parts[1]
        elif not (_looks_like_priority(parts[0]) or parts[0] in PRIORITY_EMOJIS):
            # "/priority bogus" — a lone token that names no priority
            return None

    return task_id, _resolve_priority(priority_value)


def _resolve_priority(token: str) -> PriorityType:
    """Map a priority token (name, alias or emoji) to its canonical value."""
    if token in PRIORITY_EMOJIS:
        return PRIORITY_EMOJIS[token]
    # unknown tokens pass through untouched — the executor's
    # normalize_priority has the final say
    return cast("PriorityType", PRIORITY_ALIASES.get(token.lower(), token.lower()))


def _looks_like_priority(token: str) -> bool:
    """True when a bare token names a priority (canonical names or aliases)."""
    canonical = {"urgent", "high", "normal", "low", "trivial"}
    return token.lower() in canonical or token.lower() in {name.lower() for name in PRIORITY_ALIASES}
