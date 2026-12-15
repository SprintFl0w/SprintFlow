"""Stream pin controllers (F3): pinned bar CRUD + reorder."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from litestar import Controller, delete, get, patch, post
from litestar.channels import ChannelsPlugin
from litestar.exceptions import HTTPException
from litestar.params import Parameter

from app.db import models as m
from app.domain.streams.deps import provide_pin_service
from app.domain.streams.services.pins import StreamPinError, StreamPinService


class StreamPinController(Controller):
    """Endpoints backing the stream pinned bar."""

    tags = ["Streams"]
    dependencies = {"pin_service": provide_pin_service}

    async def _accessible_stream(
        self,
        pin_service: StreamPinService,
        current_user: m.User,
        stream_id: UUID,
    ) -> m.Stream:
        """Stream the caller may see, else 404.

        Pin labels carry message content snippets and topic subjects, so the
        bar is no more readable than the stream it belongs to.
        """
        from app.domain.streams.guards import user_can_access_stream

        session = pin_service.repository.session
        # the AA repository attribute is untyped to mypy — pin the row type here
        stream: m.Stream | None = await session.get(m.Stream, str(stream_id))
        if stream is None or not await user_can_access_stream(session, current_user, stream):
            raise HTTPException(status_code=404, detail="Stream not found")
        return stream

    @get(operation_id="ListStreamPins", path="/api/streams/{stream_id:uuid}/pins")
    async def list_pins(
        self,
        pin_service: StreamPinService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
    ) -> list[dict]:
        """Pins for the stream in display order."""
        await self._accessible_stream(pin_service, current_user, stream_id)
        return await pin_service.list_for_stream(stream_id)

    @get(operation_id="ListStreamPinnedItems", path="/api/streams/{stream_id:uuid}/pinned-items")
    async def list_pinned_items(
        self,
        pin_service: StreamPinService,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        topic_id: Annotated[
            UUID | None,
            Parameter(title="Topic ID", description="Current topic; required to scope DMs"),
        ] = None,
    ) -> list[dict]:
        """Everything pinned in the stream — the bar shown on every topic.

        Stream pins (topics/docs/lobby messages) first in display order, then
        the topics' pinned messages. Inside the hidden DM host container the
        message half is limited to ``topic_id`` and only for its participants.
        """
        stream = await self._accessible_stream(pin_service, current_user, stream_id)
        return await pin_service.list_pinned_items(stream, current_user, topic_id)

    @post(operation_id="CreateStreamPin", path="/api/streams/{stream_id:uuid}/pins")
    async def create_pin(
        self,
        pin_service: StreamPinService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: dict,
    ) -> dict:
        """Pin a message or topic to the stream.

        Body: ``{"message_id": "..."} `` or ``{"topic_id": "...", "label": "..."}``.
        """
        await self._accessible_stream(pin_service, current_user, stream_id)
        try:
            pin = await pin_service.pin(
                stream_id=stream_id,
                pinned_by=current_user.id,
                message_id=UUID(data["message_id"]) if data.get("message_id") else None,
                topic_id=UUID(data["topic_id"]) if data.get("topic_id") else None,
                label=data.get("label"),
            )
        except StreamPinError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        event = {"type": "pin.created", "stream_id": str(stream_id), "pin_id": str(pin.id)}
        await channels.wait_published(event, f"stream:{stream_id}")
        pins = await pin_service.list_for_stream(stream_id)
        return next(p for p in pins if p["id"] == str(pin.id))

    @delete(operation_id="DeleteStreamPin", path="/api/pins/{pin_id:uuid}")
    async def delete_pin(
        self,
        pin_service: StreamPinService,
        channels: ChannelsPlugin,
        current_user: m.User,
        pin_id: Annotated[UUID, Parameter(title="Pin ID")],
    ) -> None:
        """Unpin (positions compact automatically)."""
        try:
            pin = await pin_service.get(pin_id)
            stream_id = pin.stream_id
        except Exception as e:
            raise HTTPException(status_code=404, detail="Pin not found") from e
        await self._accessible_stream(pin_service, current_user, UUID(str(stream_id)))

        await pin_service.unpin(pin_id)
        await channels.wait_published(
            {"type": "pin.removed", "stream_id": str(stream_id), "pin_id": str(pin_id)},
            f"stream:{stream_id}",
        )

    @patch(operation_id="ReorderStreamPins", path="/api/streams/{stream_id:uuid}/pins/order")
    async def reorder_pins(
        self,
        pin_service: StreamPinService,
        channels: ChannelsPlugin,
        current_user: m.User,
        stream_id: Annotated[UUID, Parameter(title="Stream ID")],
        data: dict,
    ) -> list[dict]:
        """Set the full pin order: ``{"ordered_pin_ids": ["...", "..."]}``."""
        await self._accessible_stream(pin_service, current_user, stream_id)
        try:
            await pin_service.reorder(
                stream_id,
                [UUID(pid) for pid in data.get("ordered_pin_ids", [])],
            )
        except StreamPinError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

        await channels.wait_published(
            {"type": "pin.reordered", "stream_id": str(stream_id)},
            f"stream:{stream_id}",
        )
        return await pin_service.list_for_stream(stream_id)
