"""Message CRUD + realtime fan-out endpoints — the registered
:class:`MessageController`.

The controller carries the service dependency wiring and inherits the
reaction, saved/pins and search endpoint groups from the sibling mixin
modules (route paths and operation_ids are unchanged).
"""

from __future__ import annotations

import contextlib
import logging
from typing import TYPE_CHECKING, Annotated, Any
from uuid import UUID

import msgspec
from advanced_alchemy.filters import LimitOffset
from advanced_alchemy.service.pagination import OffsetPagination
from litestar import Controller, delete, get, post, put
from litestar.channels import ChannelsPlugin
from litestar.enums import RequestEncodingType
from litestar.exceptions import HTTPException
from litestar.params import Body, Dependency

from app.db import models as m
from app.domain.dms.services import DirectMessageService
from app.domain.messages.controllers._pins import MessageSavedPinsEndpoints
from app.domain.messages.controllers._reactions import MessageReactionsEndpoints
from app.domain.messages.controllers._search import MessageSearchEndpoints
from app.domain.messages.controllers._shared import _attachments_map, _message_event_payload
from app.domain.messages.schemas import MessageCreate, MessageResponse
from app.domain.messages.services import MessageService
from app.domain.notifications.services import NotificationService
from app.lib.deps import create_service_dependencies
from app.lib.utils.slash_commands import parse_slash_command

if TYPE_CHECKING:
    from advanced_alchemy.filters import FilterTypes


class CommandExecute(msgspec.Struct):
    """Omnibar slash-command execution payload."""

    content: str
    topic_id: UUID | None = None
    stream_id: UUID | None = None


# Same logger channel as before the module split — log filtering by name
# is unchanged.
logger = logging.getLogger("app.domain.messages.controllers")


async def _dm_custom_bot_id(session: Any, topic: Any) -> str | None:
    """The custom bot config id when a DM's peer is one (2026-10)."""
    if topic is None:
        return None
    from sqlalchemy import select as _select

    from app.db import models as _m

    peer_ids = {str(topic.reporter_id), str(topic.assignee_id)}
    rows = (
        await session.execute(
            _select(_m.CustomBot.id).where(_m.CustomBot.user_id.in_(peer_ids))
        )
    ).scalars().all()
    for bot_id in rows:
        return str(bot_id)  # one bot per user (unique user_id)
    return None


async def _mentioned_custom_bot_ids(session: Any, mentions: list[Any]) -> list[str]:
    """Config ids of custom bots @mentioned in a message (order kept)."""
    from sqlalchemy import select as _select

    from app.db import models as _m

    target_ids = [m.target_id for m in mentions if m.mention_type == "user"]
    if not target_ids:
        return []
    rows = (
        await session.execute(
            _select(_m.CustomBot).where(_m.CustomBot.user_id.in_(target_ids))
        )
    ).scalars().all()
    by_user = {str(b.user_id): str(b.id) for b in rows}
    out: list[str] = []
    for m in mentions:
        if m.mention_type == "user":
            bot_id = by_user.get(str(m.target_id))
            if bot_id and bot_id not in out:
                out.append(bot_id)
    return out


