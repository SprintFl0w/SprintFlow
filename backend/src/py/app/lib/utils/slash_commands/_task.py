from __future__ import annotations

import re
from typing import cast

from app.lib.utils.slash_commands._data import TaskCreateCommand
from app.lib.utils.slash_commands._tables import (
    PRIORITY_ALIASES,
    PROGRESS_ALIASES,
    STATUS_ALIASES,
    PriorityType,
    ProgressType,
    StatusType,
)

#: minimal syntax: task_id + type + title
_MINIMAL_PARTS_WITH_TITLE = 3


def parse_task_command(text: str) -> TaskCreateCommand | None:
    """Parse task creation slash command.

    Supports multiple syntaxes:

    1. Emoji style (paste-friendly):
       /task S6-4_3 FE: Implement dialog 🎁 ☀️

    2. Explicit syntax:
       /task create --id S6-4_3 --type FE --title "Implement dialog" --priority normal

    3. Short syntax (typing-friendly):
       /task S6-4_3 FE Implement dialog --p normal --s in_progress

    4. Minimal syntax:
       /task S6-4_3 Implement dialog
    """
    text = text.strip()

    # Remove /task prefix
    if not text.startswith("/task"):
        return None

    text = text[5:].strip()
    if not text:
        return None

    # Handle explicit syntax with --flags
    if "--" in text:
        return _parse_explicit_task_command(text)

    # Try emoji-style parsing
    task = _parse_emoji_task_command(text)
    if task:
        return task

    # Fall back to minimal syntax
    return _parse_minimal_task_command(text)


def _parse_explicit_task_command(text: str) -> TaskCreateCommand:
    """Parse explicit syntax: --flag value or --flag=value"""
    cmd = TaskCreateCommand()

    # Extract --flags
    # `[=:]?`      — accept "--flag=value" and "--flag: value"
    # `\s*`        — accept "--flag value" (space-separated)
    # `(?!-)(\S+)` — value is the next token unless it starts another flag
    flag_pattern = re.compile(r'--(\w+)[=:]?\s*(?:"([^"]*)"|(?!-)(\S+))?')

    # Remove flags from text
    remaining = flag_pattern.sub("", text).strip()

    # Parse flags
    for match in flag_pattern.finditer(text):
        flag_name = match.group(1).lower()
        flag_value = match.group(2) or match.group(3) or ""

        if flag_name in ("id", "task_id"):
            cmd.task_id = flag_value
        elif flag_name in ("type", "task_type"):
            cmd.task_type = flag_value
        elif flag_name in ("title", "desc", "description"):
            cmd.title = flag_value
        elif flag_name in ("p", "priority"):
            # unknown tokens pass through untouched — the executor's
            # normalize_priority has the final say
            cmd.priority = cast("PriorityType", PRIORITY_ALIASES.get(flag_value.lower(), flag_value.lower()))
        elif flag_name in ("s", "status"):
            cmd.status = cast("StatusType", STATUS_ALIASES.get(flag_value.lower(), flag_value.lower()))
        elif flag_name in ("prog", "progress"):
            cmd.progress = cast("ProgressType", PROGRESS_ALIASES.get(flag_value.lower(), flag_value.lower()))
        elif flag_name in ("t", "tags"):
            cmd.tags = flag_value.split()
        elif flag_name in ("a", "assignee", "assign"):
            cmd.assignee = flag_value.lstrip("@")
        elif flag_name in ("due", "date"):
            cmd.due_date = flag_value

    # Extract remaining text for title
    if not cmd.title and remaining:
        cmd.title = remaining.strip()

    return cmd


def _parse_emoji_task_command(text: str) -> TaskCreateCommand | None:
    """Parse emoji-style command using existing emoji parser"""
    from app.lib.utils.emoji_parser import parse_task_label

    task = parse_task_label(text)
    if not task:
        return None

    return TaskCreateCommand(
        task_id=task.task_id,
        task_type=task.task_type,
        title=task.title,
        priority=task.priority,
        status=task.status,
        progress=task.progress,
        tags=task.tags,
    )


def _parse_minimal_task_command(text: str) -> TaskCreateCommand:
    """Parse minimal syntax: task_id type title"""
    cmd = TaskCreateCommand()

    parts = text.split(None, 2)
    if not parts:
        return cmd

    # First part: task ID
    cmd.task_id = parts[0]

    # Second part: type (e.g., FE, BE, BUG)
    if len(parts) > 1:
        type_part = parts[1].rstrip(":")
        cmd.task_type = type_part.upper()

    # Third part: title
    if len(parts) >= _MINIMAL_PARTS_WITH_TITLE:
        cmd.title = parts[2]

    return cmd
