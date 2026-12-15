"""Sprint service (F6) — chat-first sprints.

A sprint = time-box on topics + one auto-created hub doc (pinned to the
stream). Membership via ``topics.sprint_id``; carryover and review computed
from existing tables — no separate sprint universe.
"""

from __future__ import annotations

import contextlib
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from advanced_alchemy.extensions.litestar import repository, service
from sqlalchemy import case, func, select

# F7 v3 perf: loader profiles that stop the model-level selectin cascades
# (Sprint → stream/doc_topic → topics → messages/activities/users).
from sqlalchemy.orm import noload as _noload_all_mod

from app.db import models as m

if TYPE_CHECKING:
    from app.domain.docs.services import DocService

_noload_all = _noload_all_mod("*")
_SPRINT_SCALARS = _noload_all_mod("*")


def _sprint_member_filter(sprint_id: UUID, doc_topic_id: UUID | None):
    """Sprint membership condition — EXCLUDES the sprint's own hub doc.

    The hub doc IS part of its sprint (2026-12-07: ``topic.sprint_id`` is
    set on it so it files under the sprint instead of Backlog), but it is
    NOT a member task: it must never carry over, count in rollups, or
    render as a Scope line. Every sprint-scoped ``Topic`` query rides
    this so membership math stays doc-free in one place.
    """
    cond = m.Topic.sprint_id == sprint_id
    if doc_topic_id is not None:
        cond &= m.Topic.id != doc_topic_id
    return cond


COMPLETED_STATUSES = {"completed", "deployed"}

# ── End-of-sprint sweep knobs (2026-11) ─────────────────────────────────────
# The closing announcement fires this long BEFORE ``ends_at`` (bell announce
# to the stream + a close prompt to the stream owner — points pay at close).
CLOSE_ANNOUNCE_LEAD = timedelta(days=1)
# An active sprint still open this long PAST ``ends_at`` is auto-closed by
# the sweep, which then starts the next sprint (same interval when nothing
# is planned).
AUTO_CLOSE_GRACE = timedelta(days=1)

# ── Sprint automation (2026-11) ─────────────────────────────────────────────
# "Checked in" for a sprint topic = its status semantic is ``checked-in``
# (the raw global value plus every custom-vocabulary entry mapped onto that
# semantic — a custom "In review" with ``semantic: "checked-in"`` counts).
# At close: checked-in topics can be marked DONE (the assignee's
# acknowledgment); everything NOT checked in carries over.
CHECKED_IN_SEMANTIC = "checked-in"
# Task lists in the Sprinty asks / lead+SU reports cap at this many entries
# (the rest collapse into "+N more") — a 40-task sprint must not produce a
# 40-line wall of text.
ASK_LIST_CAP = 8
# WIP counting (2026-11): a topic counts against the per-person WIP limit
# while its status semantic is a working one (the global raw value included —
# semantic_of falls back to the value itself when no vocabulary maps it).
WIP_STATUS_SEMANTICS = frozenset({"started", "checked-in", "in_progress"})

# Emoji metadata mirrored from the frontend's emoji-utils.ts so the hub
# doc's Scope rows read exactly like dashboard task cards.
PRIORITY_EMOJIS = {"urgent": "🔴", "high": "🟠", "normal": "🟡", "low": "🟢", "trivial": "⚪"}
PROGRESS_EMOJIS = {
    "empty": "⬜️",
    "not_started": "⬜️",
    "started": "🟨",
    "in_progress": "🟧",
    "progressing": "🟧",
    "mostly_done": "🟦",
    "ready": "🟦",
    "complete": "🟩",
}
STATUS_EMOJIS = {
    "not_started": "☀️",
    "in_progress": "🛠️",
    "checked-in": "🔳",
    "completed": "✅",
    "deployed": "🚀",
    "blocked": "🚫",
    "cancelled": "❌",
}

# Status grouping for the hub doc's Scope section (mirrors STATUS_META)
SCOPE_STATUS_ORDER: list[tuple[str, str]] = [
    ("in_progress", "🛠 In Progress"),
    ("checked-in", "🔳 Checked In"),
    ("not_started", "☀️ New"),
    ("completed", "✅ Completed"),
    ("deployed", "🚀 Deployed"),
    ("blocked", "🚫 Blocked"),
    ("cancelled", "❌ Cancelled"),
]


class SprintError(Exception):
    """Sprint operation validation error."""


# ── Sprint automation helpers (2026-11) ─────────────────────────────────────
def _checked_in_values(statuses: list[dict] | None) -> set[str]:
    """Every status VALUE that means "the assignee checked in".

    The raw global value plus each custom-vocabulary entry whose semantic is
    ``checked-in`` (e.g. a custom "In review" mapped onto it).
    """
    values = {"checked-in"}
    for entry in statuses or []:
        if str(entry.get("semantic", "")).strip() == CHECKED_IN_SEMANTIC:
            value = str(entry.get("value", "")).strip()
            if value:
                values.add(value)
    return values


def _done_status_value(statuses: list[dict] | None) -> str:
    """The status value to write when marking a topic DONE.

    The stream's custom "done" value when it defines one, else the global
    ``completed``.
    """
    from app.lib.utils.stream_statuses import resolve_semantic

    return resolve_semantic(statuses, "done") or "completed"


def _checked_in_value(statuses: list[dict] | None) -> str:
    """The status value to write when a topic is CHECKED IN.

    The stream's custom "checked-in" value when it defines one, else the
    global ``checked-in``.
    """
    from app.lib.utils.stream_statuses import resolve_semantic

    return resolve_semantic(statuses, "checked-in") or "checked-in"


def _cap_task_list(lines: Any) -> str:
    """Join task lines, collapsing the tail beyond ``ASK_LIST_CAP``."""
    items = list(lines)
    if len(items) <= ASK_LIST_CAP:
        return "\n".join(items)
    return "\n".join(items[:ASK_LIST_CAP]) + f"\n… and {len(items) - ASK_LIST_CAP} more"


async def _sprinty_user_id(session: Any) -> str | None:
    """Sprinty's user id — the author of the check-in asks (best-effort)."""
    try:
        from app.domain.bots.services import BotService

        bot = await BotService(session).sprinty()
        return str(bot.id)
    except Exception:  # noqa: BLE001 - asks work without the actor
        return None


def _working_values(statuses: list[dict] | None) -> set[str]:
    """Every status VALUE that counts as work-in-progress.

    The raw global working values plus each custom-vocabulary entry whose
    semantic is a working one (started / checked-in / in_progress).
    """
    values = {"in_progress", "checked-in"}
    for entry in statuses or []:
        if str(entry.get("semantic", "")).strip() in WIP_STATUS_SEMANTICS:
            value = str(entry.get("value", "")).strip()
            if value:
                values.add(value)
    return values


def compute_sprint_health(
    *,
    starts_at: datetime,
    ends_at: datetime,
    completed: int,
    total: int,
    now: datetime,
) -> dict[str, Any]:
    """The ACTIVE sprint's health: completion % vs. window elapsed %.

    behind — the window is over (still open) or completion lags the clock
    by ≥25 points; at_risk — lags by ≥10; on_track otherwise. An empty
    sprint is on_track (nothing to fall behind on).
    """
    span = (ends_at - starts_at).total_seconds()
    elapsed = 0.0
    if span > 0:
        elapsed = (now - starts_at).total_seconds() / span * 100
    elapsed_percent = max(0, min(100, round(elapsed)))
    percent = round(completed * 100 / total) if total else 100
    if total == 0:
        health = "on_track"
    elif ends_at <= now:
        health = "behind" if percent < 100 else "on_track"
    else:
        gap = elapsed_percent - percent
        if gap >= 25:
            health = "behind"
        elif gap >= 10:
            health = "at_risk"
        else:
            health = "on_track"
    return {
        "percent": percent,
        "elapsed_percent": elapsed_percent,
        "health": health,
    }


async def auto_add_sprint_id(session: Any, stream_id: UUID) -> UUID | None:
    """The ACTIVE sprint a new task should auto-join, or None.

    Shared by EVERY task-creation path (TopicService.create, webhook
    integrations, …): answers with the stream's active sprint only when
    the stream has `sprint_auto_add_tasks` ON and sprints are not
    disabled. One indexed query — safe on hot creation paths.
    """
    row = await session.execute(
        select(m.Sprint.id)
        .join(m.Stream, m.Stream.id == m.Sprint.stream_id)
        .where(
            m.Sprint.stream_id == stream_id,
            m.Sprint.status == "active",
            m.Stream.sprint_auto_add_tasks.is_(True),
            m.Stream.sprints_disabled.is_(False),
        )
    )
    return row.scalar_one_or_none()


async def sprints_disabled_for_stream(session: Any, stream_id: UUID) -> bool:
    """Whether the sprint surface is off for this stream.

    Org gate OR per-stream switch (2026-12): the superuser's org gate
    dominates every stream's switch, and the bulk mirror keeps the row
    honest — but a stale row must never beat the gate, so the gate is ORed
    in first (``sprints/policy.py``).
    """
    from app.domain.sprints.policy import get_org_sprints_disabled

    if await get_org_sprints_disabled(session):
        return True
    return bool(
        (
            await session.execute(select(m.Stream.sprints_disabled).where(m.Stream.id == stream_id))
        ).scalar_one_or_none()
    )


async def _superuser_ids(session: Any) -> list[Any]:
    """Every ACTIVE superuser's id — the SU half of the close-time report."""
    try:
        rows = await session.execute(
            select(m.User.id).where(m.User.is_superuser.is_(True), m.User.is_active.is_(True))
        )
        return list(rows.scalars().all())
    except Exception:  # noqa: BLE001 - the report works owner-only without SUs
        return []


