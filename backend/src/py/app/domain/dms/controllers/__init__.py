"""Direct message controllers."""

from __future__ import annotations

from typing import Annotated
from uuid import UUID

from litestar import Controller, delete, get, post
from litestar.channels import ChannelsPlugin
from litestar.di import Provide
from litestar.exceptions import HTTPException
from litestar.params import Parameter
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.domain.dms.deps import provide_direct_message_service
from app.domain.dms.policy import decide_dm, decide_dm_by_id
from app.domain.dms.services import DirectMessageService


class DirectMessageController(Controller):
    """Open and list private one-to-one conversations."""

    tags = ["Direct Messages"]
    path = "/api/dms"
    dependencies = {
        "dm_service": Provide(provide_direct_message_service),
    }

    @get(operation_id="GetDmPolicy", path="/policy")
    async def get_policy(
        self,
        db_session: AsyncSession,
        current_user: m.User,
    ) -> dict:
        """Whether the caller may use direct messages right now.

        The same evaluation the write endpoints enforce (`policy.decide_dm`),
        exposed so the UI can hide DM affordances instead of letting people
        walk into a 403. A thread that predates a policy flip stays readable,
        so this answers "may I use DMs", not "may I read what I already have".
        """
        decision = await decide_dm(db_session, current_user)
        return decision.as_dict()

    @post(operation_id="OpenDirectMessage", path="/{other_user_id:uuid}")
    async def open_dm(
        self,
        dm_service: DirectMessageService,
        channels: ChannelsPlugin,
        current_user: m.User,
        db_session: AsyncSession,
        other_user_id: Annotated[UUID, Parameter(title="Other User ID")],
    ) -> dict:
        """Find-or-create the DM thread between the caller and another user.

        Bots are valid targets — DMing Sprinty opens the assistant thread.
        Refused (403) when the org-wide or team DM policy blocks the pair;
        a thread that already exists can still be OPENED (returning it), only
        posting is blocked, so flipping a switch never locks people out of
        their own history.
        """
        if str(other_user_id) == str(current_user.id):
            raise HTTPException(status_code=400, detail="You cannot DM yourself.")

        decision = await decide_dm_by_id(db_session, current_user, other_user_id)
        if not decision.allowed:
            existing = await dm_service.find_existing(current_user.id, other_user_id)
            if existing is None:
                # detail stays verbatim (may be None — Litestar substitutes its
                # own default title); UIs read `title || detail`.
                raise HTTPException(status_code=403, detail=decision.reason)  # type: ignore[arg-type]

        try:
            topic, created = await dm_service.find_or_create(current_user.id, other_user_id, channels=channels)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

        # Explicit re-open intent: opening an EXISTING pair clears the
        # caller's close/delete tombstones — the escape hatch that keeps
        # "delete for me" reversible (reading is never revoked anyway).
        if not created:
            await dm_service.clear_user_state(topic.id, current_user.id)

        return {
            "topic_id": str(topic.id),
            "stream_id": str(topic.stream_id),
            "created": created,
            "other_user_id": str(other_user_id),
        }

    @get(operation_id="GetDmActivity", path="/{topic_id:uuid}/activity")
    async def get_dm_activity(
        self,
        dm_service: DirectMessageService,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        page_size: Annotated[int, Parameter(query="pageSize", ge=1, le=200)] = 50,
        current_page: Annotated[int, Parameter(query="currentPage", ge=1)] = 1,
    ) -> dict:
        """Merged activity feed for ONE direct message (participants only).

        Chat messages + thread transitions, newest first — the same wire
        shape as the stream lobby feed, so the right panel renders both
        with one component. Strangers read 404 (confirming existence is a
        leak).
        """
        try:
            return await dm_service.activity_for_user(
                topic_id,
                current_user.id,
                page_size=page_size,
                current_page=current_page,
            )
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    @post(operation_id="CloseDirectMessage", path="/{topic_id:uuid}/close")
    async def close_dm(
        self,
        dm_service: DirectMessageService,
        channels: ChannelsPlugin,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
    ) -> dict:
        """Close the thread for the CALLER (Slack-style hide).

        The thread leaves the caller's sidebar and reopens automatically
        when anyone posts into it. The peer is unaffected; reading is never
        revoked. Strangers read 404.
        """
        try:
            topic = await dm_service.close_for_user(topic_id, current_user.id, channels=channels)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e
        return {
            "topic_id": str(topic.id),
            "closed": True,
            "reopens_on_message": True,
        }

    @delete(operation_id="DeleteDirectMessage", path="/{topic_id:uuid}", status_code=200)
    async def delete_dm(
        self,
        dm_service: DirectMessageService,
        channels: ChannelsPlugin,
        current_user: m.User,
        topic_id: Annotated[UUID, Parameter(title="Topic ID")],
        # ⚠️ NOT "scope" — a reserved Litestar handler parameter name (the
        # ASGI scope dict is injected under it; the ?view=all calls gotcha).
        mode: Annotated[str, Parameter(query="mode")] = "all",
    ) -> dict:
        """Delete a whole direct-message conversation.

        ``mode=all`` (default) hard-deletes the thread and every message
        for BOTH participants; ``mode=me`` hides it only for the caller
        (a sticky tombstone — it reappears only if they explicitly open
        the thread again). Both are participant-gated; strangers read 404.
        """
        if mode not in ("me", "all"):
            raise HTTPException(status_code=400, detail="mode must be 'me' or 'all'")
        try:
            return await dm_service.delete_conversation(
                topic_id,
                current_user.id,
                scope=mode,
                channels=channels,
            )
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    @get(operation_id="ListMyDirectMessages", path="")
    async def list_dms(
        self,
        dm_service: DirectMessageService,
        current_user: m.User,
        db_session: AsyncSession,
    ) -> dict:
        """The caller's DM threads, newest activity first.

        Carries the caller's policy decision too — the sidebar renders this
        list and its compose affordances from one round trip.
        """
        items = await dm_service.list_for_user(current_user.id)
        decision = await decide_dm(db_session, current_user)
        return {
            "items": items,
            "count": len(items),
            "policy": decision.as_dict(),
        }
