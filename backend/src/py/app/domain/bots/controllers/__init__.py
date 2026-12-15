"""Bot controllers — system-bot introspection for clients."""

from __future__ import annotations

from datetime import UTC
from typing import TYPE_CHECKING, Annotated, Any
from uuid import UUID

from litestar import Controller, get, patch, post
from litestar.channels import ChannelsPlugin
from litestar.di import Provide
from litestar.params import Parameter

from app.db import models as m  # runtime: session endpoints touch Topic/Stream rows
from app.domain.bots.deps import provide_bot_service
from app.domain.bots.services import BotService

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession


async def authorize_topic_access(
    db_session: AsyncSession, topic_id: str, user: m.User
) -> m.Topic:
    """DM participants and stream members may act on a topic's bot runs.

    Shared by the session endpoints and the Sprinty run flow-control
    endpoints (stop/resend) — strangers get 403, missing topics 404.
    """
    from app.domain.dms.services import DM_TOPIC_TYPE
    from app.domain.streams.guards import user_can_access_stream

    topic = await db_session.get(m.Topic, str(topic_id))
    if topic is None:
        from litestar.exceptions import NotFoundException

        raise NotFoundException(detail="Topic not found.")
    if getattr(topic, "topic_type", None) == DM_TOPIC_TYPE:
        if str(topic.reporter_id) != str(user.id) and str(topic.assignee_id) != str(user.id):
            from litestar.exceptions import PermissionDeniedException

            raise PermissionDeniedException(detail="This conversation is private.")
        return topic
    stream = await db_session.get(m.Stream, topic.stream_id)
    if stream is None or not await user_can_access_stream(db_session, user, stream):
        from litestar.exceptions import PermissionDeniedException

        raise PermissionDeniedException(detail="You do not have access to this stream.")
    return topic


