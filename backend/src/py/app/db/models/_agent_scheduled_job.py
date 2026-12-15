"""Agent scheduled job — work Sprinty (or a member through Sprinty) queued
for the future: run a prompt through the agent, or execute one of the
agent's tools with fixed arguments.

The SAQ sweep (``app/domain/scheduling/jobs.py``, every minute) claims due
rows:

- ``kind="prompt"`` — enqueues ``sprinty_agent_task`` with the stored
  prompt for the stored requester: the run happens in the stored topic,
  with that requester's authority and today's tool governance.
- ``kind="tool"`` — executes the tool handler directly inside the sweep
  against a fresh ``AgentContext`` (the tool's own rules still apply:
  admin-only tools refuse non-admin requesters, visibility scoping uses
  the stored requester). The result is posted into the topic as a short
  Sprinty status line.

DANGER-ZONE GATED: creation is refused while ``allow_scheduling`` is off
in the Sprinty settings (``agent/settings.py``). Jobs run with the
requester's OWN authority — scheduling never widens what the asking user
could do themselves.

Recurrence re-arms the row after each successful run (same enum as
``ScheduledMessage``), capped at ``MAX_JOB_RUNS`` total executions.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from advanced_alchemy.base import UUIDv7AuditBase
from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models._scheduled_message import RECURRENCES, MAX_HORIZON_DAYS

#: Job kinds.
KIND_PROMPT = "prompt"
KIND_TOOL = "tool"

#: Lifecycle of one scheduled job.
STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_COMPLETED = "completed"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

#: A recurring job stops after this many executions.
MAX_JOB_RUNS = 1000


class AgentScheduledJob(UUIDv7AuditBase):
    """Agent work (a prompt or one tool call) queued for the future."""

    __tablename__ = "agent_scheduled_job"
    __table_args__ = (
        Index("ix_agent_scheduled_job_due", "status", "scheduled_at"),
        {"comment": "Sprinty prompts/tool runs queued for future execution"},
    )

    topic_id: Mapped[UUID] = mapped_column(
        ForeignKey("topic.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requester_id: Mapped[UUID] = mapped_column(
        ForeignKey("user_account.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    """Whose authority + session the run uses (and who the agent answers)."""
    created_by_id: Mapped[UUID | None] = mapped_column(
        ForeignKey("user_account.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False, default=KIND_PROMPT)
    prompt: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    tool_name: Mapped[str | None] = mapped_column(String(100), nullable=True, default=None)
    tool_args: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    scheduled_at: Mapped[datetime] = mapped_column(nullable=False)
    recurrence: Mapped[str | None] = mapped_column(String(20), nullable=True, default=None)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default=STATUS_PENDING, index=True)
    result: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    error: Mapped[str | None] = mapped_column(Text, nullable=True, default=None)
    last_run_at: Mapped[datetime | None] = mapped_column(nullable=True, default=None)
    run_count: Mapped[int] = mapped_column(nullable=False, default=0)


__all__ = [
    "MAX_HORIZON_DAYS",
    "MAX_JOB_RUNS",
    "RECURRENCES",
    "KIND_PROMPT",
    "KIND_TOOL",
    "STATUS_CANCELLED",
    "STATUS_COMPLETED",
    "STATUS_FAILED",
    "STATUS_PENDING",
    "STATUS_RUNNING",
    "AgentScheduledJob",
]
