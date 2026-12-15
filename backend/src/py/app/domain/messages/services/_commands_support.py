"""Shared per-execution state and executor helpers for the MessageService
slash-command pipeline.

``MessageCommandSupport`` carries the :class:`_SlashCommandContext` dataclass
plus the helper methods the task/misc executors call (``_cmd_send_result``,
``_cmd_broadcast_topic``, …); these are the closures of the original
monolithic ``execute_command``, extracted one-for-one.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Literal

from msgspec import to_builtins

from app.db import models as m
from app.domain.messages.services._messages import MessageServiceBase

if TYPE_CHECKING:
    from collections.abc import Sequence
    from uuid import UUID

    from litestar.channels import ChannelsPlugin


@dataclass
class _SlashCommandContext:
    """Per-execution state shared by the slash-command executor methods."""

    topic: m.Topic | None
    sid: str | None
    topic_id: str | None
    sender_id: str
    channels: ChannelsPlugin | None
    post_result: bool
    activity_message_id: str | None
    result_text: str | None = None


class MessageCommandSupport(MessageServiceBase):
    """Executor helpers shared by the slash-command mixins."""

    def _cmd_topic(self, ctx: _SlashCommandContext) -> m.Topic:
        """The context topic for task-mutating executors.

        ``execute_command`` answers "Open a task chat …" and returns before
        dispatching every per-topic task command when the context carries no
        topic, so ``ctx.topic`` is always set on those paths. The assert only
        teaches mypy the dispatcher's invariant — it is unreachable at
        runtime.
        """
        topic = ctx.topic
        assert topic is not None  # noqa: S101 — mypy narrowing of the dispatcher invariant
        return topic

    # ── executor helpers (were closures of execute_command) ──────

    async def _cmd_topic_payload(self, t: m.Topic) -> dict | None:
        try:
            from app.domain.topics.services import TopicService

            svc = TopicService(session=self.repository.session)
            from app.domain.topics.schemas import TopicResponse

            # to_builtins is untyped (returns Any) — pin the event-payload shape.
            payload: dict = to_builtins(svc.to_schema(t, schema_type=TopicResponse))
        except Exception:  # noqa: BLE001
            return None
        else:
            return payload

    async def _cmd_broadcast_topic(self, ctx: _SlashCommandContext, t: m.Topic, event_type: str, **extra: Any) -> None:
        if ctx.channels is None:
            return
        # topic broadcasts must never break the command that triggered them
        with contextlib.suppress(Exception):
            event = {
                "type": event_type,
                "topic_id": ctx.topic_id,
                # resolved stream id — the stream_id parameter is None on
                # the /slash-commands/execute call path
                "stream_id": ctx.sid,
                "updated_by": ctx.sender_id,
                **extra,
            }
            payload = await self._cmd_topic_payload(t)
            if payload is not None:
                event["topic"] = payload
            await ctx.channels.wait_published(event, f"topic:{ctx.topic_id}")
            if ctx.sid:
                await ctx.channels.wait_published(event, f"stream:{ctx.sid}")

    async def _cmd_send_result(self, ctx: _SlashCommandContext, text: str) -> None:
        """Post a command result — always from **Sprinty**, never the user.

        Slash-command/system responses are bot-authored (``sender_type``
        ``"bot"``) so they read as system output in chat. The issuing user
        stays attributed where it matters: the TaskActivity trail.
        """
        ctx.result_text = text
        topic_id = ctx.topic_id
        # topic_id is None exactly when topic is None (both derive from the
        # same topic in execute_command), so the extra guard is inert.
        if not ctx.post_result or ctx.topic is None or topic_id is None:
            return
        from app.domain.bots.services import BotService

        bot_service = BotService(session=self.repository.session)
        await bot_service.post_message(topic_id, text, channels=ctx.channels, commit=False)

    async def _cmd_alert(
        self,
        ctx: _SlashCommandContext,
        content: str,
        *,
        title: str,
        recipient_ids: Sequence[UUID | str | None],
        notif_type: str = "bot_alert",
        post_chat: bool = True,
    ) -> None:
        """Fan out a bot alert (optional chat line + bell notifications).

        The issuing user is always excluded — you don't get pinged about
        your own command.
        """
        from app.domain.bots.services import BotService

        bot_service = BotService(session=self.repository.session)
        # alerts must never break the command that triggered them
        with contextlib.suppress(Exception):
            await bot_service.post_alert(
                content,
                title=title,
                topic=ctx.topic,
                stream_id=ctx.sid,
                # Sequence is covariant (callers pass list[str]/list[UUID]);
                # BotService wants a mutable list — copy defensively.
                recipient_ids=list(recipient_ids),
                notif_type=notif_type,
                channels=ctx.channels,
                exclude_user_ids=[ctx.sender_id],
                post_chat=post_chat,
                commit=False,
            )

    def _cmd_log_activity(
        self,
        ctx: _SlashCommandContext,
        field: str,
        old: object,
        new: object,
        atype: str = "field_update",
    ) -> None:
        """Queue a TaskActivity row (sync — session.add only).

        Was ``async def`` called without ``await`` everywhere: every
        slash-command activity row was silently dropped (coroutine never
        executed) — surfaced by RuntimeWarnings on the /done path.
        """
        self.repository.session.add(
            m.TaskActivity(
                topic_id=ctx.topic_id,
                user_id=ctx.sender_id,
                activity_type=atype,
                field_changed=field,
                old_value=str(old) if old is not None else None,
                new_value=str(new) if new is not None else None,
                message_id=ctx.activity_message_id,
            )
        )


    async def _resolve_user(self, query: str, sender_id: str) -> m.User | None:
        """Resolve a user by name/username/email fragment, or "me"."""
        from sqlalchemy import or_, select

        q = (query or "").strip().lstrip("@")
        if not q or q.lower() == "me":
            # session is dynamically typed on the AA service — pin the shape.
            me: m.User | None = await self.repository.session.get(m.User, sender_id)
            return me
        like = f"%{q}%"
        rows = await self.repository.session.execute(
            select(m.User)
            .where(
                or_(
                    m.User.name.ilike(like),
                    m.User.username.ilike(like),
                    m.User.email.ilike(like),
                )
            )
            .limit(2)
        )
        users = rows.scalars().all()
        # rows is dynamically typed (session is Any on the AA service) — pin shape.
        match: m.User | None = users[0] if len(users) == 1 else None
        return match

    @staticmethod
    def _parse_due_date(raw: str) -> datetime | Literal["clear"] | None:
        """Natural-language due dates: today/tomorrow/weekday/next week/ISO."""
        from datetime import timedelta

        raw = raw.strip().lower()
        today = datetime.now().astimezone().replace(hour=18, minute=0, second=0, microsecond=0)
        weekdays = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
        if raw in ("clear", "none", "remove"):
            return "clear"
        if raw in ("today",):
            return today
        if raw in ("tomorrow", "tmr"):
            return today + timedelta(days=1)
        if raw in ("next week", "next-week"):
            return today + timedelta(days=7)
        for i, day in enumerate(weekdays):
            if raw in (day, f"next {day}"):
                delta = (i - today.weekday()) % 7 or 7
                return today + timedelta(days=delta)
        try:
            dt = datetime.fromisoformat(raw)
            return dt if dt.tzinfo else dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
        except ValueError:
            return None