class BotController(Controller):
    """Public (authenticated) information about system bots."""

    tags = ["Bots"]
    path = "/api/bots"
    dependencies = {
        "bot_service": Provide(provide_bot_service),
    }

    @get(operation_id="ListSystemBots", path="")
    async def list_bots(self, bot_service: BotService) -> dict:
        """System bots with their live user ids (for @mentions etc.)."""
        from app.domain.bots.definitions import SYSTEM_BOTS

        bots: list[dict[str, Any]] = []
        for key, definition in SYSTEM_BOTS.items():
            user = await bot_service.get_bot(key)
            bots.append(
                {
                    "key": definition.key,
                    "name": definition.name,
                    "username": definition.username,
                    "email": definition.email,
                    "tagline": definition.tagline,
                    "description": definition.description,
                    "user_id": str(user.id),
                }
            )

        # Registered webhook bots are first-class chat identities too —
        # include them so clients can render/@mention them.
        #
        # ⚠️ Select EXPLICIT COLUMNS joined to user_account — never whole
        # `m.Bot` rows here. Bot rows carry Fernet-encrypted columns
        # (`api_key_enc`/`secret_enc`, key = SECRET_KEY); instantiating a
        # row decrypts them, and on a server whose SECRET_KEY changed since
        # the row was written that raises `InvalidToken` and 500s this
        # endpoint (which every page's @mention autocomplete hits). This
        # listing needs none of the secret material.
        from sqlalchemy import select

        from app.db import models as m

        rows = await bot_service.session.execute(
            select(
                m.Bot.slug,
                m.Bot.name,
                m.Bot.description,
                m.Bot.service,
                m.Bot.user_id,
                m.User.username,
                m.User.email,
            )
            .join(m.User, m.User.id == m.Bot.user_id, isouter=True)
            .where(m.Bot.is_active.is_(True))
        )
        for slug, name, description, service, user_id, username, email in rows.all():
            bots.append(
                {
                    "key": slug,
                    "name": name,
                    "username": username or slug,
                    "email": email or f"{slug}@bots.sprintflow.app",
                    "tagline": f"{service} webhook bot",
                    "description": description or f"Posts {service} events into chat",
                    "user_id": str(user_id),
                    "service": service,
                    "is_webhook_bot": True,
                }
            )

        # Enabled CUSTOM bots are first-class chat identities too (2026-10)
        # — @mention autocomplete and DM surfaces list them like the rest.
        # ⚠ Same rule as webhook bots: EXPLICIT COLUMNS only — custom_bot
        # rows carry a Fernet-encrypted api_key_enc; instantiating a row on
        # a server whose SECRET_KEY rotated raises InvalidToken and would
        # 500 the autocomplete.
        custom_rows = await bot_service.session.execute(
            select(
                m.CustomBot.slug,
                m.CustomBot.name,
                m.CustomBot.description,
                m.CustomBot.user_id,
                m.User.username,
                m.User.email,
            )
            .join(m.User, m.User.id == m.CustomBot.user_id, isouter=True)
            .where(m.CustomBot.enabled.is_(True))
        )
        for slug, name, description, user_id, username, email in custom_rows.all():
            bots.append(
                {
                    "key": slug,
                    "name": name,
                    "username": username or slug,
                    "email": email or f"{slug}@bots.sprintflow.app",
                    "tagline": "custom AI bot",
                    "description": description or "Admin-configured OpenAI-compatible bot",
                    "user_id": str(user_id),
                    "is_custom_bot": True,
                }
            )

        return {"bots": bots, "count": len(bots)}

    @get(operation_id="GetSprintyRunStatus", path="/sprinty/runs")
    async def get_sprinty_run_status(
        self,
        current_user: m.User,
        topic_id: Annotated[str | None, Parameter(query="topic_id")] = None,
        job_id: Annotated[str | None, Parameter(query="job_id")] = None,
    ) -> dict:
        """Live status of the latest Sprinty agent run (progress polling).

        Clients poll this while Sprinty works: ``status`` is
        ``queued|running|completed|failed``, ``stage``/``detail`` describe
        what the agent is doing right now and ``progress`` is 0..1. The run
        record lives in redis for 24h after completion. Lookup by
        ``topic_id`` (latest run for the topic) or by ``job_id``.
        """
        from app.domain.bots.agent.runs import get_run

        run = await get_run(topic_id=topic_id, job_id=job_id)
        if run is None:
            return {"run": None}

        # Privacy: the record only carries ids/stages, but keep it visible
        # to the requester and to superusers only.
        if not bool(current_user.is_superuser) and run.get("requester_id") != str(current_user.id):
            return {"run": None}

        return {"run": run}

    @post(operation_id="StopSprintyRun", path="/sprinty/runs/stop")
    async def stop_sprinty_run(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        data: dict,
    ) -> dict:
        """Stop the current Sprinty run (flow control, 2026-12).

        Body: ``{"topic_id": "..."} `` (the topic's latest run) or
        ``{"job_id": "..."}``. The stop is COOPERATIVE: a redis flag the
        agent loop polls between LLM rounds and tool calls — an already-
        running LLM call finishes its turn, then the run aborts without
        posting a reply. The run record becomes ``stopped`` (distinct
        from ``failed``) so clients offer a Resend.

        Only the run's requester or a superuser may stop it; the caller
        must also be able to see the topic.
        """
        from app.domain.bots.agent.runs import get_run, request_stop

        topic_id = str((data or {}).get("topic_id") or "").strip() or None
        job_id = str((data or {}).get("job_id") or "").strip() or None
        if not topic_id and not job_id:
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="topic_id or job_id is required.")

        # Authorization runs against the RESOLVED run (topic_id may point
        # at a newer job than the caller knows about).
        existing = await get_run(topic_id=topic_id, job_id=job_id)
        if existing is None:
            return {"run": None}
        if not bool(current_user.is_superuser) and existing.get("requester_id") != str(current_user.id):
            # Not yours — existence of the run is not your business.
            return {"run": None}
        await authorize_topic_access(db_session, str(existing.get("topic_id")), current_user)

        run = await request_stop(topic_id=topic_id, job_id=job_id)
        return {"run": run}

    @post(operation_id="ResendSprintyRun", path="/sprinty/runs/resend")
    async def resend_sprinty_run(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        channels: ChannelsPlugin,
        data: dict,
    ) -> dict:
        """Re-run a finished/stopped Sprinty request (flow control, 2026-12).

        Body: ``{"job_id": "..."}`` or ``{"topic_id": "..."}`` (latest
        run). The original dispatch payload (content, triggering message,
        asked-from stream, custom bot) was recorded on the run hash, so
        the SAME request re-dispatches as a NEW run — no duplicate user
        message is written to the thread. Only the run's requester (or a
        superuser) may resend, and only into a topic they can still see.
        """
        from app.domain.bots.agent.runs import clear_stop, get_run

        topic_id = str((data or {}).get("topic_id") or "").strip() or None
        job_id = str((data or {}).get("job_id") or "").strip() or None
        if not topic_id and not job_id:
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="topic_id or job_id is required.")

        run = await get_run(topic_id=topic_id, job_id=job_id)
        if run is None:
            return {"run": None}
        if not bool(current_user.is_superuser) and run.get("requester_id") != str(current_user.id):
            return {"run": None}

        run_topic_id = str(run.get("topic_id") or "")
        await authorize_topic_access(db_session, run_topic_id, current_user)

        content = run.get("content") or ""
        message_id = run.get("message_id") or None
        if not content.strip() and message_id:
            # Fall back to the triggering message's stored body.
            msg = await db_session.get(m.Message, str(message_id))
            if msg is not None:
                content = msg.content or ""
        if not content.strip():
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="Nothing to resend — the original request is gone.")

        # A fresh run never inherits the old run's stop flag.
        if run.get("job_id"):
            await clear_stop(str(run["job_id"]))

        requester_name = current_user.name or current_user.email or "there"
        context_stream_id = run.get("context_stream_id") or None
        custom_bot_id = run.get("custom_bot_id") or None
        if custom_bot_id:
            from app.domain.bots.agent.service import dispatch_custom_bot_mention

            dispatch_custom_bot_mention(
                custom_bot_id=str(custom_bot_id),
                topic_id=run_topic_id,
                requester_id=str(current_user.id),
                requester_name=requester_name,
                requester_is_admin=bool(current_user.is_superuser),
                content=content,
                channels=channels,
                message_id=message_id,
                context_stream_id=context_stream_id,
            )
        else:
            from app.domain.bots.agent.service import dispatch_sprinty_mention

            dispatch_sprinty_mention(
                topic_id=run_topic_id,
                requester_id=str(current_user.id),
                requester_name=requester_name,
                requester_is_admin=bool(current_user.is_superuser),
                content=content,
                channels=channels,
                message_id=message_id,
                context_stream_id=context_stream_id,
            )
        return {"run": run, "redispatched": True}


