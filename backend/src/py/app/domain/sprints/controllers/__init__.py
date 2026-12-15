"""Sprint controllers (F6): start/current/close sprints, topic membership."""

from __future__ import annotations

import contextlib
from datetime import datetime
from typing import Annotated
from uuid import UUID

import msgspec
from litestar import Controller, Response, delete, get, patch, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException
from litestar.params import Parameter

from app.db import models as m
from app.domain.sprints.deps import provide_sprint_service
from app.domain.sprints.services import SprintError, SprintService
from app.domain.streams.guards import requires_stream_team_membership


class SprintStart(msgspec.Struct):
    """Payload to start a sprint."""

    name: str
    starts_at: datetime
    ends_at: datetime


class SprintPlan(msgspec.Struct):
    """Payload to PLAN an upcoming (not-yet-active) sprint.

    Sprint planning (2026-10): next sprints are prepared ahead of time —
    they hold their window and goal, sit on the board as `planned`
    sections, and are activated (started) when their turn comes.
    """

    name: str
    starts_at: datetime
    ends_at: datetime
    goal: str | None = None


class SprintPatch(msgspec.Struct):
    """Payload to edit / extend / activate / close a sprint.

    ``status="active"`` on a planned sprint STARTS it now (refused while
    another sprint of the stream is active); ``status="closed"`` runs the
    existing carryover + review close. Name/goal/window edits apply to
    planned and active sprints; closed sprints are frozen.
    """

    status: str | None = None  # 'active' (activate a planned sprint) | 'closed'
    next_sprint_id: UUID | None = None
    ends_at: datetime | None = None
    starts_at: datetime | None = None
    name: str | None = None
    goal: str | None = None


class TopicSprintBulkAssign(msgspec.Struct):
    """Batch sprint membership: every topic moves in one transaction."""

    topic_ids: list[UUID]
    sprint_id: UUID | None = None


class TopicSprintAssign(msgspec.Struct):
    """Payload for topic ↔ sprint membership."""

    sprint_id: UUID | None = None


class SprintAutomationPatch(msgspec.Struct):
    """Sprint-automation switches (2026-11) — stream-level, all optional.

    ``auto_add_tasks``: every NEW task in the stream joins the ACTIVE
    sprint (the sprint bar's "Auto-add" toggle). ``auto_done_checked_in``:
    at close, topics whose status semantic is checked-in are marked done
    automatically; the rest carry over. ``wip_limit``: per-person warning
    threshold for working-semantic sprint tasks (0/None = off).
    ``sprints_disabled``: the per-stream kill switch (2026-11-16) — hides
    the sprint UI, refuses new sprints, stops auto-rollover. All survive
    sprint rollovers.
    """

    auto_add_tasks: bool | None = None
    auto_done_checked_in: bool | None = None
    wip_limit: int | None = None
    sprints_disabled: bool | None = None


