"""Stream model for SprintFlow (workspace channels)."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import UUID, String
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

if TYPE_CHECKING:
    from app.db.models._stream_subscription import StreamSubscription
    from app.db.models._team import Team
    from app.db.models._topic import Topic


class Stream(UUIDv7AuditBase):
    """Workspace channels (like Zulip streams)."""

    __tablename__ = "stream"

    name: Mapped[str] = mapped_column(String, nullable=False, index=True)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True, index=True)
    # Emoji identity shown in the sidebar/rail/dialogs (falls back to the
    # hue-tinted hash/lock glyph when unset).
    icon: Mapped[str | None] = mapped_column(String(16), nullable=True, default=None)
    is_private: Mapped[bool] = mapped_column(default=False, nullable=False)
    is_active: Mapped[bool] = mapped_column(default=True, nullable=False)
    owner_id: Mapped[UUID] = mapped_column(UUID, nullable=True, index=True)
    # Uploaded stream logo (PNG/SVG, owner/superuser only) — /api/media/{key}
    logo_url: Mapped[str | None] = mapped_column(String(length=500), nullable=True, default=None)
    # Custom status workflow (JSONB list of {value,label,color,emoji,semantic}).
    # null ⇒ the global status vocabulary applies.
    statuses: Mapped[list[dict] | None] = mapped_column(JSONB, default=None, nullable=True)
    # Stream mode: 'project' (default — sprints, tasks, PM features) or
    # 'simple' (chat-only: no sprints, no PM features; simple topics only).
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="project", server_default="project")
    # Soft-hide switch for the stream lobby: the lobby topic ROW and its
    # data are always kept (reversible) — False only removes the lobby from
    # list surfaces (sidebar/topic-list payloads drop the row).
    lobby_enabled: Mapped[bool] = mapped_column(nullable=False, default=True, server_default="true")
    # Read-only lobby (2026-10-26): the lobby's topic/status activity feed
    # keeps flowing exactly as usual, but HUMAN chat is disabled — the
    # composer renders disabled and direct message posts are refused (403).
    # Bots (Sprinty announcements, transcripts, webhook events), the stream
    # owner, superusers and team ADMINs of assigned teams keep posting.
    lobby_read_only: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    # Gates creating topic_type='simple' chat topics on a project stream.
    # Implicitly True while mode == 'simple' (the service keeps it honest).
    allow_simple_topics: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    # Sprint automation (2026-11) — stream-level so the switches SURVIVE
    # sprint rollovers (automatic planning + continuation): flipping one on
    # keeps applying to the next sprint and every one after.
    # Auto-ADD: every new task created in this stream joins the ACTIVE
    # sprint (the sprint bar's "Auto-add tasks" toggle) instead of the
    # backlog, until someone explicitly assigns it elsewhere.
    sprint_auto_add_tasks: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    # Auto-DONE at close: when the sprint closes (manual or the hourly
    # sweep), topics whose status semantic is `checked-in` are marked done
    # automatically; anything NOT checked in carries over (current
    # behavior). The closing announcement asks each assignee to check in
    # and reports the remaining items to the lead + superusers.
    sprint_auto_done_checked_in: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    # Per-person WIP limit (2026-11): NULL = off. When set, the task board
    # warns when someone holds more WORKING-semantic sprint tasks than this
    # (the sprint bar's ⚙ menu sets it via the automation endpoint).
    sprint_wip_limit: Mapped[int | None] = mapped_column(nullable=True)
    # Sprint kill switch (2026-11-16): per-stream opt-OUT from the whole
    # sprint surface. When True the stream hides the sprint bar, refuses
    # new sprint planning (REST + Sprinty tools), and the auto-close sweep
    # closes a still-running sprint WITHOUT starting the next one
    # (unfinished tasks carry to the backlog). Reversible — flipping it
    # back re-enables planning; nothing was deleted.
    sprints_disabled: Mapped[bool] = mapped_column(nullable=False, default=False, server_default="false")
    # Who may START a call (2026-12 Education Edition, Phase 2):
    # 'any' = today's behavior (every join creates the room) or 'hosts' =
    # only the stream owner + superusers may start; everyone else gets a
    # waiting response until a host's join flips the room live. DMs are
    # exempt (both sides may start — a DM is a conversation). Hosts are
    # deliberately NOT team-resolved: dumb and predictable.
    call_start_policy: Mapped[str] = mapped_column(String(10), nullable=False, default="any", server_default="any")

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        """Initialize Stream with optional slug generation."""
        name = kwargs.get("name")
        if name and "slug" not in kwargs:
            kwargs["slug"] = self._generate_slug(name)
        super().__init__(*args, **kwargs)

    @staticmethod
    def _generate_slug(name: str) -> str:
        """Generate URL-friendly slug from stream name."""
        slug = name.lower().strip()
        slug = re.sub(r"[^\w\s-]", "", slug)
        slug = re.sub(r"[-\s]+", "-", slug)
        return slug[:100]

    # Relationships - using lazy="selectin" to avoid eager loading issues
    topics: Mapped[list[Topic]] = relationship(
        back_populates="stream",
        lazy="selectin",
        cascade="all, delete-orphan",
    )
    subscriptions: Mapped[list[StreamSubscription]] = relationship(
        back_populates="stream",
        lazy="selectin",
        cascade="all, delete-orphan",
    )
    # Many-to-many relationship with teams via stream_team join table
    teams: Mapped[list[Team]] = relationship(
        secondary="stream_team",
        back_populates="streams",
        lazy="selectin",
    )
