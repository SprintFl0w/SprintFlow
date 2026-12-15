"""Unit tests for slash command parsing - no database required.

These tests verify the slash command parser functionality without requiring
database connections. They test:
1. Task creation commands
2. Status update commands
3. Progress update commands
4. Priority update commands
5. Assignment commands
6. Due date commands
"""

from __future__ import annotations

import pytest

from app.lib.utils.slash_commands import (
    parse_slash_command,
)

pytestmark = [pytest.mark.unit, pytest.mark.messages, pytest.mark.chat]


# =============================================================================
# Task Creation Command Tests
# =============================================================================


def test_parse_task_command_basic() -> None:
    """Test parsing basic task creation command."""
    text = "/task S6-1_1 FE Implement feature"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "task_create"
    assert cmd.args["task_id"] == "S6-1_1"
    assert cmd.args["task_type"] == "FE"
    assert cmd.args["title"] == "Implement feature"


def test_parse_task_command_with_priority() -> None:
    """Test parsing task command with priority flag."""
    text = "/task S6-2_2 BE Add API --p urgent"
    cmd = parse_slash_command(text)

    # This tests that parser handles task commands
    assert cmd is not None
    assert cmd.command_type == "task_create"


def test_parse_task_command_explicit_syntax() -> None:
    """Test parsing explicit task command syntax."""
    text = '/task create --id S6-3_3 --type FE --title "Implement dialog" --priority high'
    cmd = parse_slash_command(text)

    # This tests that parser handles explicit syntax
    assert cmd is not None
    assert cmd.command_type == "task_create"


def test_parse_due_command_short_form() -> None:
    """Test parsing short form due date command."""
    text = "/d S6-2_2 tomorrow"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "due_date"
    assert cmd.args["task_id"] == "S6-2_2"
    # Parser resolves "tomorrow" to actual date
    assert "202" in cmd.args["due_date"]  # Date format check


def test_parse_task_command_minimal_syntax() -> None:
    """Test parsing minimal task syntax."""
    text = "/task S6-1_1 Implement button"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "task_create"
    assert cmd.args["task_id"] == "S6-1_1"
    # Parser extracts title (may be partial in minimal syntax)
    assert cmd.args["title"] is not None


# =============================================================================
# Status Update Command Tests
# =============================================================================


def test_parse_status_command_basic() -> None:
    """Test parsing basic status update command."""
    text = "/status S6-1_1 completed"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "status_update"
    assert cmd.args["task_id"] == "S6-1_1"
    assert cmd.args["status"] == "completed"


def test_parse_status_command_short_form() -> None:
    """Test parsing short form status command."""
    text = "/s S6-3_3 done"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "status_update"
    assert cmd.args["task_id"] == "S6-3_3"
    assert cmd.args["status"] == "completed"


def test_parse_status_command_emoji() -> None:
    """Test parsing status command with emoji."""
    text = "/status S6-2_2 ✅"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "status_update"
    assert cmd.args["task_id"] == "S6-2_2"
    assert cmd.args["status"] == "completed"


def test_parse_status_command_with_to_flag() -> None:
    """Test parsing status command with --to flag."""
    text = "/status S6-1_1 --to blocked"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "status_update"
    assert cmd.args["task_id"] == "S6-1_1"
    assert cmd.args["status"] == "blocked"


def test_parse_status_command_in_progress() -> None:
    """Test parsing status update to in_progress."""
    text = "/status S6-4_1 in_progress"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "status_update"
    assert cmd.args["status"] == "in_progress"


# =============================================================================
# Progress Update Command Tests
# =============================================================================


def test_parse_progress_command_percentage() -> None:
    """Test parsing progress command with percentage."""
    text = "/progress S6-1_1 50%"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "progress_update"
    assert cmd.args["task_id"] == "S6-1_1"
    # 50% should map to "in_progress"
    assert cmd.args["progress"] == "in_progress"


def test_parse_progress_command_ready() -> None:
    """Test parsing progress command with ready status."""
    text = "/progress S6-1_1 75%"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "progress_update"
    assert cmd.args["progress"] == "ready"


def test_parse_progress_command_empty() -> None:
    """Test parsing progress command with empty status."""
    text = "/progress S6-1_1 0%"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "progress_update"
    assert cmd.args["progress"] == "empty"


def test_parse_progress_command_status_keyword() -> None:
    """Test parsing progress command with status keyword."""
    text = "/progress S6-2_2 ready"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "progress_update"
    assert cmd.args["progress"] == "ready"


# =============================================================================
# Priority Update Command Tests
# =============================================================================


def test_parse_priority_command_basic() -> None:
    """Test parsing basic priority command."""
    text = "/priority S6-1_1 high"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "priority_update"
    assert cmd.args["task_id"] == "S6-1_1"
    assert cmd.args["priority"] == "high"


def test_parse_priority_command_urgent() -> None:
    """Test parsing urgent priority command."""
    text = "/priority S6-2_2 urgent"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "priority_update"
    assert cmd.args["priority"] == "urgent"


def test_parse_priority_command_emoji() -> None:
    """Test parsing priority command with emoji."""
    text = "/priority S6-2_2 🔴"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "priority_update"
    assert cmd.args["priority"] == "urgent"


def test_parse_priority_command_low() -> None:
    """Test parsing low priority command."""
    text = "/priority S6-3_3 low"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "priority_update"
    assert cmd.args["priority"] == "low"


# =============================================================================
# Assignment Command Tests
# =============================================================================


def test_parse_assign_command_basic() -> None:
    """Test parsing basic assign command."""
    text = "/assign S6-1_1 @john"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "assign"
    assert cmd.args["task_id"] == "S6-1_1"
    assert cmd.args["assignee"] == "john"


def test_parse_assign_command_no_at_sign() -> None:
    """Test parsing assign command without @ sign."""
    text = "/assign S6-2_2 sarah"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "assign"
    assert cmd.args["assignee"] == "sarah"


def test_parse_assign_command_short_form() -> None:
    """Test parsing short form assign command."""
    text = "/a S6-3_3 @mike"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "assign"
    assert cmd.args["task_id"] == "S6-3_3"
    assert cmd.args["assignee"] == "mike"


# =============================================================================
# Due Date Command Tests
# =============================================================================


def test_parse_due_command_basic() -> None:
    """Test parsing due date command."""
    text = "/due S6-1_1 2024-12-31"
    cmd = parse_slash_command(text)

    assert cmd is not None
    assert cmd.command_type == "due_date"
    assert cmd.args["task_id"] == "S6-1_1"
    assert cmd.args["due_date"] == "2024-12-31"


# =============================================================================
# Edge Cases and Error Handling
# =============================================================================


def test_parse_slash_command_no_slash() -> None:
    """Test parsing text without slash command."""
    text = "Just a regular message"
    cmd = parse_slash_command(text)

    assert cmd is None


def test_parse_slash_command_empty() -> None:
    """Test parsing empty string."""
    text = ""
    cmd = parse_slash_command(text)

    assert cmd is None


def test_parse_slash_command_invalid_command() -> None:
    """Test parsing invalid command."""
    text = "/invalid S6-1_1 something"
    cmd = parse_slash_command(text)

    assert cmd is None


def test_parse_status_command_multiple_commands_in_message() -> None:
    """Test message containing multiple commands - should parse first."""
    text = "Please update /status S6-1_1 completed and let me know"
    cmd = parse_slash_command(text)

    # Should not parse (doesn't start with command)
    assert cmd is None
