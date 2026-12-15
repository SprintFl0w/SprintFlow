"""Slash command schemas for SprintFlow."""

from __future__ import annotations

from typing import Any

from msgspec import Struct


class SlashCommandParseRequest(Struct, kw_only=True):
    """Request for parsing a slash command."""

    content: str
    topic_id: str


class SlashCommandParseResponse(Struct, kw_only=True):
    """Response from parsing a slash command."""

    is_command: bool
    command_type: str | None = None
    args: dict[str, Any] | None = None
    error: str | None = None
    preview: str | None = None


class SlashCommandExecuteRequest(Struct, kw_only=True):
    """Request for executing a slash command.

    ``user_id`` is a legacy fallback: the authenticated user is authoritative
    (controllers derive the sender from the request identity), so it must not
    be required — clients that omit it previously 400'd the whole command.
    """

    content: str
    topic_id: str
    user_id: str | None = None
