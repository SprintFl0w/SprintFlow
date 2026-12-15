"""Slash command controllers for SprintFlow."""

from __future__ import annotations

from typing import TYPE_CHECKING
from uuid import UUID

from litestar import Controller, post
from litestar.channels import ChannelsPlugin
from litestar.di import Provide

from app.domain.messages.deps import provide_message_service
from app.domain.messages.services import MessageService
from app.domain.slash_commands.schemas import (
    SlashCommandExecuteRequest,
    SlashCommandParseRequest,
    SlashCommandParseResponse,
)
from app.domain.slash_commands.services import SlashCommandService
from app.lib.utils.slash_commands import parse_slash_command

if TYPE_CHECKING:
    from app.db import models as m


class SlashCommandController(Controller):
    """Controller for slash command operations."""

    path = "/api/slash-commands"
    dependencies = {"message_service": Provide(provide_message_service)}

    @post("/parse")
    async def parse_command(
        self,
        data: SlashCommandParseRequest,
    ) -> SlashCommandParseResponse:
        """Parse a slash command without executing it.

        This endpoint validates and previews what a slash command will do
        before the user confirms execution.
        """
        result = SlashCommandService.parse_command(data.content)

        return SlashCommandParseResponse(
            is_command=result["is_command"],
            command_type=result["command_type"],
            args=result["args"],
            error=result["error"],
            preview=result["preview"],
        )

    @post("/execute")
    async def execute_command(
        self,
        data: SlashCommandExecuteRequest,
        message_service: MessageService,
        channels: ChannelsPlugin,
        current_user: m.User,
    ) -> dict:
        """Execute a slash command on a topic.

        This endpoint parses and executes a slash command, updating
        topic metadata without creating a message.
        """
        # Parse the command
        parsed = parse_slash_command(data.content)

        if parsed is None:
            return {
                "success": False,
                "error": f"Invalid command: {data.content.split()[0] if data.content.split() else data.content}",
            }

        # Validate command has required parameters
        param_field = parsed.command_type.split("_")[0]  # 'status', 'progress', 'priority'
        param_value = parsed.args.get(param_field)

        if parsed.command_type in ["status_update", "progress_update", "priority_update"] and not param_value:
            return {
                "success": False,
                "error": f"Missing parameters for {parsed.command_type}. Usage: {parsed.command_type.replace('_update', '')} <task_id> <value>",
            }

        # Get the topic
        topic = await message_service._get_topic(data.topic_id)
        if not topic:
            return {
                "success": False,
                "error": "Topic not found",
            }

        sender_id = str(current_user.id)

        # Process the command
        try:
            await message_service._process_slash_commands(
                # Create a mock message for the activity log
                type(
                    "MockMessage",
                    (),
                    {
                        "id": None,
                        "topic_id": data.topic_id,
                        "sender_id": sender_id,
                    },
                )(),
                parsed,
                channels=channels,
            )

        except Exception as e:  # noqa: BLE001 — command errors are returned to the client as a structured failure, not a 500
            return {
                "success": False,
                "error": str(e),
            }
        else:
            return {
                "success": True,
                "command_type": parsed.command_type,
                "args": parsed.args,
            }
