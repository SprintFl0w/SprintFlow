"""Slash-command dataclasses."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.lib.utils.slash_commands._tables import PriorityType, ProgressType, StatusType


@dataclass
class SlashCommand:
    """Parsed slash command."""

    command_type: str  # 'task', 'status', 'progress', 'priority', 'assign', 'due', 'tags'
    args: dict = field(default_factory=dict)
    raw_text: str = ""


@dataclass
class TaskCreateCommand:
    """Parsed task creation command."""

    task_id: str | None = None
    task_type: str | None = None
    title: str | None = None
    priority: PriorityType = "normal"
    status: StatusType = "not_started"
    progress: ProgressType = "empty"
    tags: list[str] = field(default_factory=list)
    assignee: str | None = None
    due_date: str | None = None


@dataclass
class StatusUpdateCommand:
    """Parsed status update command.

    ``status`` doubles as the parsed VALUE slot for ``parse_progress_command``
    (which stores a ``ProgressType`` there) — consumers only forward it into
    the executor's args dict.
    """

    task_id: str
    status: StatusType | ProgressType | None = None
    progress: ProgressType | None = None


@dataclass
class AssignCommand:
    """Parsed assignment command."""

    task_id: str
    assignee: str
