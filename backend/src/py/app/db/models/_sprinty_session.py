"""Sprinty conversation session model.

A session is one continuous Sprinty conversation inside a topic (a Sprinty
DM thread, or a sprint topic where someone @mentions Sprinty). Sessions:

- give the agent real multi-turn memory — the LLM sees the session's prior
  exchanges instead of the topic's last-10-messages soup,
- power the DM chat UI's session grouping ("private chats group Sprinty by
  sessions") and the "New session" action.

A session is keyed by ``(topic_id, requester_id)`` and stays "open" while
the requester keeps talking within ``SPRINTY_SESSION_GAP_MINUTES`` (see
``app.domain.bots.agent.sessions``); after the gap the next message starts a
fresh session. ``start_message_id`` pins the first message so the chat UI
can draw the exact boundary, and the agent history window can be replayed.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._message import Message
    from app.db.models._topic import Topic
    from app.db.models._user import User


class SprintySession(UUIDv7AuditBase):
    """One continuous Sprinty conversation within a topic."""

    __tablename__ = "sprinty_session"
    __table_args__ = (
        # resolve_session always asks "latest session for (topic, requester)"
        Index("ix_sprinty_session_topic_requester", "topic_id", "requester_id"),
    )

    topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requester_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    #: Short human title derived from the first message of the session
    #: (editale via PATCH — shown as the session divider label).
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    #: First message of the session — the exact chat-grouping boundary.
    start_message_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("message.id", ondelete="SET NULL"),
        nullable=True,
    )
    #: Activity stamp refreshed on every run in the session — the open/closed
    #: test (``last_message_at >= now - gap``) reads this column. RESUMING a
    #: session bumps this too (it is the activity clock), while ``resumed_at``
    #: preserves the resume EVENT for the UI divider + history segmentation.
    last_message_at: Mapped[datetime | None] = mapped_column(nullable=True, index=True)
    #: When this (older) session was resumed — set by the resume endpoint.
    #: A resumed session's conversation re-opens: its chat divider re-renders
    #: at the resume point ("Resumed — <title>") and the agent's history
    #: window extends from here (the segment model in
    #: ``app.domain.bots.agent.sessions``). ``None`` = never resumed.
    resumed_at: Mapped[datetime | None] = mapped_column(nullable=True)

    # Relationships — never eagerly loaded (perf rule: no model-level
    # selectin cascades); access sites use explicit queries.
    topic: Mapped[Topic] = relationship(foreign_keys=[topic_id], lazy="raise")
    requester: Mapped[User] = relationship(foreign_keys=[requester_id], lazy="raise")
    start_message: Mapped[Message | None] = relationship(foreign_keys=[start_message_id], lazy="raise")
