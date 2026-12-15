"""Topic field-update endpoints — status and description (part of TopicController)."""

from __future__ import annotations

import contextlib
from typing import Annotated
from uuid import UUID

from litestar import patch
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException
from litestar.params import Parameter
from sqlalchemy import select

from app.db import models as m
from app.domain.dms.services import DirectMessageService
from app.domain.notes.services import NOTE_NOT_A_TASK_MESSAGE
from app.domain.notifications.services import NotificationService
from app.domain.topics.controllers._shared import _topic_payload, with_tag_names
from app.domain.topics.schemas import TopicResponse
from app.domain.topics.services import SIMPLE_NOT_A_TASK_MESSAGE, TopicService


class TopicUpdateEndpoints:
    """Status/description PATCH endpoints, mixed into :class:`TopicController`."""

    @patch(operation_id="UpdateTopicStatus", path="/api/topics/{topic_id:uuid}/status")
    async def update_status(
        self,
        topic_service: TopicService,
        channels: ChannelsPlugin,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        data: dict,
    ) -> TopicResponse:
        """Update topic status."""
        # DM threads are participant-only — a stranger may not flip the
        # status of someone else's DM (404, same rule as update_topic).
        status_topic = await topic_service.get(topic_id)
        if getattr(status_topic, "topic_type", "task") == "dm" and not DirectMessageService.is_participant(
            status_topic, current_user.id
        ):
            raise HTTPException(status_code=404, detail="Topic not found")

        # Simple topics are chat threads — status is a task command and
        # simple topics never convert (unlike notes). Refuse outright.
        if getattr(status_topic, "topic_type", "task") == "simple":
            raise HTTPException(status_code=400, detail=SIMPLE_NOT_A_TASK_MESSAGE)

        # Notes: status is a task command → an in-stream note CONVERTS into
        # a task first (same stream); the self-note never converts.
        if getattr(status_topic, "topic_type", "task") == "note":
            from app.domain.notes.services import convert_note_to_task, is_self_note

            if is_self_note(status_topic):
                raise HTTPException(status_code=400, detail=NOTE_NOT_A_TASK_MESSAGE)
            conversion = await convert_note_to_task(status_topic)
            topic_service.repository.session.add(
                m.TaskActivity(
                    topic_id=str(topic_id),
                    user_id=str(current_user.id),
                    activity_type="field_update",
                    field_changed=conversion["field"],
                    old_value=conversion["old_value"],
                    new_value=conversion["new_value"],
                )
            )
            await topic_service.repository.session.commit()
            await topic_service.repository.session.refresh(status_topic)
            with contextlib.suppress(Exception):
                await channels.wait_published(
                    {
                        "type": "topic.updated",
                        "topic_id": str(topic_id),
                        "stream_id": str(status_topic.stream_id),
                        "field": "topic_type",
                        "old_value": conversion["old_value"],
                        "new_value": conversion["new_value"],
                        "updated_by": str(current_user.id),
                    },
                    f"topic:{topic_id}",
                )
                await channels.wait_published(
                    {
                        "type": "topic.updated",
                        "topic_id": str(topic_id),
                        "stream_id": str(status_topic.stream_id),
                        "field": "topic_type",
                        "old_value": conversion["old_value"],
                        "new_value": conversion["new_value"],
                        "updated_by": str(current_user.id),
                    },
                    f"stream:{status_topic.stream_id}",
                )

        # NOTE: no global normalize here — TopicService.update_status resolves
        # the value against the stream's vocabulary (custom workflows use
        # their own value set; global aliases still map).
        try:
            topic = await topic_service.update_status(
                topic_id, str(data.get("status") or ""), current_user.id, channels=channels
            )
        except ValueError as e:
            # Custom per-stream workflow rejected the value
            raise HTTPException(status_code=400, detail=str(e)) from e
        status = topic.status

        stream_id = str(topic.stream_id) if topic.stream_id else None
        event = {
            "type": "topic.status_changed",
            "topic_id": str(topic_id),
            "stream_id": stream_id,
            "old_status": data.get("old_status"),
            "new_status": status,
            "updated_by": str(current_user.id),
        }
        topic_payload = _topic_payload(topic_service, topic)
        if topic_payload is not None:
            event["topic"] = topic_payload

        await channels.wait_published(event, f"topic:{topic_id}")

        if stream_id:
            await channels.wait_published(event, f"stream:{stream_id}")

        # Notify reporter + assignee about the status change
        # (notifications must never break updates).
        with contextlib.suppress(Exception):
            notification_service = NotificationService(session=topic_service.repository.session)
            await notification_service.notify(
                channels,
                recipient_ids=[topic.reporter_id, topic.assignee_id],
                actor_id=current_user.id,
                type="topic_status_changed",
                title=f"{topic.subject} moved to {status}",
                resource_type="topic",
                resource_id=str(topic_id),
                topic_id=str(topic_id),
                stream_id=stream_id,
            )

        return with_tag_names(topic_service.to_schema(topic, schema_type=TopicResponse), topic)

    @patch(operation_id="UpdateTopicDescription", path="/api/topics/{topic_id:uuid}/description")
    async def update_description(
        self,
        topic_service: TopicService,
        channels: ChannelsPlugin,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        data: dict,
    ) -> TopicResponse:
        """Update topic description (first message content) with activity logging."""
        content = data.get("content")
        if not content:
            msg = "content is required"
            raise ValueError(msg)

        topic = await topic_service.get(topic_id)

        # Only the two participants may edit a DM's description — to anyone
        # else the thread does not exist (see update_topic). Same for
        # someone else's "Note to self".
        if getattr(topic, "topic_type", "task") == "dm" and not DirectMessageService.is_participant(
            topic, current_user.id
        ):
            raise HTTPException(status_code=404, detail="Topic not found")
        if getattr(topic, "topic_type", "task") == "note":
            from app.domain.notes.services import is_self_note

            if is_self_note(topic) and str(topic.reporter_id) != str(current_user.id):
                raise HTTPException(status_code=404, detail="Topic not found")

        if not topic.first_message_id:
            first_message = m.Message(
                topic_id=str(topic_id),
                sender_id=str(current_user.id),
                content=content,
                is_first_message=True,
            )
            topic_service.repository.session.add(first_message)
            await topic_service.repository.session.flush()
            # str is accepted by the UUID column at flush time (house pattern).
            topic.first_message_id = str(first_message.id)  # type: ignore[assignment]
            old_value = None
        else:
            result = await topic_service.repository.session.execute(
                select(m.Message).where(m.Message.id == topic.first_message_id)
            )
            first_message = result.scalar_one_or_none()
            old_value = first_message.content if first_message else None

            if first_message:
                first_message.content = content
            else:
                first_message = m.Message(
                    topic_id=str(topic_id),
                    sender_id=str(current_user.id),
                    content=content,
                    is_first_message=True,
                )
                topic_service.repository.session.add(first_message)
                # str is accepted by the UUID column at flush time (house pattern).
                topic.first_message_id = str(first_message.id)  # type: ignore[assignment]

        # The description composer's detached uploads (images/files pasted or
        # picked while editing) ride the save and are claimed onto the
        # description's first message — their raw URLs are in the markdown.
        # Claim failures must never break the description save.
        attachment_ids = data.get("attachment_ids") or []
        if attachment_ids and first_message is not None:
            with contextlib.suppress(Exception):
                from app.domain.files.services import AttachmentService

                await AttachmentService(session=topic_service.repository.session).bind_attachments(
                    attachment_ids, message_id=first_message.id
                )

        await topic_service.repository.session.commit()
        await topic_service.repository.session.refresh(topic)

        activity = m.TaskActivity(
            topic_id=str(topic_id),
            user_id=str(current_user.id),
            activity_type="description_change",
            field_changed="description",
            old_value=str(old_value) if old_value is not None else None,
            new_value=str(content),
            message_id=str(topic.first_message_id),
        )
        topic_service.repository.session.add(activity)
        await topic_service.repository.session.commit()

        # Broadcast so other clients (sidebar, open topic pages) stay in sync
        # (events must never break the request).
        with contextlib.suppress(Exception):
            stream_id = str(topic.stream_id) if topic.stream_id else None
            topic_payload = _topic_payload(topic_service, topic)
            event_data: dict[str, object] = {
                "type": "topic.updated",
                "topic_id": str(topic_id),
                "stream_id": stream_id,
                "field": "description",
                "updated_by": str(current_user.id),
            }
            if topic_payload is not None:
                event_data["topic"] = topic_payload
            await channels.wait_published(event_data, f"topic:{topic_id}")
            if stream_id:
                await channels.wait_published(event_data, f"stream:{stream_id}")

        # The description IS the doc's first message — emit message.edited so
        # every open chat (including other clients) updates its content live,
        # exactly like the message edit endpoint does.
        # (events must never break the request)
        if topic.first_message_id and first_message is not None:
            with contextlib.suppress(Exception):
                from app.domain.messages.controllers import _message_event_payload

                edited_event = {
                    "type": "message.edited",
                    "message_id": str(topic.first_message_id),
                    "topic_id": str(topic_id),
                    "stream_id": stream_id,
                    "sender_id": str(current_user.id),
                    "content": content,
                }
                # payload WITH attachments — chat upserts replace the local
                # row wholesale; a bare payload blanks its attachments
                message_payload = await _message_event_payload(first_message, topic_service)
                if message_payload is not None:
                    edited_event["message"] = message_payload
                    edited_event["attachments"] = message_payload.get("attachments", [])
                await channels.wait_published(edited_event, f"topic:{topic_id}")
                if stream_id:
                    await channels.wait_published(edited_event, f"stream:{stream_id}")

        # F5: doc bodies carry [[topic refs]] — sync on every description edit
        # (ref sync must never break saves).
        if getattr(topic, "topic_type", "task") == "doc":
            with contextlib.suppress(Exception):
                from app.domain.docs.services import DocService

                doc_service = DocService(session=topic_service.repository.session)
                ref_result = await doc_service.sync_refs(topic_id, content, actor_id=current_user.id)
                if ref_result["added"] or ref_result["removed"]:
                    await channels.wait_published(
                        {"type": "doc.refs.updated", "doc_id": str(topic_id), **ref_result},
                        f"topic:{topic_id}",
                    )

        return with_tag_names(topic_service.to_schema(topic, schema_type=TopicResponse), topic)
