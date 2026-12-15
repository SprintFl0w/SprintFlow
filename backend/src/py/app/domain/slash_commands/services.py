"""Slash command service for SprintFlow."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.lib.utils.slash_commands import parse_slash_command

if TYPE_CHECKING:
    from app.lib.utils.slash_commands import SlashCommand


class SlashCommandService:
    """Service for parsing and executing slash commands."""

    @staticmethod
    def parse_command(content: str) -> dict:
        """Parse a slash command and return structured data.

        Args:
            content: The message content that may contain a slash command

        Returns:
            Dictionary with parsing results
        """
        # Check if content starts with a slash
        if not content.strip().startswith("/"):
            return {
                "is_command": False,
                "command_type": None,
                "args": None,
                "error": None,
                "preview": None,
            }

        # Try to parse the command
        parsed = parse_slash_command(content)

        if parsed is None:
            return {
                "is_command": True,
                "command_type": "unknown",
                "args": None,
                "error": f"Invalid command: {content.split()[0] if content.split() else content}",
                "preview": None,
            }

        # Generate a preview of what the command will do
        preview = SlashCommandService._generate_preview(parsed)

        return {
            "is_command": True,
            "command_type": parsed.command_type,
            "args": parsed.args,
            "error": None,
            "preview": preview,
        }

    @staticmethod
    def _generate_preview(parsed: SlashCommand) -> str:
        """Generate a human-readable preview of the command effect."""
        command_type = parsed.command_type
        args = parsed.args

        if command_type == "status_update":
            status = args.get("status", "unknown")
            return f"Update status to: {status}"
        if command_type == "progress_update":
            progress = args.get("progress", "unknown")
            return f"Update progress to: {progress}"
        if command_type == "priority_update":
            priority = args.get("priority", "unknown")
            return f"Set priority to: {priority}"
        if command_type == "assign":
            assignee = args.get("assignee", "unknown")
            return f"Assign to: {assignee}"
        if command_type == "due_date":
            due_date = args.get("due_date", "unknown")
            return f"Set due date to: {due_date}"
        if command_type == "tags_update":
            tags = args.get("tags", [])
            action = args.get("action", "set")
            return f"{action.capitalize()} tags: {', '.join(tags)}"
        if command_type == "task_create":
            task_id = args.get("task_id", "unknown")
            title = args.get("title", "Untitled")
            return f"Create task: {task_id} - {title}"
        return f"Execute {command_type}"
