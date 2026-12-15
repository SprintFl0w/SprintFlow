"""Classroom edition policy (2026-12).

ONE evaluator for the whole Classroom edition, matching the DM-policy and
timesheet-policy house pattern: every surface (services, controllers, SAQ
jobs, the client boot payload) asks THIS module — the server refusal, the
client UI copy and the cron can never drift apart.

Org-wide knobs live in ``system_setting['classroom']`` (JSONB,
superuser-managed, created lazily):

- ``enabled``                — master switch (default False). Every other
                               knob only matters when this is on. The
                               template preset sets it True.
- ``attendance_source``      — ``"calls"`` (default) | ``"manual"`` | ``"both"``.
                               ``calls`` derives attendance spans from the
                               LiveKit participant tracking; ``manual``
                               lets the lecturer mark students present.
- ``late_grace_minutes``     — a student joining within this many minutes
                               of session start is "on time"; later joins
                               count as "late" (default 5).
- ``min_attendance_ratio``   — 0.0-1.0; share of the session a student
                               must be present to count as "attended"
                               (default 0.6).
- ``allow_student_dm``       — student→lecturer private Q&A (default True).
                               Student↔student DMs stay governed by the
                               core dm_policy and are OFF for minors by
                               deployment choice — this knob only governs
                               the classroom Q&A affordance.
- ``recording_autostart``    — start recording when a session opens
                               (default True; the core recording consent
                               flow still applies per deployment policy).
- ``quiz_default_points``    — default points per correct answer written
                               to the score ledger (default 10).

PER-STREAM OVERRIDES: a course stream may carry its own knobs under
``system_setting['classroom']['stream_overrides'][<stream_id>]`` — the
per-stream edition config pattern from docs/EDITIONS.md §6. The effective
value for stream-scoped operations is the stream override (when present)
else the org-wide value. This keeps "many courses per deployment" viable
without real multi-tenancy.

Edition Module Contract (docs/EDITIONS.md §1): this module is invisible
and inert while ``enabled`` is False — routes 403 via the guard, jobs
refuse, nothing writes.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import structlog
from sqlalchemy import select

from app.db import models as m

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()

CLASSROOM_SETTINGS_KEY = "classroom"
ENABLED_FIELD = "enabled"

DEFAULTS: dict[str, object] = {
    "enabled": False,
    "attendance_source": "calls",
    "late_grace_minutes": 5,
    "min_attendance_ratio": 0.6,
    "allow_student_dm": True,
    "recording_autostart": True,
    "quiz_default_points": 10,
}


@dataclass(frozen=True)
class ClassroomSettings:
    """Resolved org-wide classroom knobs (defaults keep the module inert)."""

    enabled: bool = False
    attendance_source: str = "calls"
    late_grace_minutes: int = 5
    min_attendance_ratio: float = 0.6
    allow_student_dm: bool = True
    recording_autostart: bool = True
    quiz_default_points: int = 10
    stream_overrides: dict[str, dict[str, object]] | None = None

    def for_stream(self, stream_id: str | None) -> "ClassroomSettings":
        """Stream-scoped view: per-stream overrides win field-by-field.

        Overrides live at
        ``system_setting['classroom']['stream_overrides'][<stream_id>]``.
        Unknown streams (None / no override) get the org-wide values.
        """
        if not stream_id or not self.stream_overrides:
            return self
        ov = self.stream_overrides.get(str(stream_id))
        if not isinstance(ov, dict):
            return self
        base = {
            "enabled": self.enabled,
            "attendance_source": self.attendance_source,
            "late_grace_minutes": self.late_grace_minutes,
            "min_attendance_ratio": self.min_attendance_ratio,
            "allow_student_dm": self.allow_student_dm,
            "recording_autostart": self.recording_autostart,
            "quiz_default_points": self.quiz_default_points,
        }
        for k, v in ov.items():
            if k in base:
                base[k] = v
        return ClassroomSettings(**base)  # type: ignore[arg-type]


def _settings_from_payload(payload: object) -> dict[str, object]:
    """Normalize a stored JSONB payload (unknown keys ignored)."""
    if not isinstance(payload, dict):
        return dict(DEFAULTS)
    resolved = dict(DEFAULTS)
    for k, default in DEFAULTS.items():
        if k in payload and payload[k] is not None:
            resolved[k] = payload[k]
    ov = payload.get("stream_overrides")
    if isinstance(ov, dict):
        resolved["stream_overrides"] = {
            sid: v for sid, v in ov.items() if isinstance(v, dict)
        }
    return resolved


async def get_classroom_settings(session: AsyncSession) -> ClassroomSettings:
    """The stored org-wide classroom payload (defaults when unset)."""
    row = await session.scalar(
        select(m.SystemSetting.value).where(m.SystemSetting.key == CLASSROOM_SETTINGS_KEY)
    )
    resolved = _settings_from_payload(row)
    return ClassroomSettings(**resolved)  # type: ignore[arg-type]


async def classroom_enabled(session: AsyncSession) -> bool:
    """The master switch — False keeps every classroom surface inert."""
    return await _enabled_for(session, None)


async def _enabled_for(session: AsyncSession, stream_id: str | None) -> bool:
    settings = await get_classroom_settings(session)
    return bool(settings.for_stream(stream_id).enabled)


async def classroom_enabled_for_stream(session: AsyncSession, stream_id: str | None) -> bool:
    """Gate check for stream-scoped operations (honors per-stream override)."""
    return await _enabled_for(session, stream_id)


async def set_classroom_settings(
    session: AsyncSession,
    patch: dict[str, object],
    *,
    actor_id: object | None = None,
) -> ClassroomSettings:
    """Merge a partial patch into the stored payload (known keys only).

    Returns the resolved settings after the write. Called from the admin
    settings controller (audited) — the same surface as dm_policy/timesheet.
    """
    row = await session.scalar(
        select(m.SystemSetting).where(m.SystemSetting.key == CLASSROOM_SETTINGS_KEY)
    )
    stored = _settings_from_payload(row.value if row is not None else None)

    changed = False
    for key, default in DEFAULTS.items():
        if key in patch and patch[key] is not None and stored.get(key) != patch[key]:
            stored[key] = patch[key]
            changed = True
    if "stream_overrides" in patch and isinstance(patch["stream_overrides"], dict):
        current = stored.get("stream_overrides") if isinstance(stored.get("stream_overrides"), dict) else {}
        merged = {**current, **patch["stream_overrides"]}
        if merged != current:
            stored["stream_overrides"] = merged
            changed = True

    if changed or row is None:
        if row is None:
            row = m.SystemSetting(
                key=CLASSROOM_SETTINGS_KEY,
                value=dict(stored),
                description="Classroom edition policy (superuser managed).",
            )
            session.add(row)
        else:
            row.value = dict(stored)
        if actor_id is not None:
            row.updated_by_id = str(actor_id)  # type: ignore[assignment]
        await session.commit()
        await logger.ainfo("classroom.policy_changed", patch={k: str(v)[:60] for k, v in patch.items()}, actor=str(actor_id))

    return await get_classroom_settings(session)


def classroom_disabled_message() -> str:
    """The human refusal for gated surfaces (Litestar puts it in `detail`)."""
    return "The Classroom edition is not enabled for this workspace."


__all__ = [
    "CLASSROOM_SETTINGS_KEY",
    "DEFAULTS",
    "ClassroomSettings",
    "classroom_disabled_message",
    "classroom_enabled",
    "classroom_enabled_for_stream",
    "get_classroom_settings",
    "set_classroom_settings",
]
