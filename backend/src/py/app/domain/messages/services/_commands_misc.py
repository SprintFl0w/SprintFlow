"""Slash-command executors for listing & meta surfaces — task lists,
projects, /move, polls, /help and bot info (part of MessageService).

Each ``_cmd_*`` method is the body of one ``elif`` branch of the original
``execute_command``; the shared state arrives in ``_SlashCommandContext``
and the executor helpers live on ``MessageCommandDispatch``.
"""

from __future__ import annotations

import contextlib
from typing import TYPE_CHECKING
from uuid import UUID

from app.db import models as m
from app.domain.messages.services._commands_support import MessageCommandSupport

if TYPE_CHECKING:
    from typing import Any

    from app.domain.messages.services._commands_support import _SlashCommandContext
    from app.lib.utils.slash_commands import SlashCommand


class MessageCommandMiscMixin(MessageCommandSupport):
    """Listing/meta slash-command executors (part of MessageService)."""

    async def _cmd_help(self, ctx: _SlashCommandContext) -> None:
        # "/help" brings the full command reference up IN THE CHANNEL —
        # posted as a Sprinty message so every participant sees it.
        await self._cmd_send_result(
            ctx,
            "📚 **Slash commands** — type `/` in the composer for autocomplete:\n"
            "**Task state** (current topic): `/done` `/working` `/checkin` `/block` "
            "`/cancel` `/reopen` `/status <value>` `/progress [value|+]` `/priority <level>`\n"
            "**People & schedule**: `/assign <user>` `/unassign` `/due <date|clear>`\n"
            "**Task fields**: `/title <text>` `/desc <text>` `/tags <tags…>` · `/tags --add …` · `/tags --clear`\n"
            "**Creation & overview**: `/task <title>` `/notes <title>` `/tasks` `/my` `/project <name>` "
            "`/projects` `/move <project>`\n"
            "**Sprints**: `/sprint` (add) · `/sprint remove` · `/sprint start <name>` · "
            "`/sprint status` · `/sprint checkin-all` · `/sprint carry` (move this task to the next planned sprint)\n"
            '**Polls**: `/poll "Question" "Option A" "Option B"` (2–8 options)\n'
            "**Scheduling**: `/schedule <when> | <message>` — send later "
            "(`tomorrow 09:00`, `in 2h`, `14:30`); add `--daily` `--weekly` "
            "`--weekdays` `--monthly` to repeat · `/schedule list` · "
            "`/schedule cancel <id>`\n"
            "**Chat & meta**: `/me <action>` `/create-topic <subject>` `/sprinty` `/help`\n"
            "🐾 `/ask <question>` — ask Sprinty from any chat: it opens a fresh session in your Sprinty DM and answers there.",
        )

    async def _cmd_list_tasks(self, ctx: _SlashCommandContext) -> None:
        sid = ctx.sid
        from sqlalchemy import func, select

        rows = await self.repository.session.execute(
            select(m.Topic.status, func.count()).where(m.Topic.stream_id == sid).group_by(m.Topic.status)
        )
        counts = {r[0]: r[1] for r in rows.all()}
        topics = (
            (
                await self.repository.session.execute(
                    select(m.Topic).where(m.Topic.stream_id == sid).order_by(m.Topic.updated_at.desc())
                )
            )
            .scalars()
            .all()
        )
        order = ["in_progress", "not_started", "checked-in", "blocked", "completed", "cancelled"]
        labels = {
            "not_started": "☀️ New",
            "in_progress": "🛠️ In Progress",
            "checked-in": "🔳 Checked In",
            "completed": "✅ Completed",
            "blocked": "🚫 Blocked",
            "cancelled": "❌ Cancelled",
        }
        lines = [f"📋 **{len(topics)} tasks** in this project:"]
        for st in order:
            group = [t for t in topics if t.status == st]
            if group:
                lines.append(
                    f"{labels.get(st, st)} ({counts.get(st, 0)}): " + ", ".join(t.subject[:40] for t in group[:6])
                )
        await self._cmd_send_result(ctx, "\n".join(lines))

    async def _cmd_list_my(self, ctx: _SlashCommandContext) -> None:
        sid = ctx.sid
        sender_id = ctx.sender_id
        from sqlalchemy import select

        mine = (
            (
                await self.repository.session.execute(
                    select(m.Topic)
                    .where(m.Topic.stream_id == sid)
                    .where(m.Topic.assignee_id == sender_id)
                    .where(m.Topic.status.in_(["not_started", "in_progress", "checked-in", "blocked"]))
                    .order_by(m.Topic.due_date.is_(None), m.Topic.due_date)
                )
            )
            .scalars()
            .all()
        )
        if not mine:
            await self._cmd_send_result(ctx, "🙌 No open tasks assigned to you in this project")
        else:
            lines = [f"👤 **Your open tasks** ({len(mine)}):"]
            for t in mine:
                due = f" · due {t.due_date.date().isoformat()}" if t.due_date else ""
                lines.append(f"• {t.subject[:60]}{due}")
            await self._cmd_send_result(ctx, "\n".join(lines))

    async def _cmd_project_create(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        from app.domain.streams.schemas import StreamCreate
        from app.domain.streams.services import StreamService

        name = str(command.args.get("name") or "").strip()
        channels = ctx.channels
        sender_id = ctx.sender_id
        if not name:
            await self._cmd_send_result(ctx, "⚠️ Project name required")
        else:
            from uuid import UUID as _UUID

            stream_service = StreamService(session=self.repository.session)
            created = await stream_service.create(StreamCreate(name=name), _UUID(sender_id))
            if channels is not None:
                with contextlib.suppress(Exception):
                    await channels.wait_published(
                        {"type": "stream.created", "stream_id": str(created.id), "created_by": sender_id},
                        f"user:{sender_id}",
                    )
            await self._cmd_send_result(ctx, f"📁 Project **{name}** created — it's in your sidebar")

    async def _cmd_list_projects(self, ctx: _SlashCommandContext) -> None:
        from sqlalchemy import func, select

        rows = await self.repository.session.execute(
            select(m.Stream, func.count(m.Topic.id))
            .outerjoin(m.Topic, m.Topic.stream_id == m.Stream.id)
            .group_by(m.Stream.id)
            .order_by(func.count(m.Topic.id).desc())
            .limit(15)
        )
        lines = ["📁 **Projects**:"]
        for stream, count in rows.all():
            lines.append(f"• **{stream.name}** — {count} task{'' if count == 1 else 's'}")
        await self._cmd_send_result(ctx, "\n".join(lines))

    async def _cmd_topic_move(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        # F7 v3: /move <project> — relocate this topic to another
        # project's lobby. The (lobby) chat topic and docs are anchored
        # to their stream and cannot move.
        topic = ctx.topic
        channels = ctx.channels
        sender_id = ctx.sender_id
        if topic is None:
            await self._cmd_send_result(ctx, "⚠️ Open a topic's chat to move it")
        elif getattr(topic, "topic_type", "task") == "lobby":
            await self._cmd_send_result(ctx, "⚠️ The (lobby) topic is the stream's global chat — it can't be moved")
        elif getattr(topic, "topic_type", "task") == "doc":
            await self._cmd_send_result(ctx, "⚠️ Docs are anchored to their project — they can't be moved")
        else:
            target_name = str(command.args.get("target") or "").strip()
            if not target_name:
                await self._cmd_send_result(ctx, "⚠️ Usage: **/move <project>** — e.g. **/move Sprint Playground**")
            else:
                from sqlalchemy import func as _func
                from sqlalchemy import select as _select
                from sqlalchemy.orm import noload as _noload
                from sqlalchemy.orm import selectinload as _selectinload

                from app.domain.streams.guards import filter_visible_streams

                async def _load_user() -> m.User:
                    row = (
                        await self.repository.session.execute(
                            _select(m.User)
                            .where(m.User.id == UUID(sender_id))
                            .options(
                                _noload("*"),
                                _selectinload(m.User.teams).options(
                                    _selectinload(m.TeamMember.team).options(_noload("*"))
                                ),
                            )
                        )
                    ).scalar_one()
                    # session is dynamically typed on the AA service — pin the shape.
                    user: m.User = row
                    return user

                reported = False

                async def _resolve_target() -> m.Stream | None:
                    nonlocal reported
                    rows = await self.repository.session.execute(
                        _select(m.Stream).where(_func.lower(m.Stream.name) == target_name.lower())
                    )
                    # session is dynamically typed on the AA service — pin the shape.
                    exact: m.Stream | None = rows.scalar_one_or_none()
                    if exact is not None:
                        return exact
                    rows = await self.repository.session.execute(
                        _select(m.Stream).where(m.Stream.name.ilike(f"%{target_name}%"))
                    )
                    candidates = list(rows.scalars().all())
                    if not candidates:
                        return None
                    visible = await filter_visible_streams(
                        await _load_user(),
                        candidates,
                        session=self.repository.session,
                    )
                    if len(visible) == 1:
                        return visible[0]
                    if len(visible) > 1:
                        reported = True
                        await self._cmd_send_result(
                            ctx,
                            "⚠️ Several projects match **"
                            + target_name
                            + "** — be specific: "
                            + ", ".join(s.name for s in visible[:5]),
                        )
                        return None
                    return None

                target = await _resolve_target()
                if target is None and not reported:
                    await self._cmd_send_result(
                        ctx,
                        "⚠️ No project matched **" + target_name + "** — try **/projects** for the list",
                    )
                if target is not None and str(target.id) == str(topic.stream_id):
                    await self._cmd_send_result(ctx, "⚠️ This topic already lives in **" + target.name + "**")
                elif target is not None:
                    old_stream_id = str(topic.stream_id)
                    topic.stream_id = target.id
                    await self.repository.session.commit()

                    payload = await self._cmd_topic_payload(topic)
                    moved_event = {
                        "type": "topic.moved",
                        "topic_id": str(topic.id),
                        "old_stream_id": old_stream_id,
                        "new_stream_id": str(target.id),
                        "subject": topic.subject,
                        "topic": payload,
                    }
                    updated_new = {
                        "type": "topic.updated",
                        "topic_id": str(topic.id),
                        "stream_id": str(target.id),
                        "subject": topic.subject,
                        "topic": payload,
                    }
                    updated_old = dict(updated_new, stream_id=old_stream_id)
                    if channels is not None:
                        # events must never break requests
                        with contextlib.suppress(Exception):
                            await channels.wait_published(moved_event, f"topic:{topic.id}")
                            await channels.wait_published(moved_event, f"stream:{old_stream_id}")
                            await channels.wait_published(moved_event, f"stream:{target.id}")
                            # compat: sidebar/page refetch paths key off topic.updated
                            await channels.wait_published(updated_old, f"stream:{old_stream_id}")
                            await channels.wait_published(updated_new, f"stream:{target.id}")
                    await self._cmd_send_result(ctx, "📦 Moved to **" + target.name + "**'s lobby")

    async def _cmd_poll_create(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        # Reactions-powered poll: a `poll` topic whose first message
        # lists numbered options — votes are message reactions.
        from app.lib.utils.polls import (
            MAX_POLL_OPTIONS,
            MIN_POLL_OPTIONS,
            build_poll_markdown,
        )

        sid = ctx.sid
        sender_id = ctx.sender_id
        channels = ctx.channels
        question = str(command.args.get("question") or "").strip()
        options = [str(o).strip() for o in (command.args.get("options") or []) if str(o).strip()]
        if not sid:
            await self._cmd_send_result(ctx, "⚠️ Open a project to create a poll")
        elif not question:
            await self._cmd_send_result(
                ctx, '⚠️ Usage: **/poll "Question" "Option A" "Option B"** — or **/poll Question | A | B**'
            )
        elif len(options) < MIN_POLL_OPTIONS or len(options) > MAX_POLL_OPTIONS:
            await self._cmd_send_result(
                ctx,
                f"⚠️ A poll needs **{MIN_POLL_OPTIONS}–{MAX_POLL_OPTIONS} options** — got {len(options)}",
            )
        else:
            from app.domain.topics.schemas import TopicCreate
            from app.domain.topics.services import TopicService
            from app.lib.utils.stream_statuses import load_stream_statuses

            # Polls are not tasks: pick a status the stream's workflow
            # accepts (its first custom value, else the global default).
            statuses = await load_stream_statuses(self.repository.session, sid)
            poll_status = str(statuses[0].get("value", "")).strip() or "not_started" if statuses else "not_started"
            topic_service = TopicService(session=self.repository.session)
            poll = await topic_service.create(
                TopicCreate(
                    stream_id=UUID(sid),
                    subject=question,
                    topic_type="poll",
                    status=poll_status,
                    content=build_poll_markdown(question, options),
                ),
                # same UUID value the string form carried before
                sender_id=UUID(sender_id),
            )
            payload = await self._cmd_topic_payload(poll)
            if channels is not None:
                # poll.created/topic.created relays must never break the command
                with contextlib.suppress(Exception):
                    # poll.created is the semantic event; topic.created is
                    # the compat refetch trigger room lists already bind.
                    for event_type in ("poll.created", "topic.created"):
                        event: dict[str, Any] = {
                            "type": event_type,
                            "topic_id": str(poll.id),
                            "stream_id": sid,
                            "created_by": sender_id,
                            "question": question,
                            "options": options,
                        }
                        if payload is not None:
                            event["topic"] = payload
                        await channels.wait_published(event, f"topic:{poll.id}")
                        await channels.wait_published(event, f"stream:{sid}")
            await self._cmd_send_result(
                ctx,
                f"📊 Poll created: **{question}** — {len(options)} options, vote with the number emojis",
            )

    async def _cmd_bot_info(self, ctx: _SlashCommandContext) -> None:
        from app.domain.bots.definitions import Sprinty

        await self._cmd_send_result(
            ctx,
            f"🐾 Woof! I'm **{Sprinty.name}** — {Sprinty.tagline}\n\n"
            "Every command result, status change and alert you see in chat "
            "comes from me, so it always reads as system output — never as "
            "the person who typed it.\n\n"
            "Type **/help** to see my full bag of tricks. 🦴",
        )

    # ── /schedule — queue a send for later (2026-11) ────────────────────

    async def _cmd_schedule(self, command: SlashCommand, ctx: _SlashCommandContext) -> None:
        """``/schedule`` — create / list / cancel scheduled messages.

        The schedule always targets the TOPIC the command runs in (the
        chat surface it was typed in). Creation is gated by the Sprinty
        danger-zone ``allow_scheduling`` switch — the same gate the REST
        surface and the agent tools use.
        """
        from sqlalchemy import or_, select

        from app.db.models._scheduled_message import STATUS_PENDING, ScheduledMessage
        from app.domain.bots.agent.danger import resolve_danger_config
        from app.domain.scheduling.services import (
            cancel_scheduled_message,
            create_scheduled_message,
        )

        session = self.repository.session
        sender_id = ctx.sender_id
        sender = await session.get(m.User, sender_id)
        is_super = bool(sender is not None and sender.is_superuser)

        # Target topic: the one the command runs in — or, for stream-context
        # surfaces (omnibar on a project/dashboard), the stream's lobby.
        topic = ctx.topic
        if topic is None and ctx.sid:
            from sqlalchemy import select as _select

            topic = (
                (
                    await session.execute(
                        _select(m.Topic)
                        .where(m.Topic.stream_id == ctx.sid)
                        .where(m.Topic.topic_type == "lobby")
                        .limit(1)
                    )
                )
                .scalars()
                .first()
            )

        def _short(row_id: object) -> str:
            return str(row_id)[:8]

        async def _pending_rows():
            stmt = (
                select(ScheduledMessage)
                .where(ScheduledMessage.topic_id == str(topic.id))
                .where(ScheduledMessage.status == STATUS_PENDING)
                .order_by(ScheduledMessage.scheduled_at.asc())
            )
            if not is_super:
                stmt = stmt.where(
                    or_(
                        ScheduledMessage.created_by_id == sender_id,
                        ScheduledMessage.author_id == sender_id,
                    )
                )
            return list((await session.execute(stmt)).scalars().all())

        kind = command.command_type

        if kind == "schedule_error":
            await self._cmd_send_result(ctx, f"⚠️ {command.args.get('reason', 'Invalid /schedule command.')}")
            return

        if kind == "schedule_list":
            danger = await resolve_danger_config(session)
            if not danger.allow_scheduling:
                await self._cmd_send_result(ctx, "⚠️ Scheduling is disabled in the Sprinty danger zone (Admin → Settings).")
                return
            rows = await _pending_rows()
            if not rows:
                await self._cmd_send_result(ctx, "⏰ No pending scheduled messages in this topic.")
                return
            lines = [f"⏰ **Pending scheduled messages** ({len(rows)}):"]
            for row in rows:
                when = row.scheduled_at.strftime("%Y-%m-%d %H:%M UTC") if row.scheduled_at else "?"
                repeat = f" · repeats {row.recurrence}" if row.recurrence else ""
                marker = " 🤖" if row.sender_type == "bot" else ""
                lines.append(f"• `{_short(row.id)}` — {when}{repeat}{marker}: {row.content[:80]}")
            lines.append("_Cancel with `/schedule cancel <id>`._")
            await self._cmd_send_result(ctx, "\n".join(lines))
            return

        if kind == "schedule_cancel":
            danger = await resolve_danger_config(session)
            if not danger.allow_scheduling:
                await self._cmd_send_result(ctx, "⚠️ Scheduling is disabled in the Sprinty danger zone (Admin → Settings).")
                return
            prefix = str(command.args.get("schedule_id") or "").strip().lower()
            if not prefix:
                await self._cmd_send_result(ctx, "⚠️ Usage: `/schedule cancel <id>` (see `/schedule list` for ids)")
                return
            rows = await _pending_rows()
            matches = [row for row in rows if str(row.id).startswith(prefix)]
            if not matches:
                await self._cmd_send_result(ctx, f"⚠️ No pending scheduled message matching `{prefix}` in this topic.")
                return
            if len(matches) > 1:
                ids = ", ".join(f"`{_short(row.id)}`" for row in matches[:5])
                await self._cmd_send_result(ctx, f"⚠️ `{prefix}` matches several schedules — be more specific: {ids}")
                return
            try:
                row = await cancel_scheduled_message(session, matches[0])
            except ValueError as exc:
                await self._cmd_send_result(ctx, f"⚠️ {exc}")
                return
            await self._cmd_send_result(ctx, f"🗑️ Scheduled message `{_short(row.id)}` cancelled.")
            return

        # ── schedule_create ─────────────────────────────────────────────
        if topic is None:
            await self._cmd_send_result(ctx, "⚠️ Open a project or chat to schedule a send — /schedule posts into that conversation")
            return
        danger = await resolve_danger_config(session)
        if not danger.allow_scheduling:
            await self._cmd_send_result(ctx, "⚠️ Scheduling is disabled in the Sprinty danger zone (Admin → Settings).")
            return
        when_text = str(command.args.get("when") or "").strip()
        content = str(command.args.get("content") or "").strip()
        recurrence = command.args.get("recurrence")
        if not when_text or not content:
            await self._cmd_send_result(
                ctx,
                "⚠️ Usage: `/schedule <when> | <message>` — e.g. `/schedule tomorrow 09:00 | standup notes` "
                "(--daily/--weekly/--weekdays/--monthly to repeat)",
            )
            return
        from app.domain.scheduling.services import parse_when

        try:
            run_at = parse_when(when_text)
            row = await create_scheduled_message(
                session,
                topic=topic,
                author_id=sender_id,
                created_by_id=sender_id,
                content=content,
                when=run_at,
                recurrence=recurrence,
                channels=ctx.channels,
            )
        except ValueError as exc:
            await self._cmd_send_result(ctx, f"⚠️ {exc}")
            return
        repeat = f" · repeats {row.recurrence}" if row.recurrence else ""
        where = "this conversation" if ctx.topic is not None and str(topic.id) == ctx.topic_id else "the project's (lobby)"
        await self._cmd_send_result(
            ctx,
            f"⏰ Scheduled `{_short(row.id)}` — will post in {where} at "
            f"**{run_at.strftime('%Y-%m-%d %H:%M UTC')}**{repeat}:\n\n> {content[:200]}",
        )
