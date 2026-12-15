"""Workspace edition templates (2026-12) — one-click preset configuration.

COMMUNITY edition: the enterprise surfaces (timesheet, points, payroll)
are removed, so every template's feature map pins them OFF. The preset
names and the wire shape stay so existing clients keep working.

Templates (one-shot presets, NOT locks):

- **vanilla** — Simple topics + Simple streams only. Sprints off (the org
  gate is turned ON), timesheet, points and payroll off.
- **default** — sprints on, project streams allowed; the removed
  enterprise flags stay off.
- **enterprise** — kept as a name only; applies the same all-off map.

Selecting a template writes ``system_setting['template']`` and applies the
preset through the normal writers (feature flags + org sprints gate), so
later individual toggles may drift — the template is a starting point, not
a lock. In a single admin PATCH the template is applied FIRST and explicit
feature/sprints overrides in the same payload win (controller ordering).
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

TEMPLATE_KEY = "template"

#: The known templates, in admin-UI order (cheapest edition first).
TEMPLATES: tuple[str, ...] = ("vanilla", "default", "enterprise", "classroom")

DEFAULT_TEMPLATE = "default"


@dataclass(frozen=True)
class TemplatePreset:
    """The one-shot preset a template applies (feature map + sprints gate).

    ``extra`` carries edition payloads written into
    ``system_setting['<key>']`` verbatim (e.g. the classroom knobs) —
    a template may switch an edition module ON through this channel
    without the templates module knowing module internals.
    """

    features: dict[str, bool]
    sprints_disabled: bool
    extra: dict[str, dict[str, object]] | None = None


TEMPLATE_PRESETS: dict[str, TemplatePreset] = {
    "vanilla": TemplatePreset(
        features={"timesheet": False, "points": False, "payroll": False},
        sprints_disabled=True,
    ),
    "default": TemplatePreset(
        features={"timesheet": False, "points": False, "payroll": False},
        sprints_disabled=False,
    ),
    "enterprise": TemplatePreset(
        features={"timesheet": False, "points": False, "payroll": False},
        sprints_disabled=False,
    ),
    "classroom": TemplatePreset(
        features={"timesheet": False, "points": False, "payroll": False, "classroom": True},
        sprints_disabled=True,
        extra={
            "classroom": {
                "enabled": True,
                "attendance_source": "calls",
                "late_grace_minutes": 5,
                "min_attendance_ratio": 0.6,
                "allow_student_dm": True,
                "recording_autostart": True,
            }
        },
    ),
}


async def get_template(session: AsyncSession) -> str:
    """The stored template — defaults to ``default`` when unset."""
    row = await session.scalar(select(m.SystemSetting.value).where(m.SystemSetting.key == TEMPLATE_KEY))
    value = row.get(TEMPLATE_KEY, DEFAULT_TEMPLATE) if isinstance(row, dict) else DEFAULT_TEMPLATE
    return value if value in TEMPLATES else DEFAULT_TEMPLATE


async def template_is_vanilla(session: AsyncSession) -> bool:
    """True when the org is on the Vanilla edition (simple streams/topics only)."""
    return await get_template(session) == "vanilla"


async def apply_template(
    session: AsyncSession,
    template: str,
    *,
    actor_id: object | None = None,
) -> dict:
    """Write the template record and apply its preset. Returns the result.

    Raises ``ValueError`` for unknown templates (the controller 400s with
    the message). The template row is written FIRST, then the preset rides
    the normal writers (feature flags + org sprints gate), each of which
    commits on its own — a partial apply is still a consistent state.
    """
    if template not in TEMPLATES:
        msg = f"Unknown template {template!r} — one of: {', '.join(TEMPLATES)}"
        raise ValueError(msg)

    preset = TEMPLATE_PRESETS[template]

    setting = await session.scalar(select(m.SystemSetting).where(m.SystemSetting.key == TEMPLATE_KEY))
    if setting is None:
        setting = m.SystemSetting(
            key=TEMPLATE_KEY,
            value={TEMPLATE_KEY: template},
            description="Workspace edition template (superuser managed).",
        )
        session.add(setting)
    else:
        setting.value = {TEMPLATE_KEY: template}
    setting.updated_by_id = actor_id if actor_id is None else str(actor_id)  # type: ignore[assignment]
    await session.commit()

    from app.domain.sprints.policy import set_org_sprints_disabled
    from app.lib.feature_flags import set_feature_flags

    features = await set_feature_flags(session, dict(preset.features), actor_id=actor_id)
    sprints_disabled = await set_org_sprints_disabled(session, preset.sprints_disabled, actor_id=actor_id)

    # edition extras (contract §4): templates may switch edition modules ON
    # by writing their settings keys verbatim — each module's own writer
    # owns its key, so the templates module stays ignorant of internals.
    for key, payload in (preset.extra or {}).items():
        existing = await session.scalar(select(m.SystemSetting).where(m.SystemSetting.key == key))
        if existing is None:
            existing = m.SystemSetting(key=key, value=dict(payload), description=f"Set by the {template} template.")
            session.add(existing)
        else:
            merged = dict(existing.value) if isinstance(existing.value, dict) else {}
            merged.update(payload)
            existing.value = merged
        existing.updated_by_id = actor_id if actor_id is None else str(actor_id)  # type: ignore[assignment]
    await session.commit()

    logger.info(
        "template.applied",
        template=template,
        features=features,
        sprints_disabled=sprints_disabled,
        actor=str(actor_id),
    )
    return {"template": template, "features": features, "sprints_disabled": sprints_disabled}


__all__ = [
    "DEFAULT_TEMPLATE",
    "TEMPLATE_KEY",
    "TEMPLATE_PRESETS",
    "TEMPLATES",
    "TemplatePreset",
    "apply_template",
    "get_template",
    "template_is_vanilla",
]
