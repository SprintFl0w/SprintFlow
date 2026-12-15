"""Mention parsing/resolution for notifications.

The canonical mention syntax (matching the frontend's
``$lib/utils/mentions.ts``) is a markdown link:

- user mention:  ``[@Display Name](user:<uuid>)``
- team mention:  ``[@Display Name](team:<uuid>)``

Legacy composers also emitted ``<span data-mention-id=…>`` badges; those
are normalized here the same way the frontend does.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select

from app.db import models as m

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

MENTION_SPAN_RE = re.compile(
    r'<span[^>]*data-mention-id="(?P<id>[^"]+)"[^>]*data-mention-type="(?P<type>user|team)"[^>]*>.*?</span>',
    re.DOTALL,
)
MENTION_LINK_RE = re.compile(r"\[@([^\]]+)\]\((user|team):([^)]+)\)")


@dataclass
class Mention:
    """One parsed mention token."""

    mention_type: str  # "user" | "team"
    target_id: UUID
    name: str

    def __post_init__(self) -> None:
        self.target_id = UUID(str(self.target_id))


@dataclass
class ResolvedMentions:
    """Mentions resolved to concrete user ids to notify."""

    user_ids: list[UUID] = field(default_factory=list)
    mentioned_team_ids: list[UUID] = field(default_factory=list)

    @property
    def has_any(self) -> bool:
        return bool(self.user_ids or self.mentioned_team_ids)


def normalize_mention_spans(content: str) -> str:
    """Rewrite legacy ``<span data-mention-…>`` badges to link syntax."""

    def _replace(match: re.Match[str]) -> str:
        name_match = re.search(r">([^<]*)</span>$", match.group(0).strip())
        name = name_match.group(1).strip() if name_match else "mention"
        return f"[@{name}]({match.group('type')}:{match.group('id')})"

    return MENTION_SPAN_RE.sub(_replace, content or "")


def parse_mentions(content: str) -> list[Mention]:
    """All mentions in a message body (deduplicated, order preserved)."""
    content = normalize_mention_spans(content or "")
    mentions: list[Mention] = []
    seen: set[tuple[str, str]] = set()
    for match in MENTION_LINK_RE.finditer(content):
        name, mention_type, raw_id = match.groups()
        try:
            target_id = UUID(raw_id.strip())
        except ValueError:
            continue
        key = (mention_type, str(target_id))
        if key in seen:
            continue
        seen.add(key)
        mentions.append(Mention(mention_type=mention_type, target_id=target_id, name=name))
    return mentions


async def resolve_mention_user_ids(session: AsyncSession, mentions: list[Mention]) -> ResolvedMentions:
    """Resolve mentions to real, active user ids to notify.

    - ``user`` mentions resolve to that user (if active).
    - ``team`` mentions resolve to every active member of the team.
    """
    resolved = ResolvedMentions()

    for mention in mentions:
        if mention.mention_type == "user":
            user = await session.get(m.User, mention.target_id)
            if user is not None and user.is_active:
                resolved.user_ids.append(user.id)
        elif mention.mention_type == "team":
            team = await session.get(m.Team, mention.target_id)
            if team is None:
                continue
            resolved.mentioned_team_ids.append(team.id)
            rows = await session.execute(select(m.TeamMember.user_id).where(m.TeamMember.team_id == team.id))
            for user_id in rows.scalars().all():
                user = await session.get(m.User, user_id)
                if user is not None and user.is_active:
                    resolved.user_ids.append(user_id)

    # dedupe, keep order
    seen: set[UUID] = set()
    unique: list[UUID] = []
    for user_id in resolved.user_ids:
        if user_id not in seen:
            seen.add(user_id)
            unique.append(user_id)
    resolved.user_ids = unique
    return resolved
