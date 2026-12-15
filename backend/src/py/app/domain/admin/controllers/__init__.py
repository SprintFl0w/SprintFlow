"""Admin domain controllers."""

from app.domain.admin.controllers._agent_settings import AgentSettingsController
from app.domain.admin.controllers._audit import AuditController
from app.domain.admin.controllers._dashboard import DashboardController
from app.domain.admin.controllers._settings import AdminSettingsController
from app.domain.admin.controllers._sprints import AdminSprintsController
from app.domain.admin.controllers._teams import AdminTeamsController
from app.domain.admin.controllers._users import AdminUsersController

__all__ = (
    "AgentSettingsController",
    "AdminSettingsController",
    "AdminSprintsController",
    "AdminTeamsController",
    "AdminUsersController",
    "AuditController",
    "DashboardController",
)
