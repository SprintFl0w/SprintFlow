"""Direct messaging service for SprintFlow.

A DM is a topic with ``topic_type == "dm"`` whose two participants are the
``reporter`` and the ``assignee``. The subject is the canonical,
lexicographically-sorted id pair ``{userA-id}-{userB-id}`` so the same pair
always maps to the same thread regardless of who opens it.

DM topics live in a dedicated hidden host stream ("Direct Messages",
``slug=direct-messages``) and are invisible to everyone except the two
participants — enforced in every topic/message read path and in the
WebSocket subscription layer.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.orm import joinedload, noload

from app.db import models as m

if TYPE_CHECKING:
    from uuid import UUID

    from litestar.channels import ChannelsPlugin
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()

DM_STREAM_SLUG = "direct-messages"
DM_STREAM_NAME = "Direct Messages"
DM_TOPIC_TYPE = "dm"

# dm_subject() joins two 36-char uuids with a dash (36 + 1 + 36)
DM_SUBJECT_LEN = 73

# Rejected verbatim by every surface that tries to edit a DM thread as if it
# were a task (topic PATCH, slash commands, generic topic create). The
# participant columns ARE the DM — reassigning it orphans the real peer.
DM_NOT_A_TASK_MESSAGE = "DM threads are private conversations — they cannot be edited as tasks."

# Read-only slash commands that still make sense with a DM as the context
# (omnibar / bot slash tool). Everything else is refused by execute_command.
DM_SAFE_SLASH_COMMANDS = frozenset({
    "help",
    "bot_info",
    "list_tasks",
    "list_my",
    "list_projects",
    # /schedule (2026-11): DMs are conversations — scheduling a send into
    # the thread is exactly what the composer clock button does.
    "schedule_create",
    "schedule_list",
    "schedule_cancel",
    "schedule_error",
})


def dm_peer_from_subject(subject: str | None, reporter_id: UUID | str) -> str | None:
    """The DM's other participant, recovered from the canonical subject.

    The subject is ``dm_subject(a, b)`` — two 36-char uuids joined by one
    dash (73 chars). ``reporter_id`` is immutable through the API (no write
    path touches it), so the half that is not the reporter is the peer.
    Returns ``None`` when the subject is not a canonical pair or does not
    contain the reporter — a row we cannot reason about and must not touch
    (this gate keeps a data repair from guessing).
    """
    s = (subject or "").strip().lower()
    if len(s) != DM_SUBJECT_LEN or s[36] != "-":
        return None
    a, b = s[:36], s[37:]
    try:
        import uuid as _uuid

        _uuid.UUID(a)
        _uuid.UUID(b)
    except ValueError:
        return None
    if dm_subject(a, b) != s:
        return None
    ra = str(reporter_id).lower()
    if a == ra and b != ra:
        return b
    if b == ra and a != ra:
        return a
    return None


def dm_subject(user_a: UUID | str, user_b: UUID | str) -> str:
    """Canonical DM subject: the sorted id pair."""
    a, b = sorted([str(user_a), str(user_b)])
    return f"{a}-{b}"


def is_dm_host_stream(stream: object) -> bool:
    """True for the hidden stream that hosts every DM topic.

    Structural marker, not content: nothing inside it is readable through the
    stream surface (its topics are filtered out of every stream query), so a
    caller who is *in* a DM may still resolve the stream shell it lives under.
    """
    return getattr(stream, "slug", None) == DM_STREAM_SLUG


async def publish_dm_message(
    channels: ChannelsPlugin | None,
    topic: m.Topic | None,
    message: m.Message | None,
    *,
    sender_name: str | None = None,
    session: AsyncSession | None = None,
) -> None:
    """Tell both participants' personal channels that a DM message landed.

    DM traffic never touches stream channels (privacy — lobby/stream
    listeners must not see private threads), so without this a new DM
    message only ever reaches a socket that has the thread's ``topic:{id}``
    open. Participants' omni sockets always carry their ``user:{id}``
    channel, which powers sidebar DM-list refresh + unread badges.

    A dedicated event type (``dm.message``, NOT ``message.created``) keeps
    double delivery away from the chat surfaces: an open DM thread's socket
    sits on BOTH ``topic:{id}`` and ``user:{id}``, and chat handlers must
    not see the same message twice. Never raises.

    ALSO the reopen chokepoint (2026-11): every message landing in a thread
    clears both participants' ``closed_at`` tombstone — a closed (Slack-
    style hidden) conversation reopens the moment someone posts into it.
    Pass the caller's request ``session`` when one is handy so the clear
    rides that connection; without one the write falls back to the
    sessionless engine (same pattern as ``record_user_activity``).
    """
    if channels is None or topic is None or message is None:
        return
    # Reopen first (best-effort DB write, never breaks posting) so the
    # sidebars that refetch on the event below see the thread again.
    await reopen_closed_participants(topic, session=session)
    try:
        event = {
            "type": "dm.message",
            "message_id": str(message.id),
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
            "sender_id": str(message.sender_id),
            "sender_type": getattr(message, "sender_type", None) or "user",
            "sender_name": sender_name,
            "content_preview": (message.content or "")[:140],
            "created_at": (message.created_at.isoformat() if message.created_at else None),
        }
        for user_id in {str(topic.reporter_id), str(topic.assignee_id)}:
            await channels.wait_published(event, f"user:{user_id}")
    except Exception as exc:  # noqa: BLE001 - side-channel must never break posting
        logger.warning("dm.message_publish_failed: %r", exc)


async def reopen_closed_participants(
    topic: m.Topic,
    *,
    session: AsyncSession | None = None,
) -> None:
    """Clear ``closed_at`` for both participants of a thread (new message).

    Best-effort — a failed clear just means the thread stays hidden until
    the next message or an explicit open. ``deleted_at`` ("delete for me")
    is deliberately NOT cleared here: a deleted conversation stays deleted
    until the user opens it again.
    """
    import uuid as _uuid

    from sqlalchemy import update

    from app.lib.settings import get_settings

    try:
        topic_pk = _uuid.UUID(str(topic.id))
        participants = {str(topic.reporter_id), str(topic.assignee_id)}
    except (ValueError, AttributeError, TypeError):
        return
    stmt = (
        update(m.DmThreadState)
        .where(m.DmThreadState.topic_id == topic_pk)
        .where(m.DmThreadState.user_id.in_(participants))
        .values(closed_at=None)
    )
    try:
        if session is not None:
            await session.execute(stmt)
            await session.commit()
            return
        engine = get_settings().db.get_engine()
        async with engine.begin() as conn:
            await conn.execute(stmt)
    except Exception:  # noqa: BLE001 - cosmetic reopen must never break posting
        logger.warning("dm.reopen_failed topic=%s", topic.id, exc_info=True)


class DirectMessageService:
    """Find-or-create DM threads between two users."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # ── host stream ─────────────────────────────────────────────────

    async def _dm_stream(self, owner_id: UUID | str) -> m.Stream:
        """The hidden stream that hosts all DM topics (find-or-create)."""
        stream = (
            await self.session.execute(select(m.Stream).where(m.Stream.slug == DM_STREAM_SLUG))
        ).scalar_one_or_none()
        if stream is None:
            stream = m.Stream(
                name=DM_STREAM_NAME,
                slug=DM_STREAM_SLUG,
                description="Private one-to-one conversations.",
                is_private=True,
                owner_id=str(owner_id),
            )
            self.session.add(stream)
            await self.session.flush([stream])
            logger.info("dm.stream_created", stream_id=str(stream.id))
        return stream

    # ── find-or-create ──────────────────────────────────────────────

    async def find_existing(
        self,
        user_a: UUID | str,
        user_b: UUID | str,
    ) -> m.Topic | None:
        """The DM thread between two users, if one already exists.

        Used by the policy check: a blocked pair may still reopen a thread
        they already have (reading is never revoked) — only creating a new
        one is refused.
        """
        return (
            await self.session.execute(
                select(m.Topic)
                .where(m.Topic.topic_type == DM_TOPIC_TYPE)
                .where(m.Topic.subject == dm_subject(user_a, user_b))
                .limit(1)
            )
        ).scalar_one_or_none()

    async def find_or_create(
        self,
        initiator_id: UUID | str,
        other_id: UUID | str,
        *,
        channels: ChannelsPlugin | None = None,
    ) -> tuple[m.Topic, bool]:
        """Open (or return) the DM thread between two users.

        Returns ``(topic, created)``.
        """
        initiator_id = str(initiator_id)
        other_id = str(other_id)

        # UUID pk (never the raw str): a str-keyed User in the identity map
        # makes any later selectinload sort crash with
        # "'<' not supported between instances of 'str' and 'UUID'" — the
        # same gotcha AgentContext._as_pk documents.
        import uuid as _uuid_mod

        try:
            other_pk: UUID | str = _uuid_mod.UUID(other_id)
        except ValueError:
            other_pk = other_id
        other_user = await self.session.get(m.User, other_pk)
        if other_user is None:
            msg = "User not found"
            raise ValueError(msg)

        subject = dm_subject(initiator_id, other_id)
        existing = (
            await self.session.execute(
                select(m.Topic).where(m.Topic.topic_type == DM_TOPIC_TYPE).where(m.Topic.subject == subject).limit(1)
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing, False

        stream = await self._dm_stream(initiator_id)
        topic = m.Topic(
            stream_id=stream.id,
            subject=subject,
            topic_type=DM_TOPIC_TYPE,
            reporter_id=initiator_id,
            assignee_id=other_id,
            status="not_started",
            priority="normal",
            progress="empty",
        )
        self.session.add(topic)
        await self.session.flush([topic])
        topic.last_activity_at = topic.created_at
        await self.session.flush()
        await self.session.commit()
        logger.info("dm.created", topic_id=str(topic.id), pair=subject)

        # Realtime: tell both participants their DM list changed. The user
        # channel is private — only these two clients hear it.
        if channels is not None:
            event = {
                "type": "dm.created",
                "topic_id": str(topic.id),
                "stream_id": str(stream.id),
                "participants": [initiator_id, other_id],
            }
            for user_id in {initiator_id, other_id}:
                try:
                    await channels.wait_published(event, f"user:{user_id}")
                except Exception:  # noqa: BLE001
                    logger.warning("dm.created_publish_failed", user_id=user_id)

        return topic, True

    # ── listing ─────────────────────────────────────────────────────

    async def list_for_user(self, user_id: UUID | str) -> list[dict]:
        """The caller's DM threads, most recently active first.

        Each entry carries the other participant's display info so clients
        never have to parse the uuid-pair subject.

        Per-user view state (2026-11): threads the caller CLOSED
        (``closed_at``) or DELETED-for-me (``deleted_at``) are hidden from
        this list — closing hides until the next message reopens the thread,
        deleting-for-me hides until the user explicitly opens it again
        (``POST /api/dms/{other_user_id}``). The PEER still sees the thread.
        """
        user_id = str(user_id)
        # EXISTS tombstone for this caller on this thread — one round trip,
        # no join fanout (the state table is 0..1 rows per (user, topic)).
        hidden_state = (
            select(m.DmThreadState.id)
            .where(
                m.DmThreadState.topic_id == m.Topic.id,
                m.DmThreadState.user_id == user_id,
                or_(
                    m.DmThreadState.closed_at.is_not(None),
                    m.DmThreadState.deleted_at.is_not(None),
                ),
            )
            .exists()
        )
        rows = (
            (
                await self.session.execute(
                    select(m.Topic)
                    .where(m.Topic.topic_type == DM_TOPIC_TYPE)
                    .where(
                        or_(
                            m.Topic.reporter_id == user_id,
                            m.Topic.assignee_id == user_id,
                        )
                    )
                    .where(~hidden_state)
                    .order_by(m.Topic.last_activity_at.desc().nullslast())
                    .limit(100)
                )
            )
            .scalars()
            .all()
        )

        other_ids = [t.assignee_id if str(t.reporter_id) == user_id else t.reporter_id for t in rows]
        name_map = await self._user_info_map(other_ids)

        # F0: unread badges on the sidebar DM rows — same chat-style
        # read-state semantics as stream topics (own messages never count).
        unread_map: dict = {}
        try:
            from app.domain.topics.services import TopicReadStateService

            read_state = TopicReadStateService(session=self.session)
            # user_id is the str-normalized caller id; the UUID column's bind
            # processor coerces it (topic_ids are real UUIDs either way).
            unread_map = await read_state.unread_summary(user_id=cast("UUID", user_id), topic_ids=[t.id for t in rows])
        except Exception as exc:  # noqa: BLE001 - badges are cosmetic
            logger.warning("dm.unread_summary_failed: %r", exc)

        items = []
        for topic in rows:
            other_id = str(topic.assignee_id) if str(topic.reporter_id) == user_id else str(topic.reporter_id)
            info = name_map.get(other_id, {})
            unread = unread_map.get(str(topic.id), {})
            items.append(
                {
                    "topic_id": str(topic.id),
                    "stream_id": str(topic.stream_id),
                    "other_user_id": other_id,
                    "other_user_name": info.get("name"),
                    "other_user_email": info.get("email"),
                    "other_user_avatar_url": info.get("avatar_url"),
                    "is_bot": info.get("is_bot", False),
                    "unread_count": int(unread.get("unread_count", 0)),
                    "has_mention": bool(unread.get("has_mention", False)),
                    "last_activity_at": (topic.last_activity_at.isoformat() if topic.last_activity_at else None),
                    "created_at": (topic.created_at.isoformat() if topic.created_at else None),
                }
            )
        return items

    async def _user_info_map(self, user_ids: Iterable[UUID | str | None]) -> dict[str, Any]:
        ids = {str(uid) for uid in user_ids if uid}
        if not ids:
            return {}
        rows = await self.session.execute(
            select(m.User.id, m.User.name, m.User.username, m.User.email, m.User.is_bot, m.User.avatar_url).where(
                m.User.id.in_(ids)
            )
        )
        return {
            str(uid): {
                # Display name = profile name only (username is never a
                # person's display name).
                "name": name or email,
                "email": email,
                "is_bot": bool(is_bot),
                "avatar_url": avatar_url,
            }
            for uid, name, username, email, is_bot, avatar_url in rows.all()
        }

    # ── activity feed (2026-11 user ask: activity in DMs) ────────────

    async def activity_for_user(
        self,
        topic_id: UUID | str,
        user_id: UUID | str,
        *,
        page_size: int = 50,
        current_page: int = 1,
    ) -> dict:
        """Merged activity feed for ONE DM thread (participants only).

        Same wire shape as the lobby's ``StreamActivityItem`` feed — chat
        messages + TaskActivity transitions, newest first — so the client
        renders both surfaces with one component. ``topic_subject`` stays
        empty (the uuid-pair subject is never surfaced) and ``topic_type``
        is ``"dm"``.
        """
        topic = await self._participant_topic(topic_id, user_id)
        session = self.session
        page_size = max(1, min(page_size, 200))
        offset = (max(1, current_page) - 1) * page_size
        per_source_limit = offset + page_size
        topic_pk = topic.id

        # ── messages (deleted excluded) ─────────────────────────────
        mstmt = (
            select(m.Message)
            .where(m.Message.topic_id == topic_pk, m.Message.is_deleted.is_(False))
            .options(
                joinedload(m.Message.sender).options(noload("*")),
                noload(m.Message.reactions),
            )
            .order_by(m.Message.created_at.desc(), m.Message.id.desc())
            .limit(per_source_limit)
        )
        messages = (await session.execute(mstmt)).scalars().unique().all()
        message_total = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(m.Message)
                    .where(m.Message.topic_id == topic_pk, m.Message.is_deleted.is_(False))
                )
            ).scalar_one()
        )

        # ── TaskActivity transitions on the thread ──────────────────
        astmt = (
            select(m.TaskActivity)
            .where(m.TaskActivity.topic_id == str(topic_pk))
            .options(joinedload(m.TaskActivity.user).options(noload("*")))
            .order_by(m.TaskActivity.created_at.desc(), m.TaskActivity.id.desc())
            .limit(per_source_limit)
        )
        activities = (await session.execute(astmt)).scalars().unique().all()
        activity_total = int(
            (
                await session.execute(
                    select(func.count())
                    .select_from(m.TaskActivity)
                    .where(m.TaskActivity.topic_id == str(topic_pk))
                )
            ).scalar_one()
        )

        # ── merge + page slice ──────────────────────────────────────
        merged: list[tuple[m.Message | m.TaskActivity, str]] = []
        merged.extend((row, "message") for row in messages)
        merged.extend((row, "activity") for row in activities)
        merged.sort(key=lambda pair: (pair[0].created_at, str(pair[0].id)), reverse=True)
        page_rows = merged[offset : offset + page_size]

        attachments_map: dict[str, list[dict]] = {}
        page_messages = [row for row, _k in page_rows if isinstance(row, m.Message)]
        if page_messages:
            with contextlib.suppress(Exception):
                from app.domain.files.services import AttachmentService

                svc = AttachmentService(session=session)
                rows = (
                    await session.execute(
                        select(m.Attachment)
                        .where(m.Attachment.message_id.in_([str(r.id) for r in page_messages]))
                        .order_by(m.Attachment.created_at)
                    )
                ).scalars().all()
                for row in rows:
                    attachments_map.setdefault(str(row.message_id), []).append(svc.to_public(row))

        items: list[dict] = []
        for row, _kind in page_rows:
            if isinstance(row, m.Message):
                sender = row.sender
                items.append(
                    {
                        "id": str(row.id),
                        "type": "message.created",
                        "topic_id": str(row.topic_id),
                        "topic_subject": "",
                        "topic_status": None,
                        "topic_type": DM_TOPIC_TYPE,
                        "actor": self._actor_dict(sender),
                        "content": row.content,
                        "is_first_message": bool(row.is_first_message),
                        "reactions": [],
                        "attachments": attachments_map.get(str(row.id), []),
                        "field_changed": None,
                        "old_value": None,
                        "new_value": None,
                        "created_at": row.created_at.isoformat() if row.created_at else None,
                    }
                )
            else:
                actor = row.user
                field = row.field_changed
                if field == "status":
                    ev_type = "topic.status_changed"
                elif field and field.startswith("sprint"):
                    ev_type = "topic.sprint_changed"
                else:
                    ev_type = "topic.updated"
                items.append(
                    {
                        "id": str(row.id),
                        "type": ev_type,
                        "topic_id": str(row.topic_id),
                        "topic_subject": "",
                        "topic_status": row.new_value if field == "status" else None,
                        "topic_type": DM_TOPIC_TYPE,
                        "actor": self._actor_dict(actor),
                        "content": None,
                        "is_first_message": False,
                        "reactions": [],
                        "attachments": [],
                        "field_changed": field,
                        "old_value": row.old_value,
                        "new_value": row.new_value,
                        "created_at": row.created_at.isoformat() if row.created_at else None,
                    }
                )

        return {
            "items": items,
            "limit": page_size,
            "offset": offset,
            "total": message_total + activity_total,
        }

    @staticmethod
    def _actor_dict(user: m.User | None) -> dict | None:
        """The lobby feed's actor shape (snake_case on the wire)."""
        if user is None:
            return None
        return {
            "id": str(user.id),
            "name": user.name,
            "username": user.username,
            "avatar_url": user.avatar_url,
            "is_bot": bool(getattr(user, "is_bot", False)),
        }

    # ── per-user view state: close / hide / delete ───────────────────

    async def _participant_topic(self, topic_id: UUID | str, user_id: UUID | str) -> m.Topic:
        """The DM topic, 404 for anyone who is not one of its two people.

        House DM visibility rule: strangers read as NOT FOUND (never 403 —
        confirming existence is a leak).
        """
        topic = (
            await self.session.execute(
                select(m.Topic).where(m.Topic.id == str(topic_id)).limit(1)
            )
        ).scalar_one_or_none()
        if topic is None or getattr(topic, "topic_type", "task") != DM_TOPIC_TYPE:
            raise ValueError("DM thread not found")
        if not self.is_participant(topic, user_id):
            raise ValueError("DM thread not found")
        return topic

    async def _upsert_state(self, topic_id: str, user_id: str) -> m.DmThreadState:
        """The caller's state row for a thread (find-or-create)."""
        row = (
            await self.session.execute(
                select(m.DmThreadState)
                .where(m.DmThreadState.topic_id == topic_id)
                .where(m.DmThreadState.user_id == user_id)
                .limit(1)
            )
        ).scalar_one_or_none()
        if row is None:
            row = m.DmThreadState(topic_id=topic_id, user_id=user_id)
            self.session.add(row)
            await self.session.flush([row])
        return row

    async def close_for_user(
        self,
        topic_id: UUID | str,
        user_id: UUID | str,
        *,
        channels: ChannelsPlugin | None = None,
    ) -> m.Topic:
        """Close the thread for ONE participant (Slack-style hide).

        The thread leaves that user's sidebar and REOPENS automatically when
        anyone posts into it (``publish_dm_message`` clears ``closed_at``).
        Reading is never revoked — the thread route stays reachable.
        """
        user_id = str(user_id)
        topic = await self._participant_topic(topic_id, user_id)
        row = await self._upsert_state(str(topic.id), user_id)
        row.closed_at = datetime.now(UTC)
        await self.session.commit()
        await self._publish_hidden(channels, topic, [user_id])
        return topic

    async def hide_for_user(
        self,
        topic_id: UUID | str,
        user_id: UUID | str,
        *,
        channels: ChannelsPlugin | None = None,
    ) -> m.Topic:
        """Delete the conversation FOR ME: a sticky tombstone.

        Unlike close, ``deleted_at`` survives new messages — the thread
        stays out of this user's list until they explicitly open it again
        (``POST /api/dms/{other_user_id}`` clears the tombstone). The peer
        keeps everything.
        """
        user_id = str(user_id)
        topic = await self._participant_topic(topic_id, user_id)
        row = await self._upsert_state(str(topic.id), user_id)
        row.deleted_at = datetime.now(UTC)
        row.closed_at = None  # deleted supersedes any close
        await self.session.commit()
        await self._publish_hidden(channels, topic, [user_id])
        return topic

    async def clear_user_state(self, topic_id: UUID | str, user_id: UUID | str) -> None:
        """Explicit re-open: drop the caller's close/delete tombstones.

        Called when ``POST /api/dms/{other_user_id}`` returns an EXISTING
        thread — opening a conversation is an explicit intent to see it
        again, and it is the escape hatch that keeps "delete for me"
        reversible.
        """
        user_id = str(user_id)
        row = (
            await self.session.execute(
                select(m.DmThreadState)
                .where(m.DmThreadState.topic_id == str(topic_id))
                .where(m.DmThreadState.user_id == user_id)
                .limit(1)
            )
        ).scalar_one_or_none()
        if row is not None and (row.closed_at is not None or row.deleted_at is not None):
            row.closed_at = None
            row.deleted_at = None
            await self.session.commit()

    async def delete_conversation(
        self,
        topic_id: UUID | str,
        user_id: UUID | str,
        *,
        scope: str = "all",
        channels: ChannelsPlugin | None = None,
    ) -> dict:
        """Delete a whole DM conversation.

        - ``scope="all"`` (default): HARD delete for both participants —
          the topic row goes and the DB FK cascades take every message,
          reaction, attachment row, read state and activity. Both sides are
          told via ``dm.deleted`` on their personal channels.
        - ``scope="me"``: the sticky per-user tombstone (see
          ``hide_for_user``) — the peer keeps their copy.
        """
        user_id = str(user_id)
        topic = await self._participant_topic(topic_id, user_id)
        topic_id_str = str(topic.id)
        stream_id_str = str(topic.stream_id)
        participants = [str(topic.reporter_id), str(topic.assignee_id)]
        if scope == "me":
            await self.hide_for_user(topic_id_str, user_id, channels=channels)
            return {"topic_id": topic_id_str, "scope": "me"}

        # scope="all": remove the thread itself. capture scalars BEFORE the
        # delete (the commit expires the instance).
        await self.session.delete(topic)
        await self.session.commit()
        logger.info("dm.deleted", topic_id=topic_id_str, by=user_id)

        if channels is not None:
            event = {
                "type": "dm.deleted",
                "topic_id": topic_id_str,
                "stream_id": stream_id_str,
            }
            with contextlib.suppress(Exception):
                for uid in participants:
                    await channels.wait_published(event, f"user:{uid}")
            # open-thread sockets ride topic:{id} — the chat view navigates
            # away on this instead of sitting on a ghost thread.
            with contextlib.suppress(Exception):
                await channels.wait_published(
                    {"type": "topic.deleted", "topic_id": topic_id_str, "stream_id": stream_id_str, "subject": ""},
                    f"topic:{topic_id_str}",
                )
        return {"topic_id": topic_id_str, "scope": "all"}

    async def _publish_hidden(
        self,
        channels: ChannelsPlugin | None,
        topic: m.Topic,
        user_ids: list[str],
    ) -> None:
        """Tell the affected users' tabs (and only theirs) a thread left
        their sidebar. Best-effort — the actor's own tab already patched."""
        if channels is None:
            return
        event = {
            "type": "dm.hidden",
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
        }
        with contextlib.suppress(Exception):
            for uid in set(user_ids):
                await channels.wait_published(event, f"user:{uid}")

    # ── access helper ───────────────────────────────────────────────

    @staticmethod
    def is_participant(topic: m.Topic, user_id: UUID | str) -> bool:
        """True when ``user_id`` is one of the DM's two participants."""
        if getattr(topic, "topic_type", "task") != DM_TOPIC_TYPE:
            return True  # non-DM topics are not restricted by this rule
        uid = str(user_id)
        return uid in {str(topic.reporter_id), str(topic.assignee_id)}
