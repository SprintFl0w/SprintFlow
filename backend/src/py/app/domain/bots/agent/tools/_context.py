"""Agent context, visibility scoping, ToolSpec, and JSON-safe serialization helpers."""

from __future__ import annotations

import re
import uuid as _uuid_mod
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any, overload
from uuid import UUID

from sqlalchemy import ColumnElement
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m

# ── context ────────────────────────────────────────────────────────────


@dataclass(slots=True)
class AgentContext:
    """Everything a tool handler needs at run time."""

    session: AsyncSession
    requester_id: str
    requester_name: str
    topic_id: str | None = None
    stream_id: str | None = None
    channels: Any | None = None  # ChannelsPlugin (app-scoped singleton)
    is_admin: bool = False  # superuser → unrestricted tools + global search
    notes: dict[str, Any] = field(default_factory=dict)
    # Asked-from override (2026-10): the stream the question was asked FROM
    # (quick-add capture bar → its stream's board). The DM topic itself
    # lives on the hidden host stream, so ``build_system_prompt`` re-deriving
    # stream context from the topic would clobber a plain ``stream_id``
    # override — this field wins after the topic derivation, and the prompt
    # presents it as the working project.
    context_stream_id: str | None = None
    # CUSTOM bot identity (2026-10): when a custom GenAI bot answers, its
    # user id + display name ride here — recent-message labeling ("who"),
    # reply authorship and the prompt's self-identity all key off it.
    bot_user_id: str | None = None
    bot_name: str | None = None
    # DM scope (2026-11): True ONLY when this run happens inside a DM (the
    # Sprinty DM thread, a /ask one-shot session, or a DM where Sprinty was
    # @mentioned) — i.e. a direct ask to Sprinty. It is the single switch
    # behind `_accessible_topic_condition`: DM threads are searchable/
    # readable ONLY from a DM run. Stream/lobby runs — admins included —
    # get DM-free search context so DM content can never leak into an
    # answer posted outside the DM it was written in.
    dm_scope: bool = False
    # Danger zone (2026-11): the resolved DangerConfig for this run —
    # web access / browser / scheduling switches. Tool handlers read it
    # (instead of re-resolving) when they need a second look.
    danger: Any = None


# Command types a MEMBER may run through Sprinty. ⚠️ The parsed command_type
# is what lands here, not the slash word: bare "/project <name>" parses to
# ``project_create`` (a WRITE — stream creation) while "/projects" parses to
# ``list_projects`` (a listing). "project" must therefore NEVER be in this
# set, or members could have Sprinty create projects for them.
#
# /schedule is deliberately NOT here: users run it directly (composer clock
# UI → /api/schedule, or the slash command executed by MessageService) —
# and when a member asks Sprinty to schedule something, the dedicated
# ``schedule_message`` tool covers it with wider targeting.
READONLY_COMMANDS = {
    "tasks",
    "my",
    "projects",
    "list_tasks",
    "list_my",
    "list_projects",
    "help",
    "bot_info",
}


async def _visible_stream_ids(ctx: AgentContext) -> set[str] | None:
    """Stream ids visible to the requester; ``None`` = unrestricted (admins)."""
    if ctx.is_admin:
        return None
    from sqlalchemy import select
    from sqlalchemy.orm import selectinload

    from app.domain.streams.guards import filter_visible_streams

    user = (
        await ctx.session.execute(
            select(m.User).where(m.User.id == str(ctx.requester_id)).options(selectinload(m.User.teams))
        )
    ).scalar_one_or_none()
    if user is None:
        return set()
    streams = (await ctx.session.execute(select(m.Stream).options(selectinload(m.Stream.teams)))).scalars().all()
    visible = await filter_visible_streams(user, list(streams), session=ctx.session)
    return {str(s.id) for s in visible}


