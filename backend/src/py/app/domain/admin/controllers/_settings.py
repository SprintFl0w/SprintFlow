"""Admin Settings Controller — org-wide runtime policy (superuser only).

Today this surface carries one switch, ``allow_dms``. It lives in the
``system_setting`` table rather than in the environment so a superuser can
turn direct messaging off (or back on) without a redeploy — and so the
server-side DM guards and the client's UI read the SAME value.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from litestar import Controller, get, patch
from litestar.di import Provide
from msgspec import UNSET
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models as m
from app.domain.accounts.guards import requires_superuser
from app.domain.admin.deps import provide_audit_log_service
from app.domain.admin.schemas._settings import (
    AdminSettings,
    AdminSettingsUpdate,
    SprintsSettings,
)
from app.domain.classroom.policy import get_classroom_settings
from app.domain.dms.policy import get_dm_policy_value, set_global_allow_dms
from app.domain.sprints.policy import get_org_sprints_disabled, set_org_sprints_disabled
from app.lib.templates import get_template

if TYPE_CHECKING:
    from litestar import Request
    from litestar.security.jwt import Token

    from app.domain.admin.services import AuditLogService


class AdminSettingsController(Controller):
    """Read/update org-wide settings."""

    tags = ["Admin"]
    path = "/api/admin/settings"
    guards = [requires_superuser]
    dependencies = {
        "audit_service": Provide(provide_audit_log_service),
    }

    @get(operation_id="AdminGetSettings", path="")
    async def get_settings(
        self,
        db_session: AsyncSession,
    ) -> AdminSettings:
        """Current org-wide settings (features = EFFECTIVE flag map)."""
        from app.lib.feature_flags import get_feature_flags

        policy = await get_dm_policy_value(db_session)
        classroom = await get_classroom_settings(db_session)
        return AdminSettings(
            allow_dms=bool(policy.get("allow_dms", True)),
            features=(await get_feature_flags(db_session)).as_dict(),
            template=await get_template(db_session),
            sprints=SprintsSettings(disabled=await get_org_sprints_disabled(db_session)),
            classroom={
                "enabled": classroom.enabled,
                "attendanceSource": classroom.attendance_source,
                "lateGraceMinutes": classroom.late_grace_minutes,
                "minAttendanceRatio": classroom.min_attendance_ratio,
                "allowStudentDm": classroom.allow_student_dm,
                "recordingAutostart": classroom.recording_autostart,
            },
        )

    @patch(operation_id="AdminUpdateSettings", path="")
    async def update_settings(
        self,
        request: Request[m.User, Token, Any],
        audit_service: AuditLogService,
        db_session: AsyncSession,
        data: AdminSettingsUpdate,
    ) -> AdminSettings:
        """Update org-wide settings (audited)."""
        changes: list[str] = []
        if data.allow_dms is not UNSET:
            await set_global_allow_dms(
                db_session,
                bool(data.allow_dms),
                actor_id=request.user.id,
            )
            changes.append(f"allow_dms={bool(data.allow_dms)}")

        # Edition template FIRST (2026-12): a template is a one-shot preset
        # — it rewrites the feature flags AND the org sprints gate, so any
        # explicit features/sprints keys in the SAME payload are applied
        # below and win over the preset.
        if data.template is not UNSET:
            from litestar.exceptions import HTTPException

            from app.lib.templates import TEMPLATES, apply_template

            if data.template not in TEMPLATES:
                raise HTTPException(
                    status_code=400,
                    detail=f"Unknown template {data.template!r} — one of: {', '.join(TEMPLATES)}",
                )
            await apply_template(db_session, data.template, actor_id=request.user.id)
            changes.append(f"template={data.template}")

        effective_features: dict[str, bool] | None = None
        if data.features is not UNSET:
            from app.lib.feature_flags import set_feature_flags

            effective_features = await set_feature_flags(db_session, dict(data.features), actor_id=request.user.id)
            changes.append(f"features={data.features}")

        sprints_disabled: bool | None = None
        if data.sprints is not UNSET and data.sprints.disabled is not UNSET:
            sprints_disabled = await set_org_sprints_disabled(
                db_session, bool(data.sprints.disabled), actor_id=request.user.id
            )
            changes.append(f"sprints.disabled={sprints_disabled}")

        # Classroom edition (applied after templates so an explicit classroom
        # patch in the same payload wins over the preset, same ordering rule
        # as features/sprints).
        if data.classroom is not UNSET:
            from app.domain.classroom.policy import set_classroom_settings

            patch: dict[str, object] = {}
            for field in (
                "enabled",
                "attendance_source",
                "late_grace_minutes",
                "min_attendance_ratio",
                "allow_student_dm",
                "recording_autostart",
            ):
                v = getattr(data.classroom, field, UNSET)
                if v is not UNSET:
                    patch[field] = v
            if patch:
                await set_classroom_settings(db_session, patch, actor_id=request.user.id)
                changes.append(f"classroom={patch}")

        if changes:
            await audit_service.log_action(
                action="admin.settings.update",
                actor_id=request.user.id,
                actor_email=request.user.email,
                target_type="system_setting",
                target_label="dm_policy,features,template,sprints",
                details={"changes": changes},
                request=request,
            )

        policy = await get_dm_policy_value(db_session)
        from app.domain.classroom.policy import get_classroom_settings as _gcs
        from app.lib.feature_flags import get_feature_flags

        features = effective_features or (await get_feature_flags(db_session)).as_dict()
        template = await get_template(db_session)
        sprints_flag = sprints_disabled if sprints_disabled is not None else await get_org_sprints_disabled(db_session)
        classroom = await _gcs(db_session)
        return AdminSettings(
            allow_dms=bool(policy.get("allow_dms", True)),
            features=features,
            template=template,
            sprints=SprintsSettings(disabled=sprints_flag),
            classroom={
                "enabled": classroom.enabled,
                "attendanceSource": classroom.attendance_source,
                "lateGraceMinutes": classroom.late_grace_minutes,
                "minAttendanceRatio": classroom.min_attendance_ratio,
                "allowStudentDm": classroom.allow_student_dm,
                "recordingAutostart": classroom.recording_autostart,
            },
        )
