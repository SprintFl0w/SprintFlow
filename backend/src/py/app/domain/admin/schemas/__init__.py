"""Admin domain schemas."""

from app.domain.admin.schemas._audit import AuditLogEntry
from app.domain.admin.schemas._dashboard import ActivityLogEntry, DashboardStats, RecentActivity
from app.domain.admin.schemas._settings import AdminSettings, AdminSettingsUpdate
from app.domain.admin.schemas._streams import AdminStreamSummary, AdminStreamTeam, AdminStreamUpdate
from app.domain.admin.schemas._teams import AdminTeamDetail, AdminTeamSummary, AdminTeamUpdate
from app.domain.admin.schemas._users import AdminUserDetail, AdminUserSummary, AdminUserTeamsSet, AdminUserUpdate

__all__ = (
    "ActivityLogEntry",
    "AdminStreamSummary",
    "AdminStreamTeam",
    "AdminStreamUpdate",
    "AdminTeamDetail",
    "AdminTeamSummary",
    "AdminTeamUpdate",
    "AdminUserDetail",
    "AdminUserSummary",
    "AdminUserTeamsSet",
    "AdminUserUpdate",
    "AuditLogEntry",
    "DashboardStats",
    "RecentActivity",
)
