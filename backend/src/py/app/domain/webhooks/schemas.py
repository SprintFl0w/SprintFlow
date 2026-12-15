"""Schemas for webhook bot management."""

from __future__ import annotations

import msgspec


class BotCreate(msgspec.Struct):
    """Registration payload for a new webhook bot."""

    name: str
    service: str
    description: str | None = None
    default_stream_id: str | None = None
    default_topic_subject: str | None = None
    secret: str | None = None


class BotUpdate(msgspec.Struct, omit_defaults=True):
    """Partial update for a registered webhook bot."""

    name: str | msgspec.UnsetType | None = msgspec.UNSET
    description: str | msgspec.UnsetType | None = msgspec.UNSET
    default_stream_id: str | msgspec.UnsetType | None = msgspec.UNSET
    default_topic_subject: str | msgspec.UnsetType | None = msgspec.UNSET
    secret: str | msgspec.UnsetType | None = msgspec.UNSET
    is_active: bool | msgspec.UnsetType | None = msgspec.UNSET
