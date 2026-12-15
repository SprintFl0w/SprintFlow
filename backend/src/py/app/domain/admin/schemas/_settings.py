"""Admin settings schemas (org-wide runtime policy)."""

from __future__ import annotations

import msgspec

from app.lib.schema import CamelizedBaseStruct


class SprintsSettings(CamelizedBaseStruct, kw_only=True):
    """Org-wide sprints gate (mirrors ``system_setting['sprints']``)."""

    disabled: bool = False
    """When True, the sprint surface is off for EVERY stream — it dominates
    each stream's own sprints switch (and new streams default to sprints
    disabled while it is on)."""


class AdminSettings(CamelizedBaseStruct, kw_only=True):
    """Org-wide settings a superuser can read and change at runtime.

    ``features`` is the EFFECTIVE feature-flag map (in the community
    edition every enterprise surface is removed, so the flags are pinned
    off); the PATCH merges its keys into the stored org overrides.
    ``template`` is the workspace edition (vanilla | default | enterprise |
    classroom) and ``sprints`` the org-wide sprint gate. ``classroom``
    mirrors the edition master switch.
    """

    allow_dms: bool = True
    features: dict[str, bool] = msgspec.field(default_factory=dict)
    template: str = "default"
    sprints: SprintsSettings = msgspec.field(default_factory=SprintsSettings)
    classroom: dict[str, object] = msgspec.field(default_factory=dict)


class SprintsSettingsPatch(CamelizedBaseStruct, omit_defaults=True):
    """Partial org-wide sprints-gate update (camelCase; omitted unchanged)."""

    disabled: bool | msgspec.UnsetType = msgspec.UNSET


class ClassroomSettingsPatch(CamelizedBaseStruct, omit_defaults=True):
    """Partial classroom-edition update (camelCase; omitted unchanged).

    ``enabled`` is the master switch; other known knobs pass through to
    the classroom policy writer.
    """

    enabled: bool | msgspec.UnsetType = msgspec.UNSET
    attendance_source: str | msgspec.UnsetType = msgspec.UNSET
    late_grace_minutes: int | msgspec.UnsetType = msgspec.UNSET
    min_attendance_ratio: float | msgspec.UnsetType = msgspec.UNSET
    allow_student_dm: bool | msgspec.UnsetType = msgspec.UNSET
    recording_autostart: bool | msgspec.UnsetType = msgspec.UNSET


class AdminSettingsUpdate(CamelizedBaseStruct, omit_defaults=True):
    """PATCH payload for org-wide settings (camel case, like the GET body).

    Omitted fields stay unchanged. ``template`` is applied FIRST (one-shot
    preset); explicit ``features``/``sprints`` in the SAME payload win over
    the preset (they are applied after it).
    """

    allow_dms: bool | msgspec.UnsetType = msgspec.UNSET
    features: dict[str, bool] | msgspec.UnsetType = msgspec.UNSET
    template: str | msgspec.UnsetType = msgspec.UNSET
    sprints: SprintsSettingsPatch | msgspec.UnsetType = msgspec.UNSET
    classroom: ClassroomSettingsPatch | msgspec.UnsetType = msgspec.UNSET