def _session_payload(
    session_row: m.SprintySession,
    *,
    is_current: bool = False,
) -> dict[str, Any]:
    """Wire shape of one Sprinty session (snake_case like bots endpoints)."""
    return {
        "id": str(session_row.id),
        "topic_id": str(session_row.topic_id),
        "requester_id": str(session_row.requester_id),
        "title": session_row.title,
        "created_at": session_row.created_at.isoformat() if session_row.created_at else None,
        "updated_at": session_row.updated_at.isoformat() if session_row.updated_at else None,
        "last_message_at": (session_row.last_message_at.isoformat() if session_row.last_message_at else None),
        "resumed_at": (session_row.resumed_at.isoformat() if session_row.resumed_at else None),
        "start_message_id": (str(session_row.start_message_id) if session_row.start_message_id else None),
        "is_current": is_current,
    }


def _current_session_id(rows: list[m.SprintySession]) -> str | None:
    """The session the NEXT message would continue — the most recently
    ACTIVE one (``last_message_at``), which resume support makes distinct
    from the newest-created row.
    """
    def _anchor(row: m.SprintySession):
        return row.last_message_at or row.created_at

    anchored = [row for row in rows if _anchor(row) is not None]
    if not anchored:
        return None
    return str(max(anchored, key=_anchor).id)