async def _accessible_topic_condition(ctx: AgentContext) -> ColumnElement[bool] | None:
    """SQL clause matching every TOPIC the requester may read; ``None`` = all.

    Non-admin scope = topics in visible streams **plus the requester's own
    DM threads** (``topic_type='dm'`` where they are reporter or assignee)
    — but the DM leg exists ONLY when the run itself is a DM / direct ask
    to Sprinty (``ctx.dm_scope``). In stream/lobby runs DM threads are out
    of scope for EVERYONE (admins included): DM content must not surface
    in an answer posted outside the DM it was written in. DM topics live
    on the hidden "Direct Messages" host stream, which
    ``filter_visible_streams`` never returns — the ``dm_scope`` leg is
    what lets Sprinty read the very DM conversation it is answering in.
    """
    from sqlalchemy import and_, or_
    from sqlalchemy import false as sa_false

    not_dm = m.Topic.topic_type != "dm"
    if ctx.is_admin:
        # Superusers keep unrestricted global search — but DM threads
        # enter scope only when the run itself is a DM.
        return None if ctx.dm_scope else not_dm

    visible = await _visible_stream_ids(ctx)
    if ctx.dm_scope:
        own_dm = and_(
            m.Topic.topic_type == "dm",
            or_(
                m.Topic.reporter_id == _as_pk(ctx.requester_id),
                m.Topic.assignee_id == _as_pk(ctx.requester_id),
            ),
        )
        if not visible:
            return own_dm
        return or_(m.Topic.stream_id.in_(visible), own_dm)

    # Non-DM run: visible streams ONLY — never DM threads (the requester's
    # own DMs included; the DM is the only place DM content is discussable).
    if not visible:
        return sa_false()  # no visible streams and no DM leg → nothing readable
    return and_(m.Topic.stream_id.in_(visible), not_dm)


@overload
def _as_pk(pk: None) -> None: ...


@overload
def _as_pk(pk: UUID) -> UUID: ...


@overload
def _as_pk(pk: str) -> UUID | str: ...


def _as_pk(pk: object) -> object:
    """Normalize a tool-input id to UUID before session.get().

    get() with a str pk inserts str-keyed rows into the identity map; when a
    later selectin load sorts those states alongside UUID-keyed rows of the
    same class, sorted() raises ``TypeError: '<' not supported between
    instances of 'str' and 'UUID'``. Coercing to UUID keeps one key type.
    Unparseable strings pass through unchanged (downstream layers coerce).
    """
    if isinstance(pk, str):
        try:
            return _uuid_mod.UUID(pk)
        except ValueError:
            return pk
    return pk


async def _can_see_topic(ctx: AgentContext, topic: m.Topic) -> bool:
    """May the requester READ this topic (visible streams + own DMs)?"""
    if ctx.is_admin:
        return True
    from sqlalchemy import select

    scope = await _accessible_topic_condition(ctx)
    if scope is None:
        return True
    row = await ctx.session.execute(select(m.Topic.id).where(m.Topic.id == topic.id).where(scope))
    return row.first() is not None


async def _can_see_stream(ctx: AgentContext, stream: m.Stream) -> bool:
    """May the requester READ this stream (admins unrestricted)?"""
    if ctx.is_admin:
        return True
    visible = await _visible_stream_ids(ctx)
    return visible is None or str(stream.id) in visible


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """One tool: JSON-schema description + async handler."""

    name: str
    description: str
    input_schema: dict[str, Any]
    handler: Callable[..., Awaitable[str]]

    def openai_schema(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


# ── serialization helpers ──────────────────────────────────────────────


def _plain(value: Any) -> Any:
    """JSON-safe scalar conversion for DB values."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (UUID, datetime, date, Decimal)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    try:
        import json

        return json.loads(json.dumps(value, default=str))
    except (TypeError, ValueError):
        return str(value)


def _clip(text: str | None, limit: int = 4000) -> str:
    if not text:
        return ""
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[: limit - 1] + "…"
