"""Message schemas for SprintFlow."""

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel

from app.db.models import Message


class MessageCreate(BaseModel):
    """Schema for creating a message."""

    topic_id: str | None = None
    content: str
    is_first_message: bool = False
    # F4: detached uploads to claim onto this message
    attachment_ids: list[str] = []
    # Sprinty asked-from context (2026-10): the stream the sender is
    # looking at when they dispatch the agent (quick-add capture bar's
    # Sprinty mode). Never stored on the message — it only scopes the
    # dispatched agent run (validated + access-checked there).
    context_stream_id: str | None = None
    # Structured meta (2026-10-27): call-share announcements carry
    # {"kind": "share_event", "share": "board|screen|video|…"} so the
    # meeting thread renders them as stage actions. Plain chat: null.
    meta: dict | None = None


class ReactionRequest(BaseModel):
    """Body for adding/toggling a message reaction."""

    emoji: str


class ReactionSummary(BaseModel):
    """Aggregated reaction counts for one emoji."""

    emoji: str
    count: int
    users: list[str] = []
    user_ids: list[str] = []


class UserResponseSimple(BaseModel):
    """Simple user response for embedding in other responses."""

    id: str
    username: str | None = None
    name: str | None = None
    email: str
    avatar_url: str | None = None
    is_bot: bool = False
    # Powers the SUPERUSER role badge next to message sender names.
    is_superuser: bool = False
    is_verified: bool
    joined_at: str


class MessageResponse(BaseModel):
    """Schema for message response."""

    id: str
    topic_id: str
    sender_id: str
    sender_type: str = "user"
    sender: UserResponseSimple
    content: str
    rendered_content: str | None
    is_edited: bool
    edited_at: datetime | None
    is_deleted: bool
    is_first_message: bool
    created_at: str
    reactions: list[dict] = []
    attachments: list[dict] = []  # F4: file attachments (raw_url, preview_kind, …)
    # Structured message meta — call_started rows carry
    # {"kind": "call_started", "room", "mode", "actor_id"} so clients can
    # collapse consecutive announcements (plain chat messages: null).
    meta: dict | None = None

    @classmethod
    def from_orm(cls, message: Message) -> MessageResponse:
        """Create response from ORM model."""
        return cls(
            id=str(message.id),
            topic_id=str(message.topic_id),
            sender_id=str(message.sender_id),
            sender_type=getattr(message, "sender_type", None) or "user",
            sender=UserResponseSimple(
                id=str(message.sender.id),
                username=message.sender.username,
                name=message.sender.name,
                email=message.sender.email,
                avatar_url=message.sender.avatar_url,
                is_bot=bool(getattr(message.sender, "is_bot", False)),
                is_superuser=bool(getattr(message.sender, "is_superuser", False)),
                is_verified=message.sender.is_verified,
                joined_at=message.sender.joined_at.isoformat() if message.sender.joined_at else "",
            ),
            content=message.content,
            rendered_content=message.rendered_content,
            is_edited=message.is_edited,
            # field is datetime | None — pass the datetime itself (the old
            # isoformat() round-trip parsed back to the identical value)
            edited_at=message.edited_at,
            is_deleted=message.is_deleted,
            is_first_message=message.is_first_message,
            created_at=message.created_at.isoformat(),
            meta=getattr(message, "meta", None),
            reactions=[
                {"emoji": r.emoji, "user_id": str(r.user_id), "user_name": r.user.name} for r in message.reactions
            ]
            if message.reactions
            else [],
        )
