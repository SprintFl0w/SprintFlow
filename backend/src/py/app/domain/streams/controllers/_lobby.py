"""Stream lobby read-state, read-all and lobby-topic endpoints (part of StreamController)."""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime
from typing import Annotated, cast
from uuid import UUID

from litestar import get, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException
from litestar.params import Parameter
from sqlalchemy import String, and_, func, or_, select
from sqlalchemy.orm import noload, selectinload

from app.db import models as m
from app.domain.streams.guards import requires_stream_team_membership
from app.domain.streams.schemas import LobbyReadResponse
from app.domain.streams.services import StreamService
from app.domain.topics.schemas import TopicResponse
from app.domain.topics.services import TopicService


class StreamLobbyEndpoints:
    """Lobby high-water marks, read-all and the lobby topic, mixed into :class:`StreamController`."""

    # ────────────────────────────────────────────────────────────────────
    # F7 v2 — per-user lobby read-state (the "new since your last visit"
    # high-water mark for the Stream Lobby feed).
    # ────────────────────────────────────────────────────────────────────
    @get(
        operation_id="GetStreamLobbyRead",
        path="/api/streams/{stream_id:uuid}/lobby-read",
        guards=[requires_stream_team_membership],
    )
    async def get_stream_lobby_read(
        self,
        stream_service: StreamService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        current_user: m.User,
    ) -> LobbyReadResponse:
        """The caller's lobby high-water mark for this stream (None if never visited)."""
        session = stream_service.repository.session
        row = (
            await session.execute(
                select(m.StreamLobbyReadState).where(
                    m.StreamLobbyReadState.user_id == current_user.id,
                    m.StreamLobbyReadState.stream_id == stream_id,
                )
            )
        ).scalar_one_or_none()
        return LobbyReadResponse(last_seen_at=row.last_seen_at if row else None)

    @post(
        operation_id="MarkStreamLobbyRead",
        path="/api/streams/{stream_id:uuid}/lobby-read",
        guards=[requires_stream_team_membership],
    )
    async def mark_stream_lobby_read(
        self,
        stream_service: StreamService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        current_user: m.User,
    ) -> LobbyReadResponse:
        """Upsert the caller's lobby high-water mark to now."""
        session = stream_service.repository.session
        now = datetime.now(UTC)
        row = (
            await session.execute(
                select(m.StreamLobbyReadState).where(
                    m.StreamLobbyReadState.user_id == current_user.id,
                    m.StreamLobbyReadState.stream_id == stream_id,
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            row.last_seen_at = now
        else:
            session.add(
                m.StreamLobbyReadState(
                    user_id=current_user.id,
                    stream_id=stream_id,
                    last_seen_at=now,
                )
            )
        await session.commit()
        return LobbyReadResponse(last_seen_at=now)

    # ────────────────────────────────────────────────────────────────────
    # Read-all (2026-10): catch up on an ENTIRE stream in one click — the
    # sidebar stream row, the dashboard unread card, My Work stream groups
    # and the stream page header all drive this one endpoint.
    # ────────────────────────────────────────────────────────────────────
    @post(
        operation_id="MarkStreamReadAll",
        path="/api/streams/{stream_id:uuid}/read-all",
        guards=[requires_stream_team_membership],
    )
    async def mark_stream_read_all(
        self,
        channels: ChannelsPlugin,
        stream_service: StreamService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        current_user: m.User,
    ) -> dict:
        """Mark every topic in this stream read for the caller.

        One grouped query finds each topic's newest message (UUIDv7 ids are
        time-ordered, so ``max(id)`` IS the newest — and watermarking it
        makes the chat-style ``id > last_read`` predicate count zero), then
        the caller's read states advance to those watermarks (never
        backwards) and missing rows are created. Topics with no messages
        need no row — they have nothing unread.

        DM containment holds: threads the caller is not part of are never
        touched. The lobby's "new since your last visit" high-water mark is
        bumped too, so Read-all clears every unread surface for the stream
        at once. Personal event: ``stream.read_all`` rides the caller's own
        ``user:{id}`` channel so their OTHER tabs clear the same badges.
        """
        session = stream_service.repository.session
        stream = await session.get(m.Stream, str(stream_id))
        if stream is None:
            raise HTTPException(status_code=404, detail="Stream not found")

        user_id = str(current_user.id)
        topic_rows = await session.execute(
            select(m.Topic.id).where(
                m.Topic.stream_id == str(stream_id),
                # DM privacy (house rule): a caller who is not part of a DM
                # thread never reads — or read-marks — through it. Self-notes
                # ("Note to self", reporter == assignee) are owner-only the
                # same way; in-stream notes are stream-scoped like tasks.
                or_(
                    m.Topic.topic_type.not_in(("dm", "note")),
                    and_(
                        m.Topic.topic_type == "dm",
                        or_(m.Topic.reporter_id == user_id, m.Topic.assignee_id == user_id),
                    ),
                    and_(
                        m.Topic.topic_type == "note",
                        or_(m.Topic.assignee_id.is_(None), m.Topic.reporter_id == user_id),
                    ),
                ),
            )
        )
        topic_ids = [str(row[0]) for row in topic_rows.all()]

        now = datetime.now(UTC)
        touched = 0

        if topic_ids:
            # ⚠️ postgres has no max(uuid) — cast to text. UUIDv7 ids render
            # as fixed-width lowercase hex, so text max is STILL the
            # time-ordered newest id (the same string comparison the
            # read-state service uses for its never-backwards check).
            latest_rows = await session.execute(
                select(m.Message.topic_id, func.max(m.Message.id.cast(String)).label("newest"))
                .where(
                    m.Message.topic_id.in_(topic_ids),
                    m.Message.is_deleted.is_(False),
                )
                .group_by(m.Message.topic_id)
            )
            latest = {str(tid): str(mid) for tid, mid in latest_rows.all()}

            state_rows = await session.execute(
                select(m.TopicReadState).where(
                    m.TopicReadState.user_id == user_id,
                    m.TopicReadState.topic_id.in_(topic_ids),
                )
            )
            states = {str(s.topic_id): s for s in state_rows.scalars().all()}

            for tid, newest in latest.items():
                state = states.get(tid)
                if state is None:
                    session.add(
                        m.TopicReadState(
                            user_id=current_user.id,
                            topic_id=tid,
                            last_read_message_id=newest,
                            last_read_at=now,
                        )
                    )
                    touched += 1
                elif not state.last_read_message_id or newest > str(state.last_read_message_id):
                    # never move backwards (late-arriving old ids / deleted tails)
                    state.last_read_message_id = newest
                    state.last_read_at = now
                    touched += 1

        # The lobby feed's "N new since your last visit" banner shares the
        # same catch-up semantics — Read-all covers it.
        lobby_state = (
            await session.execute(
                select(m.StreamLobbyReadState).where(
                    m.StreamLobbyReadState.user_id == user_id,
                    m.StreamLobbyReadState.stream_id == str(stream_id),
                )
            )
        ).scalar_one_or_none()
        if lobby_state is not None:
            lobby_state.last_seen_at = now
        else:
            session.add(
                m.StreamLobbyReadState(
                    user_id=current_user.id,
                    stream_id=stream_id,
                    last_seen_at=now,
                )
            )

        await session.commit()

        # events must never break requests
        with contextlib.suppress(Exception):
            await channels.wait_published(
                {
                    "type": "stream.read_all",
                    "stream_id": str(stream_id),
                    "user_id": user_id,
                    "topics": touched,
                },
                channels=f"user:{current_user.id}",
            )

        return {"stream_id": str(stream_id), "topics_read": touched}

    # ────────────────────────────────────────────────────────────────────
    # F7 v3 — the stream's (lobby) global-chat topic.
    # ────────────────────────────────────────────────────────────────────
    @get(
        operation_id="GetStreamLobbyTopic",
        path="/api/streams/{stream_id:uuid}/lobby-topic",
        guards=[requires_stream_team_membership],
    )
    async def get_stream_lobby_topic(
        self,
        topic_service: TopicService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        current_user: m.User,
    ) -> TopicResponse | None:
        """The stream's (lobby) topic — auto-created with the stream, plain chat."""
        session = topic_service.repository.session
        row = (
            await session.execute(
                select(m.Topic)
                .where(
                    m.Topic.stream_id == stream_id,
                    m.Topic.topic_type == "lobby",
                )
                .options(
                    noload("*"),
                    selectinload(m.Topic.stream).options(noload("*")),
                    selectinload(m.Topic.tag_objs).options(noload("*")),
                )
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        response = cast("TopicResponse", topic_service.to_schema(row, schema_type=TopicResponse))
        # Per-caller composer capability (2026-10-26): the lobby surface
        # disables its chatbox from THIS flag instead of guessing roles
        # client-side. Unset (None) on every other path — an unset flag
        # never locks a composer (the authoritative 403 still guards the
        # API). Note `Topic.stream` is selectin-loaded above, so the
        # policy's team-admin lookup has its stream row.
        from app.domain.streams.policy import can_post_in_lobby

        response.lobby_can_post = await can_post_in_lobby(session, current_user, row)
        return response
