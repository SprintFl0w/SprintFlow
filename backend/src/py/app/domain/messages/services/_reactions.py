"""Message reaction operations — mixed into :class:`MessageService`.

The reaction REST surface lives in the controllers; these are the service
methods behind it. Loader shape matches ``list_and_count_for_topic``
(sender columns + reactions only, never the model-level selectin cascade).
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import joinedload, noload, selectinload

from app.db import models as m
from app.domain.messages.services._messages import MessageServiceBase


class MessageReactionsMixin(MessageServiceBase):
    """Reaction read/write behaviour for :class:`MessageService`."""

    # ── Reactions (message_reaction REST surface) ────────────────

    MAX_EMOJI_LEN = 50

    async def get_message_for_reactions(self, message_id: UUID | str) -> m.Message | None:
        """Load a message with exactly what reaction payloads serialize.

        Sender columns + reactions (with reaction-user names) only — the same
        loader shape ``list_and_count_for_topic`` uses, never the model-level
        selectin cascade.
        """
        from sqlalchemy import select

        stmt = (
            select(m.Message)
            .where(m.Message.id == str(message_id))
            .options(
                joinedload(m.Message.sender).options(noload("*")),
                selectinload(m.Message.reactions).options(
                    joinedload(m.MessageReaction.user).options(noload("*")),
                ),
                noload(m.Message.topic),
            )
            # The identity map may hold this message with an already-loaded
            # (stale) reactions collection from earlier in the request —
            # always overwrite from the DB so freshly-added/removed reactions
            # are visible to the same request.
            .execution_options(populate_existing=True)
        )
        # session is dynamically typed on the AA service — pin the shape.
        message: m.Message | None = (await self.repository.session.execute(stmt)).unique().scalar_one_or_none()
        return message

    @staticmethod
    def reactions_payload(message: m.Message) -> list[dict]:
        """Canonical raw reactions list — same shape as ``MessageResponse``."""
        return [
            {"emoji": r.emoji, "user_id": str(r.user_id), "user_name": r.user.name}
            for r in sorted(message.reactions or [], key=lambda r: (r.emoji, r.created_at))
        ]

    @staticmethod
    def aggregate_reactions(reactions: list[dict]) -> list[dict]:
        """Aggregate raw reactions into per-emoji counts for UI chips."""
        out: dict[str, dict] = {}
        for r in reactions:
            entry = out.setdefault(r["emoji"], {"emoji": r["emoji"], "count": 0, "users": [], "user_ids": []})
            entry["count"] += 1
            entry["users"].append(r["user_name"])
            entry["user_ids"].append(r["user_id"])
        return list(out.values())

    async def add_reaction(self, message_id: UUID | str, user_id: UUID | str, emoji: str) -> m.Message:
        """Add the user's reaction (idempotent per user+emoji)."""
        emoji = (emoji or "").strip()
        if not emoji or len(emoji) > self.MAX_EMOJI_LEN or any(c in emoji for c in "\r\n\t\x00"):
            msg = "emoji must be a non-empty string of at most 50 characters"
            raise ValueError(msg)
        from sqlalchemy import select

        existing = await self.repository.session.execute(
            select(m.MessageReaction).where(
                m.MessageReaction.message_id == str(message_id),
                m.MessageReaction.user_id == str(user_id),
                m.MessageReaction.emoji == emoji,
            )
        )
        if existing.scalar_one_or_none() is None:
            self.repository.session.add(
                m.MessageReaction(message_id=str(message_id), user_id=str(user_id), emoji=emoji)
            )
            await self.repository.session.commit()
        message = await self.get_message_for_reactions(message_id)
        if message is None:
            msg = "message not found"
            raise LookupError(msg)
        return message

    async def remove_reaction(self, message_id: UUID | str, user_id: UUID | str, emoji: str) -> m.Message:
        """Remove the user's reaction (no-op when absent)."""
        emoji = (emoji or "").strip()
        from sqlalchemy import delete as sa_delete

        await self.repository.session.execute(
            sa_delete(m.MessageReaction).where(
                m.MessageReaction.message_id == str(message_id),
                m.MessageReaction.user_id == str(user_id),
                m.MessageReaction.emoji == emoji,
            )
        )
        await self.repository.session.commit()
        message = await self.get_message_for_reactions(message_id)
        if message is None:
            msg = "message not found"
            raise LookupError(msg)
        return message
