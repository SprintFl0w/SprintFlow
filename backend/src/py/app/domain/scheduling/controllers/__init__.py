"""Scheduling controllers — REST for scheduled messages + agent jobs.

Members schedule sends for topics they can post in and cancel/reschedule
their own; superusers see everything on a topic and manage agent jobs
org-wide (``?all=1``). Agent-job creation additionally requires the
``allow_scheduling`` danger-zone switch (the same gate the Sprinty tools
use).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any

from litestar import Controller, delete, get, patch, post
from litestar.exceptions import HTTPException, NotFoundException, PermissionDeniedException
from litestar.params import Parameter

from app.db import models as m
from app.db.models._agent_scheduled_job import AgentScheduledJob
from app.db.models._scheduled_message import ScheduledMessage
from app.domain.accounts.guards import requires_active_user
from app.domain.scheduling.services import (
    cancel_agent_job,
    cancel_scheduled_message,
    create_agent_job,
    create_scheduled_message,
    job_row,
    message_row,
    parse_when,
    reschedule_agent_job,
    reschedule_scheduled_message,
)

if TYPE_CHECKING:
    from litestar.channels import ChannelsPlugin
    from sqlalchemy.ext.asyncio import AsyncSession


async def _topic_for(session: AsyncSession, topic_id: str) -> m.Topic:
    topic = await session.get(m.Topic, str(topic_id))
    if topic is None:
        raise NotFoundException(detail="Topic not found.")
    return topic


async def _ensure_topic_access(session: AsyncSession, topic: m.Topic, user: m.User) -> None:
    """The message-adjacent visibility rule (DM participants / stream access)."""
    from app.domain.messages.controllers._shared import topic_visible_for_user

    if not await topic_visible_for_user(session, topic, user):
        raise NotFoundException(detail="Topic not found.")


async def _ensure_can_post(session: AsyncSession, topic: m.Topic, user: m.User) -> None:
    """Access + the DM-post policy (org/team switches) for scheduling a send."""
    await _ensure_topic_access(session, topic, user)
    if getattr(topic, "topic_type", "task") == "dm":
        from app.domain.dms.policy import enforce_dm_post_allowed

        await enforce_dm_post_allowed(session, user, topic)


def _parse_body_when(raw: Any) -> datetime:
    """REST ``scheduled_at``: ISO strings only (frontend contract)."""
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    try:
        return parse_when(str(raw or ""))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _recurrence_or_400(raw: Any) -> str | None:
    from app.domain.scheduling.services import normalize_recurrence

    try:
        return normalize_recurrence(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ScheduledMessageController(Controller):
    """Scheduled chat messages (send later)."""

    tags = ["Scheduling"]
    path = "/api/schedule/messages"
    guards = [requires_active_user]

    @get(operation_id="ListScheduledMessages", path="")
    async def list_messages(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        topic_id: Annotated[str, Parameter(query="topic_id")],
        include_done: Annotated[bool, Parameter(query="include_done")] = False,
    ) -> dict:
        """Pending scheduled messages for one topic (own rows; all for superusers)."""
        topic = await _topic_for(db_session, topic_id)
        await _ensure_topic_access(db_session, topic, current_user)
        author_id = None if bool(current_user.is_superuser) else str(current_user.id)
        rows = await _list_messages(
            db_session, topic_id=str(topic.id), author_id=author_id, include_terminal=include_done
        )
        return {"messages": [message_row(row) for row in rows]}

    @post(operation_id="CreateScheduledMessage", path="")
    async def create_message(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        channels: ChannelsPlugin,
        data: dict,
    ) -> dict:
        """Schedule a message: ``{topic_id, content, scheduled_at, recurrence?}``."""
        payload = data or {}
        topic_id = str(payload.get("topic_id") or "").strip()
        if not topic_id:
            raise HTTPException(status_code=400, detail="topic_id is required.")
        topic = await _topic_for(db_session, topic_id)
        await _ensure_can_post(db_session, topic, current_user)
        when = _parse_body_when(payload.get("scheduled_at"))
        try:
            row = await create_scheduled_message(
                db_session,
                topic=topic,
                author_id=str(current_user.id),
                created_by_id=str(current_user.id),
                content=str(payload.get("content") or ""),
                when=when,
                recurrence=payload.get("recurrence"),
                channels=channels,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"message": message_row(row)}

    @patch(operation_id="RescheduleScheduledMessage", path="/{message_id:uuid}")
    async def reschedule_message(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        message_id: UUID,
        data: dict,
    ) -> dict:
        """Move a pending schedule: ``{scheduled_at?, recurrence?}``."""
        row = await _own_message(db_session, str(message_id), current_user)
        payload = data or {}
        try:
            when = _parse_body_when(payload["scheduled_at"]) if payload.get("scheduled_at") else None
            row = await reschedule_scheduled_message(
                db_session,
                row,
                when=when,
                recurrence=payload["recurrence"] if "recurrence" in payload else None,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"message": message_row(row)}

    @delete(operation_id="CancelScheduledMessage", path="/{message_id:uuid}", status_code=200)
    async def cancel_message(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        message_id: UUID,
    ) -> dict:
        """Cancel a pending scheduled message (owner or superuser)."""
        row = await _own_message(db_session, str(message_id), current_user)
        try:
            row = await cancel_scheduled_message(db_session, row)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"message": message_row(row)}


async def _list_messages(
    session: AsyncSession,
    *,
    topic_id: str,
    author_id: str | None,
    include_terminal: bool,
):
    from app.domain.scheduling.services import list_scheduled_messages

    return await list_scheduled_messages(
        session,
        topic_id=topic_id,
        author_id=author_id,
        include_terminal=include_terminal,
    )


async def _own_message(session: AsyncSession, message_id: str, user: m.User) -> ScheduledMessage:
    row = await session.get(ScheduledMessage, str(message_id))
    if row is None:
        raise NotFoundException(detail="Scheduled message not found.")
    if str(row.created_by_id or row.author_id) != str(user.id) and not bool(user.is_superuser):
        raise PermissionDeniedException(detail="Not your scheduled message.")
    return row


class ScheduledJobController(Controller):
    """Scheduled agent jobs (a prompt run or one tool call, later)."""

    tags = ["Scheduling"]
    path = "/api/schedule/jobs"
    guards = [requires_active_user]

    @get(operation_id="ListScheduledJobs", path="")
    async def list_jobs(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        topic_id: Annotated[str | None, Parameter(query="topic_id")] = None,
        all_users: Annotated[bool, Parameter(query="all")] = False,
        include_done: Annotated[bool, Parameter(query="include_done")] = False,
    ) -> dict:
        """Scheduled agent jobs (own by default; ``all=1`` for superusers)."""
        requester_id: str | None = str(current_user.id)
        if all_users:
            if not bool(current_user.is_superuser):
                raise PermissionDeniedException(detail="Superusers only.")
            requester_id = None
        rows = await _list_jobs(
            db_session,
            topic_id=topic_id,
            requester_id=requester_id,
            include_terminal=include_done,
        )
        return {"jobs": [job_row(row) for row in rows]}

    @post(operation_id="CreateScheduledJob", path="")
    async def create_job(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        data: dict,
    ) -> dict:
        """Schedule agent work: ``{kind, topic_id, prompt|tool_name+tool_args, scheduled_at, recurrence?}``.

        ``kind="prompt"`` runs the instruction through Sprinty in the topic
        (the reply posts there); ``kind="tool"`` executes one agent tool
        with fixed arguments and posts the result. Runs use the caller's
        live authority — scheduling never grants more than the caller has.
        """
        await _ensure_scheduling_enabled(db_session)
        payload = data or {}
        topic_id = str(payload.get("topic_id") or "").strip()
        if not topic_id:
            raise HTTPException(status_code=400, detail="topic_id is required.")
        topic = await _topic_for(db_session, topic_id)
        await _ensure_topic_access(db_session, topic, current_user)
        when = _parse_body_when(payload.get("scheduled_at"))
        try:
            row = await create_agent_job(
                db_session,
                topic=topic,
                requester_id=str(current_user.id),
                created_by_id=str(current_user.id),
                kind=str(payload.get("kind") or "prompt"),
                when=when,
                recurrence=payload.get("recurrence"),
                prompt=payload.get("prompt"),
                tool_name=payload.get("tool_name"),
                tool_args=payload.get("tool_args") or {},
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"job": job_row(row)}

    @patch(operation_id="RescheduleScheduledJob", path="/{job_id:uuid}")
    async def reschedule_job(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        job_id: UUID,
        data: dict,
    ) -> dict:
        row = await _own_job(db_session, str(job_id), current_user)
        payload = data or {}
        try:
            when = _parse_body_when(payload["scheduled_at"]) if payload.get("scheduled_at") else None
            row = await reschedule_agent_job(
                db_session,
                row,
                when=when,
                recurrence=payload["recurrence"] if "recurrence" in payload else None,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"job": job_row(row)}

    @delete(operation_id="CancelScheduledJob", path="/{job_id:uuid}", status_code=200)
    async def cancel_job(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        job_id: UUID,
    ) -> dict:
        row = await _own_job(db_session, str(job_id), current_user)
        try:
            row = await cancel_agent_job(db_session, row)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"job": job_row(row)}


async def _list_jobs(
    session: AsyncSession,
    *,
    topic_id: str | None,
    requester_id: str | None,
    include_terminal: bool,
):
    from app.domain.scheduling.services import list_agent_jobs

    return await list_agent_jobs(
        session,
        topic_id=topic_id,
        requester_id=requester_id,
        include_terminal=include_terminal,
    )


async def _own_job(session: AsyncSession, job_id: str, user: m.User) -> AgentScheduledJob:
    row = await session.get(AgentScheduledJob, str(job_id))
    if row is None:
        raise NotFoundException(detail="Scheduled job not found.")
    if str(row.requester_id) != str(user.id) and not bool(user.is_superuser):
        raise PermissionDeniedException(detail="Not your scheduled job.")
    return row


async def _ensure_scheduling_enabled(session: AsyncSession) -> None:
    from app.domain.bots.agent.danger import resolve_danger_config

    danger = await resolve_danger_config(session)
    if not danger.allow_scheduling:
        raise PermissionDeniedException(
            detail="Scheduling is disabled in the Sprinty danger zone (Admin → Settings)."
        )
