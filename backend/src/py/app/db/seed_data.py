"""Seed data for SprintFlow — the default workspace streams.

Two idempotent seeds run from the startup lifespan (``app/server/core.py``)
and can also be invoked standalone via :func:`initialize_default_data`:

1. **Welcome** — a MIXED stream: a project stream with *Allow simple
   topics* ON, so it carries both 💬 Simple (chat) topics and ✅ Task
   topics. The welcome announcement is a SIMPLE topic and a small example
   task demonstrates the task side of the house.

2. **Tasks & Sprints Examples** — a Task-Topic-ONLY stream (simple topics
   disabled): a pinned "How to use Sprints" guide task, a live ACTIVE
   example sprint with sample tasks in several states, a PLANNED example
   sprint with pre-assigned tasks, and a couple of backlog examples.

Both seeds are per-artifact idempotent (checked by stream name) and safe
to run on every boot. The Welcome stream's mixed settings are applied at
most ONCE per database — a ``system_setting`` marker records the v2 seed —
so an admin who later re-configures the stream is never fought by the
seed on the next restart. Streams are created through the services (not
raw inserts) so slugs, the auto ``(lobby)`` topic and the creator
subscription all behave exactly like a UI-created stream.
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select

from app.db.models import Stream, User

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db.models import Topic

logger = logging.getLogger(__name__)

WELCOME_STREAM_NAME = "Welcome"
EXAMPLES_STREAM_NAME = "Tasks & Sprints Examples"
EXAMPLES_STREAM_ICON = "🎯"

#: Each example sprint window (days).
SPRINT_EXAMPLE_DAYS = 14

#: One-shot marker: the mixed-Welcome seed has been applied to this
#: database. Present ⇒ the seed NEVER mutates an existing Welcome stream
#: again — an admin's later changes win over the seed.
SEED_MARKER_KEY = "seed.default_workspace_v2"

WELCOME_MARKDOWN = """## Welcome to SprintFlow! 🎉

SprintFlow combines Linear's design precision with Zulip's topic-based chat architecture — every conversation lives in a topic, and every topic can be a task.

### This stream is mixed 💬✅
**Welcome** carries BOTH topic kinds — pick one each time you create a topic:
- 💬 **Simple topics** — plain conversations. This announcement is one: no status, no priority, just chat.
- ✅ **Task topics** — the topic IS the task: the first message is the description, the thread is its history, and status / priority / progress / assignee / sprints all apply.

### Quick start
1. Open **🎯 Tasks & Sprints Examples** — a task-topics-only stream with a guided sprint example (an active sprint + a planned one) and sample tasks in every state.
2. Create your own topic here: 💬 chat or ✅ task, your choice.
3. Drive tasks from chat: `/status`, `/priority`, `/progress`, `/due`, `/sprint` work right inside a task thread.
4. Press **Cmd/Ctrl+K** for the OmniCommand palette, and @mention **Sprinty** (the system pup) anywhere — or DM `/ask <question>` for a private answer.

### Getting help
- The 🎯 **Tasks & Sprints Examples** stream demonstrates the whole workflow first.
- @mention **Sprinty** in any thread, or reach out to your team admin.

Happy managing! 🎊"""

WELCOME_EXAMPLE_TASK_MARKDOWN = """This topic looks like a chat thread, but it **is** a task — the first message is the task description and the replies are its history. Try it right here:

- `/status in_progress` — flip the task to 🛠️ (and `/status completed` fills its progress too)
- `/priority high` — retint the priority glyph
- `/progress mostly_done` — fill the progress bar
- `/reopen` — when you're done playing, back to ☀️ New

Task rows render a fixed emoji triple — **progress → status → priority** — on the board, in sprint scope docs and on every task card: 🟨 🛠️ 🟠 reads as *progressing · in progress · high*.

The stream's **Tasks** view is the board where these rows live. This Welcome stream's board is your sandbox — the 🎯 **Tasks & Sprints Examples** stream has a fuller guided example with sprints."""

SPRINT_HOWTO_MARKDOWN = """A **sprint** is a time-boxed cycle of topics in THIS stream. Every project stream runs its own sprints, and each sprint gets an auto-created **Scope** doc that stays in sync with its topics.

### Start or plan one
- **Start now** — `/sprint start <name>` in any task thread of this stream creates a 2-week sprint and pins its Scope doc to the stream bar.
- **Plan ahead** — on the Tasks board, the sprint strip's **＋ Plan sprint** sets a name, goal and window WITHOUT starting it. Planned sprints queue in the strip; **▶ Start** activates one when its turn comes.

