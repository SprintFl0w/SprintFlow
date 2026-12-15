"""Slash commands for SprintFlow task management.

Provides typing-friendly commands for task creation and updates.

## Task Creation

Basic syntax (emoji-style, paste-friendly):
```
/task S6-4_3 FE: Implement confirmation dialog 🎁 ☀️
```

Explicit syntax (natural language):
```
/task create --id S6-4_3 --type FE --title "Implement confirmation dialog" --priority normal --status not_started --tags "feature morning"
```

Short syntax (typing-friendly):
```
/task S6-4_3 FE Implement dialog --p normal --s in_progress
```

## Status Updates

Natural syntax:
```
/status S6-4_3 started
/status S6-4_3 --to in_progress
/status S6-4_3 ✅
```

## Command Vocabulary

/status, /progress, /priority, /assign, /unassign, /due, /tags, /title,
/desc, /sprint join|leave, /task, /list, /help, /poll — see
``parse_slash_command`` for the dispatcher and the ``parse_*`` helpers
for each command's grammar.
"""

from app.lib.utils.slash_commands._attr import parse_assign_command, parse_due_command, parse_tags_command
from app.lib.utils.slash_commands._data import AssignCommand, SlashCommand, StatusUpdateCommand, TaskCreateCommand
from app.lib.utils.slash_commands._dispatch import parse_slash_command
from app.lib.utils.slash_commands._status import parse_priority_command, parse_progress_command, parse_status_command
from app.lib.utils.slash_commands._tables import PriorityType, ProgressType, StatusType
from app.lib.utils.slash_commands._task import parse_task_command

__all__ = [
    "AssignCommand",
    "PriorityType",
    "ProgressType",
    "SlashCommand",
    "StatusType",
    "StatusUpdateCommand",
    "TaskCreateCommand",
    "parse_assign_command",
    "parse_due_command",
    "parse_priority_command",
    "parse_progress_command",
    "parse_slash_command",
    "parse_status_command",
    "parse_tags_command",
    "parse_task_command",
]
