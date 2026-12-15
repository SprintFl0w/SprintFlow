"""Emoji task label parser for SprintFlow.

Parses and formats task labels in the format:
[Progress][Priority] ID - Type: Description [Tags]

Example: ⬜🟡 S6-4_3 - FE: Implement confirmation dialog 🎁
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

# Canonical task enums — the ONLY values stored on topics.
STATUS_VALUES = ("not_started", "in_progress", "checked-in", "completed", "blocked", "cancelled")
StatusType = Literal[
    "not_started",
    "in_progress",
    "checked-in",
    "completed",
    "blocked",
    "cancelled",
]

PriorityType = Literal["urgent", "high", "normal", "low", "trivial"]
ProgressType = Literal["empty", "started", "progressing", "mostly_done", "complete"]
PROGRESS_VALUES = ("empty", "started", "progressing", "mostly_done", "complete")
PRIORITY_VALUES = ("urgent", "high", "normal", "low", "trivial")

# Emoji mappings
PRIORITY_EMOJIS: dict[str, PriorityType] = {
    "🔴": "urgent",
    "🟠": "high",
    "🟡": "normal",
    "🟢": "low",
    "⚪": "trivial",
}

PROGRESS_EMOJIS: dict[str, ProgressType] = {
    "⬜": "empty",
    "🟨": "started",
    "🟧": "progressing",
    "🟦": "mostly_done",
    "🟩": "complete",
}

STATUS_EMOJIS: dict[str, StatusType] = {
    "☀️": "not_started",
    "☀": "not_started",
    "🛠️": "in_progress",
    "🛠": "in_progress",
    "🔳": "checked-in",
    "✅": "completed",
    "🚫": "blocked",
    "❌": "cancelled",
}

# Reverse mappings for formatting
PRIORITY_TO_EMOJI: dict[PriorityType, str] = {v: k for k, v in PRIORITY_EMOJIS.items()}
PROGRESS_TO_EMOJI: dict[ProgressType, str] = {v: k for k, v in PROGRESS_EMOJIS.items()}
STATUS_TO_EMOJI: dict[StatusType, str] = {v: k for k, v in STATUS_EMOJIS.items()}

# Task type emojis
TASK_TYPE_EMOJIS: dict[str, str] = {
    "feature": "🎁",
    "bug": "🐞",
    "maintenance": "🔧",
    "documentation": "📚",
    "innovation": "🚀",
    "security": "🔒",
    "design": "🎨",
    "testing": "🧪",
    "performance": "⚡",
    "mobile": "📱",
    "backend": "💻",
    "frontend": "🌐",
    "refactor": "🔄",
    "analytics": "📈",
    "communication": "💬",
    "milestone": "🎯",
    "scheduled": "🗓️",
    "hotfix": "🔥",
    "enhancement": "✨",
    "tooling": "🛠️",
}

# Common tags that appear after the title
COMMON_TAGS = set(TASK_TYPE_EMOJIS.values())


@dataclass
class ParsedTask:
    """Parsed task data from emoji label."""

    task_id: str
    task_type: str
    title: str
    priority: PriorityType
    progress: ProgressType
    status: StatusType
    tags: list[str]


def parse_task_label(text: str) -> ParsedTask | None:
    """Parse emoji task label from text.

    Args:
        text: Text containing task label (e.g., topic subject or message)

    Returns:
        ParsedTask if found, None otherwise

    Example:
        >>> text = "⬜🟡 S6-4_3 - FE: Implement confirmation dialog 🎁"
        >>> task = parse_task_label(text)
        >>> task.task_id
        'S6-4_3'
    """
    # More flexible pattern - just look for the core structure
    # Any emojis, then task ID, separator, type, title
    pattern = re.compile(
        r"^[\s]*"  # Leading whitespace
        r"(?P<emojis>[🔴🟠🟡🟢⚪⬜🟨🟩☀️☀🛠️🛠🔳✅🚫🚀]+)?"  # Optional emojis at start
        r"\s+"  # Space
        r"(?P<task_id>[\w-]+)"  # Task ID
        r"\s*[-:—]\s*"  # Separator (- or : or —)
        r"(?P<task_type>\w+):\s*"  # Task type
        r"(?P<rest>.+)$",  # Rest of the line (title + tags)
        re.MULTILINE,
    )

    match = pattern.search(text)
    if not match:
        return None

    # Parse emojis from start
    emojis_start = match.group("emojis") or ""
    emojis_end = ""
    title = match.group("rest")

    # Check if there are emojis at the end (tags)
    end_emoji_pattern = re.compile(r"^(.+?)[\s]+([🎁🐞🔧📚🚀🔒🎨🧪⚡📱💻🌐🔄📈💬🎯🗓️🔥✨☀️☀🛠️🛠🔳✅🚫🚀]+)$")
    end_match = end_emoji_pattern.match(title)
    if end_match:
        title = end_match.group(1).strip()
        emojis_end = end_match.group(2)
    else:
        # Try simpler pattern
        simple_end = re.compile(r"^(.+?)[\s]+([🎁🐞🔧📚🚀🔒🎨🧪⚡📱💻🌐🔄📈💬🎯🗓️🔥✨]+)$")
        simple_match = simple_end.match(title)
        if simple_match:
            title = simple_match.group(1).strip()
            emojis_end = simple_match.group(2)

    # Extract tags from end emojis
    tags = [e for e in emojis_end.split() if e]

    # Determine priority, progress, status from start emojis
    priority: PriorityType = "normal"
    progress: ProgressType = "empty"
    status: StatusType = "not_started"

    for emoji in emojis_start:
        if emoji in PRIORITY_EMOJIS:
            priority = PRIORITY_EMOJIS[emoji]
        elif emoji in PROGRESS_EMOJIS:
            progress = PROGRESS_EMOJIS[emoji]
        elif emoji in STATUS_EMOJIS:
            status = STATUS_EMOJIS[emoji]

    return ParsedTask(
        task_id=match.group("task_id"),
        task_type=match.group("task_type"),
        title=title,
        priority=priority,
        progress=progress,
        status=status,
        tags=tags,
    )


def format_task_label(parsed: ParsedTask) -> str:
    """Format task back to emoji label.

    Args:
        parsed: ParsedTask object

    Returns:
        Formatted task label string
    """
    progress_emoji = PROGRESS_TO_EMOJI.get(parsed.progress, "⬜")
    priority_emoji = PRIORITY_TO_EMOJI.get(parsed.priority, "🟡")
    STATUS_TO_EMOJI.get(parsed.status, "☀️")

    tags_str = " ".join(parsed.tags) if parsed.tags else ""
    separator = " " if tags_str else ""

    return (
        f"{progress_emoji}{priority_emoji} {parsed.task_id} - {parsed.task_type}: {parsed.title}{separator}{tags_str}"
    )


def extract_task_from_topic_subject(subject: str) -> ParsedTask | None:
    """Extract task data from topic subject.

    Args:
        subject: Topic subject line

    Returns:
        ParsedTask if subject contains task label, None otherwise
    """
    return parse_task_label(subject)


def extract_task_from_message(content: str) -> ParsedTask | None:
    """Extract task data from message content (if it's a task creation message).

    Args:
        content: Message content

    Returns:
        ParsedTask if message contains task label, None otherwise
    """
    # Look for #task command pattern
    task_command_pattern = re.compile(
        r"#task\s+(?P<label>.+)",
        re.IGNORECASE,
    )
    match = task_command_pattern.search(content)
    if match:
        return parse_task_label(match.group("label"))

    # Fall back to direct label search
    return parse_task_label(content)


# Command parsers for >status:, >assign:, etc.
COMMAND_PATTERNS = {
    "status": re.compile(r">status:\s*(?P<value>[🛠️🛠✅🚫🔳☀️☀🚀])", re.IGNORECASE),
    "progress": re.compile(r">progress:\s*(?P<value>[⬜🟨🟩])", re.IGNORECASE),
    "priority": re.compile(r">priority:\s*(?P<value>\w+)", re.IGNORECASE),
    "assign": re.compile(r">assign:\s*@(?P<value>[\w-]+)", re.IGNORECASE),
    "due": re.compile(r">due:\s*(?P<value>\d{4}-\d{2}-\d{2})", re.IGNORECASE),
    "tags": re.compile(r">tags:\s*(?P<value>[🎁🐞🔧📚🚀🔒\s]+)", re.IGNORECASE),
}


@dataclass
class Command:
    """Parsed command from message."""

    command_type: str
    value: str


def parse_commands(text: str) -> list[Command]:
    """Parse commands from message text.

    Args:
        text: Message text

    Returns:
        List of Command objects
    """
    commands: list[Command] = [
        Command(command_type=cmd_type, value=match.group("value"))
        for cmd_type, pattern in COMMAND_PATTERNS.items()
        for match in pattern.finditer(text)
    ]
    return commands


def map_status_emoji(emoji: str) -> StatusType:
    """Map status emoji to status string."""
    return STATUS_EMOJIS.get(emoji, "not_started")


def map_progress_emoji(emoji: str) -> ProgressType:
    """Map progress emoji to progress string."""
    return PROGRESS_EMOJIS.get(emoji, "empty")


def map_priority_text(text: str) -> PriorityType:
    """Map priority text to priority string."""
    priority_map: dict[str, PriorityType] = {
        "urgent": "urgent",
        "high": "high",
        "normal": "normal",
        "low": "low",
        "trivial": "trivial",
    }
    return priority_map.get(text.lower(), "normal")


# ── Canonical normalizers ───────────────────────────────────────────
# percent_to_progress bucket boundaries (percentages inclusive at the top
# of each bucket; see percent_to_progress)
_PROGRESS_PCT_STARTED_MAX = 33
_PROGRESS_PCT_PROGRESSING_MAX = 66
_PROGRESS_PCT_COMPLETE = 100

_STATUS_ALIASES: dict[str, str] = {
    "new": "not_started",
    "not-started": "not_started",
    "todo": "not_started",
    "planned": "not_started",
    "started": "in_progress",
    "in-progress": "in_progress",
    "working": "in_progress",
    "review": "checked-in",
    "checked_in": "checked-in",
    "checking": "checked-in",
    "testing": "checked-in",
    "deployed": "completed",
    "done": "completed",
    "finished": "completed",
}

_PROGRESS_ALIASES: dict[str, str] = {
    "not_started": "empty",
    "not-started": "empty",
    "in_progress": "started",
    "in-progress": "started",
    "progress": "started",
    "mid": "progressing",
    "ready": "mostly_done",
    "mostly-done": "mostly_done",
    "completed": "complete",
    "done": "complete",
    "finished": "complete",
    # spoken fractions — the vocabulary LLM toolcalls naturally emit
    # (2026-10: Sprinty's update_task/create_task used to advertise exactly
    # these, and every one of them silently normalized to "empty")
    "quarter": "started",
    "one_quarter": "started",
    "half": "progressing",
    "three_quarter": "mostly_done",
    "three_quarters": "mostly_done",
}

_PRIORITY_ALIASES: dict[str, str] = {}


def normalize_status(value: str | None) -> str:
    """Map any stored/legacy status spelling to the canonical value."""
    raw = (value or "not_started").strip().lower().replace(" ", "-")
    return _STATUS_ALIASES.get(raw, raw if raw in STATUS_VALUES else "not_started")


def percent_to_progress(pct: int) -> ProgressType:
    """Bucket a completion percentage into the canonical progress vocabulary.

    Shared by ``/progress 50%`` parsing and ``normalize_progress`` so every
    entry point maps the same percentage to the same bucket:
    0 -> empty, 1-33 -> started, 34-66 -> progressing, 67-99 -> mostly_done,
    100+ -> complete.
    """
    if pct <= 0:
        return "empty"
    if pct >= _PROGRESS_PCT_COMPLETE:
        return "complete"
    if pct <= _PROGRESS_PCT_STARTED_MAX:
        return "started"
    if pct <= _PROGRESS_PCT_PROGRESSING_MAX:
        return "progressing"
    return "mostly_done"


def normalize_progress(value: str | None) -> str:
    """Map any stored/legacy progress spelling to the canonical value.

    Unknown spellings fall back to ``empty`` — except numeric percentages
    (``"50%"``, ``"50"``), which bucket like the /progress command does
    instead of silently resetting the task's progress.
    """
    raw = (value or "empty").strip().lower().replace("-", "_").replace(" ", "_")
    mapped = _PROGRESS_ALIASES.get(raw)
    if mapped is not None:
        return mapped
    if raw in PROGRESS_VALUES:
        return raw
    raw = raw.removesuffix("%")
    if raw.isdigit():
        return percent_to_progress(int(raw))
    return "empty"


def normalize_priority(value: str | None) -> str:
    """Map any stored/legacy priority spelling to the canonical value."""
    raw = (value or "normal").strip().lower().replace("-", "_").replace(" ", "_")
    return _PRIORITY_ALIASES.get(raw, raw if raw in PRIORITY_VALUES else "normal")