class SprintController(Controller):
    """Sprint endpoints — the sprint surface is the hub doc + chat."""

    tags = ["Sprints"]
    dependencies = {"sprint_service": provide_sprint_service}

    @post(operation_id="StartSprint", path="/api/streams/{stream_id:uuid}/sprints")
    async def start_sprint(
        self,
        sprint_service: SprintService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: SprintStart,
    ) -> dict:
        """Start a sprint: hub doc auto-created (never auto-pinned), event broadcast."""
        try:
            sprint = await sprint_service.start_sprint(
                stream_id=stream_id,
                name=data.name,
                starts_at=data.starts_at,
                ends_at=data.ends_at,
                creator_id=current_user.id,
            )
        except SprintError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        await channels.wait_published(
            {"type": "sprint.started", "stream_id": str(stream_id), "sprint_id": str(sprint.id), "name": sprint.name},
            f"stream:{stream_id}",
        )

        # Notify all stream participants (subscribers + assigned-team members).
        notified = await sprint_service.notify_participants_of_start(
            sprint, actor_id=current_user.id, channels=channels
        )

        stats = await sprint_service.sprint_stats(sprint.id)
        stats["notified_participants"] = notified
        return stats

    @post(
        operation_id="PlanSprint",
        path="/api/streams/{stream_id:uuid}/sprints/planned",
    )
    async def plan_sprint(
        self,
        sprint_service: SprintService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: SprintPlan,
    ) -> dict:
        """PLAN an upcoming sprint (sprint planning, 2026-10).

        Creates the sprint with status `planned` — its window/goal show on
        the task board and the planner strip; tasks can be pre-assigned;
        activation (`PATCH status="active"`) starts it for real. The hub
        doc is created but NOT pinned (only the active sprint's doc pins).
        """
        try:
            sprint = await sprint_service.plan_sprint(
                stream_id=stream_id,
                name=data.name,
                starts_at=data.starts_at,
                ends_at=data.ends_at,
                goal=data.goal,
                creator_id=current_user.id,
            )
        except SprintError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        with contextlib.suppress(Exception):  # events must never break planning
            await channels.wait_published(
                {
                    "type": "sprint.planned",
                    "stream_id": str(stream_id),
                    "sprint_id": str(sprint.id),
                    "name": sprint.name,
                    "goal": sprint.goal,
                    "starts_at": sprint.starts_at.isoformat(),
                    "ends_at": sprint.ends_at.isoformat(),
                    "planned_by": str(current_user.id),
                },
                f"stream:{stream_id}",
            )

        stats = await sprint_service.sprint_stats(sprint.id)
        stats["doc_topic_id"] = str(sprint.doc_topic_id)
        return stats

    @get(operation_id="ListStreamSprints", path="/api/streams/{stream_id:uuid}/sprints")
    async def list_sprints(
        self,
        sprint_service: SprintService,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """All of the stream's sprints (active first) for the sidebar archive."""
        sprints = await sprint_service.list_for_stream(stream_id)
        return {
            "sprints": [
                {
                    "sprint_id": str(s.id),
                    "name": s.name,
                    "goal": s.goal,
                    "status": s.status,
                    "starts_at": s.starts_at.isoformat(),
                    "ends_at": s.ends_at.isoformat(),
                    "doc_topic_id": str(s.doc_topic_id),
                }
                for s in sprints
            ]
        }

    @get(operation_id="GetCurrentSprint", path="/api/streams/{stream_id:uuid}/sprints/current")
    async def current_sprint(
        self,
        sprint_service: SprintService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> dict:
        """The active sprint with live stats (absent → empty dict).

        The payload also carries the CALLER's stake (``my_tasks``) so the
        sprint bar's check-in-all affordance needs no extra request.
        """
        sprint = await sprint_service.current_sprint(stream_id)
        if sprint is None:
            return {"sprint": None}
        stats = await sprint_service.sprint_stats(sprint.id)
        stats["doc_topic_id"] = str(sprint.doc_topic_id)
        with contextlib.suppress(Exception):  # the stake is additive, never load-bearing
            stats["my_tasks"] = await sprint_service.sprint_my_status(sprint.id, current_user.id)
        return {"sprint": stats}

    @post(operation_id="SprintCheckInAll", path="/api/sprints/{sprint_id:uuid}/check-in-all")
    async def check_in_all(
        self,
        sprint_service: SprintService,
        channels: ChannelsPlugin,
        current_user: m.User,
        sprint_id: Annotated[UUID, Parameter(title="Sprint ID")],
    ) -> dict:
        """Check the caller in on EVERY unchecked task they hold in the
        sprint (one request — the "I'm done with my part" button).

        Each topic moves to the stream's checked-in status via the
        canonical topic-status path, so activity rows, the progress link
        and the automatic check-in prompt machinery all apply.
        """
        session = sprint_service.repository.session
        sprint = await sprint_service.get(sprint_id)
        stream = await session.get(m.Stream, str(sprint.stream_id))
        from app.domain.streams.guards import user_can_access_stream

        if stream is None or not await user_can_access_stream(session, current_user, stream):
            # 404 (not 403): existence is a leak, house style
            raise HTTPException(status_code=404, detail="Sprint not found")
        try:
            return await sprint_service.check_in_all(sprint_id, user_id=current_user.id, channels=channels)
        except SprintError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    @get(operation_id="SprintReport", path="/api/sprints/{sprint_id:uuid}/report")
    async def sprint_report(
        self,
        sprint_service: SprintService,
        current_user: m.User,
        sprint_id: Annotated[UUID, Parameter(title="Sprint ID")],
        format: str = "json",  # noqa: A002 — the query param is `format`
    ) -> dict | Response:
        """Full sprint report — per-topic rows, per-assignee rollup, logged
        hours and (closed sprints) what carried. ``?format=csv`` streams a
        download; JSON is the default.
        """
        session = sprint_service.repository.session
        sprint = await sprint_service.get(sprint_id)
        stream = await session.get(m.Stream, str(sprint.stream_id))
        from app.domain.streams.guards import user_can_access_stream

        if stream is None or not await user_can_access_stream(session, current_user, stream):
            raise HTTPException(status_code=404, detail="Sprint not found")
        report = await sprint_service.sprint_report(sprint_id)
        if (format or "json").lower() != "csv":
            return report

        import csv
        import io

        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(
            ["subject", "task_id", "assignee", "status", "priority", "progress", "due_date", "hours_seconds"]
        )
        for row in [*report["topics"], *report["carried"]]:
            writer.writerow(
                [
                    row["subject"],
                    row["task_id"] or "",
                    row["assignee_name"] or "unassigned",
                    row["status"],
                    row["priority"],
                    row["progress"],
                    row["due_date"] or "",
                    row["hours_seconds"],
                ]
            )
        safe_name = "".join(c for c in report["name"] if c.isalnum() or c in "-_ ")[:60].strip() or "sprint"
        return Response(
            content=buffer.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="sprint-{safe_name}.csv"'},
        )

    @get(operation_id="SprintCalendar", path="/api/sprints/{sprint_id:uuid}/calendar.ics", exclude_from_auth=True)
    async def sprint_calendar(
        self,
        sprint_service: SprintService,
        sprint_id: Annotated[UUID, Parameter(title="Sprint ID")],
        token: str = "",
    ) -> Response[str]:
        """The sprint's ICS calendar (window + per-task due dates).

        Calendar clients cannot send Authorization headers, so this route
        accepts the same JWT via ``?token=`` (the WS convention) and
        validates it manually — fail-closed on anything malformed.
        """
        from litestar.security.jwt import Token

        from app.domain.accounts.guards import current_user_from_token
        from app.domain.streams.guards import user_can_access_stream
        from app.lib.settings import get_settings

        settings = get_settings()
        try:
            token_obj = Token.decode(token, secret=settings.app.SECRET_KEY, algorithm="HS256")
        except Exception as e:
            raise HTTPException(status_code=401, detail="Invalid token") from e
        user = await current_user_from_token(token_obj, None)  # type: ignore[arg-type]
        if user is None:
            raise HTTPException(status_code=401, detail="Invalid token")
        session = sprint_service.repository.session
        sprint = await sprint_service.get(sprint_id)
        stream = await session.get(m.Stream, str(sprint.stream_id))
        if stream is None or not await user_can_access_stream(session, user, stream):
            raise HTTPException(status_code=404, detail="Sprint not found")
        ics = await sprint_service.sprint_ics(sprint_id)
        return Response(
            content=ics,
            media_type="text/calendar",
            headers={"Content-Disposition": "inline"},
        )

    @get(operation_id="ListDashboardSprints", path="/api/sprints/mine")
    async def dashboard_sprints(
        self,
        sprint_service: SprintService,
        current_user: m.User,
        view: str = "all",
        limit: int = 25,
    ) -> dict:
        """Dashboard sprint previews.

        Superusers see EVERY sprint (``?view=all`` — the default);
        regular users always see only the sprints that hold tasks
        assigned to them (``view`` is clamped to "mine"). Each row
        carries the scope rollup + the viewer's own tasks.

        ⚠️ the query param is ``view``, NOT ``scope`` — ``scope`` is a
        reserved Litestar handler-parameter name (the calls oversight
        endpoint hit this first; see AGENTS.md).
        """
        sprints = await sprint_service.dashboard_sprints(
            user=current_user,
            view=view,
            limit=min(max(limit, 1), 100),
        )
        return {"sprints": sprints}

    @get(operation_id="GetSprintStats", path="/api/sprints/{sprint_id:uuid}")
    async def sprint_stats(
        self,
        sprint_service: SprintService,
        sprint_id: Annotated[UUID, Parameter(title="Sprint ID")],
    ) -> dict:
        """Scope rollup + velocity for a sprint (hub doc header + digests)."""
        return await sprint_service.sprint_stats(sprint_id)

    @patch(operation_id="UpdateSprint", path="/api/sprints/{sprint_id:uuid}")
    async def update_sprint(
        self,
        sprint_service: SprintService,
        channels: ChannelsPlugin,
        current_user: m.User,
        sprint_id: Annotated[UUID, Parameter(title="Sprint ID")],
        data: SprintPatch,
    ) -> dict:
        """Edit a sprint: rename / re-goal / move the window, ACTIVATE a
        planned sprint (``status="active"``) or close it with carryover
        (``status="closed"`` — posts the review).
        """
        # 1. Identity edits (planned + active sprints; closed → 400 from the
        #    service). Announced once below, so the ends_at shortcut the old
        #    handler took is folded into the shared update_details path.
        edits_requested = any(
            value is not None
            for value in (data.name, data.goal, data.starts_at, data.ends_at)
        )
        if edits_requested and data.status != "closed":
            try:
                sprint = await sprint_service.update_details(
                    sprint_id,
                    name=data.name,
                    goal=data.goal,
                    starts_at=data.starts_at,
                    ends_at=data.ends_at,
                )
            except SprintError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e

            # Sidebar realtime + board sprint headers read these fields —
            # announce the change instead of letting open surfaces show a
            # stale name/window/goal until reload.
            with contextlib.suppress(Exception):  # events must never break updates
                await channels.wait_published(
                    {
                        "type": "sprint.updated",
                        "stream_id": str(sprint.stream_id),
                        "sprint_id": str(sprint.id),
                        "name": sprint.name,
                        "goal": sprint.goal,
                        "status": sprint.status,
                        "starts_at": sprint.starts_at.isoformat(),
                        "ends_at": sprint.ends_at.isoformat(),
                        "updated_by": str(current_user.id),
                    },
                    f"stream:{sprint.stream_id}",
                )

        # 2. Lifecycle: activate a planned sprint (start it now).
        if data.status == "active":
            try:
                sprint = await sprint_service.activate_sprint(sprint_id, actor_id=current_user.id)
            except SprintError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e
            with contextlib.suppress(Exception):  # events must never break activation
                await channels.wait_published(
                    {
                        "type": "sprint.started",
                        "stream_id": str(sprint.stream_id),
                        "sprint_id": str(sprint.id),
                        "name": sprint.name,
                    },
                    f"stream:{sprint.stream_id}",
                )
            # Activation is a sprint start — participants hear about it.
            await sprint_service.notify_participants_of_start(
                sprint, actor_id=current_user.id, channels=channels
            )
            stats = await sprint_service.sprint_stats(sprint_id)
            stats["doc_topic_id"] = str(sprint.doc_topic_id)
            return stats

        # 3. Lifecycle: close with carryover (+ review summary post).
        if data.status == "closed":
            try:
                return await sprint_service.close_sprint(
                    sprint_id,
                    actor_id=current_user.id,
                    next_sprint_id=data.next_sprint_id,
                    channels=channels,
                )
            except SprintError as e:
                raise HTTPException(status_code=400, detail=str(e)) from e

        return await sprint_service.sprint_stats(sprint_id)

    @delete(operation_id="DeleteSprint", path="/api/sprints/{sprint_id:uuid}", status_code=200)
    async def delete_sprint(
        self,
        sprint_service: SprintService,
        channels: ChannelsPlugin,
        current_user: m.User,
        sprint_id: Annotated[UUID, Parameter(title="Sprint ID")],
    ) -> dict:
        """Delete a planned (or closed) sprint — its topics fall back to the
        backlog and the auto-created hub doc is removed. The ACTIVE sprint
        must be closed first (that runs carryover + review).
        """
        try:
            result = await sprint_service.delete_sprint(sprint_id)
        except SprintError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        stream_id = result.get("stream_id")
        with contextlib.suppress(Exception):  # events must never break deletes
            if stream_id:
                await channels.wait_published(
                    {
                        "type": "sprint.deleted",
                        "stream_id": stream_id,
                        "sprint_id": str(sprint_id),
                        "name": result.get("name"),
                        "deleted_by": str(current_user.id),
                    },
                    f"stream:{stream_id}",
                )
        return result

    @patch(
        operation_id="SetSprintAutomation",
        path="/api/streams/{stream_id:uuid}/sprints/automation",
        guards=[requires_stream_team_membership],
    )
    async def set_sprint_automation(
        self,
        sprint_service: SprintService,
        channels: ChannelsPlugin,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: SprintAutomationPatch,
    ) -> dict:
        """Flip the stream's sprint-automation switches (sprint bar toggles).

        Stream-level so the settings survive sprint rollovers — automatic
        planning and its CONTINUATION are one switch each. Announces
        ``sprint.updated`` on the stream channel so open sprint bars
        re-render without a refetch.
        """
        try:
            result = await sprint_service.set_automation(
                stream_id,
                auto_add_tasks=data.auto_add_tasks,
                auto_done_checked_in=data.auto_done_checked_in,
                wip_limit=data.wip_limit,
                sprints_disabled=data.sprints_disabled,
            )
        except SprintError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

        with contextlib.suppress(Exception):  # events must never break toggles
            await channels.wait_published(
                {
                    "type": "sprint.updated",
                    "stream_id": str(stream_id),
                    "auto_add_tasks": result["auto_add_tasks"],
                    "auto_done_checked_in": result["auto_done_checked_in"],
                    "wip_limit": result["wip_limit"],
                    "sprints_disabled": result["sprints_disabled"],
                },
                f"stream:{stream_id}",
            )
        return {"stream_id": str(stream_id), **result}

    @post(operation_id="BulkAssignTopicSprint", path="/api/topics/bulk-sprint")
    async def bulk_assign_topics(
        self,
        sprint_service: SprintService,
        channels: ChannelsPlugin,
        current_user: m.User,
        data: TopicSprintBulkAssign,
    ) -> dict:
        """Move many topics in/out of a sprint in ONE request (bulk assign).

        Single transaction, one sprint validation, one scope-doc sync per
        affected sprint — instead of N round trips each syncing the doc.
        """
        try:
            topics = await sprint_service.bulk_assign_topics(
                topic_ids=data.topic_ids,
                sprint_id=data.sprint_id,
                actor_id=current_user.id,
                channels=channels,
            )
        except SprintError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {
            "updated": [
                {
                    "topic_id": str(t.id),
                    "sprint_id": str(t.sprint_id) if t.sprint_id else None,
                }
                for t in topics
            ]
        }

    @post(operation_id="AssignTopicSprint", path="/api/topics/{topic_id:uuid}/sprint")
    async def assign_topic(
        self,
        sprint_service: SprintService,
        channels: ChannelsPlugin,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        data: TopicSprintAssign,
    ) -> dict:
        """Add/remove a topic to/from a sprint (chat trail + WS event)."""
        # DM threads are writable only by their two participants — a
        # stranger must not change (or probe the existence of) someone
        # else's DM through the sprint surface. Non-DM topics unchanged.
        from app.domain.dms.services import DirectMessageService

        sprint_topic = await sprint_service.repository.session.get(m.Topic, str(topic_id))
        if (
            sprint_topic is not None
            and getattr(sprint_topic, "topic_type", "task") == "dm"
            and not DirectMessageService.is_participant(sprint_topic, current_user.id)
        ):
            raise HTTPException(status_code=404, detail="Topic not found")
        try:
            topic = await sprint_service.assign_topic(
                topic_id=topic_id,
                sprint_id=data.sprint_id,
                actor_id=current_user.id,
                channels=channels,
            )
        except SprintError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {
            "topic_id": str(topic.id),
            "sprint_id": str(topic.sprint_id) if topic.sprint_id else None,
        }