### Add tasks
- `/sprint` in a task thread → the task joins the **active** sprint.
- `/sprint remove` → back to the backlog.
- **Planning** — tasks can be pre-assigned to a PLANNED sprint, so its scope is already filled the moment you activate it.

### The Scope doc
Each sprint's hub doc (e.g. "Example Sprint 1 — Scope") lives in this stream and rewrites itself: the **Scope** section lists the sprint's topics grouped by status with the emoji triple. Notes go ABOVE the `<!-- sprint:scope -->` marker — the section below it is system-owned. Sprints no longer auto-pin the doc (2026-11-16) — pin it manually when wanted; closed sprints freeze their doc as the record.

### Closing
Closing pays **completion points** and rolls unfinished tasks forward — into the next planned sprint, or the backlog when none is planned. Close from the sprint ⋯ menu, or let the hourly sweep do it: **1 day before** the window ends everyone gets a closing announcement, and **1 day past** the end the sprint auto-closes and starts the next planned sprint (auto-planned with the same interval when nothing is queued).

### The shipped examples
**Example Sprint 1** is ACTIVE with sample tasks in every state; **Example Sprint 2** is PLANNED with two tasks pre-assigned. Complete things on the board and watch the strip, the group headers and the Scope doc react. The examples are yours to rename, complete or cancel."""


def _as_uuid(value: str | UUID) -> UUID:
    """Normalize the seed owner id (the legacy seed API accepted str ids)."""
    return value if isinstance(value, UUID) else UUID(str(value))


async def _welcome_seed_applied(db_session: AsyncSession) -> bool:
    """Has the v2 (mixed Welcome) seed already run on this database?"""
    from app.db import models as m

    row = await db_session.scalar(select(m.SystemSetting).where(m.SystemSetting.key == SEED_MARKER_KEY))
    return row is not None


async def _mark_welcome_seed_applied(db_session: AsyncSession, user_id: str | UUID) -> None:
    """Record the one-shot v2 seed marker (best-effort — never breaks seeding)."""
    from app.db import models as m

    try:
        db_session.add(
            m.SystemSetting(
                key=SEED_MARKER_KEY,
                value={"applied_at": datetime.now(UTC).isoformat()},
                description="Default-workspace seed v2 (mixed Welcome + Tasks & Sprints Examples) has been applied.",
                updated_by_id=str(user_id),
            )
        )
        await db_session.commit()
    except Exception as e:  # noqa: BLE001 — the marker is an optimization, never a seed failure
        logger.warning("Could not write the v2 seed marker: %s", e)
    # Idempotence never depends on the marker write succeeding: the seed is
    # per-artifact idempotent by stream name either way.


async def create_default_welcome_stream(db_session: AsyncSession, user_id: str | UUID) -> Stream:
    """Ensure the Welcome stream exists as a MIXED stream (Simple + Task topics).

    - Missing → create it (project mode + *Allow simple topics* ON) with a
      simple welcome announcement and a small example task.
    - Present → topics are left alone; the mixed settings are applied at
      most ONCE per database (guarded by the v2 seed marker) so a later
      admin change to the stream is final.

    Args:
        db_session: Database session
        user_id: ID of the user creating the stream (typically team owner)

    Returns:
        The Welcome stream
    """
    from app.domain.streams.schemas import StreamCreate
    from app.domain.streams.services import StreamService
    from app.domain.topics.schemas import TopicCreate
    from app.domain.topics.services import TopicService

    user_id = _as_uuid(user_id)
    welcome = (
        await db_session.execute(select(Stream).where(Stream.name == WELCOME_STREAM_NAME).limit(1))
    ).scalar_one_or_none()

    if welcome is not None:
        if not await _welcome_seed_applied(db_session):
            # One-shot v2 upgrade of a pre-existing (v1) Welcome stream:
            # make it MIXED, then never touch it again.
            welcome.mode = "project"
            welcome.allow_simple_topics = True
            await db_session.commit()
            await _mark_welcome_seed_applied(db_session, user_id)
            logger.info("Welcome stream upgraded to MIXED (Simple + Task topics)")
        else:
            logger.info("Welcome stream already exists, skipping creation")
        return welcome

    # StreamService.create also auto-creates the (lobby) topic and
    # subscribes the creator — the UI-identical path.
    stream_service = StreamService(session=db_session)
    welcome = await stream_service.create(
        StreamCreate(
            name=WELCOME_STREAM_NAME,
            description=(
                "Welcome to SprintFlow! Start here — this stream mixes 💬 simple chat topics with ✅ task topics."
            ),
            icon="👋",
            is_private=False,  # Public stream visible to all team members
            mode="project",  # board + sprints stay available…
            allow_simple_topics=True,  # …and 💬 simple topics are allowed too — the MIX
        ),
        user_id,
    )

    topics_service = TopicService(session=db_session)
    # The announcement is a chat, not a task — a SIMPLE topic.
    await topics_service.create(
        TopicCreate(
            stream_id=welcome.id,
            subject="👋 Welcome to SprintFlow!",
            topic_type="simple",
            content=WELCOME_MARKDOWN,
        ),
        user_id,
    )
    # A small task example so both kinds are visible from day one.
    await topics_service.create(
        TopicCreate(
            stream_id=welcome.id,
            subject="⭐ Example: this topic IS a task",
            topic_type="task",
            status="in_progress",
            progress="started",
            priority="normal",
            content=WELCOME_EXAMPLE_TASK_MARKDOWN,
        ),
        user_id,
    )

    await _mark_welcome_seed_applied(db_session, user_id)
    logger.info("Created MIXED Welcome stream with ID: %s", welcome.id)
    return welcome


async def create_task_examples_stream(db_session: AsyncSession, user_id: str | UUID) -> Stream | None:
    """Ensure the Task-Topic-ONLY examples stream exists.

    The stream is created with simple topics DISABLED — everything in it is
    a ✅ task topic: the "How to use Sprints" guide, a live ACTIVE example
    sprint with sample tasks, a PLANNED example sprint with pre-assigned
    tasks, and two backlog examples.

    Returns:
        The stream, or None when the user could not be resolved.
    """
    existing = (
        await db_session.execute(select(Stream).where(Stream.name == EXAMPLES_STREAM_NAME).limit(1))
    ).scalar_one_or_none()
    if existing is not None:
        logger.info("Examples stream already exists, skipping creation")
        return existing

    from app.domain.sprints.services import SprintService
    from app.domain.streams.schemas import StreamCreate
    from app.domain.streams.services import StreamService
    from app.domain.streams.services.pins import StreamPinService
    from app.domain.topics.schemas import TopicCreate
    from app.domain.topics.services import TopicService

    user_id = _as_uuid(user_id)
    stream_service = StreamService(session=db_session)
    stream = await stream_service.create(
        StreamCreate(
            name=EXAMPLES_STREAM_NAME,
            description=(
                "Task topics ONLY — a guided sprint example (Example Sprint 1 active, Example Sprint 2 planned) "
                "plus sample tasks in every state. Simple chat topics are disabled in this stream."
            ),
            icon=EXAMPLES_STREAM_ICON,
            is_private=False,
            mode="project",
            allow_simple_topics=False,  # ⭐ Task topics ONLY — the whole point
        ),
        user_id,
    )
    stream_id = stream.id
    now = datetime.now(UTC)

    # ── The two example sprints ──────────────────────────────────────────
    # start_sprint creates the hub "— Scope" doc (nothing is pinned
    # automatically since 2026-11-16); plan_sprint does the same for the
    # not-yet-started sprint.
    sprint_service = SprintService(session=db_session)
    active_sprint = await sprint_service.start_sprint(
        stream_id=stream_id,
        name="Example Sprint 1",
        starts_at=now,
        ends_at=now + timedelta(days=SPRINT_EXAMPLE_DAYS),
        creator_id=user_id,
    )
    await sprint_service.update_details(
        active_sprint.id,
        goal="Explore the board and the sprint workflow with the sample tasks.",
    )
    planned_sprint = await sprint_service.plan_sprint(
        stream_id=stream_id,
        name="Example Sprint 2",
        starts_at=now + timedelta(days=SPRINT_EXAMPLE_DAYS),
        ends_at=now + timedelta(days=SPRINT_EXAMPLE_DAYS * 2),
        creator_id=user_id,
        goal="Pre-assigned tasks waiting for their window — activate to start.",
    )

    # ── The example task topics (ALL task type — simple topics are off) ──
    topics_service = TopicService(session=db_session)

    async def _task(
        subject: str,
        content: str,
        *,
        status: str = "not_started",
        progress: str = "empty",
        priority: str = "normal",
    ) -> Topic:
        return await topics_service.create(
            TopicCreate(
                stream_id=stream_id,
                subject=subject,
                content=content,
                topic_type="task",
                status=status,
                progress=progress,
                priority=priority,
            ),
            user_id,
        )

    howto = await _task("How to use Sprints", SPRINT_HOWTO_MARKDOWN)
    s1_write = await _task(
        "Write the task description in the first message",
        "The first message of a task topic is its description — edit it any time from the topic header and keep "
        "the discussion in the replies below. This example also shows a due date on the sprint scope.",
        priority="normal",
    )
    s1_move = await _task(
        "Move a task across the board columns",
        "Drag it — or `/status` it — through the workflow: ☀️ New → 🛠️ In Progress → 🔳 Checked In → ✅ Completed. "
        "Every move lands in the lobby activity feed and in this task's own thread.",
        status="in_progress",
        progress="progressing",
        priority="high",
    )
    s1_complete = await _task(
        "Complete a task and watch the sprint react",
        "Mark this one done with `/status completed` — the sprint strip's percentage, the board group counts and "
        "the sprint's Scope doc all update in place.",
        status="completed",
        progress="complete",
        priority="normal",
    )
    s2_preassigned = await _task(
        "Pre-assigned to a planned sprint",
        "This task belongs to **Example Sprint 2** (planned) — proof that scope can be prepared before a sprint "
        "starts. When that sprint activates, this task is already in it.",
        priority="normal",
    )
    s2_carryover = await _task(
        "Carryover lands here when Sprint 1 closes",
        "When a sprint closes, unfinished tasks roll forward — into the next planned sprint when one exists "
        "(this one), otherwise back to the backlog.",
        priority="low",
    )
    await _task(
        "A blocked task — waiting on an external review",
        "🚫 Blocked is a first-class status: `/block` plus a reason in the thread. Blocked tasks stay visible in "
        "the board's Blocked group instead of being forgotten.",
        status="blocked",
        priority="urgent",
    )
    await _task(
        "A low-priority nice-to-have",
        "Priorities span 🔴 urgent → 🟠 high → 🟡 normal → 🟢 low → ⚪ trivial — sort the board by priority from "
        "the toolbar to keep the 🔴s on top.",
        priority="low",
    )

    # One due-date example (the service takes a string; the model wants a
    # datetime — set it directly, like the /due command does).
    s1_write.due_date = now + timedelta(days=3)
    await db_session.commit()

    # Sprint membership (trail lines + Scope-doc sync ride the service).
    await sprint_service.bulk_assign_topics(
        topic_ids=[s1_write.id, s1_move.id, s1_complete.id],
        sprint_id=active_sprint.id,
        actor_id=user_id,
    )
    await sprint_service.bulk_assign_topics(
        topic_ids=[s2_preassigned.id, s2_carryover.id],
        sprint_id=planned_sprint.id,
        actor_id=user_id,
    )

    # Pin the guide next to the (auto-pinned) active sprint's Scope doc.
    # ⚠ StreamPinService.pin is FLUSH-only (AA create never commits) — the
    # commit below is what makes the pin survive the seed's session.
    try:
        await StreamPinService(session=db_session).pin(
            stream_id=stream_id,
            pinned_by=user_id,
            topic_id=howto.id,
            label="How to use Sprints — the guide",
        )
    except Exception as e:  # noqa: BLE001 — pinning is decoration, never a seed failure
        logger.warning("Could not pin the sprint guide: %s", e)
    await db_session.commit()

    logger.info("Created Task-Topic-ONLY examples stream with ID: %s", stream.id)
    return stream


async def seed_default_workspace(db_session: AsyncSession, user_id: str | UUID) -> None:
    """Seed both default streams (idempotent — safe on every boot)."""
    await create_default_welcome_stream(db_session, user_id)
    await create_task_examples_stream(db_session, user_id)


async def initialize_default_data(db_session: AsyncSession | None = None, user_id: str | UUID | None = None) -> None:
    """Initialize default data for the application.

    Standalone entry point (scripts / one-off runs): opens its own session
    when none is given and resolves the first superuser (else the first
    user) as the seed owner. The startup lifespan calls
    :func:`seed_default_workspace` directly instead.

    Args:
        db_session: Optional database session (a fresh one is opened when omitted)
        user_id: Optional seed owner (defaults to the first superuser)
    """
    if db_session is None:
        from sqlalchemy.ext.asyncio import async_sessionmaker

        from app.lib.settings import get_settings

        maker = async_sessionmaker(get_settings().db.get_engine(), expire_on_commit=False)
        async with maker() as session:
            await initialize_default_data(session, user_id)
        return

    if not user_id:
        result = await db_session.execute(select(User).where(User.is_superuser.is_(True)).limit(1))
        owner = result.scalar_one_or_none()
        if owner is None:
            result = await db_session.execute(select(User).limit(1))
            owner = result.scalar_one_or_none()
        if owner is None:
            logger.warning("No user found, cannot seed the default workspace")
            return
        user_id = owner.id

    await seed_default_workspace(db_session, user_id)
    logger.info("Default data initialization complete")
