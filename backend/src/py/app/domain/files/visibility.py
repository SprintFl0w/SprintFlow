"""Attachment visibility — THE rule for reading an attachment's bytes (F4).

Attachments inherit the visibility of whatever they are bound to: message
attachments follow the message's topic (DM participants only for DMs),
task-level rows (``topic_id``) follow the topic, stream-bound rows require
stream access, team-bound rows require team membership. Anything
unresolvable denies — a download/list surface must fail closed, otherwise a
stranger could pull files out of private DM threads.

Extracted from the attachment controller so every surface that serves or
enumerates attachment rows shares ONE implementation (universal attachment
architecture — see docs/ATTACHMENTS.md).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m


async def attachment_readable(
    session: AsyncSession,
    att: m.Attachment,
    current_user: m.User,
) -> bool:
    """Whether ``current_user`` may open this file.

    Fail closed on any lookup error; unbound rows (all owner ids NULL — the
    state between upload and claim) are readable only by their uploader.
    """
    from app.domain.messages.controllers import topic_visible_for_user

    try:
        if att.message_id:
            message = await session.get(m.Message, str(att.message_id))
            if message is None:
                return False
            topic = await session.get(m.Topic, str(message.topic_id))
            return await topic_visible_for_user(session, topic, current_user)
        if att.topic_id:
            topic = await session.get(m.Topic, str(att.topic_id))
            return await topic_visible_for_user(session, topic, current_user)
        if att.stream_id:
            from app.domain.dms.services import is_dm_host_stream
            from app.domain.streams.guards import user_can_access_stream

            stream = await session.get(m.Stream, str(att.stream_id))
            if stream is None:
                return False
            if not await user_can_access_stream(session, current_user, stream):
                return False
            # In the hidden DM host container every DM shares ONE stream, so
            # stream access is not enough: a staged (unclaimed) row there is
            # private content of a single DM pair. Raw must never read looser
            # than the stream list endpoint, which already restricts host
            # rows to their uploader — mirror, don't fork (docs/ATTACHMENTS.md
            # §2). Without this, any user who shares a DM (any DM) could pull
            # another pair's staged-but-unsent draft bytes by attachment id.
            return not (is_dm_host_stream(stream) and str(att.uploader_id) != str(current_user.id))
        if att.team_id:
            # Team-description files: readable by the team's members (and
            # superusers) — mirrors the requires_team_membership team guard.
            if current_user.is_superuser:
                return True
            member = await session.execute(
                select(m.TeamMember.user_id).where(
                    m.TeamMember.team_id == str(att.team_id),
                    m.TeamMember.user_id == str(current_user.id),
                )
            )
            return member.first() is not None
        # unbound rows should not exist (upload requires exactly one owner);
        # only their uploader may see them
        return str(att.uploader_id) == str(current_user.id)
    except Exception:  # noqa: BLE001 — fail closed on guard errors
        return False


__all__ = ("attachment_readable",)
