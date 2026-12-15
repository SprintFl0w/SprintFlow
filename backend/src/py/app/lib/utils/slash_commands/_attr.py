from __future__ import annotations

import re
from datetime import datetime, timedelta

from app.lib.utils.slash_commands._data import AssignCommand

#: commands that take a value need task_id + at least one more token
_MIN_PARTS_WITH_VALUE = 2


def parse_assign_command(text: str) -> AssignCommand | None:
    """Parse assign slash command.

    Supports:
    - /assign S6-4_3 @sarah
    - /assign S6-4_3 sarah
    - /a S6-4_3 @john (short)

    Returns: AssignCommand or None
    """
    text = text.strip()

    # Check for /assign or /a
    if not (text.startswith(("/assign", "/a "))):
        return None

    # Remove prefix
    text = text[7:].strip() if text.startswith("/assign") else text[3:].strip()

    if not text:
        return None

    parts = text.split()
    if len(parts) < _MIN_PARTS_WITH_VALUE:
        return None

    task_id = parts[0]
    assignee = parts[1].lstrip("@")

    return AssignCommand(task_id=task_id, assignee=assignee)


def parse_due_command(text: str) -> tuple[str, str] | None:
    """Parse due date slash command.

    Supports:
    - /due S6-4_3 2024-06-15
    - /due S6-4_3 --date 2024-06-15
    - /due S6-4_3 tomorrow
    - /due S6-4_3 next week
    - /d S6-4_3 2024-06-15 (short)

    Returns: (task_id, due_date_string) or None
    """
    text = text.strip()

    # Check for /due or /d
    if not (text.startswith(("/due", "/d "))):
        return None

    # Remove prefix
    text = text[4:].strip() if text.startswith("/due") else text[3:].strip()

    if not text:
        return None

    # Handle --date syntax
    if "--date" in text:
        date_match = re.search(r'--date\s+(?:"([^"]*)"|(\S+))', text)
        if date_match:
            date_match.group(1) or date_match.group(2)
            remaining = text[: date_match.start()]
        else:
            return None
    else:
        remaining = text

    # Extract task ID and due date
    parts = remaining.split()
    if len(parts) < _MIN_PARTS_WITH_VALUE:
        return None

    task_id = parts[0]
    due_value = parts[1]

    # Handle relative dates
    if due_value.lower() == "tomorrow":
        # local server date on purpose — due dates follow the server calendar
        due_value = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d")  # noqa: DTZ005
    elif due_value.lower() == "nextweek" or due_value.lower() == "next week":
        due_value = (datetime.now() + timedelta(weeks=1)).strftime("%Y-%m-%d")  # noqa: DTZ005
    elif due_value.lower() == "today":
        due_value = datetime.now().strftime("%Y-%m-%d")  # noqa: DTZ005

    return task_id, due_value


def parse_tags_command(text: str) -> tuple[str, list[str], str] | None:
    """Parse tags slash command.

    Supports:
    - /tags S6-4_3 🎁 🐞 🔧
    - /tags S6-4_3 --add "feature bug"
    - /tags S6-4_3 --clear
    - /t S6-4_3 frontend mobile (short)

    Returns: (task_id, tags_list, action) where action is 'set', 'add', or 'clear'
    """
    text = text.strip()

    # Check for /tags or /t
    if not (text.startswith(("/tags", "/t "))):
        return None

    # Remove prefix
    text = text[5:].strip() if text.startswith("/tags") else text[3:].strip()

    if not text:
        return None

    action = "set"  # Default action
    tags: list[str] = []

    # Handle --clear
    if "--clear" in text:
        action = "clear"

    # Handle --add
    if "--add" in text:
        action = "add"
        add_match = re.search(r'--add\s+(?:"([^"]*)"|(\S+))', text)
        if add_match:
            tags = (add_match.group(1) or add_match.group(2)).split()

    # Extract task ID
    parts = text.split()
    if not parts:
        return None

    task_id = parts[0]

    # Extract tags if not using --add
    if not tags:
        # Find the task ID position
        tag_start = 1
        # Skip over flags
        while tag_start < len(parts) and parts[tag_start].startswith("--"):
            tag_start += 1
            if tag_start < len(parts):
                tag_start += 1  # Skip flag value

        tags = parts[tag_start:]

    return task_id, tags, action