class SprintService(service.SQLAlchemyAsyncRepositoryService[m.Sprint]):
    """Sprint operations for a stream."""

    class Repo(repository.SQLAlchemyAsyncRepository[m.Sprint]):
        """Sprint SQLAlchemy Repository."""

        model_type = m.Sprint

    repository_type = Repo

    @staticmethod
    def _defaulted_name(name: str | None, starts_at: datetime, ends_at: datetime) -> str:
        """Blank name → the window itself: ``Sprint Oct 23 - Nov 6``.

        The default sprint name (2026-10) — sprints are windows of work, so
        an unnamed sprint is named for its window instead of failing.
        """
        clean = (name or "").strip()
        if clean:
            return clean[:80]
        return f"Sprint {starts_at:%b %d} - {ends_at:%b %d}"

    async def start_sprint(
        self,
        *,
        stream_id: UUID,
        name: str,
        starts_at: datetime,
        ends_at: datetime,
        creator_id: UUID,
    ) -> m.Sprint:
        """Create the sprint, its hub doc, and pin the doc to the stream."""
        if ends_at <= starts_at:
            msg = "ends_at must be after starts_at"
            raise SprintError(msg)
        # Stream-level kill switch (2026-11-16): a stream that disabled
        # sprints refuses new ones (REST + Sprinty tools both ride here).
        if await sprints_disabled_for_stream(self.repository.session, stream_id):
            msg = "Sprints are disabled for this stream"
            raise SprintError(msg)

        clean_name = self._defaulted_name(name, starts_at, ends_at)

        active = await self.get_one_or_none(stream_id=stream_id, status="active")
        if active is not None:
            msg = f"Stream already has an active sprint: {active.name}"
            raise SprintError(msg)

        doc_service = await self._doc_service()
        doc = await doc_service.create_doc(
            stream_id=stream_id,
            subject=f"{clean_name} — Scope",
            content=(
                f"Auto-created hub doc for **{clean_name}** ({starts_at:%b %d} → {ends_at:%b %d}).\n\n"
                "## Scope\n\nTopics added via `/sprint` in their thread appear here automatically.\n"
            ),
            creator_id=creator_id,
        )

        sprint = await self.create(
            {
                "stream_id": str(stream_id),
                "name": clean_name,
                "doc_topic_id": str(doc.id),
                "starts_at": starts_at,
                "ends_at": ends_at,
                "status": "active",
            }
        )

        # No automatic pinning (2026-11-16): the hub doc is created but the
        # stream bar is the USER's — pin it manually when wanted. Auto-pin
        # used to evict whoever was pinned under the cap of 3.

        # Scope docs are NOT sprint members (2026-12-08 user mandate): the
        # doc belongs to the sprint ONLY via ``sprint.doc_topic_id`` — it
        # must never carry ``topic.sprint_id`` (that made it render as a
        # droppable card inside the sprint's board group and hijack task
        # grouping). It is a sprint attachment, not a list item.

        await self.sync_scope_doc(sprint.id)

        return sprint

    async def notify_participants_of_start(
        self,
        sprint: m.Sprint,
        *,
        actor_id: UUID,
        channels: Any | None = None,
    ) -> int:
        """Notify every participant of the stream that the sprint started.

        Participants = stream subscribers ∪ members of the stream's
        assigned teams (see ``StreamSubscriptionService.participant_ids``).
        The actor (sprint starter) is not self-notified.

        Returns:
            Number of notifications created.
        """
        from app.domain.notifications.services import NotificationService
        from app.domain.streams.services.subscriptions import (
            StreamSubscriptionService,
        )

        try:
            subscription_service = StreamSubscriptionService(session=self.repository.session)
            participant_ids = await subscription_service.participant_ids(sprint.stream_id)
            if not participant_ids:
                return 0

            stream = sprint.stream
            stream_name = stream.name if stream is not None else "the stream"
            notification_service = NotificationService(session=self.repository.session)
            # notify declares the wider union; a copy satisfies list invariance
            recipients: list[UUID | str | None] = list(participant_ids)
            created = await notification_service.notify(
                channels,
                recipient_ids=recipients,
                actor_id=actor_id,
                type="sprint_started",
                title=f"🏃 Sprint “{sprint.name}” started in {stream_name}",
                body=(
                    f"{sprint.starts_at:%b %d} → {sprint.ends_at:%b %d} — "
                    "add tasks to the sprint with /sprint in a task thread."
                ),
                resource_type="sprint",
                resource_id=sprint.id,
                # the bell deep-links to the sprint's SCOPE DOC topic view,
                # never the board (2026-10 routing fix)
                topic_id=sprint.doc_topic_id,
                stream_id=sprint.stream_id,
            )
            return len(created)
        except Exception:  # noqa: BLE001 - notifications must never break sprint start
            return 0

    async def current_sprint(self, stream_id: UUID) -> m.Sprint | None:
        return await self.get_one_or_none(
            stream_id=stream_id,
            status="active",
            load=[_SPRINT_SCALARS],
        )

    async def next_planned_sprint(self, stream_id: UUID) -> m.Sprint | None:
        """The stream's earliest PLANNED sprint (the `/sprint carry`
        destination; None when nothing is planned)."""
        return (
            (
                await self.repository.session.execute(
                    select(m.Sprint)
                    .where(m.Sprint.stream_id == stream_id, m.Sprint.status == "planned")
                    .order_by(m.Sprint.starts_at)
                    .limit(1)
                )
            )
            .scalars()
            .first()
        )

    async def list_for_stream(self, stream_id: UUID) -> list[m.Sprint]:
        """All of a stream's sprints — active first, then planned, then closed."""
        # F7 v3 perf: sprints only need scalar columns here — the model-level
        # selectin on stream/doc_topic cascades into topics → messages → users.
        rows = await self.repository.session.execute(
            select(m.Sprint)
            .where(m.Sprint.stream_id == stream_id)
            .options(_noload_all)
            .order_by(m.Sprint.starts_at.desc())
        )
        sprints = list(rows.scalars().all())
        rank = {"active": 0, "planned": 1, "closed": 2}
        sprints.sort(key=lambda s: rank.get(s.status, 3))
        return sprints

    # ── Sprint planning (2026-10) ────────────────────────────────────────
    # Sprints are no longer only "started now": a stream can PLAN upcoming
    # sprints ahead of time, edit their window/goal, and activate one when
    # its turn comes. Several planned sprints may coexist; exactly one
    # sprint per stream may be active at a time (unchanged rule).

    async def plan_sprint(
        self,
        *,
        stream_id: UUID,
        name: str,
        starts_at: datetime,
        ends_at: datetime,
        creator_id: UUID,
        goal: str | None = None,
    ) -> m.Sprint:
        """Create a PLANNED (upcoming) sprint with its hub doc — not active,
        not pinned.

        The hub doc exists from day one so the scope can be written before
        the sprint starts. Nothing is EVER pinned automatically (2026-11-16
        removed the activation auto-pin) — the pin is a manual act.
        """
        if ends_at <= starts_at:
            msg = "ends_at must be after starts_at"
            raise SprintError(msg)
        # Stream-level kill switch (2026-11-16): a disabled stream plans
        # nothing — the auto-close rollover skips planning too.
        if await sprints_disabled_for_stream(self.repository.session, stream_id):
            msg = "Sprints are disabled for this stream"
            raise SprintError(msg)
        clean_name = self._defaulted_name(name, starts_at, ends_at)

        doc_service = await self._doc_service()
        doc = await doc_service.create_doc(
            stream_id=stream_id,
            subject=f"{clean_name} — Scope",
            content=(
                f"Auto-created hub doc for **{clean_name}** "
                f"({starts_at:%b %d} → {ends_at:%b %d}) — PLANNED, not started yet.\n\n"
                "## Scope\n\nTopics added via `/sprint` in their thread appear here automatically.\n"
            ),
            creator_id=creator_id,
        )

        sprint = await self.create(
            {
                "stream_id": str(stream_id),
                "name": clean_name[:80],
                "goal": (goal or "").strip()[:280] or None,
                "doc_topic_id": str(doc.id),
                "starts_at": starts_at,
                "ends_at": ends_at,
                "status": "planned",
            }
        )

        # Scope docs are NOT sprint members (2026-12-08 user mandate) —
        # same rule as the active-sprint path: the doc rides
        # ``sprint.doc_topic_id`` only, never ``topic.sprint_id``.

        return sprint

    async def update_details(
        self,
        sprint_id: UUID,
        *,
        name: str | None = None,
        goal: str | None = None,
        starts_at: datetime | None = None,
        ends_at: datetime | None = None,
    ) -> m.Sprint:
        """Edit a planned/active sprint's identity: name, goal, window.

        Closed sprints are frozen (the review already posted). Dates may
        move freely for planned sprints; an ACTIVE sprint's window is also
        editable any time — the "extend" use case widened. The hourly
        auto-close sweep reads ``ends_at`` live, so extending an active
        sprint defers its close, and moving the end beyond an
        already-sent closing announcement re-arms the announcement for
        the NEW date (see below).
        """
        sprint = await self.get(sprint_id)
        if sprint.status == "closed":
            msg = "A closed sprint can no longer be edited"
            raise SprintError(msg)
        if name is not None and name.strip():
            sprint.name = name.strip()[:80]
        if goal is not None:
            sprint.goal = goal.strip()[:280] or None
        if starts_at is not None:
            sprint.starts_at = starts_at
        if ends_at is not None:
            sprint.ends_at = ends_at
        if sprint.ends_at <= sprint.starts_at:
            msg = "ends_at must be after starts_at"
            raise SprintError(msg)
        # One-shot closing announce (2026-11): when an ACTIVE sprint's end
        # moves PAST a date that was already announced, re-arm the announce
        # so the sweep announces the NEW closing date — the stale
        # "closes Oct 30" bell must not be the last word after an
        # extension. (Auto-close defers by itself; only the announce is
        # one-shot and needs the reset.)
        if (
            sprint.status == "active"
            and sprint.closing_announced_at is not None
            and sprint.ends_at > datetime.now(UTC) + CLOSE_ANNOUNCE_LEAD
        ):
            sprint.closing_announced_at = None
        await self.repository.session.commit()
        return sprint

    async def activate_sprint(self, sprint_id: UUID, *, actor_id: UUID | None = None) -> m.Sprint:
        """Move a planned sprint to `active` (start it now).

        Refused while another sprint of the stream is still active — close
        (or carry over) that one first. The hub doc is NOT pinned
        automatically (2026-11-16 removed the auto-pin — the stream bar is
        the user's to curate); the scope still syncs.
        """
        sprint = await self.get(sprint_id)
        if sprint.status == "active":
            msg = "Sprint is already active"
            raise SprintError(msg)
        if sprint.status == "closed":
            msg = "A closed sprint cannot be reactivated"
            raise SprintError(msg)
        active = await self.get_one_or_none(stream_id=sprint.stream_id, status="active")
        if active is not None:
            msg = f"Stream already has an active sprint: {active.name}. Close it first."
            raise SprintError(msg)
        sprint.status = "active"
        await self.repository.session.commit()

        await self.sync_scope_doc(sprint.id)
        return sprint

    async def delete_sprint(self, sprint_id: UUID) -> dict[str, Any]:
        """Delete a planned/closed sprint: its topics fall back to the
        backlog and the auto-created hub doc is removed (best-effort).

        The ACTIVE sprint cannot be deleted — close it first (that runs the
        carryover + review flow). Returns the released topic ids so the
        controller can announce them.
        """
        sprint = await self.get(sprint_id)
        if sprint.status == "active":
            msg = "Close the active sprint before deleting it"
            raise SprintError(msg)

        rows = await self.repository.session.execute(
            select(m.Topic).where(_sprint_member_filter(sprint_id, sprint.doc_topic_id)).options(_noload_all)
        )
        topics = list(rows.scalars().all())
        for topic in topics:
            topic.sprint_id = None
        await self.repository.session.commit()

        doc_topic_id = sprint.doc_topic_id
        await self.repository.delete(sprint.id)

        with contextlib.suppress(Exception):  # doc cleanup must not break the delete
            from app.domain.topics.services import TopicService

            await TopicService(session=self.repository.session).delete(doc_topic_id)

        return {
            "sprint_id": str(sprint_id),
            "stream_id": str(sprint.stream_id),
            "name": sprint.name,
            "released_topic_ids": [str(t.id) for t in topics],
            "doc_topic_id": str(doc_topic_id),
        }

    async def dashboard_sprints(
        self,
        user: m.User,
        *,
        view: str = "all",
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Sprint previews for the dashboard widget.

        ``view="all"`` (meaningful for superusers only) returns EVERY
        sprint; everyone else gets the sprints that hold at least one
        task assigned to them ("their sprints"). Each row carries the
        scope rollup plus the viewer's own tasks inside the sprint so the
        widget renders with zero follow-up requests.

        Pure column selects — no ORM entity hydration, so the model-level
        selectin cascades (Sprint → stream/doc_topic → topics → messages)
        never fire (see the selectin-cascade ban in AGENTS.md).
        """
        session = self.repository.session
        is_super = bool(getattr(user, "is_superuser", False))
        see_all = is_super and view != "mine"

        status_rank = case(
            (m.Sprint.status == "active", 0),
            (m.Sprint.status == "planned", 1),
            else_=2,
        )

        stmt = (
            select(
                m.Sprint.id,
                m.Sprint.name,
                m.Sprint.status,
                m.Sprint.starts_at,
                m.Sprint.ends_at,
                m.Sprint.stream_id,
                m.Sprint.doc_topic_id,
                m.Stream.name.label("stream_name"),
            )
            .join(m.Stream, m.Stream.id == m.Sprint.stream_id)
            .order_by(status_rank, m.Sprint.starts_at.desc())
            .limit(limit)
        )
        if not see_all:
            # "Their sprints": the sprint holds ≥1 non-doc task assigned to me.
            stmt = stmt.where(
                select(m.Topic.sprint_id)
                .where(
                    m.Topic.sprint_id == m.Sprint.id,
                    m.Topic.assignee_id == user.id,
                    m.Topic.topic_type != "doc",
                )
                .exists()
            )

        rows = (await session.execute(stmt)).all()
        if not rows:
            return []

        sprint_ids = [str(r.id) for r in rows]

        # Scope rollup for every previewed sprint in ONE grouped query.
        stats_rows = (
            await session.execute(
                select(
                    m.Topic.sprint_id,
                    func.count().label("total"),
                    func.sum(case((m.Topic.status.in_(COMPLETED_STATUSES), 1), else_=0)).label("completed"),
                )
                .where(m.Topic.sprint_id.in_(sprint_ids))
                .group_by(m.Topic.sprint_id)
            )
        ).all()
        totals = {str(r.sprint_id): (int(r.total or 0), int(r.completed or 0)) for r in stats_rows}

        # The viewer's own tasks inside those sprints, in ONE query.
        task_rows = (
            await session.execute(
                select(
                    m.Topic.id,
                    m.Topic.sprint_id,
                    m.Topic.subject,
                    m.Topic.task_id,
                    m.Topic.status,
                    m.Topic.priority,
                    m.Topic.due_date,
                )
                .where(
                    m.Topic.sprint_id.in_(sprint_ids),
                    m.Topic.assignee_id == user.id,
                    m.Topic.topic_type != "doc",
                )
                .order_by(
                    m.Topic.due_date.asc().nulls_last(),
                    m.Topic.priority,
                    m.Topic.subject,
                )
            )
        ).all()

        # Check-in classification (2026-11): resolve each sprint's stream
        # vocabulary once — the panel's check-in buttons + counts read the
        # semantics, which raw status values cannot express.
        from app.lib.utils.stream_statuses import load_stream_statuses

        stream_of_sprint = {str(r.id): str(r.stream_id) for r in rows}
        statuses_by_stream: dict[str, list[dict] | None] = {}
        for sid in set(stream_of_sprint.values()):
            statuses_by_stream[sid] = await load_stream_statuses(session, sid)
        checked_values_by_sprint = {
            sprint_id: _checked_in_values(statuses_by_stream.get(stream_of_sprint[sprint_id]))
            for sprint_id in sprint_ids
        }
        done_values_by_sprint = {
            sprint_id: set(COMPLETED_STATUSES) | {_done_status_value(statuses_by_stream.get(stream_of_sprint[sprint_id]))}
            for sprint_id in sprint_ids
        }

        mine: dict[str, list[dict[str, Any]]] = {}
        my_unchecked: dict[str, int] = {}
        for r in task_rows:
            sid = str(r.sprint_id)
            checked = r.status in checked_values_by_sprint.get(sid, {"checked-in"})
            done = r.status in done_values_by_sprint.get(sid, set())
            mine.setdefault(sid, []).append(
                {
                    "topic_id": str(r.id),
                    "task_id": r.task_id,
                    "subject": r.subject,
                    "status": r.status,
                    "priority": r.priority,
                    "due_date": r.due_date.isoformat() if r.due_date else None,
                    "checked_in": checked,
                    "completed": done,
                }
            )
            if not checked and not done:
                my_unchecked[sid] = my_unchecked.get(sid, 0) + 1

        previews: list[dict[str, Any]] = []
        for r in rows:
            total, completed = totals.get(str(r.id), (0, 0))
            sid = str(r.id)
            health = compute_sprint_health(
                starts_at=r.starts_at,
                ends_at=r.ends_at,
                completed=completed,
                total=total,
                now=datetime.now(UTC),
            )
            previews.append(
                {
                    "sprint_id": sid,
                    "name": r.name,
                    "status": r.status,
                    "starts_at": r.starts_at.isoformat(),
                    "ends_at": r.ends_at.isoformat(),
                    "stream_id": str(r.stream_id),
                    "stream_name": r.stream_name,
                    "doc_topic_id": str(r.doc_topic_id),
                    "total": total,
                    "completed": completed,
                    "percent": round(completed * 100 / total) if total else 0,
                    "health": health,
                    "my_unchecked_count": my_unchecked.get(sid, 0),
                    "my_tasks": mine.get(sid, []),
                    "my_tasks_total": len(mine.get(sid, [])),
                }
            )
        return previews

    async def assign_topic(
        self,
        *,
        topic_id: UUID,
        sprint_id: UUID | None,
        actor_id: UUID,
        channels: Any | None = None,
    ) -> m.Topic:
        """Move a topic in/out of a sprint with a chat-visible trail."""
        from sqlalchemy.orm import noload as _noload

        # the AA repository attribute is untyped to mypy — pin the row type here
        topic: m.Topic | None = (
            await self.repository.session.execute(select(m.Topic).where(m.Topic.id == topic_id).options(_noload("*")))
        ).scalar_one_or_none()
        if topic is None:
            msg = "Topic not found"
            raise SprintError(msg)
        if topic.topic_type == "doc":
            msg = "Docs cannot join sprints"
            raise SprintError(msg)
        if topic.topic_type == "note":
            # Notes are drafts — becoming a task (any task command) is the
            # path to a sprint, never direct membership.
            msg = "Notes are drafts and cannot be added to a sprint. Convert the note to a task first."
            raise SprintError(msg)
        if topic.topic_type == "simple":
            # Simple topics are chat threads — sprints do not apply and
            # they never convert (unlike notes).
            msg = "Simple topics are chat threads — status, priority, progress, assignment, due dates and sprints do not apply."
            raise SprintError(msg)

        old_sprint_id = topic.sprint_id
        if sprint_id is not None:
            sprint = await self.get(sprint_id)
            if sprint.stream_id != topic.stream_id:
                msg = "Sprint belongs to a different stream"
                raise SprintError(msg)
            # Sprint planning (2026-10): pre-assigning to PLANNED sprints is
            # the planning workflow; closed sprints stay frozen.
            if sprint.status not in ("active", "planned"):
                msg = "Sprint is not active"
                raise SprintError(msg)
        topic.sprint_id = sprint_id
        await self.repository.session.commit()

        name = await self._sprint_name(sprint_id)
        content = f"🏃 added to **{name}**" if sprint_id else "🏃 removed from sprint"
        await self._post_system_line(str(topic_id), content, actor_id)

        # keep the hub doc's Scope section in sync (join → new sprint, leave → old)
        await self.sync_scope_doc(sprint_id or old_sprint_id, channels=channels)

        if channels is not None:
            with contextlib.suppress(Exception):  # events must never break requests
                event = {
                    "type": "topic.sprint_changed",
                    "topic_id": str(topic_id),
                    "stream_id": str(topic.stream_id),
                    "sprint_id": str(sprint_id) if sprint_id else None,
                    "updated_by": str(actor_id),
                }
                await channels.wait_published(event, f"topic:{topic_id}")
                await channels.wait_published(event, f"stream:{topic.stream_id}")
        return topic

    async def bulk_assign_topics(
        self,
        *,
        topic_ids: list[UUID],
        sprint_id: UUID | None,
        actor_id: UUID,
        channels: Any | None = None,
    ) -> list[m.Topic]:
        """Move many topics in/out of a sprint in one transaction.

        One pruned topic query, one sprint validation, one commit, per-topic
        trail lines, and a single scope-doc sync per affected sprint.
        """
        from sqlalchemy.orm import noload as _noload

        unique_ids = list(dict.fromkeys(str(t) for t in topic_ids))
        if not unique_ids:
            return []

        rows = await self.repository.session.execute(
            select(m.Topic).where(m.Topic.id.in_(unique_ids)).options(_noload("*"))
        )
        topics = list(rows.scalars().all())
        if len(topics) != len(unique_ids):
            msg = "One or more topics not found"
            raise SprintError(msg)

        sprint = None
        if sprint_id is not None:
            sprint = await self.get(sprint_id)
            # Sprint planning (2026-10): tasks may be pre-assigned to PLANNED
            # sprints — that is the whole point of planning the next sprint
            # before it starts. Closed sprints stay frozen.
            if sprint.status not in ("active", "planned"):
                msg = "Sprint is not active"
                raise SprintError(msg)
            for topic in topics:
                if topic.topic_type == "doc":
                    msg = "Docs cannot join sprints"
                    raise SprintError(msg)
                if topic.topic_type == "note":
                    msg = "Notes are drafts and cannot be added to a sprint. Convert the note to a task first."
                    raise SprintError(msg)
                if topic.topic_type == "simple":
                    # Simple topics are chat threads — sprints never apply.
                    msg = "Simple topics are chat threads — status, priority, progress, assignment, due dates and sprints do not apply."
                    raise SprintError(msg)
                if sprint.stream_id != topic.stream_id:
                    msg = "Sprint belongs to a different stream"
                    raise SprintError(msg)

        old_sprint_ids = {t.sprint_id for t in topics if t.sprint_id}
        for topic in topics:
            topic.sprint_id = sprint_id
        await self.repository.session.commit()

        name = await self._sprint_name(sprint_id)
        content = f"🏃 added to **{name}**" if sprint_id else "🏃 removed from sprint"
        for topic in topics:
            await self._post_system_line(str(topic.id), content, actor_id)

        # keep hub docs in sync — ONE sync per affected sprint, not per topic
        for sid in ({sprint_id} if sprint_id else set()) | old_sprint_ids:
            await self.sync_scope_doc(sid, channels=channels)

        if channels is not None:
            with contextlib.suppress(Exception):  # events must never break requests
                for topic in topics:
                    event = {
                        "type": "topic.sprint_changed",
                        "topic_id": str(topic.id),
                        "stream_id": str(topic.stream_id),
                        "sprint_id": str(sprint_id) if sprint_id else None,
                        "updated_by": str(actor_id),
                    }
                    await channels.wait_published(event, f"topic:{topic.id}")
                    await channels.wait_published(event, f"stream:{topic.stream_id}")
        return topics

    async def close_sprint(
        self,
        sprint_id: UUID,
        *,
        actor_id: UUID,
        next_sprint_id: UUID | None = None,
        channels: Any | None = None,
    ) -> dict[str, Any]:
        """Close a sprint: carry over incomplete topics, post review summary."""
        sprint = await self.get(sprint_id)
        if sprint.status == "closed":
            msg = "Sprint already closed"
            raise SprintError(msg)

        topics_in = (
            (
                await self.repository.session.execute(
                    select(m.Topic).where(_sprint_member_filter(sprint_id, sprint.doc_topic_id)).options(_noload_all)
                )
            )
            .scalars()
            .all()
        )

        # ── Auto-done (2026-11): checked-in topics marked done at close ──
        # When the stream enables ``sprint_auto_done_checked_in``, every
        # topic whose status semantic is ``checked-in`` is completed at
        # close — checking in is the assignee's acknowledgment of the work.
        # Everything NOT checked in carries over (the pre-automation
        # behavior, unchanged). Auto-done topics land in the ``completed``
        # bucket below, so they earn the completion points like manual
        # completions, and each gets an activity row + a Sprinty trail
        # line. NO intermediate commit here: the writes ride the carryover
        # commit below as one transaction (a mid-pass commit would expire
        # the hydrated topics under some session configs).
        auto_done_ids: set[str] = set()
        auto_done_assignees: dict[str, int] = {}
        if topics_in:
            auto_done_flag = (
                await self.repository.session.execute(
                    select(m.Stream.sprint_auto_done_checked_in).where(m.Stream.id == sprint.stream_id)
                )
            ).scalar_one_or_none()
            if auto_done_flag:
                from app.lib.utils.stream_statuses import load_stream_statuses

                statuses = await load_stream_statuses(self.repository.session, sprint.stream_id)
                checked_values = _checked_in_values(statuses)
                done_value = _done_status_value(statuses)
                for topic in topics_in:
                    if topic.status in checked_values and topic.status not in COMPLETED_STATUSES:
                        old_status = topic.status
                        topic.status = done_value
                        topic.progress = "complete"
                        auto_done_ids.add(str(topic.id))
                        if topic.assignee_id is not None:
                            key = str(topic.assignee_id)
                            auto_done_assignees[key] = auto_done_assignees.get(key, 0) + 1
                        self.repository.session.add(
                            m.TaskActivity(
                                topic_id=str(topic.id),
                                user_id=str(actor_id),
                                activity_type="status_change",
                                field_changed="status",
                                old_value=old_status,
                                new_value=done_value,
                            )
                        )

        completed = [t for t in topics_in if t.status in COMPLETED_STATUSES or str(t.id) in auto_done_ids]
        completed_ids = {str(t.id) for t in completed}
        incomplete = [t for t in topics_in if str(t.id) not in completed_ids]

        # resolve the destination sprint: explicit next, else the next planned one.
        # Sprints-DISABLED streams (2026-11-16) never get an implicit
        # destination: queued planned sprints stay frozen, unfinished tasks
        # carry to the BACKLOG — the switch means "no more sprints", not
        # "hoard everything into a sprint that will never start".
        target = None
        if next_sprint_id is not None:
            target = await self.get(next_sprint_id)
        elif not await sprints_disabled_for_stream(self.repository.session, sprint.stream_id):
            target = (
                (
                    await self.repository.session.execute(
                        select(m.Sprint)
                        .where(m.Sprint.stream_id == sprint.stream_id, m.Sprint.status == "planned")
                        .order_by(m.Sprint.starts_at)
                    )
                )
                .scalars()
                .first()
            )

        carried: list[str] = []
        for topic in incomplete:
            topic.sprint_id = target.id if target is not None else None
            carried.append(str(topic.id))
            await self._post_system_line(
                str(topic.id),
                f"→ carried to **{target.name}**" if target is not None else "→ carried to backlog",
                actor_id,
            )
        await self.repository.session.commit()

        # Auto-done trail lines (after the close commits): the thread shows
        # WHY the task flipped to done — the assignee had checked in.
        for done_topic_id in auto_done_ids:
            with contextlib.suppress(Exception):  # trail must never break the close
                await self._post_system_line(
                    done_topic_id, "✅ checked in — marked done at sprint close", actor_id
                )

        sprint.status = "closed"
        await self.repository.session.commit()

        # No automatic unpin (2026-11-16): pins are never added
        # automatically anymore, so the close must not silently undo a
        # MANUAL pin either — the user curates the stream bar.

        # Auto-done assignee bell (2026-11): people whose tasks were closed
        # for them learn it happened (and why) — one bell per assignee.
        if auto_done_assignees:
            with contextlib.suppress(Exception):  # never breaks the close
                from app.domain.notifications.services import NotificationService

                sprinty_actor = await _sprinty_user_id(self.repository.session)
                for assignee_id, count in auto_done_assignees.items():
                    word = "task was" if count == 1 else "tasks were"
                    await NotificationService(session=self.repository.session).notify(
                        channels,
                        recipient_ids=[assignee_id],
                        actor_id=sprinty_actor,
                        type="sprint_auto_done",
                        title=f"✅ {count} {word} marked done at sprint close",
                        body=(
                            f"“{sprint.name}” closed with your checked-in {word} marked done — "
                            "they earned their completion points."
                        ),
                        resource_type="sprint",
                        resource_id=sprint.id,
                        stream_id=sprint.stream_id,
                    )

        # freeze the closed sprint's scope; refresh the carryover target's too
        await self.sync_scope_doc(sprint.id, channels=channels)
        if target is not None:
            await self.sync_scope_doc(target.id, channels=channels)

        velocity = await self._velocity(sprint)
        summary = {
            "sprint_id": str(sprint.id),
            "name": sprint.name,
            "completed": len(completed),
            "carried": len(carried),
            "carried_topic_ids": carried,
            "next_sprint_id": str(target.id) if target is not None else None,
            "velocity": velocity,
        }

        # Persist the close result (2026-11): the sprint report lists what
        # carried even after those topics moved to the next sprint.
        with contextlib.suppress(Exception):  # bookkeeping must not break the close
            sprint.closed_summary = {
                "completed": len(completed),
                "carried": len(carried),
                "carried_topic_ids": carried,
                "next_sprint_id": str(target.id) if target is not None else None,
                "velocity": velocity,
                "closed_at": datetime.now(UTC).isoformat(),
            }
            await self.repository.session.commit()

        if channels is not None:
            with contextlib.suppress(Exception):
                await channels.wait_published(
                    {"type": "sprint.closed", "stream_id": str(sprint.stream_id), **summary},
                    f"stream:{sprint.stream_id}",
                )
        return summary

    async def close_all_sprints(self, *, actor_id: UUID, channels: Any | None = None) -> dict[str, Any]:
        """Close EVERY active sprint org-wide (superuser admin action).

        Each sprint closes with the normal per-sprint semantics
        (``next_sprint_id=None``): checked-in tasks auto-done, completion
        points paid, unfinished tasks carried to the stream's next PLANNED
        sprint — or to the BACKLOG when that stream has sprints disabled
        (the org sprints gate disables every stream, so with the gate ON a
        close-all parks everything in the backlog). Nothing is ever
        started or activated; planned sprints are left untouched and
        reported. One close per sprint = one commit per sprint (the close
        commits internally and expires instances, so the loop works on the
        id/name scalars captured up front).
        """
        session = self.repository.session
        rows = (
            await session.execute(
                select(m.Sprint.id, m.Sprint.name, m.Sprint.stream_id).where(m.Sprint.status == "active")
            )
        ).all()
        planned_remaining = (
            await session.execute(select(func.count(m.Sprint.id)).where(m.Sprint.status == "planned"))
        ).scalar_one()

        closed: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        carried_total = 0
        streams_touched: set[str] = set()
        for row in rows:
            try:
                summary = await self.close_sprint(row.id, actor_id=actor_id, next_sprint_id=None, channels=channels)
            except SprintError as exc:  # already closed by a race — skip, don't abort the sweep
                errors.append({"sprint_id": str(row.id), "name": row.name, "reason": str(exc)})
                continue
            carried_total += int(summary.get("carried") or 0)
            closed.append(
                {
                    "sprint_id": str(row.id),
                    "name": row.name,
                    "stream_id": str(row.stream_id),
                    "completed": summary.get("completed") or 0,
                    "carried": summary.get("carried") or 0,
                }
            )
            streams_touched.add(str(row.stream_id))

        return {
            "closed": len(closed),
            "skipped": len(errors),
            "carried": carried_total,
            "planned_remaining": int(planned_remaining),
            "streams": sorted(streams_touched),
            "sprints": closed,
            "errors": errors,
        }

    # ── End-of-sprint sweep (2026-11) ────────────────────────────────────
    # 1 day BEFORE the window ends the stream is announced and the owner is
    # prompted to close; 1 day PAST the end the sweep closes the sprint
    # automatically and starts the next one (same interval when nothing is
    # planned). Both steps run from the hourly SAQ cron (``jobs``).

    async def announce_closing(
        self,
        sprint: m.Sprint,
        *,
        now: datetime,
        channels: Any | None = None,
    ) -> bool:
        """Announce an active sprint's closing — one-shot per sprint.

        Participants learn the window is ending (bell ``sprint_closing``);
        the stream owner additionally gets the actionable prompt
        (``sprint_close_prompt``): closing pays the completion points and
        rolls unfinished tasks forward, so an admin closing at a good
        moment beats the automatic close.

        Sprint automation (2026-11): **Sprinty asks each assigned person**
        to check in on their not-yet-checked-in sprint tasks before the
        close (bell ``sprint_checkin_request`` + a Sprinty DM with the
        checklist), and the team lead (stream owner) + every superuser get
        the remaining-unchecked report (``sprint_closing_unchecked``) —
        those are the tasks that will carry over unless someone checks in.

        Stamps ``closing_announced_at`` so the sweep never re-announces.

        Returns:
            True when the announcement went out (first time), False when it
            was already announced or the sprint is not active.
        """
        if sprint.status != "active" or sprint.closing_announced_at is not None:
            return False
        if sprint.ends_at > now + CLOSE_ANNOUNCE_LEAD:
            return False  # not within the closing window yet — the job pre-filters, this guards
        session = self.repository.session
        # Build every string BEFORE any notifying commit — a commit expires
        # the instance and post-commit attribute access is sync IO.
        stream = sprint.stream
        stream_name = stream.name if stream is not None else "the stream"
        owner_id = stream.owner_id if stream is not None else None
        sprint_id = sprint.id
        stream_id = sprint.stream_id
        doc_topic_id = sprint.doc_topic_id
        sprint_name = sprint.name
        ended = sprint.ends_at <= now
        when = (
            f"closes {sprint.ends_at:%b %d}"
            if not ended
            else f"ended {sprint.ends_at:%b %d} — it closes automatically within a day"
        )
        window = f"{sprint.starts_at:%b %d} → {sprint.ends_at:%b %d}"

        # ── Check-in bookkeeping (2026-11) — queried + string-built up
        # front: every notify()/DM post below commits, and hydrated-row
        # attribute access after a commit is sync IO (MissingGreenlet).
        from app.lib.utils.stream_statuses import load_stream_statuses

        statuses = await load_stream_statuses(session, stream_id)
        checked_values = _checked_in_values(statuses)
        auto_done_on = bool(
            (
                await session.execute(
                    select(m.Stream.sprint_auto_done_checked_in).where(m.Stream.id == stream_id)
                )
            ).scalar_one_or_none()
        )
        unfinished = (
            (
                await session.execute(
                    select(m.Topic)
                    .where(
                        m.Topic.sprint_id == sprint_id,
                        m.Topic.topic_type != "doc",
                        m.Topic.status.notin_(COMPLETED_STATUSES),
                    )
                    .options(_noload_all)
                )
            )
            .scalars()
            .all()
        )
        remaining = [t for t in unfinished if t.status not in checked_values]
        # assignee names for the report lists — one query, before any commit
        assignee_ids = {t.assignee_id for t in remaining if t.assignee_id is not None}
        assignee_names: dict[str, str] = {}
        if assignee_ids:
            name_rows = await session.execute(
                select(m.User.id, m.User.name).where(m.User.id.in_(list(assignee_ids)))
            )
            assignee_names = {str(r.id): r.name for r in name_rows.all()}

        def _task_line(t: m.Topic) -> str:
            return f"- [{t.subject}](/streams/{stream_id}/topics/{t.id})"

        # Per-assignee groups: Sprinty asks each assigned person individually.
        by_assignee: dict[str, list[m.Topic]] = {}
        for t in remaining:
            if t.assignee_id is not None:
                by_assignee.setdefault(str(t.assignee_id), []).append(t)

        ask_bells: list[dict[str, Any]] = []
        ask_dms: list[tuple[str, str]] = []  # (assignee_id, dm content)
        for assignee_id, tasks in by_assignee.items():
            who = assignee_names.get(assignee_id, "there")
            count = len(tasks)
            word = "task" if count == 1 else "tasks"
            ask_bells.append(
                {
                    "recipient_id": assignee_id,
                    "title": f"🐾 Check in — {count} sprint {word} waiting",
                    "body": (
                        f"“{sprint_name}” {when}. {count} of your {word} not checked in — "
                        "check in (🔳) before close; the rest carry over."
                    ),
                    "topic_id": tasks[0].id,
                }
            )
            ask_dms.append(
                (
                    assignee_id,
                    (
                        f"🐾 Hi {who} — **{sprint_name}** {when}.\n\n"
                        f"You have **{count}** {word} in the sprint not checked in:\n\n"
                        f"{_cap_task_list([_task_line(t) for t in tasks])}\n\n"
                        "Please check in on them before the sprint closes — move each to "
                        "🔳 Checked In (`/checkin` works in the task thread). "
                        + (
                            "Checked-in tasks are marked done automatically at close; "
                            "anything not checked in carries over to the next sprint."
                            if auto_done_on
                            else "Anything not checked in carries over to the next sprint."
                        )
                    ),
                )
            )

        # Lead (stream owner) + superusers: the remaining-unchecked report.
        report_recipients: list[UUID | str | None] = []
        seen_recipients: set[str] = set()
        for rid in (owner_id, *(await _superuser_ids(session))):
            if rid is None:
                continue
            key = str(rid)
            if key not in seen_recipients:
                seen_recipients.add(key)
                report_recipients.append(rid)
        report_body = ""
        report_title = ""
        if remaining and report_recipients:
            disposition = (
                "Checked-in tasks are marked done at close; these will CARRY OVER."
                if auto_done_on
                else "These will carry over at close unless someone checks in."
            )
            report_title = f"📋 {len(remaining)} task{'' if len(remaining) == 1 else 's'} not checked in — “{sprint_name}”"
            report_body = (
                f"{stream_name}: {len(remaining)} sprint task{'' if len(remaining) == 1 else 's'} "
                f"still unchecked before close. {disposition}\n"
                + _cap_task_list(
                    f"- {t.subject} — {assignee_names.get(str(t.assignee_id), 'unassigned') if t.assignee_id else 'unassigned'}"
                    for t in remaining
                )
            )

        sprinty_id = await _sprinty_user_id(session)

        from app.domain.notifications.services import NotificationService
        from app.domain.streams.services.subscriptions import StreamSubscriptionService

        notification_service = NotificationService(session=session)
        with contextlib.suppress(Exception):  # the announce must never break the sweep
            participant_ids = await StreamSubscriptionService(session=session).participant_ids(stream_id)
            if participant_ids:
                # notify declares the wider union; a copy satisfies list invariance
                recipients: list[UUID | str | None] = list(participant_ids)
                await notification_service.notify(
                    channels,
                    recipient_ids=recipients,
                    actor_id=None,
                    type="sprint_closing",
                    title=f"⏳ Sprint “{sprint_name}” {when}",
                    body=(
                        f"{stream_name}: {window}. "
                        "Completion points pay when the sprint closes."
                    ),
                    resource_type="sprint",
                    resource_id=sprint_id,
                    # deep-link to the scope doc topic, not the board
                    topic_id=doc_topic_id,
                    stream_id=stream_id,
                )
        if owner_id is not None:
            with contextlib.suppress(Exception):
                await notification_service.notify(
                    channels,
                    recipient_ids=[owner_id],
                    actor_id=None,
                    type="sprint_close_prompt",
                    title=f"🏁 Close sprint “{sprint_name}”" if not ended else f"🏁 Sprint “{sprint_name}” needs closing",
                    body=(
                        f"It {when}. Close it now to pay completion points and roll unfinished "
                        f"tasks into the next sprint — otherwise it auto-closes "
                        f"{(sprint.ends_at + AUTO_CLOSE_GRACE):%b %d}."
                    ),
                    resource_type="sprint",
                    resource_id=sprint_id,
                    # deep-link to the scope doc topic, not the board
                    topic_id=doc_topic_id,
                    stream_id=stream_id,
                )

        # ── Sprinty asks each assigned person to check in (2026-11) ────
        # A bell authored by Sprinty (deep-links the person's first
        # unchecked task) plus a Sprinty DM carrying the full checklist.
        # Every step best-effort: a failed ask never breaks the sweep.
        for bell in ask_bells:
            with contextlib.suppress(Exception):
                await notification_service.notify(
                    channels,
                    recipient_ids=[bell["recipient_id"]],
                    actor_id=sprinty_id,
                    type="sprint_checkin_request",
                    title=bell["title"],
                    body=bell["body"],
                    resource_type="sprint",
                    resource_id=sprint_id,
                    topic_id=bell["topic_id"],
                    stream_id=stream_id,
                )
        for assignee_id, content in ask_dms:
            with contextlib.suppress(Exception):
                await self._send_sprinty_checkin_dm(session, assignee_id, content)

        # ── Lead + SUs: the remaining-unchecked report (before close) ──
        if remaining and report_recipients:
            with contextlib.suppress(Exception):
                await notification_service.notify(
                    channels,
                    recipient_ids=report_recipients,
                    actor_id=None,
                    type="sprint_closing_unchecked",
                    title=report_title,
                    body=report_body,
                    resource_type="sprint",
                    resource_id=sprint_id,
                    topic_id=doc_topic_id,
                    stream_id=stream_id,
                )

        sprint.closing_announced_at = now
        await session.commit()
        return True

    @staticmethod
    async def _send_sprinty_checkin_dm(session: Any, assignee_id: str, content: str) -> None:
        """Deliver one Sprinty check-in ask into the assignee's DM thread.

        Creates (or reuses) the Sprinty ↔ assignee DM and posts the
        checklist as Sprinty. Honors the DM policy (a bot sender is exempt
        from the org switch, but a peer whose teams disabled DMs is never
        pinged) — the bell still went out either way. Raises on failure;
        the caller suppresses.
        """
        from app.domain.bots.services import BotService
        from app.domain.dms.policy import decide_dm
        from app.domain.dms.services import DirectMessageService
        from app.lib.utils.pk import coerce_pk

        bot = await BotService(session).sprinty()
        assignee = await session.get(m.User, coerce_pk(assignee_id))
        if assignee is None or not assignee.is_active:
            return
        if not (await decide_dm(session, bot, assignee)).allowed:
            return
        dm_topic, _created = await DirectMessageService(session).find_or_create(bot.id, assignee.id)
        await BotService(session).post_message(dm_topic.id, content, commit=True)

    async def auto_close(
        self,
        sprint: m.Sprint,
        *,
        actor_id: UUID,
        channels: Any | None = None,
    ) -> dict[str, Any]:
        """Auto-close a sprint past its grace window and start the next one.

        The next sprint is the stream's earliest PLANNED sprint; when none
        is planned, one is created with the SAME interval starting where
        the closed one ended (the cadence continues, named for its window).
        The normal close runs first (points pay, unfinished tasks carry
        over into the next sprint), then the next sprint is activated, and
        the stream is notified of the rollover (``sprint_auto_closed``).
        """
        session = self.repository.session
        # Capture scalars up front — the close's commits expire instances.
        prev_name = sprint.name
        prev_starts = sprint.starts_at
        prev_ends = sprint.ends_at
        sprint_id = sprint.id
        stream_id = sprint.stream_id
        interval = prev_ends - prev_starts

        # Stream-level kill switch (2026-11-16): a disabled stream still
        # gets its running sprint CLOSED (points pay, unfinished carry) —
        # but nothing is planned or activated afterwards; the unfinished
        # tasks ride to the backlog via close_sprint(next_sprint_id=None).
        disabled = await sprints_disabled_for_stream(session, stream_id)

        nxt = None
        planned_next = False
        if not disabled:
            nxt = (
                (
                    await session.execute(
                        select(m.Sprint)
                        .where(m.Sprint.stream_id == stream_id, m.Sprint.status == "planned")
                        .order_by(m.Sprint.starts_at)
                        .limit(1)
                    )
                )
                .scalars()
                .first()
            )
            planned_next = nxt is not None
            if nxt is None:
                nxt = await self.plan_sprint(
                    stream_id=stream_id,
                    name="",
                    starts_at=prev_ends,
                    ends_at=prev_ends + interval,
                    creator_id=actor_id,
                )
        nxt_name = nxt.name if nxt is not None else prev_name
        nxt_starts = nxt.starts_at if nxt is not None else prev_ends
        nxt_ends = nxt.ends_at if nxt is not None else (prev_ends + interval)
        nxt_id = nxt.id if nxt is not None else None
        # captured BEFORE the close's commits (instances expire — MissingGreenlet)
        nxt_doc_topic_id = nxt.doc_topic_id if nxt is not None else None

        summary = await self.close_sprint(sprint_id, actor_id=actor_id, next_sprint_id=nxt_id, channels=channels)
        if nxt_id is not None:
            await self.activate_sprint(nxt_id, actor_id=actor_id)

        # Announce the rollover (bell) — best-effort, never breaks the sweep.
        with contextlib.suppress(Exception):
            from app.domain.notifications.services import NotificationService
            from app.domain.streams.services.subscriptions import StreamSubscriptionService

            participant_ids = await StreamSubscriptionService(session=session).participant_ids(stream_id)
            points = summary.get("points") or []
            total_pts = sum(int(p.get("points", 0)) for p in points)
            pts_word = f"{total_pts} completion points paid" if total_pts else "no completion points (nothing completed)"
            if disabled:
                rollover = (
                    f"Past its window by more than a day — {pts_word}. "
                    "Sprints are disabled for this stream, so nothing was planned after it — "
                    "unfinished tasks carried to the backlog."
                )
            else:
                rollover = (
                    f"Past its window by more than a day — {pts_word}. "
                    f"Sprint “{nxt_name}” is now active ({nxt_starts:%b %d} → {nxt_ends:%b %d})"
                    + ("" if planned_next else ", auto-planned with the same interval") + "."
                )
            await NotificationService(session=session).notify(
                channels,
                recipient_ids=list(participant_ids),
                actor_id=None,
                type="sprint_auto_closed",
                title=f"⚙️ Sprint “{prev_name}” auto-closed",
                body=rollover,
                resource_type="sprint",
                resource_id=nxt_id,
                # deep-link to the next sprint's scope doc topic, not the board
                topic_id=nxt_doc_topic_id,
                stream_id=stream_id,
            )
        return summary

    async def sprint_stats(self, sprint_id: UUID) -> dict[str, Any]:
        """Scope rollup for the hub doc / digests."""
        sprint = await self.get(sprint_id, load=[_SPRINT_SCALARS])
        topics_in = (
            (
                await self.repository.session.execute(
                    select(m.Topic).where(_sprint_member_filter(sprint_id, sprint.doc_topic_id)).options(_noload_all)
                )
            )
            .scalars()
            .all()
        )

        by_status: dict[str, int] = {}
        unassigned = 0
        for t in topics_in:
            by_status[t.status] = by_status.get(t.status, 0) + 1
            if t.assignee_id is None:
                unassigned += 1

        completed = sum(count for status, count in by_status.items() if status in COMPLETED_STATUSES)
        total = len(topics_in)
        # Sprint automation switches (2026-11) ride every stats payload —
        # the sprint bar's toggles read them from the same currentSprint
        # call it already makes (no extra request).
        auto_row = (
            await self.repository.session.execute(
                select(
                    m.Stream.sprint_auto_add_tasks,
                    m.Stream.sprint_auto_done_checked_in,
                    m.Stream.sprint_wip_limit,
                    m.Stream.sprints_disabled,
                ).where(m.Stream.id == sprint.stream_id)
            )
        ).first()
        # Per-assignee WIP counts (2026-11): one grouped query over the
        # sprint's working-semantic topics — the board's warning chips read
        # this against the stream's WIP limit.
        statuses = None
        wip_by_assignee: dict[str, int] = {}
        if topics_in:
            from app.lib.utils.stream_statuses import load_stream_statuses

            statuses = await load_stream_statuses(self.repository.session, sprint.stream_id)
            working = _working_values(statuses)
            wip_rows = (
                await self.repository.session.execute(
                    select(m.Topic.assignee_id, func.count())
                    .where(
                        m.Topic.sprint_id == sprint_id,
                        m.Topic.status.in_(working),
                        m.Topic.assignee_id.is_not(None),
                    )
                    .group_by(m.Topic.assignee_id)
                )
            ).all()
            wip_by_assignee = {str(r.assignee_id): int(r[1]) for r in wip_rows}
        health = compute_sprint_health(
            starts_at=sprint.starts_at,
            ends_at=sprint.ends_at,
            completed=completed,
            total=total,
            now=datetime.now(UTC),
        )
        return {
            "sprint_id": str(sprint.id),
            "name": sprint.name,
            "goal": sprint.goal,
            "status": sprint.status,
            "starts_at": sprint.starts_at.isoformat(),
            "ends_at": sprint.ends_at.isoformat(),
            "total": total,
            "by_status": by_status,
            "completed": completed,
            "percent": round(completed * 100 / total) if total else 0,
            "unassigned": unassigned,
            "velocity": await self._velocity(sprint),
            "auto_add_tasks": bool(auto_row[0]) if auto_row is not None else False,
            "auto_done_checked_in": bool(auto_row[1]) if auto_row is not None else False,
            "wip_limit": int(auto_row[2]) if auto_row is not None and auto_row[2] else None,
            "sprints_disabled": bool(auto_row[3]) if auto_row is not None else False,
            "assignee_wip": wip_by_assignee,
            "health": health,
        }

    async def set_automation(
        self,
        stream_id: UUID,
        *,
        auto_add_tasks: bool | None = None,
        auto_done_checked_in: bool | None = None,
        wip_limit: int | None = None,
        sprints_disabled: bool | None = None,
    ) -> dict[str, Any]:
        """Flip the stream's sprint-automation switches (sprint bar toggles).

        Stream-level on purpose: the settings SURVIVE sprint rollovers —
        automatic planning and its CONTINUATION are one switch each. Only
        the provided flags change; the response returns all current
        values. ``wip_limit`` accepts a positive int (0/None clears it).
        Raises ``SprintError`` when the stream does not exist.
        """
        stream = await self.repository.session.get(m.Stream, stream_id)
        if stream is None:
            msg = "Stream not found"
            raise SprintError(msg)
        if auto_add_tasks is not None:
            stream.sprint_auto_add_tasks = bool(auto_add_tasks)
        if auto_done_checked_in is not None:
            stream.sprint_auto_done_checked_in = bool(auto_done_checked_in)
        if wip_limit is not None:
            stream.sprint_wip_limit = max(0, int(wip_limit)) or None
        if sprints_disabled is not None:
            stream.sprints_disabled = bool(sprints_disabled)
        await self.repository.session.commit()
        return {
            "auto_add_tasks": bool(stream.sprint_auto_add_tasks),
            "auto_done_checked_in": bool(stream.sprint_auto_done_checked_in),
            "wip_limit": stream.sprint_wip_limit,
            "sprints_disabled": bool(stream.sprints_disabled),
        }

    async def sprint_my_status(self, sprint_id: UUID, user_id: UUID) -> dict[str, Any]:
        """The caller's stake in a sprint (the check-in-all affordance).

        ``unchecked`` lists the caller's topics that are neither completed
        nor checked-in — exactly the set ``check_in_all`` flips.
        """
        from app.lib.utils.stream_statuses import load_stream_statuses

        session = self.repository.session
        sprint = await self.get(sprint_id, load=[_SPRINT_SCALARS])
        topics_in = (
            (
                await session.execute(
                    select(m.Topic)
                    .where(
                        m.Topic.sprint_id == sprint_id,
                        m.Topic.assignee_id == user_id,
                        m.Topic.topic_type != "doc",
                    )
                    .options(_noload_all)
                )
            )
            .scalars()
            .all()
        )
        statuses = await load_stream_statuses(session, sprint.stream_id)
        checked_values = _checked_in_values(statuses)
        done_values = set(COMPLETED_STATUSES) | {_done_status_value(statuses)}
        unchecked: list[dict[str, str]] = []
        checked_in = 0
        for t in topics_in:
            if t.status in checked_values:
                checked_in += 1
            elif t.status not in done_values:
                unchecked.append({"topic_id": str(t.id), "subject": t.subject})
        return {"total": len(topics_in), "unchecked": unchecked, "checked_in": checked_in}

    async def check_in_all(
        self,
        sprint_id: UUID,
        *,
        user_id: UUID,
        channels: Any | None = None,
    ) -> dict[str, Any]:
        """Check the caller in on EVERY unchecked task they hold in the
        sprint — the self-serve counterpart to Sprinty's closing ask.

        Each topic moves to the stream's own checked-in status value via
        the canonical ``TopicService.update_status`` path (activity log +
        progress link + the automatic work signal ride along). Completed
        topics are untouched; already-checked-in ones count as ``already``.
        """
        from app.lib.utils.stream_statuses import load_stream_statuses
        from app.domain.topics.services import TopicService

        session = self.repository.session
        sprint = await self.get(sprint_id, load=[_SPRINT_SCALARS])
        topics_in = (
            (
                await session.execute(
                    select(m.Topic)
                    .where(
                        m.Topic.sprint_id == sprint_id,
                        m.Topic.assignee_id == user_id,
                        m.Topic.topic_type != "doc",
                    )
                    .options(_noload_all)
                )
            )
            .scalars()
            .all()
        )
        statuses = await load_stream_statuses(session, sprint.stream_id)
        checked_values = _checked_in_values(statuses)
        checked_value = _checked_in_value(statuses)
        done_values = set(COMPLETED_STATUSES) | {_done_status_value(statuses)}

        topic_service = TopicService(session=session)
        updated: list[str] = []
        already = 0
        for t in topics_in:
            if t.status in checked_values:
                already += 1
            elif t.status not in done_values:
                await topic_service.update_status(t.id, checked_value, user_id, channels=channels)
                updated.append(str(t.id))
        return {"updated": updated, "already": already}

    # ── Sprint report + calendar export (2026-11) ────────────────────────

    async def sprint_report(self, sprint_id: UUID) -> dict[str, Any]:
        """Full sprint report (2026-11): every topic row + per-assignee
        rollup + logged hours (time entries attributed to the sprint's
        topics) +, for CLOSED sprints, what carried (from the persisted
        close summary). Powers the report endpoint's JSON and CSV views.
        """
        session = self.repository.session
        sprint = await self.get(sprint_id, load=[_SPRINT_SCALARS])
        stats = await self.sprint_stats(sprint_id)

        topics_in = (
            (
                await session.execute(
                    select(m.Topic).where(_sprint_member_filter(sprint_id, sprint.doc_topic_id)).options(_noload_all)
                )
            )
            .scalars()
            .all()
        )
        topic_ids = [str(t.id) for t in topics_in]

        # names for every assignee in scope (sprint + carried) — one query
        assignee_ids = {t.assignee_id for t in topics_in if t.assignee_id is not None}
        carried: list[dict[str, Any]] = []
        summary = sprint.closed_summary or {}
        carried_ids = [str(cid) for cid in (summary.get("carried_topic_ids") or [])]
        carried_rows: list[m.Topic] = []
        if carried_ids:
            carried_rows = (
                (
                    await session.execute(
                        select(m.Topic).where(m.Topic.id.in_(carried_ids)).options(_noload_all)
                    )
                )
                .scalars()
                .all()
            )
            assignee_ids.update(t.assignee_id for t in carried_rows if t.assignee_id is not None)
        names: dict[str, str] = {}
        if assignee_ids:
            name_rows = await session.execute(
                select(m.User.id, m.User.name).where(m.User.id.in_(list(assignee_ids)))
            )
            names = {str(r.id): r.name for r in name_rows.all()}

        stream_name = (
            await session.execute(select(m.Stream.name).where(m.Stream.id == sprint.stream_id))
        ).scalar_one_or_none()

        def _row(t: m.Topic) -> dict[str, Any]:
            return {
                "topic_id": str(t.id),
                "subject": t.subject,
                "task_id": t.task_id,
                "status": t.status,
                "priority": t.priority,
                "progress": t.progress,
                "due_date": t.due_date.isoformat() if t.due_date else None,
                "assignee_id": str(t.assignee_id) if t.assignee_id else None,
                "assignee_name": names.get(str(t.assignee_id)) if t.assignee_id else None,
            }

        # per-assignee rollup over the topics STILL in the sprint + carried
        rollup: dict[str, dict[str, Any]] = {}

        def _bump(user_key: str | None, *, completed: int = 0, carried: int = 0, total: int = 0) -> None:
            if not user_key:
                return
            entry = rollup.setdefault(
                user_key,
                {"user_id": user_key, "name": names.get(user_key, "User"), "total": 0, "completed": 0, "carried": 0},
            )
            entry["total"] += total
            entry["completed"] += completed
            entry["carried"] += carried

        for t in topics_in:
            key = str(t.assignee_id) if t.assignee_id else None
            _bump(key, total=1, completed=1 if t.status in COMPLETED_STATUSES else 0)
        for t in carried_rows:
            _bump(str(t.assignee_id) if t.assignee_id else None, carried=1)

        by_assignee = list(rollup.values())
        by_assignee.sort(key=lambda e: (-e["completed"], e["name"]))

        return {
            "sprint_id": str(sprint.id),
            "name": sprint.name,
            "goal": sprint.goal,
            "status": sprint.status,
            "stream_id": str(sprint.stream_id),
            "stream_name": stream_name,
            "starts_at": sprint.starts_at.isoformat(),
            "ends_at": sprint.ends_at.isoformat(),
            "stats": stats,
            "topics": [_row(t) for t in topics_in],
            "carried": [_row(t) for t in carried_rows],
            "by_assignee": by_assignee,
            "generated_at": datetime.now(UTC).isoformat(),
        }

    async def sprint_ics(self, sprint_id: UUID) -> str:
        """RFC 5545 calendar for a sprint: the window itself + one all-day
        event per task due date. Calendar clients fetch it with ``?token=``.
        """
        session = self.repository.session
        sprint = await self.get(sprint_id, load=[_SPRINT_SCALARS])
        stream_name = (
            await session.execute(select(m.Stream.name).where(m.Stream.id == sprint.stream_id))
        ).scalar_one_or_none()
        topics_in = (
            (
                await session.execute(
                    select(m.Topic)
                    .where(m.Topic.sprint_id == sprint_id, m.Topic.due_date.is_not(None))
                    .options(_noload_all)
                    .order_by(m.Topic.due_date)
                )
            )
            .scalars()
            .all()
        )

        def _dt(dt: datetime) -> str:
            return dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")

        def _esc(text: str) -> str:
            return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")

        stamp = _dt(datetime.now(UTC))
        lines = [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//SprintFlow//Sprint//EN",
            "CALSCALE:GREGORIAN",
            "BEGIN:VEVENT",
            f"UID:sprint-{sprint.id}@sprintflow",
            f"DTSTAMP:{stamp}",
            f"DTSTART:{_dt(sprint.starts_at)}",
            f"DTEND:{_dt(sprint.ends_at)}",
            f"SUMMARY:{_esc(f'Sprint {sprint.name}' + (f' — {stream_name}' if stream_name else ''))}",
            "END:VEVENT",
        ]
        for t in topics_in:
            if not t.due_date:
                continue
            desc = _esc(f"Sprint {sprint.name} — {stream_name or ''} · /streams/{sprint.stream_id}/topics/{t.id}")
            lines += [
                "BEGIN:VEVENT",
                f"UID:due-{t.id}@sprintflow",
                f"DTSTAMP:{stamp}",
                f"DTSTART;VALUE=DATE:{t.due_date.strftime('%Y%m%d')}",
                f"SUMMARY:{_esc('Due: ' + t.subject)}",
                f"DESCRIPTION:{desc}",
                "END:VEVENT",
            ]
        lines.append("END:VCALENDAR")
        return "\r\n".join(lines) + "\r\n"

    async def sync_scope_doc(self, sprint_id: UUID | None, channels: Any | None = None) -> None:
        """Rewrite the hub doc's Scope section from ``topics.sprint_id``.

        Each member renders as a markdown link to its topic thread, grouped
        by status. Membership changes re-sync automatically so the doc can
        never drift from the sprint.
        """
        if sprint_id is None:
            return
        sprint = await self.get(sprint_id, load=[_SPRINT_SCALARS])
        topics_in = (
            (
                await self.repository.session.execute(
                    select(m.Topic).where(_sprint_member_filter(sprint_id, sprint.doc_topic_id)).options(_noload_all)
                )
            )
            .scalars()
            .all()
        )

        completed = sum(1 for t in topics_in if t.status in COMPLETED_STATUSES)
        total = len(topics_in)
        percent = round(completed * 100 / total) if total else 0

        # completion dates (end) from the status-change activity log
        done_ids = [str(t.id) for t in topics_in if t.status in COMPLETED_STATUSES]
        end_dates: dict[str, object] = {}
        if done_ids:
            rows = await self.repository.session.execute(
                select(
                    m.TaskActivity.topic_id,
                    func.max(m.TaskActivity.created_at),
                )
                .where(
                    m.TaskActivity.activity_type == "status_change",
                    m.TaskActivity.field_changed == "status",
                    m.TaskActivity.new_value.in_(COMPLETED_STATUSES),
                    m.TaskActivity.topic_id.in_(done_ids),
                )
                .group_by(m.TaskActivity.topic_id)
            )
            end_dates = {str(tid): ts for tid, ts in rows.all()}

        scope_lines: list[str] = [
            f"**{total}** topics · **{completed}** done · **{percent}%**",
            "",
            "## Scope",
            "",
        ]
        if not topics_in:
            scope_lines.append("_No topics yet — add them with_ `/sprint` _in a task thread._")
        else:
            remaining = list(topics_in)
            for status, label in SCOPE_STATUS_ORDER:
                group = [t for t in remaining if t.status == status]
                if not group:
                    continue
                scope_lines.append(f"**{label} ({len(group)})**")
                scope_lines.append("")
                scope_lines.extend(self._scope_line(t, sprint.stream_id, end_dates) for t in group)
                scope_lines.append("")
                remaining = [t for t in remaining if t.status != status]
            scope_lines.extend(
                self._scope_line(t, sprint.stream_id, end_dates) for t in remaining
            )  # statuses outside the known set

        doc = await self.repository.session.get(m.Topic, sprint.doc_topic_id)
        if doc is None or doc.first_message_id is None:
            return
        body = await self.repository.session.get(m.Message, doc.first_message_id)
        if body is None:
            return
        # The preamble is user-editable and preserved; only the section after
        # the marker is system-owned and regenerated here.
        marker = "<!-- sprint:scope -->"
        old = body.content or ""
        if marker in old:
            preamble = old.split(marker, 1)[0].rstrip()
        else:
            preamble = (
                f"Auto-created hub doc for **{sprint.name}** ({sprint.starts_at:%b %d} → {sprint.ends_at:%b %d})."
            )
        body.content = f"{preamble}\n\n{marker}\n\n" + "\n".join(scope_lines).rstrip() + "\n"
        await self.repository.session.commit()

        if channels is not None:
            with contextlib.suppress(Exception):  # events must never break ops
                event = {
                    "type": "message.edited",
                    "message_id": str(body.id),
                    "topic_id": str(sprint.doc_topic_id),
                    "stream_id": str(sprint.stream_id),
                    "content": body.content,
                    "is_first_message": True,
                }
                await channels.wait_published(event, f"topic:{sprint.doc_topic_id}")
                await channels.wait_published(event, f"stream:{sprint.stream_id}")

    @staticmethod
    def _scope_line(t: m.Topic, stream_id: UUID, end_dates: dict) -> str:
        """One Scope row: emoji triple + linked subject + dates.

        🗓 start (created) · 📅 due · 🏁 completed-on (from activity log).
        """
        priority = PRIORITY_EMOJIS.get((t.priority or "").lower(), "🟡")
        progress = PROGRESS_EMOJIS.get((t.progress or "").lower(), "⬜️")
        status = STATUS_EMOJIS.get((t.status or "").lower(), "☀️")
        link = f"/streams/{stream_id}/topics/{t.id}"
        line = f"- {priority}{progress}{status} [{t.subject}]({link})"
        if t.created_at:
            line += f" · 🗓 {t.created_at:%b %d}"
        if t.due_date:
            line += f" · ⏰ {t.due_date:%b %d}"
        end = end_dates.get(str(t.id))
        if end is not None:
            line += f" · 🏁 {end:%b %d}"
        return line

    async def _velocity(self, sprint: m.Sprint) -> int:
        """Completed topics attributed via TaskActivity inside the window."""
        rows = await self.repository.session.execute(
            select(m.TaskActivity.topic_id)
            .where(
                m.TaskActivity.activity_type == "status_change",
                m.TaskActivity.field_changed == "status",
                m.TaskActivity.new_value.in_(COMPLETED_STATUSES),
                m.TaskActivity.created_at >= sprint.starts_at,
                m.TaskActivity.created_at <= sprint.ends_at,
            )
            .distinct()
        )
        return len(set(rows.scalars().all()))

    async def _sprint_name(self, sprint_id: UUID | None) -> str | None:
        if sprint_id is None:
            return None
        sprint = await self.get(sprint_id, load=[_SPRINT_SCALARS])
        return sprint.name

    async def _post_system_line(self, topic_id: str, content: str, actor_id: UUID) -> None:
        """Post a short chat line so the sprint trail lives in the thread.

        Trail lines are bot-authored (Sprinty) — they are system output, not
        something the acting user "said".
        """
        from app.domain.bots.services import BotService

        with contextlib.suppress(Exception):  # trail lines must never break ops
            bot_service = BotService(session=self.repository.session)
            await bot_service.post_message(topic_id, content, commit=True)

    async def _doc_service(self) -> DocService:
        from app.domain.docs.services import DocService

        return DocService(session=self.repository.session)
