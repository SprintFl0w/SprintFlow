"""Slash-command dispatcher for :class:`MessageService`.

``execute_command`` validates the context, then delegates each
``command_type`` to a ``_cmd_*`` method defined in ``_commands_tasks.py``
(task mutations) and ``_commands_misc.py`` (lists, projects, polls, help).
The shared per-call state travels in ``_SlashCommandContext``; the executor
helpers live on ``MessageCommandSupport``.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.db import models as m
from app.domain.dms.services import DM_SAFE_SLASH_COMMANDS
from app.domain.messages.services._commands_misc import MessageCommandMiscMixin
from app.domain.messages.services._commands_support import _SlashCommandContext
from app.domain.messages.services._commands_tasks import MessageCommandTasksMixin

if TYPE_CHECKING:
    from litestar.channels import ChannelsPlugin

    from app.lib.utils.slash_commands import SlashCommand


class MessageCommandsMixin(MessageCommandTasksMixin, MessageCommandMiscMixin):
    """Slash-command dispatch, mixed into :class:`MessageService`."""

    async def execute_command(
        self,
        command: SlashCommand,
        *,
        sender_id: str,
        channels: ChannelsPlugin | None = None,
        topic: m.Topic | None = None,
        stream_id: str | None = None,
        post_result: bool = True,
        activity_message_id: str | None = None,
    ) -> str | None:
        """Execute a parsed slash command in a topic or stream context.

        Applies the change, logs activity, broadcasts realtime events and
        either posts a result message to the thread (chat) or returns the
        result text (omnibar). Returns the result text (when not posted).
        """
        if (
            topic is None
            and stream_id is None
            and command.command_type
            in (
                "list_tasks",
                "list_my",
                "task_create",
                "notes_create",
            )
        ):
            return "⚠️ Open a project to use this command"

        ctx = _SlashCommandContext(
            topic=topic,
            sid=str(topic.stream_id) if topic is not None else stream_id,
            topic_id=str(topic.id) if topic is not None else None,
            sender_id=sender_id,
            channels=channels,
            post_result=post_result,
            activity_message_id=activity_message_id,
        )

        # ⭐ DM threads are conversations, not task surfaces. Slash commands
        # are never parsed from DM chat messages (see create()), but the
        # omnibar and the bot slash tool CAN arrive with a DM topic as the
        # context. `/assign me` on a DM overwrote the peer participant with
        # the sender and silently turned the thread into a self-DM — the
        # real peer lost participant status (every read path 404s "Topic
        # not found") and dm.message fan-out (keyed on reporter/assignee)
        # never reached them again. Only read-only commands pass.
        if (
            topic is not None
            and getattr(topic, "topic_type", "task") == "dm"
            and (command.command_type not in DM_SAFE_SLASH_COMMANDS)
        ):
            return "⚠️ DM threads are private conversations — task commands do not apply here."

        # ⭐ Notes are drafts (2026-10): "using any Task commands will convert
        # it to task topic". An in-stream note CONVERTS into a task (same
        # stream) the moment a task-mutating command runs on it, and the
        # command then applies to the fresh task. Sprint membership is the
        # one refusal — convert first, then join the sprint. The self-note
        # ("Note to self", DM mode) never converts: it allows the read-only
        # set plus its own title/description edits and refuses the rest.
        if topic is not None and getattr(topic, "topic_type", "task") == "note":
            import contextlib

            from app.domain.notes.services import (
                NOTE_CONVERTING_SLASH_COMMANDS,
                NOTES_CANNOT_SPRINT,
                SELF_NOTE_SAFE_SLASH_COMMANDS,
                convert_note_to_task,
                is_self_note,
            )

            if is_self_note(topic):
                if command.command_type not in SELF_NOTE_SAFE_SLASH_COMMANDS:
                    return (
                        "⚠️ Note to self is a private draft — task commands do not apply here. "
                        "Create a note inside a stream to stage a task."
                    )
            else:
                if command.command_type in ("sprint_join", "sprint_leave", "sprint_start"):
                    return f"⚠️ {NOTES_CANNOT_SPRINT}"
                if command.command_type in NOTE_CONVERTING_SLASH_COMMANDS:
                    conversion = await convert_note_to_task(topic)
                    self.repository.session.add(
                        m.TaskActivity(
                            topic_id=str(topic.id),
                            user_id=str(sender_id),
                            activity_type="field_update",
                            field_changed=conversion["field"],
                            old_value=conversion["old_value"],
                            new_value=conversion["new_value"],
                        )
                    )
                    await self.repository.session.commit()
                    # Realtime: open sidebars re-slot the row (NOTES → task
                    # groups) and the topic header swaps its controls.
                    if channels is not None:
                        with contextlib.suppress(Exception):  # events must never break commands
                            event = {
                                "type": "topic.updated",
                                "topic_id": str(topic.id),
                                "stream_id": str(topic.stream_id),
                                "field": "topic_type",
                                "old_value": conversion["old_value"],
                                "new_value": conversion["new_value"],
                                "updated_by": str(sender_id),
                            }
                            await channels.wait_published(event, f"topic:{topic.id}")
                            if topic.stream_id:
                                await channels.wait_published(event, f"stream:{topic.stream_id}")

        # ⭐ Simple topics (2026-10) are plain chat threads — task commands
        # are REFUSED outright (never convert, unlike notes), sprints never
        # apply. Read-only lists, help, /task (a NEW task in the stream)
        # and title/description edits still pass.
        if topic is not None and getattr(topic, "topic_type", "task") == "simple":
            from app.domain.topics.services import (
                SIMPLE_NOT_A_TASK_MESSAGE,
                SIMPLE_TASK_REFUSING_SLASH_COMMANDS,
            )

            if command.command_type in SIMPLE_TASK_REFUSING_SLASH_COMMANDS:
                return f"⚠️ {SIMPLE_NOT_A_TASK_MESSAGE}"

        # ── one-shot state commands ─────────────────────────────────
        if topic is None and command.command_type in (
            "task_state",
            "status_update",
            "progress_update",
            "increment_progress",
            "priority_update",
            "assign",
            "unassign",
            "due_date",
            "title_update",
            "desc_update",
        ):
            await self._cmd_send_result(ctx, "⚠️ Open a task chat to use this command — or use /task to create one")
            return ctx.result_text

        if command.command_type == "task_state":
            await self._cmd_task_state(command, ctx)
        elif command.command_type == "status_update":
            await self._cmd_status_update(command, ctx)
        elif command.command_type == "progress_update":
            await self._cmd_progress_update(command, ctx)
        elif command.command_type == "increment_progress":
            await self._cmd_increment_progress(command, ctx)
        elif command.command_type == "priority_update":
            await self._cmd_priority_update(command, ctx)
        elif command.command_type == "assign":
            await self._cmd_assign(command, ctx)
        elif command.command_type == "unassign":
            await self._cmd_unassign(command, ctx)
        elif command.command_type == "due_date":
            await self._cmd_due_date(command, ctx)
        elif command.command_type == "title_update":
            await self._cmd_title_update(command, ctx)
        elif command.command_type == "desc_update":
            await self._cmd_desc_update(command, ctx)
        elif command.command_type in (
            "sprint_join",
            "sprint_leave",
            "sprint_start",
            "sprint_status",
            "sprint_checkin_all",
            "sprint_carry",
        ):
            await self._cmd_sprint_commands(command, ctx)
        elif command.command_type == "task_create":
            if not ctx.sid:
                await self._cmd_send_result(ctx, "⚠️ Open a project to create a task")
                return ctx.result_text
            if await self._cmd_task_create(command, ctx):
                # invalid custom-workflow status — result already posted and
                # the original returned before the final commit
                return ctx.result_text
        elif command.command_type == "notes_create":
            if not ctx.sid:
                await self._cmd_send_result(ctx, "⚠️ Open a project to create a note — /notes works inside a stream")
                return ctx.result_text
            await self._cmd_notes_create(command, ctx)
        elif command.command_type == "help":
            await self._cmd_help(ctx)
        elif command.command_type == "list_tasks":
            if not ctx.sid:
                await self._cmd_send_result(ctx, "⚠️ Open a project to list its tasks")
                return ctx.result_text
            await self._cmd_list_tasks(ctx)
        elif command.command_type == "list_my":
            if not ctx.sid:
                await self._cmd_send_result(ctx, "⚠️ Open a project to list your tasks")
                return ctx.result_text
            await self._cmd_list_my(ctx)
        elif command.command_type == "project_create":
            await self._cmd_project_create(command, ctx)
        elif command.command_type == "list_projects":
            await self._cmd_list_projects(ctx)
        elif command.command_type == "topic_move":
            await self._cmd_topic_move(command, ctx)
        elif command.command_type == "poll_create":
            await self._cmd_poll_create(command, ctx)
        elif command.command_type == "tags_update":
            await self._cmd_tags_update(command, ctx)
        elif command.command_type in (
            "schedule_create",
            "schedule_list",
            "schedule_cancel",
            "schedule_error",
        ):
            await self._cmd_schedule(command, ctx)
        elif command.command_type == "bot_info":
            await self._cmd_bot_info(ctx)

        if ctx.result_text and post_result and topic is not None:
            # keep the freshly created result message in the same flush
            await self.repository.session.commit()
        return ctx.result_text

    async def _process_slash_commands(
        self,
        message: m.Message,
        command: SlashCommand,
        channels: ChannelsPlugin | None = None,
    ) -> None:
        """Execute a slash command posted as a chat message."""
        topic = await self._get_topic(str(message.topic_id))
        if not topic:
            return
        await self.execute_command(
            command,
            sender_id=str(message.sender_id),
            channels=channels,
            topic=topic,
            post_result=True,
            activity_message_id=getattr(message, "id", None),
        )