class MessageController(
    Controller,
    MessageSavedPinsEndpoints,
    MessageSearchEndpoints,
    MessageReactionsEndpoints,
):
    """Controller for message operations."""

    path = "/api/messages"
    dependencies = {
        **create_service_dependencies(
            MessageService,
            key="message_service",
            # Message relationships are selectin-loaded on the model.
            load=[],
            filters={
                "created_at": True,  # enables createdBefore/createdAfter cursors
                "pagination_type": "limit_offset",
                "pagination_size": 50,
            },
        ),
    }

    @get("/{message_id:uuid}")
    async def get_message(
        self,
        message_id: UUID,
        message_service: MessageService,
        current_user: m.User,
    ) -> MessageResponse:
        """Get a message by ID."""
        message = await message_service.get(message_id)
        # Same rule as every other message surface: a stranger must not be
        # able to read a DM (or private-stream) message by guessing its id —
        # 404, so the response reveals nothing about the message.
        topic = await message_service._get_topic(str(message.topic_id))
        if not await self._topic_visible(message_service, topic, current_user):
            raise HTTPException(status_code=404, detail="Message not found")
        # Attachments ride this response too: clients upsert the fetched row
        # over their local copy keyed by id — an attachments-less payload
        # would blank attachment-only messages (pins, deep links, refetches).
        response = MessageResponse.from_orm(message)
        att_map = await _attachments_map(message_service, [message])
        response.attachments = att_map.get(str(message.id), [])
        return response

    @get(operation_id="ListTopicMessages", path="/topics/{topic_id:uuid}")
    async def list_messages(
        self,
        topic_id: UUID,
        message_service: MessageService,
        filters: Annotated[list[FilterTypes], Dependency(skip_validation=True)],
        current_user: m.User,
    ) -> OffsetPagination[MessageResponse]:
        """List messages for a topic, paginated newest-first.

        Uses the framework's built-in filter dependencies:
        ``currentPage``/``pageSize`` select the page, and ``createdBefore``
        acts as a cursor for loading older messages while new ones stream in.
        """
        # DMs are hidden channels — non-participants cannot read them.
        dm_topic = await message_service._get_topic(str(topic_id))
        if dm_topic is not None and not DirectMessageService.is_participant(dm_topic, current_user.id):
            raise HTTPException(status_code=404, detail="Topic not found")

        results, total = await message_service.list_and_count_for_topic(topic_id, *filters)

        limit = 50
        offset = 0
        for f in filters:
            if isinstance(f, LimitOffset):
                limit = f.limit
                offset = f.offset

        responses = [MessageResponse.from_orm(msg) for msg in results]
        attachments_map = await _attachments_map(message_service, results)
        for resp in responses:
            resp.attachments = attachments_map.get(resp.id, [])

        return OffsetPagination(
            items=responses,
            limit=limit,
            offset=offset,
            total=total,
        )

    @post("/topics/{topic_id:uuid}")
    async def create_message(
        self,
        topic_id: UUID,
        channels: ChannelsPlugin,
        message_service: MessageService,
        data: MessageCreate,
        current_user: m.User,
        stream_id: str | None = None,  # Accept stream_id from client payload
    ) -> MessageResponse:
        """Create a new message."""
        data.topic_id = str(topic_id)

        # DMs are hidden channels — only the two participants may post.
        dm_topic = await message_service._get_topic(str(topic_id))
        if dm_topic is not None and not DirectMessageService.is_participant(dm_topic, current_user.id):
            raise HTTPException(status_code=404, detail="Topic not found")
        is_dm = getattr(dm_topic, "topic_type", "task") == "dm" if dm_topic else False

        # DM policy (org-wide switch, or a member's team switching allow_dms
        # off): writing into a thread that a switch has since closed is
        # refused with a readable reason. Reading is deliberately still open
        # to the two participants — a policy flip must never hide a
        # conversation from the people who wrote it.
        if is_dm and dm_topic is not None:
            from app.domain.dms.policy import enforce_dm_post_allowed

            await enforce_dm_post_allowed(message_service.repository.session, current_user, dm_topic)
        elif dm_topic is not None and getattr(dm_topic, "stream_id", None) is not None:
            # Stream moderation (2026-12): a muted/timed-out or banned user
            # cannot post in the stream. Reading stays open (house rule).
            from app.domain.moderation.policy import enforce_stream_post_allowed

            await enforce_stream_post_allowed(
                message_service.repository.session, current_user, dm_topic.stream_id
            )

        message = await message_service.create(data, current_user.id, channels)

        # Use stream_id from client payload, or fetch from topic if not provided
        if not stream_id:
            topic = await message_service._get_topic(str(topic_id))
            stream_id = str(topic.stream_id) if topic else None

        # Publish directly to channels using wait_published
        message_payload = await _message_event_payload(message, message_service)
        event = {
            "type": "message.created",
            "message_id": str(message.id),
            "topic_id": str(topic_id),
            "stream_id": stream_id,
            # DM marker: the sound layer routes DM pings through the
            # `dm.message` personal-channel event instead (own cue), so
            # the topic-channel copy must identify itself.
            "is_dm": dm_topic is not None and getattr(dm_topic, "topic_type", "task") == "dm",
            "sender_id": str(current_user.id),
            "content": data.content,
            "is_first_message": data.is_first_message,
        }
        if message_payload is not None:
            event["message"] = message_payload
            # F4: include claimed attachments in the broadcast
            event["attachments"] = message_payload.get("attachments", [])

        await channels.wait_published(event, f"topic:{topic_id}")

        # DM traffic never touches stream channels — the lobby and stream
        # listeners must not see private conversations.
        dm_topic_type = getattr(dm_topic, "topic_type", "task") if dm_topic else "task"
        if stream_id and dm_topic_type != "dm":
            await channels.wait_published(event, f"stream:{stream_id}")

        # DM side-channel: ping both participants' personal user channels so
        # their sidebar DM list/badges update even with the thread closed.
        # Dedicated event type — an open thread's socket is on topic:{id}
        # AND user:{id}; message.created must not arrive twice.
        if dm_topic_type == "dm":
            from app.domain.dms.services import publish_dm_message

            await publish_dm_message(
                channels,
                dm_topic,
                message,
                sender_name=current_user.name,
                # the reopen-on-message tombstone clear rides this session
                session=message_service.repository.session,
            )

        # zulip-compat event queues (best-effort, no-op when none registered)
        with contextlib.suppress(Exception):  # compat fanout must never break chat
            from app.domain.webhooks.zulip_api import publish_message_event

            zulip_topic = dm_topic if dm_topic is not None else message.topic
            if zulip_topic is not None:
                await publish_message_event(message_service.repository.session, message, zulip_topic, current_user)

        # Notify participants (reporter + assignee) about the new message,
        # then any @mentioned users (and members of @mentioned teams).
        try:
            topic = dm_topic if dm_topic is not None else await message_service._get_topic(str(topic_id))
            notification_service = NotificationService(session=message_service.repository.session)
            if topic is not None:
                # ⚠️ A DM topic's subject is the sorted uuid pair (dm_subject)
                # — never surface it. Per-recipient human titles: the actor
                # is the sender and the only recipient is the peer, so
                # "from <sender>" is correct for everyone who receives it.
                if is_dm:
                    message_title = f"New message from {current_user.name or current_user.email}"
                else:
                    message_title = f"New message in {topic.subject}"
                await notification_service.notify(
                    channels,
                    recipient_ids=[topic.reporter_id, topic.assignee_id],
                    actor_id=current_user.id,
                    type="message_new",
                    title=message_title,
                    body=data.content[:200] if data.content else None,
                    resource_type="topic",
                    resource_id=str(topic_id),
                    topic_id=str(topic_id),
                    stream_id=stream_id,
                )

            from app.lib.mentions import parse_mentions, resolve_mention_user_ids

            mentions = parse_mentions(data.content or "")
            if mentions:
                resolved = await resolve_mention_user_ids(message_service.repository.session, mentions)
                if resolved.user_ids:
                    mention_title = f"{current_user.name or current_user.email} " + (
                        "mentioned you in a direct message"
                        if is_dm
                        else f"mentioned you in {topic.subject if topic else 'a topic'}"
                    )
                    # notify takes the wider id union; list is invariant, so
                    # widen into a fresh list (notify only reads it).
                    mention_recipients: list[UUID | str | None] = []
                    mention_recipients.extend(resolved.user_ids)
                    await notification_service.notify(
                        channels,
                        recipient_ids=mention_recipients,
                        actor_id=current_user.id,
                        type="mention",
                        title=mention_title,
                        body=data.content[:200] if data.content else None,
                        resource_type="topic",
                        resource_id=str(topic_id),
                        topic_id=str(topic_id),
                        stream_id=stream_id,
                        actor_name=current_user.name or current_user.email,
                    )

            # ── reply notifications (2026-11) ────────────────────────
            # A `>>shortid` ref IS a reply (4chan-style, chat-refs.ts):
            # the owner of every referenced message gets a `reply` bell —
            # the replier themself and bot accounts are skipped inside
            # notify(). No refs in the body ⇒ zero extra queries.
            from app.domain.notifications.replies import notify_reply_owners

            await notify_reply_owners(
                message_service.repository.session,
                channels,
                topic=topic,
                reply_message=message,
                actor=current_user,
                stream_id=stream_id,
                is_dm=is_dm,
            )

            # ── Sprinty agentic hook ─────────────────────────────────
            # DMs with Sprinty: every message is addressed to the agent —
            # no @mention required. CUSTOM bots (2026-10) run the same way
            # when the DM's peer is one of them.
            dm_with_sprinty = False
            custom_dm_bot_id: str | None = None
            if is_dm and topic is not None:
                from app.domain.bots.services import BotService as _BotService

                _bot_service = _BotService(session=message_service.repository.session)
                _sprinty = await _bot_service.sprinty()
                dm_with_sprinty = str(_sprinty.id) in {
                    str(topic.reporter_id),
                    str(topic.assignee_id),
                }
                if not dm_with_sprinty:
                    custom_dm_bot_id = await _dm_custom_bot_id(
                        message_service.repository.session, topic
                    )
                if dm_with_sprinty:
                    # A pure /schedule command runs deterministically in
                    # MessageService.create — dispatching the agent too
                    # would schedule twice (the model would call its own
                    # schedule tool on the same raw text).
                    from app.lib.utils.slash_commands import parse_slash_command as _parse_slash

                    parsed_command = _parse_slash(data.content or "")
                    if parsed_command is None or not str(parsed_command.command_type).startswith("schedule"):
                        from app.domain.bots.agent.service import dispatch_sprinty_mention

                        dispatch_sprinty_mention(
                            topic_id=str(topic_id),
                            requester_id=str(current_user.id),
                            requester_name=(current_user.name or current_user.email or "there"),
                            requester_is_admin=bool(current_user.is_superuser),
                            content=data.content,
                            channels=channels,
                            message_id=str(message.id),
                            # Asked-from scoping (2026-10): the quick-add capture
                            # bar's Sprinty mode sends the stream it sits on so
                            # the agent's stream-scoped tools default there.
                            context_stream_id=data.context_stream_id,
                        )

            # ── custom-bot DM dispatch (2026-10) ─────────────────────
            if custom_dm_bot_id:
                from app.domain.bots.agent.service import dispatch_custom_bot_mention

                dispatch_custom_bot_mention(
                    custom_bot_id=custom_dm_bot_id,
                    topic_id=str(topic_id),
                    requester_id=str(current_user.id),
                    requester_name=(current_user.name or current_user.email or "there"),
                    requester_is_admin=bool(current_user.is_superuser),
                    content=data.content,
                    channels=channels,
                    message_id=str(message.id),
                    context_stream_id=data.context_stream_id,
                )

            # Bots are inactive accounts, so resolve_mention_user_ids skips
            # them — check the raw mention targets for the Sprinty user id.
            # (In a Sprinty DM the agent already ran — never double-dispatch.)
            if mentions and not dm_with_sprinty:
                from app.domain.bots.agent.service import dispatch_sprinty_mention
                from app.domain.bots.services import BotService

                bot_service = BotService(session=message_service.repository.session)
                sprinty_user = await bot_service.sprinty()
                if any(mention.mention_type == "user" and mention.target_id == sprinty_user.id for mention in mentions):
                    dispatch_sprinty_mention(
                        topic_id=str(topic_id),
                        requester_id=str(current_user.id),
                        requester_name=(current_user.name or current_user.email or "there"),
                        requester_is_admin=bool(current_user.is_superuser),
                        content=data.content,
                        channels=channels,
                        message_id=str(message.id),
                    )

                # CUSTOM bot mentions (2026-10): an @mention of a custom
                # bot's user id starts that bot's own agent run.
                mentioned_bot_ids = await _mentioned_custom_bot_ids(
                    message_service.repository.session, mentions
                )
                for bot_id in mentioned_bot_ids[:1]:  # one run per message
                    from app.domain.bots.agent.service import dispatch_custom_bot_mention

                    dispatch_custom_bot_mention(
                        custom_bot_id=bot_id,
                        topic_id=str(topic_id),
                        requester_id=str(current_user.id),
                        requester_name=(current_user.name or current_user.email or "there"),
                        requester_is_admin=bool(current_user.is_superuser),
                        content=data.content,
                        channels=channels,
                        message_id=str(message.id),
                    )
        except Exception:
            logger.exception("Failed to create message notifications")

        # The post response and the event must agree — claimed attachments
        # ride both, or the realtime copy blanks the row that just showed them.
        response = MessageResponse.from_orm(message)
        response.attachments = (message_payload or {}).get("attachments", [])
        return response

    @post(operation_id="ExecuteCommand", path="/commands")
    async def execute_command(
        self,
        channels: ChannelsPlugin,
        message_service: MessageService,
        data: CommandExecute,
        current_user: m.User,
    ) -> dict:
        """Run a slash command from the omnibar/command palette.

        Context-aware: pass ``topic_id`` for task commands (topic page) or
        ``stream_id`` for project commands (stream/dashboard). Returns the
        result text; realtime events broadcast exactly like the chat path.
        """
        command = parse_slash_command(data.content)
        if command is None:
            return {
                "ok": False,
                "result": "Unknown command — type /help for the full list",
            }

        topic = None
        stream_id = str(data.stream_id) if data.stream_id else None
        if data.topic_id:
            topic = await message_service._get_topic(str(data.topic_id))
            if topic is not None:
                # F7 v3: the (lobby) topic is plain chat — task commands don't
                # apply. /schedule is the exception: scheduling a send into
                # the lobby conversation is exactly its purpose.
                if (
                    getattr(topic, "topic_type", "task") == "lobby"
                    and not str(getattr(command, "command_type", "")).startswith("schedule")
                ):
                    return {
                        "ok": False,
                        "result": "The (lobby) topic is plain stream chat — task commands do not apply here.",
                    }
                stream_id = str(topic.stream_id)

        result = await message_service.execute_command(
            command,
            sender_id=str(current_user.id),
            channels=channels,
            topic=topic,
            stream_id=stream_id,
            post_result=False,
        )
        return {"ok": True, "result": result or "Done"}

    @put("/{message_id:uuid}")
    async def update_message(
        self,
        message_id: UUID,
        channels: ChannelsPlugin,
        message_service: MessageService,
        current_user: m.User,
        data: dict = Body(title="Message Update", media_type=RequestEncodingType.JSON),
    ) -> MessageResponse:
        """Update a message."""
        content = data.get("content")
        if not content:
            msg = "content is required"
            raise ValueError(msg)

        message = await message_service.get(message_id)
        if str(message.sender_id) != str(current_user.id) and not current_user.is_superuser:
            raise HTTPException(
                status_code=403,
                detail="You can only edit your own messages",
            )

        message = await message_service.update(message_id, content)
        topic = await message_service._get_topic(str(message.topic_id))
        if topic is not None and not DirectMessageService.is_participant(topic, current_user.id):
            raise HTTPException(status_code=404, detail="Message not found")
        stream_id = str(topic.stream_id) if topic else None

        event = {
            "type": "message.edited",
            "message_id": str(message_id),
            "topic_id": str(message.topic_id),
            "stream_id": stream_id,
            "sender_id": str(message.sender_id),
            "content": content,
        }
        message_payload = await _message_event_payload(message, message_service)
        if message_payload is not None:
            event["message"] = message_payload
            event["attachments"] = message_payload.get("attachments", [])

        await channels.wait_published(event, f"topic:{message.topic_id}")

        # DM traffic never touches stream channels
        if stream_id and getattr(topic, "topic_type", "task") != "dm":
            await channels.wait_published(event, f"stream:{stream_id}")

        response = MessageResponse.from_orm(message)
        response.attachments = (message_payload or {}).get("attachments", [])
        return response

    @post(operation_id="MoveMessage", path="/{message_id:uuid}/move")
    async def move_message(
        self,
        message_id: UUID,
        channels: ChannelsPlugin,
        message_service: MessageService,
        current_user: m.User,
        data: dict = Body(title="Message Move", media_type=RequestEncodingType.JSON),
    ) -> MessageResponse:
        """Move a chat message to another topic (any type, across streams).

        Body: snake_case ``topic_id``. The service enforces 404 (missing/
        deleted/invisible — DM house style, never leak existence), 403
        (only the sender or a superuser) and 400 (anchored first messages,
        system anchors, same-topic no-ops). Both sides hear about it:
        ``message.moved`` fans out to the source and target topic channels
        always, and to the stream channels whenever that side's topic is
        NOT a DM (DM traffic never touches stream channels).
        """
        topic_id = data.get("topic_id")
        if not topic_id:
            msg = "topic_id is required"
            raise ValueError(msg)

        result = await message_service.move_message(
            message_id=message_id,
            target_topic_id=UUID(str(topic_id)),
            requester_id=current_user.id,
            is_superuser=current_user.is_superuser,
        )
        message, source, target = result.message, result.source, result.target

        # Serialize BEFORE publishing — same batch loader as update_message,
        # so the realtime copy carries the attachments and cannot blank a row.
        message_payload = await _message_event_payload(message, message_service)
        event: dict[str, Any] = {
            "type": "message.moved",
            "message_id": str(message.id),
            "from_topic_id": str(source.id),
            "to_topic_id": str(target.id),
            "from_stream_id": str(source.stream_id) if source.stream_id else None,
            "to_stream_id": str(target.stream_id) if target.stream_id else None,
        }
        if message_payload is not None:
            event["message"] = message_payload

        await channels.wait_published(event, f"topic:{source.id}")
        await channels.wait_published(event, f"topic:{target.id}")

        # Stream channels: only sides that are NOT DMs and actually have a
        # stream; a same-stream move publishes ONCE (dedupe by id).
        published_streams: set[str] = set()
        for side in (source, target):
            side_stream = str(side.stream_id) if side.stream_id else None
            if not side_stream or getattr(side, "topic_type", "task") == "dm" or side_stream in published_streams:
                continue
            published_streams.add(side_stream)
            await channels.wait_published(event, f"stream:{side_stream}")

        response = MessageResponse.from_orm(message)
        response.attachments = (message_payload or {}).get("attachments", [])
        return response

    @delete("/{message_id:uuid}")
    async def delete_message(
        self,
        message_id: UUID,
        channels: ChannelsPlugin,
        message_service: MessageService,
        current_user: m.User,
    ) -> None:
        """Soft delete a message."""
        message = await message_service.get(message_id)
        if str(message.sender_id) != str(current_user.id) and not current_user.is_superuser:
            raise HTTPException(
                status_code=403,
                detail="You can only delete your own messages",
            )
        topic = await message_service._get_topic(str(message.topic_id))
        if topic is not None and not DirectMessageService.is_participant(topic, current_user.id):
            raise HTTPException(status_code=404, detail="Message not found")
        stream_id = str(topic.stream_id) if topic else None

        await channels.wait_published(
            {
                "type": "message.deleted",
                "message_id": str(message_id),
                "topic_id": str(message.topic_id),
                "stream_id": None if getattr(topic, "topic_type", "task") == "dm" else stream_id,
            },
            f"topic:{message.topic_id}",
        )

        if stream_id and getattr(topic, "topic_type", "task") != "dm":
            await channels.wait_published(
                {
                    "type": "message.deleted",
                    "message_id": str(message_id),
                    "topic_id": str(message.topic_id),
                    "stream_id": stream_id,
                },
                f"stream:{stream_id}",
            )

        await message_service.delete(message_id)
