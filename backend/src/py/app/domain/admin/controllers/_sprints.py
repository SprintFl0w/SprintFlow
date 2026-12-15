"""Admin Sprints Controller — org-wide sprint lifecycle (superuser only).

The org-wide "close all sprints" action (2026-12): every ACTIVE sprint in
every stream closes with the normal per-sprint semantics (checked-in
tasks auto-done, completion points paid, unfinished tasks carried to the
stream's next PLANNED sprint — or the BACKLOG when that stream has sprints
disabled, which with the org sprints gate ON means every stream). Nothing
is ever started or activated; planned sprints stay untouched and are
reported in the response.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from litestar import Controller, post

from app.domain.accounts.guards import requires_superuser
from app.domain.sprints.deps import provide_sprint_service
from app.domain.sprints.services import SprintService

if TYPE_CHECKING:
    from litestar.channels import ChannelsPlugin
    from litestar.security.jwt import Token

    from app.db import models as m


class AdminSprintsController(Controller):
    """Org-wide sprint actions — superuser only."""

    tags = ["Admin", "Sprints"]
    path = "/api/admin/sprints"
    guards = [requires_superuser]
    dependencies = {"sprint_service": provide_sprint_service}

    @post(operation_id="AdminCloseAllSprints", path="/close-all")
    async def close_all_sprints(
        self,
        sprint_service: SprintService,
        channels: ChannelsPlugin,
        current_user: m.User,
    ) -> dict:
        """Close every active sprint org-wide.

        Returns ``{closed, skipped, carried, planned_remaining, streams,
        sprints, errors}`` — one entry per closed sprint with its
        completed/carried counts, plus any sprints that raced into
        "closed" between the sweep's read and its close (skipped, not fatal).
        """
        return await sprint_service.close_all_sprints(
            actor_id=current_user.id,
            channels=channels,
        )
