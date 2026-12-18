"""Stream service for SprintFlow."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

import structlog
from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import and_, func, or_, select

from app.db import models as m
from app.domain.streams.schemas import StreamResponse

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


async def _classroom_lobby_default(session: AsyncSession) -> bool:
    """Whether NEW project streams should be born with a moderated lobby.

    True when the workspace edition is classroom (the announcements-board
    pattern) — read via the template record, mirroring
    ``template_is_vanilla``. Any failure is non-fatal (default False).
    """
    try:
        from app.lib.templates import get_template

        return (await get_template(session)) == "classroom"
    except Exception:  # noqa: BLE001 — cosmetic default, never block create
        return False


async def _call_start_policy_default(session: AsyncSession, data: "StreamCreate") -> str:
    """Resolve ``call_start_policy`` for a NEW stream (2026-12 Phase 2).

    DECIDED 2026-12-17 (user): host-only start is RETIRED as a default —
    it dead-ends when the host is absent ("it stuck"). Explicit payload
    values are honored (validated); everything else is 'any' (anyone may
    start). The 'hosts' option stays available per-stream in the edit
    modal for deployments that want it, but nothing seeds it anymore.
    """
    from app.domain.calls.services import CALL_START_POLICY_ANY, CALL_START_POLICY_HOSTS

    explicit = getattr(data, "call_start_policy", None)
    if explicit is not None:
        return explicit if explicit in (CALL_START_POLICY_ANY, CALL_START_POLICY_HOSTS) else CALL_START_POLICY_ANY
    return CALL_START_POLICY_ANY
from app.lib.deps import CompositeServiceMixin
from app.lib.service import AutoSlugServiceMixin

if TYPE_CHECKING:
    from app.domain.streams.schemas import StreamCreate
    from app.domain.teams.services import TeamService

logger = structlog.get_logger()

#: Allowed stream modes — 'project' is the full PM experience, 'simple' is
#: a chat-only stream (no sprints, no project management, simple topics).
STREAM_MODES = ("project", "simple")


class StreamService(
    CompositeServiceMixin, AutoSlugServiceMixin[m.Stream], service.SQLAlchemyAsyncRepositoryService[m.Stream]
):
    """Service for stream operations."""

    class Repo(repository.SQLAlchemyAsyncSlugRepository[m.Stream]):
        """Stream SQLAlchemy Repository."""

        model_type = m.Stream

    repository_type = Repo
    match_fields = ["name"]

    @property
    def teams(self) -> TeamService:
        """Lazy-loaded team service sharing this session.

        Returns:
            The team service instance.
        """
        from app.domain.teams.services import TeamService

        return self._get_service(TeamService)

    async def create(  # type: ignore[override]  # AA base takes generic data/kwargs; our callers always pass (StreamCreate, owner_id)
        self,
        data: StreamCreate,
        owner_id: UUID,
    ) -> m.Stream:
        """Create a new stream and assign the requested teams.

        Per the subscription spec: when no teams are specified the stream
        stays public (no team assignment). The creator joins their own
        stream, so they are automatically subscribed.

        Args:
            data: Stream creation data.
            owner_id: ID of the stream owner.

        Returns:
            The created stream with team assignments.
        """
        from app.domain.streams.services.subscriptions import StreamSubscriptionService

        # Stream Options (2026-10): mode must be a known value; a simple
        # stream implicitly opts into simple topics (keep the flag honest).
        if data.mode not in STREAM_MODES:
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="mode must be 'project' or 'simple'")

        # Edition template (2026-12): the Vanilla org admits Simple streams
        # only — project mode is refused at the door (400, same shape as an
        # unknown mode above).
        if data.mode == "project":
            from app.lib.templates import template_is_vanilla

            if await template_is_vanilla(self.repository.session):
                from litestar.exceptions import HTTPException

                raise HTTPException(
                    status_code=400,
                    detail="The workspace edition is Vanilla — only Simple streams are allowed.",
                )

        # Sprint kill switch default (2026-12): the org gate dominates —
        # while the superuser's gate is ON, new streams are born with
        # sprints disabled (the gate's bulk mirror does the same for
        # existing rows; the per-stream row must never disagree).
        from app.domain.sprints.policy import get_org_sprints_disabled

        sprints_disabled = bool(getattr(data, "sprints_disabled", False)) or await get_org_sprints_disabled(
            self.repository.session
        )

        obj: dict[str, Any] = {
            "name": data.name,
            "description": data.description,
            "is_private": data.is_private,
            "owner_id": owner_id,
            # Stream Options: mode, lobby soft-hide, read-only lobby,
            # simple-topic opt-in.
            "mode": data.mode,
            "lobby_enabled": data.lobby_enabled,
            # Classroom edition (2026-12): new streams are born with a
            # MODERATED lobby (owner/admins/SUs post, members read) — the
            # lobby becomes the announcements board. Callers may override
            # explicitly.
            "lobby_read_only": bool(getattr(data, "lobby_read_only", False))
            or (data.mode == "project" and await _classroom_lobby_default(self.repository.session)),
            # Simple mode implies simple topics — persist the honest flag.
            "allow_simple_topics": True if data.mode == "simple" else data.allow_simple_topics,
            # Sprint kill switch (2026-11-16) — off by default, ON while the
            # org gate is ON (resolved above).
            "sprints_disabled": sprints_disabled,
            # Host-only call start (2026-12 Education Edition Phase 2) —
            # classroom-enabled orgs seed 'hosts' (the teacher starts the
            # lesson, students wait) unless the caller explicitly chose;
            # every other org keeps 'any' (today's behavior).
            "call_start_policy": await _call_start_policy_default(self.repository.session, data),
        }
        # Emoji identity — empty string normalizes to NULL (glyph fallback).
        icon = (data.icon or "").strip()
        if icon:
            obj["icon"] = icon[:16]
        # Custom status workflow (list[StreamStatusDef] → JSONB dicts)
        statuses = data.statuses
        if statuses is not None:
            obj["statuses"] = [
                {"value": s.value, "label": s.label, "color": s.color, "emoji": s.emoji, "semantic": s.semantic}
                for s in statuses
            ]
        stream = await super().create(obj)

        # Assign only explicitly requested teams — no teams ⇒ public stream.
        for team_id in data.team_ids or []:
            team = await self.teams.get(team_id)
            if team not in stream.teams:
                stream.teams.append(team)

        await self.repository.session.commit()

        # The creator joined their stream: auto-subscribe them.
        subscription_service = StreamSubscriptionService(session=self.repository.session)
        await subscription_service.subscribe(stream.id, owner_id)

        # F7 v3: every stream gets its (lobby) topic — the stream-global chat.
        # Plain conversation: task commands and status/priority do not apply
        # (guards in the topics controllers), and it cannot be deleted.
        from datetime import UTC, datetime

        lobby = m.Topic(
            stream_id=str(stream.id),
            subject="lobby",
            topic_type="lobby",
            status="not_started",
            priority="normal",
            progress="empty",
            reporter_id=str(owner_id),
            last_activity_at=datetime.now(UTC),
        )
        self.repository.session.add(lobby)
        await self.repository.session.commit()
        return stream

    async def update(  # type: ignore[override]  # AA base takes generic data/kwargs; our callers always pass (item_id, dict)
        self,
        item_id: UUID,
        data: dict[str, Any],
    ) -> m.Stream:
        """Update a stream and emit WebSocket event.

        Stream Options (2026-10): an explicitly provided ``mode`` must be a
        known value (400 otherwise) and switching to ``simple`` forces
        ``allow_simple_topics=True`` so the opt-in flag stays honest.
        Omitted keys (absent from the dict) never overwrite — the PUT
        controller drops them before this runs.
        """
        await self.get_one(id=item_id)

        data = dict(data)
        if "mode" in data:
            if data["mode"] not in STREAM_MODES:
                from litestar.exceptions import HTTPException

                raise HTTPException(status_code=400, detail="mode must be 'project' or 'simple'")
            # Edition template (2026-12): the Vanilla org cannot GROW into
            # project mode — the restriction holds both at create and here
            # (project → simple still works; the gate only blocks one way).
            if data["mode"] == "project":
                from app.lib.templates import template_is_vanilla

                if await template_is_vanilla(self.repository.session):
                    from litestar.exceptions import HTTPException

                    raise HTTPException(
                        status_code=400,
                        detail="The workspace edition is Vanilla — streams cannot be switched to project mode.",
                    )
            if data["mode"] == "simple":
                data["allow_simple_topics"] = True

        if "call_start_policy" in data:
            # Host-only call start (2026-12 Phase 2): unknown values are
            # refused — the column is a strict 'any' | 'hosts' switch.
            from app.domain.calls.services import CALL_START_POLICY_ANY, CALL_START_POLICY_HOSTS

            if data["call_start_policy"] not in (CALL_START_POLICY_ANY, CALL_START_POLICY_HOSTS):
                from litestar.exceptions import HTTPException

                raise HTTPException(status_code=400, detail="call_start_policy must be 'any' or 'hosts'")

        return await super().update(item_id=item_id, data=data)

    def to_schema_with_counts(self, streams: list[m.Stream], topic_counts: dict[str, int]) -> list[StreamResponse]:
        """Convert streams to schema with topic counts."""
        return [
            StreamResponse(
                id=stream.id,
                name=stream.name,
                slug=stream.slug,
                description=stream.description,
                icon=getattr(stream, "icon", None),
                is_private=stream.is_private,
                is_active=stream.is_active,
                created_at=stream.created_at,
                updated_at=stream.updated_at,
                topic_count=topic_counts.get(str(stream.id), 0),
                # the model column is annotated via sqlalchemy.UUID (db models
                # are outside this scope); the runtime value is uuid.UUID | None
                owner_id=cast("UUID | None", stream.owner_id),
                statuses=getattr(stream, "statuses", None),
                logo_url=getattr(stream, "logo_url", None),
                mode=getattr(stream, "mode", "project"),
                lobby_enabled=bool(getattr(stream, "lobby_enabled", True)),
                lobby_read_only=bool(getattr(stream, "lobby_read_only", False)),
                allow_simple_topics=bool(getattr(stream, "allow_simple_topics", False)),
                sprints_disabled=bool(getattr(stream, "sprints_disabled", False)),
                call_start_policy=getattr(stream, "call_start_policy", "any"),
            )
            for stream in streams
        ]

    # ── Stream overhaul: sidebar badges (unread / incomplete) + pins ────

    async def unread_counts_for_streams(self, user_id: UUID, stream_ids: list[UUID]) -> dict[str, int]:
        """The caller's unread message count per stream (sidebar badge).

        Delegates to ``TopicReadStateService.unread_counts_by_stream`` —
        the same chat semantics as ``TopicReadStateService.unread_summary``
        (other people's non-deleted messages past the read position, or
        with no read position at all), computed with per-topic capped
        index seeks instead of a whole-``message``-table scan (the 2026-10
        read-status perf fix). DM threads count only for their
        participants — the rollup joins Topic, so the containment is
        explicit (see the DM privacy notes in AGENTS.md).

        The lobby and transcripts are EXCLUDED: the lobby's own "new since
        your last visit" high-water mark tracks it (visits never advance
        chat read-state there, so lobby/system noise would otherwise badge
        a stream forever), and transcript lines are call artifacts nobody
        opens as chat — the same 2026-10-01 product decision that removed
        the lobby's topic-row badge.
        """
        if not stream_ids:
            return {}
        # Lazy import (dms/services.py pattern) — topics does not import
        # streams, but keeping it lazy avoids any future cycle risk.
        from app.domain.topics.services import TopicReadStateService

        read_state = TopicReadStateService(session=self.repository.session)
        return await read_state.unread_counts_by_stream(user_id=user_id, stream_ids=stream_ids)

    async def incomplete_task_counts(self, streams: list[m.Stream]) -> dict[str, int]:
        """Tasks not yet done/cancelled per stream.

        One grouped query over (stream, status, topic_type); the per-stream
        "closed" status set is resolved in Python so each stream's CUSTOM
        status workflow (``semantic`` = done/cancelled) is respected without
        per-stream SQL. Docs, transcripts, the lobby and DMs are never tasks.
        """
        if not streams:
            return {}
        stream_ids = [str(s.id) for s in streams]
        stmt = (
            select(
                m.Topic.stream_id,
                m.Topic.status,
                func.count(m.Topic.id).label("n"),
            )
            .where(
                m.Topic.stream_id.in_(stream_ids),
                m.Topic.topic_type.not_in(("dm", "lobby", "doc", "transcript", "simple")),
            )
            .group_by(m.Topic.stream_id, m.Topic.status)
        )
        rows = await self.repository.session.execute(stmt)
        counts: dict[str, int] = {}
        for row in rows:
            stream = next((s for s in streams if str(s.id) == str(row.stream_id)), None)
            closed = self.closed_statuses_for(stream)
            if row.status in closed:
                continue
            counts[str(row.stream_id)] = counts.get(str(row.stream_id), 0) + int(row.n)
        return counts

    @staticmethod
    def closed_statuses_for(stream: m.Stream | None) -> set[str]:
        """Status values that count as "not incomplete" for this stream.

        A custom workflow replaces the global vocabulary: statuses whose
        ``semantic`` is done/cancelled close the task. Without one, the
        global completed/cancelled values apply.
        """
        closed = {"completed", "cancelled"}
        for s in getattr(stream, "statuses", None) or []:
            if isinstance(s, dict) and s.get("semantic") in ("done", "cancelled"):
                value = s.get("value")
                if value:
                    closed.add(str(value))
        return closed

    async def pinned_stream_ids(self, user_id: UUID, stream_ids: list[UUID] | None = None) -> set[str]:
        """The streams the caller pinned to their sidebar (optionally scoped)."""
        stmt = select(m.PinnedStream.stream_id).where(m.PinnedStream.user_id == str(user_id))
        if stream_ids is not None:
            stmt = stmt.where(m.PinnedStream.stream_id.in_([str(s) for s in stream_ids]))
        rows = await self.repository.session.execute(stmt)
        return {str(row[0]) for row in rows}

    async def muted_stream_ids(self, user_id: UUID, stream_ids: list[UUID] | None = None) -> set[str]:
        """The streams the caller personally muted (hidden from their sidebar).

        Optional ``stream_ids`` scopes the set to the listed streams (the
        /api/streams list uses that to stamp ``is_muted`` per row); called
        without it, every mute of the caller is returned (the muted-ids
        endpoint). Personal preference only — never an access change.
        """
        stmt = select(m.MutedStream.stream_id).where(m.MutedStream.user_id == str(user_id))
        if stream_ids is not None:
            stmt = stmt.where(m.MutedStream.stream_id.in_([str(s) for s in stream_ids]))
        rows = await self.repository.session.execute(stmt)
        return {str(row[0]) for row in rows}
