"""Slash-command executors that mutate tasks — state, progress, priority,
people, due dates, sprints, task creation and tags (part of MessageService).

Each ``_cmd_*`` method is the body of one ``elif`` branch of the original
``execute_command``; the shared state arrives in ``_SlashCommandContext``
and the executor helpers live on ``MessageCommandDispatch``.
"""

from __future__ import annotations

import contextlib
from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from app.db import models as m
from app.domain.messages.services._commands_support import MessageCommandSupport
from app.domain.topics.services.field_links import apply_status_progress_links
from app.lib.utils.emoji_parser import normalize_priority, normalize_progress, normalize_status

if TYPE_CHECKING:
    from typing import Any

    from app.domain.messages.services._commands_support import _SlashCommandContext
    from app.lib.utils.slash_commands import SlashCommand


class MessageCommandTasksMixin(MessageCommandSupport):
    """Task-mutating slash-command executors (part of MessageService)."""

    async def _cmd_task_state(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        state = command.args.get("state")
        sid = ctx.sid
        topic = self._cmd_topic(ctx)
        from app.lib.utils.stream_statuses import (
            load_stream_statuses,
            resolve_semantic,
            status_values,
        )

        # Custom per-stream workflows: map the global state shortcut
        # through the vocabulary's `semantic` field; fall back to a
        # custom value equal to the global one; never guess silently.
        statuses = await load_stream_statuses(self.repository.session, sid) if sid else None
        semantic_for_state = {
            "done": "done",
            "working": "started",
            "checkin": "checked-in",
            "block": "blocked",
            "cancel": "cancelled",
            "reopen": "started",
        }
        global_for_state = {
            "done": "completed",
            "working": "in_progress",
            "checkin": "checked-in",
            "block": "blocked",
            "cancel": "cancelled",
            "reopen": "in_progress",
        }
        done_value = "completed"
        old_status, old_progress = topic.status, topic.progress
        if statuses:
            values = status_values(statuses)
            target = resolve_semantic(statuses, semantic_for_state.get(state or "", ""))
            if target is None:
                fallback = global_for_state.get(state or "")
                target = fallback if fallback in values else None
            if target is None:
                await self._cmd_send_result(
                    ctx,
                    "⚠️ This project uses a custom workflow — use **/status <value>** with one of: "
                    + ", ".join(f"**{v}**" for v in sorted(values)),
                )
            else:
                topic.status = target
                done_value = resolve_semantic(statuses, "done") or done_value
                if topic.status == done_value and topic.progress != "complete":
                    topic.progress = "complete"
                elif state == "working" and topic.progress == "empty":
                    topic.progress = "started"
                elif state == "reopen" and topic.progress == "complete":
                    topic.progress = "progressing"
        elif state == "done":
            topic.status = "completed"
            topic.progress = "complete"
        elif state == "working":
            topic.status = "in_progress"
            topic.progress = "started"
        elif state == "checkin":
            topic.status = "checked-in"
        elif state == "block":
            topic.status = "blocked"
        elif state == "cancel":
            topic.status = "cancelled"
        elif state == "reopen":
            topic.status = "in_progress"
            if topic.progress == "complete":
                topic.progress = "progressing"
        # Linked transitions (2026-10): /status obeys the same matrix as
        # every other surface (New ⇒ progress resets, Checked In ⇒ 100%,
        # In Progress ⇒ at least Started). The custom-workflow nuances
        # above stay; the helper adds the canonical links.
        await apply_status_progress_links(
            topic,
            session=self.repository.session,
            stream_id=topic.stream_id,
            explicit_status=True,
            explicit_progress=False,
        )
        if (topic.status, topic.progress) != (old_status, old_progress):
            await self.repository.session.flush()
            self._cmd_log_activity(ctx, "status", old_status, topic.status, "status_change")
            if topic.progress != old_progress:
                self._cmd_log_activity(ctx, "progress", old_progress, topic.progress, "progress_change")
            await self.repository.session.commit()
            await self._cmd_broadcast_topic(
                ctx, topic, "topic.status_changed", old_status=old_status, new_status=topic.status
            )
            # /working · /checkin · /reopen — starting work on the task
            emoji = {
                "done": "✅",
                "working": "🛠️",
                "checkin": "🔳",
                "block": "🚫",
                "cancel": "❌",
                "reopen": "☀️",
            }.get(state or "", "")
            label = {
                "done": "Completed",
                "working": "In Progress",
                "checkin": "Checked In",
                "block": "Blocked",
                "cancel": "Cancelled",
                "reopen": "Reopened",
            }.get(state or "", state)
            # Custom workflows: report the stream's own label/emoji
            if statuses:
                entry = next((e for e in statuses if str(e.get("value", "")) == topic.status), None)
                if entry:
                    label = str(entry.get("label") or label)
                    emoji = str(entry.get("emoji") or emoji)
            await self._cmd_send_result(ctx, f"{emoji} Task marked **{label}**")
            # bot alerts: the bell rings for people who care, not the actor
            if state == "done":
                await self._cmd_alert(
                    ctx,
                    f"✅ **{topic.subject}** was marked completed",
                    title=f"Completed: {topic.subject}",
                    recipient_ids=[topic.reporter_id, topic.assignee_id],
                    notif_type="task_completed",
                    post_chat=False,
                )
            elif state == "block":
                await self._cmd_alert(
                    ctx,
                    f"🚫 **{topic.subject}** is blocked",
                    title=f"Blocked: {topic.subject}",
                    recipient_ids=[topic.reporter_id, topic.assignee_id],
                    notif_type="task_blocked",
                    post_chat=False,
                )

    async def _cmd_status_update(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        from app.lib.utils.stream_statuses import resolve_status_input

        sid = ctx.sid
        topic = self._cmd_topic(ctx)
        topic_id = ctx.topic_id
        # State words are valid /status inputs too (/status checkin, /status
        # new, …) — map them BEFORE resolve_status_input, whose
        # normalize_status coerces unknown spellings to not_started and
        # would silently misroute them.
        state_aliases = {
            "new": "not_started",
            "working": "in_progress",
            "inprogress": "in_progress",
            "done": "completed",
            "checkin": "checked-in",
            "block": "blocked",
            "cancel": "cancelled",
            "reopen": "in_progress",
        }
        raw = str(command.args.get("status") or "").strip().lower().replace(" ", "").replace("-", "")
        raw_status = state_aliases.get(raw, command.args.get("status"))
        try:
            new_status = await resolve_status_input(self.repository.session, sid, raw_status)
        except ValueError as e:
            await self._cmd_send_result(ctx, f"⚠️ {e}")
            new_status = None
        target_id = command.args.get("task_id") or topic_id
        if new_status is None:
            pass  # invalid value — usage error already posted
        elif target_id != topic_id:
            await self._cmd_send_result(ctx, "⚠️ Cross-topic updates are not supported from chat yet")
        else:
            old_status = topic.status
            topic.status = new_status
            # Linked transitions (2026-10): /status obeys the same matrix as
            # every other surface (New ⇒ progress resets, Checked In ⇒ 100%,
            # In Progress ⇒ at least Started). The helper subsumes the old
            # completed-rule.
            linked = await apply_status_progress_links(
                topic,
                session=self.repository.session,
                stream_id=topic.stream_id,
                explicit_status=True,
                explicit_progress=False,
            )
            await self.repository.session.flush()
            self._cmd_log_activity(ctx, "status", old_status, topic.status, "status_change")
            for field, old_value, new_value in linked:
                if field == "progress":
                    self._cmd_log_activity(ctx, "progress", old_value, new_value, "progress_change")
            await self.repository.session.commit()
            await self._cmd_broadcast_topic(
                ctx, topic, "topic.status_changed", old_status=old_status, new_status=topic.status
            )
            suffix = "".join(
                f" · Progress → **{new_value}**" for field, _old, new_value in linked if field == "progress"
            )
            await self._cmd_send_result(ctx, f"✅ Status → **{topic.status}**{suffix}")

    async def _cmd_progress_update(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        new_progress = normalize_progress(command.args.get("progress"))
        topic = self._cmd_topic(ctx)
        topic_id = ctx.topic_id
        target_id = command.args.get("task_id") or topic_id
        if target_id != topic_id:
            await self._cmd_send_result(ctx, "⚠️ Cross-topic updates are not supported from chat yet")
        else:
            old_progress = topic.progress
            topic.progress = new_progress
            # Linked transitions (2026-10): /progress obeys the same matrix
            # as every other surface (complete ⇒ completed, started on New
            # ⇒ In Progress, drop on Completed ⇒ reopen).
            linked = await apply_status_progress_links(
                topic,
                session=self.repository.session,
                stream_id=topic.stream_id,
                explicit_progress=True,
                explicit_status=False,
            )
            await self.repository.session.flush()
            self._cmd_log_activity(ctx, "progress", old_progress, topic.progress, "progress_change")
            for field, old_value, new_value in linked:
                if field == "status":
                    self._cmd_log_activity(ctx, "status", old_value, new_value, "status_change")
                    await self._cmd_broadcast_topic(
                        ctx,
                        topic,
                        "topic.status_changed",
                        old_status=old_value,
                        new_status=new_value,
                    )
            await self.repository.session.commit()
            await self._cmd_broadcast_topic(
                ctx, topic, "topic.updated", field="progress", old_value=old_progress, new_value=new_progress
            )
            suffix = "".join(
                f" · Status → **{new_value}**" for field, _old, new_value in linked if field == "status"
            )
            await self._cmd_send_result(ctx, f"📈 Progress → **{new_progress}**{suffix}")

    async def _cmd_increment_progress(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        from app.lib.utils.emoji_parser import PROGRESS_VALUES

        topic = self._cmd_topic(ctx)
        old_progress = topic.progress
        current = normalize_progress(old_progress)
        idx = PROGRESS_VALUES.index(current) if current in PROGRESS_VALUES else 0
        new_progress = PROGRESS_VALUES[min(idx + 1, len(PROGRESS_VALUES) - 1)]
        topic.progress = new_progress
        linked = await apply_status_progress_links(
            topic,
            session=self.repository.session,
            stream_id=topic.stream_id,
            explicit_progress=True,
            explicit_status=False,
        )
        await self.repository.session.flush()
        self._cmd_log_activity(ctx, "progress", old_progress, new_progress, "progress_change")
        for field, old_value, new_value in linked:
            if field == "status":
                self._cmd_log_activity(ctx, "status", old_value, new_value, "status_change")
                await self._cmd_broadcast_topic(
                    ctx,
                    topic,
                    "topic.status_changed",
                    old_status=old_value,
                    new_status=new_value,
                )
        await self.repository.session.commit()
        await self._cmd_broadcast_topic(
            ctx, topic, "topic.updated", field="progress", old_value=old_progress, new_value=new_progress
        )
        suffix = "".join(
            f" · Status → **{new_value}**" for field, _old, new_value in linked if field == "status"
        )
        await self._cmd_send_result(ctx, f"📈 Progress → **{new_progress}**{suffix}")

    async def _cmd_priority_update(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        new_priority = normalize_priority(command.args.get("priority"))
        topic = self._cmd_topic(ctx)
        old_priority = topic.priority
        topic.priority = new_priority
        await self.repository.session.flush()
        self._cmd_log_activity(ctx, "priority", old_priority, new_priority, "priority_change")
        await self.repository.session.commit()
        await self._cmd_broadcast_topic(
            ctx, topic, "topic.updated", field="priority", old_value=old_priority, new_value=new_priority
        )
        await self._cmd_send_result(ctx, f"🔺 Priority → **{new_priority}**")

    async def _cmd_assign(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        name = str(command.args.get("assignee") or "").strip()
        resolved = await self._resolve_user(name, ctx.sender_id)
        topic = self._cmd_topic(ctx)
        if resolved is None:
            await self._cmd_send_result(ctx, f"⚠️ No user found for **{name}**")
        else:
            old_assignee = topic.assignee_id
            topic.assignee_id = resolved.id
            await self.repository.session.flush()
            self._cmd_log_activity(ctx, "assignee", old_assignee, resolved.id, "assignment")
            await self.repository.session.commit()
            await self._cmd_broadcast_topic(
                ctx,
                topic,
                "topic.updated",
                field="assignee_id",
                old_value=str(old_assignee) if old_assignee else None,
                new_value=str(resolved.id),
            )
            who = resolved.name or resolved.email
            await self._cmd_send_result(ctx, f"👤 Assigned to **{who}**")
            await self._cmd_alert(
                ctx,
                f"👤 You were assigned to **{topic.subject}**",
                title=f"Assigned to you: {topic.subject}",
                recipient_ids=[resolved.id],
                notif_type="task_assigned",
                post_chat=False,
            )

    async def _cmd_unassign(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        topic = self._cmd_topic(ctx)
        old_assignee = topic.assignee_id
        topic.assignee_id = None
        await self.repository.session.flush()
        self._cmd_log_activity(ctx, "assignee", old_assignee, None, "assignment")
        await self.repository.session.commit()
        await self._cmd_broadcast_topic(
            ctx,
            topic,
            "topic.updated",
            field="assignee_id",
            old_value=str(old_assignee) if old_assignee else None,
            new_value=None,
        )
        await self._cmd_send_result(ctx, "👤 Assignee cleared")

    async def _cmd_due_date(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        topic = self._cmd_topic(ctx)
        raw = str(command.args.get("due_date") or "").strip()
        parsed_due = self._parse_due_date(raw)
        # `_parse_due_date` returns "clear" (a str) or a datetime — a str
        # here means exactly the old `== "clear"` check.
        if raw.lower() in ("clear", "none", "remove") or isinstance(parsed_due, str):
            old_due = topic.due_date
            topic.due_date = None
            await self.repository.session.flush()
            self._cmd_log_activity(ctx, "due_date", old_due, None, "due_date_change")
            await self.repository.session.commit()
            await self._cmd_broadcast_topic(
                ctx,
                topic,
                "topic.updated",
                field="due_date",
                old_value=str(old_due) if old_due else None,
                new_value=None,
            )
            await self._cmd_send_result(ctx, "📅 Due date cleared")
        elif parsed_due is None:
            await self._cmd_send_result(
                ctx, f"⚠️ Could not parse date **{raw}** — try YYYY-MM-DD, today, tomorrow or a weekday"
            )
        else:
            old_due = topic.due_date
            topic.due_date = parsed_due
            await self.repository.session.flush()
            self._cmd_log_activity(ctx, "due_date", old_due, parsed_due, "due_date_change")
            await self.repository.session.commit()
            await self._cmd_broadcast_topic(
                ctx,
                topic,
                "topic.updated",
                field="due_date",
                old_value=str(old_due) if old_due else None,
                new_value=parsed_due.isoformat(),
            )
            await self._cmd_send_result(ctx, f"📅 Due → **{parsed_due.date().isoformat()}**")

    async def _cmd_title_update(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        new_title = str(command.args.get("title") or "").strip()
        topic = self._cmd_topic(ctx)
        if new_title:
            old_subject = topic.subject
            topic.subject = new_title
            await self.repository.session.flush()
            self._cmd_log_activity(ctx, "subject", old_subject, new_title)
            await self.repository.session.commit()
            await self._cmd_broadcast_topic(
                ctx, topic, "topic.updated", field="subject", old_value=old_subject, new_value=new_title
            )
            await self._cmd_send_result(ctx, f"✏️ Renamed to **{new_title}**")

    async def _cmd_desc_update(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        content = str(command.args.get("description") or "").strip()
        topic = self._cmd_topic(ctx)
        topic_id = ctx.topic_id
        sender_id = ctx.sender_id
        if content:
            first_message: m.Message | None = None
            if topic.first_message_id:
                first_message = await self.repository.session.get(m.Message, str(topic.first_message_id))
            if first_message:
                first_message.content = content
            else:
                first_message = m.Message(
                    topic_id=topic_id,
                    sender_id=sender_id,
                    content=content,
                    is_first_message=True,
                )
                self.repository.session.add(first_message)
                await self.repository.session.flush()
                # same value the old str(...) assignment adapted to the UUID column
                topic.first_message_id = first_message.id
            await self.repository.session.flush()
            self._cmd_log_activity(ctx, "description", None, content, "description_change")
            await self.repository.session.commit()
            await self._cmd_broadcast_topic(ctx, topic, "topic.updated", field="description")
            await self._cmd_send_result(ctx, "📄 Description updated")

    async def _cmd_sprint_commands(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        from datetime import UTC, timedelta

        from app.domain.sprints.services import SprintError, SprintService

        sid = ctx.sid
        topic = ctx.topic
        topic_id = ctx.topic_id
        sender_id = ctx.sender_id
        channels = ctx.channels
        sprint_service = SprintService(session=self.repository.session)
        try:
            if command.command_type == "sprint_start":
                name = str(command.args.get("name") or "").strip()
                if not name:
                    await self._cmd_send_result(ctx, "⚠️ Usage: **/sprint start <name>**")
                elif not sid:
                    await self._cmd_send_result(ctx, "⚠️ Open a project to start a sprint")
                else:
                    starts = datetime.now(UTC)
                    started = await sprint_service.start_sprint(
                        stream_id=UUID(sid),
                        name=name,
                        starts_at=starts,
                        ends_at=starts + timedelta(days=14),
                        creator_id=UUID(sender_id),
                    )
                    await self.repository.session.commit()
                    if channels is not None:
                        with contextlib.suppress(Exception):
                            await channels.wait_published(
                                {
                                    "type": "sprint.started",
                                    "stream_id": sid,
                                    "sprint_id": str(started.id),
                                    "name": started.name,
                                },
                                f"stream:{sid}",
                            )
                    await self._cmd_send_result(
                        ctx,
                        f"🚀 Started **{started.name}** — scope doc pinned · ends {started.ends_at:%b %d}",
                    )
                    # stream-wide alert: everyone subscribed to the project
                    from app.domain.bots.services import BotService as _BotSvc

                    subscriber_ids = (
                        await _BotSvc(session=self.repository.session).stream_subscriber_ids(sid) if sid else []
                    )
                    if subscriber_ids:
                        await self._cmd_alert(
                            ctx,
                            f"🚀 Sprint **{started.name}** started",
                            title=f"Sprint started: {started.name}",
                            recipient_ids=subscriber_ids,
                            notif_type="sprint_started",
                            post_chat=False,
                        )
            elif not sid:
                await self._cmd_send_result(ctx, "⚠️ Open a project to use /sprint")
            else:
                sprint = await sprint_service.current_sprint(UUID(sid))
                if sprint is None:
                    await self._cmd_send_result(
                        ctx,
                        "⚠️ No active sprint in this project — start one with **/sprint start <name>**",
                    )
                elif command.command_type == "sprint_join":
                    await sprint_service.assign_topic(
                        topic_id=UUID(topic_id),
                        sprint_id=sprint.id,
                        actor_id=UUID(sender_id),
                        channels=channels,
                    )
                    # A topic-less omnibar context already left through
                    # UUID(None)'s TypeError inside the call above (caught by
                    # the handler below), so ctx.topic is set on every path
                    # that reaches this point — the assert only narrows.
                    assert topic is not None  # noqa: S101 — mypy narrowing; UUID(None) raises first
                    await self.repository.session.commit()
                    await self._cmd_broadcast_topic(ctx, topic, "topic.sprint_changed", sprint_id=str(sprint.id))
                    # assign_topic already posted the chat trail — no extra line
                    ctx.result_text = f"🏃 Added to **{sprint.name}**"
                elif command.command_type == "sprint_status":
                    stats = await sprint_service.sprint_stats(sprint.id)
                    my = await sprint_service.sprint_my_status(sprint.id, UUID(sender_id))
                    days = max(0, (sprint.ends_at - datetime.now(UTC)).days)
                    health = stats.get("health", {})
                    icon = {"on_track": "🟢", "at_risk": "🟡", "behind": "🔴"}.get(str(health.get("health")), "⚪️")
                    await self._cmd_send_result(
                        ctx,
                        f"📊 **{stats['name']}** {icon} {stats['percent']}% done · "
                        f"{stats['completed']}/{stats['total']} · {days}d left · "
                        f"⚡ {stats['velocity']} velocity\n"
                        f"　　Yours: {my['total']} in sprint · {len(my['unchecked'])} not checked in"
                        + (
                            " — `/sprint checkin-all` to check in on all of them"
                            if my["unchecked"]
                            else ""
                        ),
                    )

                elif command.command_type == "sprint_checkin_all":
                    result = await sprint_service.check_in_all(
                        sprint.id, user_id=UUID(sender_id), channels=channels
                    )
                    count = len(result.get("updated", []))
                    if count == 0:
                        await self._cmd_send_result(
                            ctx,
                            "✅ Nothing to check in — "
                            + (
                                f"all {result.get('already', 0)} of your sprint tasks are already checked in."
                                if result.get("already")
                                else "you hold no tasks in this sprint."
                            ),
                        )
                    else:
                        # the board/badges must see every status move — one
                        # event per updated topic on its own channels
                        for tid in result["updated"]:
                            fresh = await self.repository.session.get(m.Topic, str(tid))
                            if fresh is None or channels is None:
                                continue
                            with contextlib.suppress(Exception):
                                event: dict[str, Any] = {
                                    "type": "topic.status_changed",
                                    "topic_id": str(fresh.id),
                                    "stream_id": sid,
                                    "updated_by": sender_id,
                                }
                                payload = await self._cmd_topic_payload(fresh)
                                if payload is not None:
                                    event["topic"] = payload
                                await channels.wait_published(event, f"topic:{fresh.id}")
                                if sid:
                                    await channels.wait_published(event, f"stream:{sid}")
                        await self.repository.session.commit()
                        await self._cmd_send_result(
                            ctx,
                            f"✅ Checked in on **{count}** task{'' if count == 1 else 's'} — "
                            "they count as done-with-my-part at sprint close.",
                        )

                elif command.command_type == "sprint_carry":
                    nxt = await sprint_service.next_planned_sprint(UUID(sid))
                    if nxt is None:
                        await self._cmd_send_result(
                            ctx,
                            "🗓 No planned sprint to carry to — **/sprint remove** drops the task to the backlog.",
                        )
                    else:
                        assert topic is not None  # noqa: S101 — sprint commands run in a task thread
                        await sprint_service.assign_topic(
                            topic_id=UUID(topic_id),
                            sprint_id=nxt.id,
                            actor_id=UUID(sender_id),
                            channels=channels,
                        )
                        await self._cmd_broadcast_topic(ctx, topic, "topic.sprint_changed", sprint_id=str(nxt.id))
                        ctx.result_text = f"🗓 Carried to **{nxt.name}**"

                else:
                    await sprint_service.assign_topic(
                        topic_id=UUID(topic_id),
                        sprint_id=None,
                        actor_id=UUID(sender_id),
                        channels=channels,
                    )
                    # Same as sprint_join: UUID(None) raises before this line.
                    assert topic is not None  # noqa: S101 — mypy narrowing; UUID(None) raises first
                    await self.repository.session.commit()
                    await self._cmd_broadcast_topic(ctx, topic, "topic.sprint_changed", sprint_id=None)
                    ctx.result_text = "🏃 Removed from sprint"
        except SprintError as e:
            await self._cmd_send_result(ctx, f"⚠️ {e}")
        except (ValueError, TypeError) as e:
            await self._cmd_send_result(ctx, f"⚠️ Could not run sprint command: {e}")

    async def _cmd_task_create(self, command: SlashCommand, ctx: _SlashCommandContext) -> bool:
        sid = ctx.sid
        sender_id = ctx.sender_id
        channels = ctx.channels
        from app.domain.topics.schemas import TopicCreate
        from app.domain.topics.services import TopicService

        title = str(command.args.get("title") or "").strip()
        if not title:
            await self._cmd_send_result(ctx, "⚠️ Task title required")
            return False
        topic_service = TopicService(session=self.repository.session)
        # execute_command guarantees a stream context here (it answers
        # "Open a project to create a task" otherwise). TopicCreate's UUID
        # fields already receive these ids as strings today — the explicit
        # UUID() calls produce the identical field values.
        try:
            created = await topic_service.create(
                TopicCreate(
                    # sid is guaranteed non-None by execute_command's guard above
                    stream_id=UUID(sid),
                    subject=title,
                    priority=normalize_priority(command.args.get("priority")),
                    status=normalize_status(command.args.get("status")),
                    progress=normalize_progress(command.args.get("progress")),
                ),
                sender_id=UUID(sender_id),
            )
        except ValueError as e:
            # custom per-stream workflow rejected the status
            await self._cmd_send_result(ctx, f"⚠️ {e}")
            return True
        # /task --tags "frontend mobile" → apply at creation
        task_tag_names = [str(t).strip().lstrip("#") for t in (command.args.get("tags") or []) if str(t).strip()]
        if task_tag_names:
            created.tag_objs = await self._resolve_tag_rows(task_tag_names)
            await self.repository.session.flush()
        payload = await self._cmd_topic_payload(created)
        if channels is not None:
            with contextlib.suppress(Exception):
                event: dict[str, Any] = {
                    "type": "topic.created",
                    "topic_id": str(created.id),
                    # NOTE: use the resolved `sid`, not the stream_id
                    # parameter — on the /slash-commands/execute path
                    # the parameter is None, which silently skipped the
                    # stream-channel broadcast (clients never saw new
                    # tasks without a reload).
                    "stream_id": sid,
                    "created_by": sender_id,
                }
                if payload is not None:
                    event["topic"] = payload
                await channels.wait_published(event, f"topic:{created.id}")
                if sid:
                    await channels.wait_published(event, f"stream:{sid}")
        await self._cmd_send_result(ctx, f"📋 Task created: **{title}** — id `{created.id}`")
        return False

    async def _cmd_notes_create(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        """/notes <title> — a draft Note topic in the CURRENT stream.

        Notes are drafts: no status/priority/progress/assignee, never in a
        sprint (TopicService.create forces all of that for topic_type
        'note'), and they surface in the stream's sidebar NOTES group. Any
        task command on them later converts them into a task.
        """
        sid = ctx.sid
        sender_id = ctx.sender_id
        channels = ctx.channels
        from sqlalchemy import select as _select

        from app.domain.dms.services import is_dm_host_stream
        from app.domain.topics.schemas import TopicCreate
        from app.domain.topics.services import TopicService

        title = str(command.args.get("title") or "").strip()
        if not title:
            await self._cmd_send_result(ctx, "⚠️ Note title required — usage: `/notes <title>`")
            return

        # The DM host container must never grow note (or any) topics through
        # the command path — /notes typed inside a self-note or DM chat has
        # the HIDDEN stream as ctx.sid. Notes to self are born only through
        # POST /api/notes/self.
        stream_row = await self.repository.session.execute(
            _select(m.Stream).where(m.Stream.id == str(sid))
        )
        stream_obj = stream_row.scalar_one_or_none()
        if stream_obj is None:
            await self._cmd_send_result(ctx, "⚠️ Stream not found")
            return
        if is_dm_host_stream(stream_obj):
            await self._cmd_send_result(
                ctx,
                "⚠️ Notes to self are managed from the sidebar's NOTES section — /notes creates a note inside a stream.",
            )
            return

        topic_service = TopicService(session=self.repository.session)
        try:
            created = await topic_service.create(
                TopicCreate(stream_id=UUID(str(sid)), subject=title, topic_type="note"),
                sender_id=UUID(sender_id),
            )
        except ValueError as e:
            await self._cmd_send_result(ctx, f"⚠️ {e}")
            return
        payload = await self._cmd_topic_payload(created)
        if channels is not None:
            with contextlib.suppress(Exception):
                event: dict[str, Any] = {
                    "type": "topic.created",
                    "topic_id": str(created.id),
                    "stream_id": sid,
                    "created_by": sender_id,
                }
                if payload is not None:
                    event["topic"] = payload
                await channels.wait_published(event, f"topic:{created.id}")
                if sid:
                    await channels.wait_published(event, f"stream:{sid}")
        await self._cmd_send_result(ctx, f"📝 Note created: **{title}** — any task command converts it into a task")

    async def _cmd_tags_update(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        # /tags — first real writer for topic tags (parser existed, the
        # execution half was never wired).
        mode = str(command.args.get("mode") or "set")
        names = [str(t).strip().lstrip("#") for t in (command.args.get("tags") or [])]
        names = [n for n in names if n]
        topic = ctx.topic
        if topic is None:
            await self._cmd_send_result(ctx, "⚠️ Open a task chat to manage its tags")
        elif mode == "clear":
            old = ", ".join(t.name for t in topic.tag_objs) or None
            topic.tag_objs = []
            await self.repository.session.flush()
            self._cmd_log_activity(ctx, "tags", old, None, "tags_change")
            await self.repository.session.commit()
            await self._cmd_broadcast_topic(ctx, topic, "topic.updated", field="tags", old_value=old, new_value=None)
            await self._cmd_send_result(ctx, "🏷️ Tags cleared")
        else:
            from advanced_alchemy.utils.text import slugify

            resolved = await self._resolve_tag_rows(names)
            if mode == "add":
                existing_slugs = {slugify(t.name) for t in topic.tag_objs}
                for t in resolved:
                    if slugify(t.name) not in existing_slugs:
                        topic.tag_objs.append(t)
            else:
                topic.tag_objs = resolved
            await self.repository.session.flush()
            new_list = ", ".join(t.name for t in topic.tag_objs) or None
            self._cmd_log_activity(ctx, "tags", None, new_list, "tags_change")
            await self.repository.session.commit()
            await self._cmd_broadcast_topic(ctx, topic, "topic.updated", field="tags", new_value=new_list)
            await self._cmd_send_result(ctx, f"🏷️ Tags: {new_list}" if new_list else "🏷️ No valid tags provided")
