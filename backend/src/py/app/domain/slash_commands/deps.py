"""Dependency providers for slash commands module."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.domain.slash_commands.services import SlashCommandService


def provide_slash_command_service() -> type[SlashCommandService]:
    """Provide the slash command service."""
    from app.domain.slash_commands.services import SlashCommandService

    return SlashCommandService


__all__ = ["provide_slash_command_service"]
