"""Per-user stream sidebar pins and mutes (part of StreamController)."""

from __future__ import annotations

import contextlib
from typing import Annotated
from uuid import UUID

from litestar import delete, get, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException
from litestar.params import Parameter
from sqlalchemy import delete as sa_delete
from sqlalchemy import select

from app.db import models as m
from app.domain.streams.services import StreamService


class StreamSidebarEndpoints:
    """Sidebar pin/mute endpoints, mixed into :class:`StreamController`."""

    # ────────────────────────────────────────────────────────────────────
    # Stream overhaul — per-user sidebar pins.
    # ────────────────────────────────────────────────────────────────────
    @get(operation_id="ListPinnedStreams", path="/api/streams/pinned")
    async def list_pinned_streams(
        self,
        stream_service: StreamService,
        current_user: m.User,
    ) -> list[dict]:
        """The caller's pinned streams, oldest pin first."""
        session = stream_service.repository.session
        rows = await session.execute(
            select(m.PinnedStream.stream_id)
            .where(m.PinnedStream.user_id == str(current_user.id))
            .order_by(m.PinnedStream.created_at)
        )
        return {"stream_ids": [str(row[0]) for row in rows]}  # type: ignore[return-value]  # pre-existing: the endpoint returns {"stream_ids": [...]}; annotation kept verbatim so the OpenAPI shape is unchanged

    @post(operation_id="PinStream", path="/api/streams/{stream_id:uuid}/pin")
    async def pin_stream(
        self,
        channels: ChannelsPlugin,
        stream_service: StreamService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """Pin a stream to the caller's sidebar (idempotent)."""
        session = stream_service.repository.session
        stream = await session.get(m.Stream, str(stream_id))
        if stream is None:
            raise HTTPException(status_code=404, detail="Stream not found")
        from app.domain.streams.guards import user_can_access_stream

        if not await user_can_access_stream(session, current_user, stream):
            # 404, not 403 — confirming a private stream's existence is a leak
            raise HTTPException(status_code=404, detail="Stream not found")
        existing = (
            await session.execute(
                select(m.PinnedStream).where(
                    m.PinnedStream.user_id == str(current_user.id),
                    m.PinnedStream.stream_id == str(stream_id),
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(m.PinnedStream(user_id=current_user.id, stream_id=stream_id))
            await session.commit()
        await self._publish_pin_event(channels, current_user.id, str(stream_id), True)
        return {"pinned": True, "stream_id": str(stream_id)}

    @delete(operation_id="UnpinStream", path="/api/streams/{stream_id:uuid}/pin", status_code=200)
    async def unpin_stream(
        self,
        channels: ChannelsPlugin,
        stream_service: StreamService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """Remove a stream from the caller's sidebar pins (idempotent)."""
        session = stream_service.repository.session
        await session.execute(
            sa_delete(m.PinnedStream).where(
                m.PinnedStream.user_id == str(current_user.id),
                m.PinnedStream.stream_id == str(stream_id),
            )
        )
        await session.commit()
        await self._publish_pin_event(channels, current_user.id, str(stream_id), False)
        return {"pinned": False, "stream_id": str(stream_id)}

    @staticmethod
    async def _publish_pin_event(
        channels: ChannelsPlugin,
        user_id: UUID,
        stream_id: str,
        pinned: bool,
    ) -> None:
        """Personal-surface event — only the pinner's own sessions care."""
        # events must never break requests
        with contextlib.suppress(Exception):
            await channels.wait_published(
                {
                    "type": "stream.pinned" if pinned else "stream.unpinned",
                    "stream_id": stream_id,
                    "user_id": str(user_id),
                },
                channels=f"user:{user_id}",
            )

    # ────────────────────────────────────────────────────────────────────
    # Personal stream mute (2026-10) — hide a stream from YOUR sidebar.
    #
    # A muted stream vanishes from the caller's sidebar (tree, rail chips,
    # flyout) but stays fully functional for everyone else and remains
    # reachable through search + its direct URL; the search result carries
    # the unmute control. Never global, never an access change: the mute is
    # a per-user row (``muted_stream``) exactly like the sidebar pins, the
    # endpoints reuse the stream-access guard (404, never 403 — confirming
    # a private stream's existence is a leak) and events ride the caller's
    # personal ``user:{id}`` channel so their other tabs follow.
    # ────────────────────────────────────────────────────────────────────
    @get(operation_id="ListMutedStreams", path="/api/streams/muted")
    async def list_muted_streams(
        self,
        stream_service: StreamService,
        current_user: m.User,
    ) -> dict:
        """The caller's muted (sidebar-hidden) streams, oldest mute first."""
        rows = await stream_service.muted_stream_ids(current_user.id)
        return {"stream_ids": sorted(rows)}

    @post(operation_id="MuteStream", path="/api/streams/{stream_id:uuid}/mute")
    async def mute_stream(
        self,
        channels: ChannelsPlugin,
        stream_service: StreamService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """Mute a stream for the caller (idempotent) — hides it from their sidebar."""
        session = stream_service.repository.session
        stream = await session.get(m.Stream, str(stream_id))
        if stream is None:
            raise HTTPException(status_code=404, detail="Stream not found")
        from app.domain.dms.services import is_dm_host_stream

        # The hidden DM container is not a navigable stream — its threads
        # surface in the DIRECT MESSAGES section, never as a stream row, so
        # there is nothing to mute.
        if is_dm_host_stream(stream):
            raise HTTPException(status_code=404, detail="Stream not found")
        from app.domain.streams.guards import user_can_access_stream

        if not await user_can_access_stream(session, current_user, stream):
            # 404, not 403 — confirming a private stream's existence is a leak
            raise HTTPException(status_code=404, detail="Stream not found")
        existing = (
            await session.execute(
                select(m.MutedStream).where(
                    m.MutedStream.user_id == str(current_user.id),
                    m.MutedStream.stream_id == str(stream_id),
                )
            )
        ).scalar_one_or_none()
        if existing is None:
            session.add(m.MutedStream(user_id=current_user.id, stream_id=stream_id))
            await session.commit()
        await self._publish_mute_event(channels, current_user.id, str(stream_id), True)
        return {"muted": True, "stream_id": str(stream_id)}

    @delete(operation_id="UnmuteStream", path="/api/streams/{stream_id:uuid}/mute", status_code=200)
    async def unmute_stream(
        self,
        channels: ChannelsPlugin,
        stream_service: StreamService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """Un-mute a stream for the caller (idempotent).

        Self-service without an access guard on purpose (mirrors leave): a
        mute left behind by a since-revoked team membership must still be
        clearable — it is the caller's own row.
        """
        session = stream_service.repository.session
        await session.execute(
            sa_delete(m.MutedStream).where(
                m.MutedStream.user_id == str(current_user.id),
                m.MutedStream.stream_id == str(stream_id),
            )
        )
        await session.commit()
        await self._publish_mute_event(channels, current_user.id, str(stream_id), False)
        return {"muted": False, "stream_id": str(stream_id)}

    @staticmethod
    async def _publish_mute_event(
        channels: ChannelsPlugin,
        user_id: UUID,
        stream_id: str,
        muted: bool,
    ) -> None:
        """Personal-surface event — only the muting user's own sessions care."""
        # events must never break requests
        with contextlib.suppress(Exception):
            await channels.wait_published(
                {
                    "type": "stream.muted" if muted else "stream.unmuted",
                    "stream_id": stream_id,
                    "user_id": str(user_id),
                },
                channels=f"user:{user_id}",
            )