class SprintySessionController(Controller):
    """Sprinty conversation sessions.

    Sessions power the agent's multi-turn memory and the DM chat's session
    grouping. All routes are scoped to the CALLER's sessions for a topic
    they can access (superusers may pass ``all=1`` to list a topic's every
    requester's sessions — the DM peer needs it to see the shared thread's
    boundaries, since both participants write into the same topic).
    """

    tags = ["Bots"]
    path = "/api/bots/sprinty/sessions"

    @staticmethod
    async def _authorize_topic(db_session: AsyncSession, topic_id: str, user: m.User) -> m.Topic:
        """DM participants and stream members may use session endpoints."""
        return await authorize_topic_access(db_session, topic_id, user)

    @get(operation_id="ListSprintySessions", path="")
    async def list_sessions(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        topic_id: Annotated[str, Parameter(query="topic_id")],
        all_sessions: Annotated[bool, Parameter(query="all")] = False,
    ) -> dict:
        """A topic's Sprinty sessions (newest first), for the chat grouping.

        Default: only the caller's own sessions. ``all=1`` (superusers, or
        the DM peer of a Sprinty thread) returns every requester's sessions
        — the shared DM thread shows one conversation, not per-viewer ones.
        (The query parameter stays ``all``; the python name avoids shadowing
        the builtin.)
        """
        from app.domain.bots.agent.sessions import list_sessions as list_session_rows

        await self._authorize_topic(db_session, topic_id, current_user)

        requester_id: str | None = str(current_user.id)
        if all_sessions or bool(current_user.is_superuser):
            # DM threads are shared by exactly two people — one conversation.
            topic = await db_session.get(m.Topic, str(topic_id))
            if topic is not None and getattr(topic, "topic_type", "") == "dm":
                requester_id = None
            elif not bool(current_user.is_superuser):
                requester_id = str(current_user.id)
            else:
                requester_id = None

        rows = await list_session_rows(db_session, topic_id=topic_id, requester_id=requester_id)
        current_id = _current_session_id(rows)
        return {
            "sessions": [
                _session_payload(row, is_current=str(row.id) == current_id)
                for row in rows
            ],
        }

    @get(operation_id="GetSprintySession", path="/{session_id:uuid}")
    async def get_session(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        session_id: UUID,
    ) -> dict:
        """One session (owner or superuser)."""
        from app.db import models as m

        row = await db_session.get(m.SprintySession, str(session_id))
        if row is None:
            from litestar.exceptions import NotFoundException

            raise NotFoundException(detail="Session not found.")
        if str(row.requester_id) != str(current_user.id) and not bool(current_user.is_superuser):
            from litestar.exceptions import PermissionDeniedException

            raise PermissionDeniedException(detail="Not your session.")
        await self._authorize_topic(db_session, str(row.topic_id), current_user)
        return {"session": _session_payload(row, is_current=True)}

    @post(operation_id="StartSprintySession", path="")
    async def start_session(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        data: dict,
    ) -> dict:
        """Force-start a fresh Sprinty session for the caller in a topic.

        Body: ``{"topic_id": "...", "title": "optional label"}``. The next
        message in that topic opens the new session.
        """
        from app.domain.bots.agent.sessions import force_new_session

        topic_id = str((data or {}).get("topic_id") or "").strip()
        if not topic_id:
            from litestar.exceptions import HTTPException

            raise HTTPException(status_code=400, detail="topic_id is required.")
        await self._authorize_topic(db_session, topic_id, current_user)
        row = await force_new_session(
            db_session,
            topic_id=topic_id,
            requester_id=str(current_user.id),
            title=(data or {}).get("title"),
        )
        return {"session": _session_payload(row, is_current=True)}

    @post(operation_id="ResumeSprintySession", path="/{session_id:uuid}/resume")
    async def resume_session(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        session_id: UUID,
    ) -> dict:
        """Resume an older session: the next message continues THAT conversation.

        The session's idle clock re-arms (it becomes the most recently
        active one, so the session resolver picks it again) and
        ``resumed_at`` records the event — the DM chat renders a
        "Resumed — <title>" divider at the resume point and the agent's
        memory extends from there. Owner or superuser.
        """
        from app.domain.bots.agent.sessions import resume_session as resume_session_row

        row = await db_session.get(m.SprintySession, str(session_id))
        if row is None:
            from litestar.exceptions import NotFoundException

            raise NotFoundException(detail="Session not found.")
        if str(row.requester_id) != str(current_user.id) and not bool(current_user.is_superuser):
            from litestar.exceptions import PermissionDeniedException

            raise PermissionDeniedException(detail="Not your session.")
        await self._authorize_topic(db_session, str(row.topic_id), current_user)
        row = await resume_session_row(db_session, row)
        return {"session": _session_payload(row, is_current=True)}

    @patch(operation_id="RenameSprintySession", path="/{session_id:uuid}")
    async def rename_session(
        self,
        db_session: AsyncSession,
        current_user: m.User,
        session_id: str,
        data: dict,
    ) -> dict:
        """Rename a session (owner or superuser). Body: ``{"title": "..."}``."""
        from datetime import datetime

        from app.db import models as m

        row = await db_session.get(m.SprintySession, str(session_id))
        if row is None:
            from litestar.exceptions import NotFoundException

            raise NotFoundException(detail="Session not found.")
        if str(row.requester_id) != str(current_user.id) and not bool(current_user.is_superuser):
            from litestar.exceptions import PermissionDeniedException

            raise PermissionDeniedException(detail="Not your session.")
        title = str((data or {}).get("title") or "").strip()[:200]
        row.title = title or None
        row.updated_at = datetime.now(UTC)
        await db_session.commit()
        return {"session": _session_payload(row)}
