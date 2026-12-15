"""System domain controllers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, TypeVar

import structlog
from litestar import Controller, MediaType, get
from litestar.response import Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.domain.system import schemas as s

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.lib.settings import AppSettings

logger = structlog.get_logger()
OnlineOffline = TypeVar("OnlineOffline", bound=Literal["online", "offline"])


class SystemController(Controller):
    """System health and configuration."""

    tags = ["System"]
    dependencies = {}

    @get(
        operation_id="SystemHealth",
        name="system:health",
        path="/health",
        summary="Health Check",
        exclude_from_auth=True,
        security=[],  # Public endpoint - no auth required
    )
    async def check_system_health(
        self,
        db_session: AsyncSession,
        settings: AppSettings,
    ) -> Response[s.SystemHealth]:
        """Check database available and returns app config info.

        Args:
            db_session: The database session.
            settings: Application settings.

        Returns:
            The response object.
        """
        db_status: Literal["online", "offline"]
        try:
            await db_session.execute(text("select 1"))
            db_status = "online"
        except SQLAlchemyError:
            db_status = "offline"

        healthy = db_status == "online"
        if healthy:
            await logger.adebug(
                "System Health",
                database_status=db_status,
            )
        else:
            await logger.awarn(
                "System Health Check",
                database_status=db_status,
            )

        return Response(
            content=s.SystemHealth(database_status=db_status, app=settings.NAME),
            status_code=200 if healthy else 500,
            media_type=MediaType.JSON,
        )

    @get(
        operation_id="OAuthConfig",
        name="system:oauth-config",
        path="/api/config/oauth",
        summary="Get OAuth Configuration",
        exclude_from_auth=True,
        security=[],  # Public endpoint - no auth required
    )
    async def get_oauth_config(self, settings: AppSettings) -> s.OAuthConfig:
        """Get OAuth provider configuration for frontend.

        Args:
            settings: Application settings.

        Returns:
            OAuth configuration indicating which providers are enabled.
        """
        from app.domain.accounts.services import get_oidc_provider_configs

        providers: list[s.SSOProviderInfo] = []
        if settings.google_oauth_enabled:
            providers.append(s.SSOProviderInfo(name="google", display_name="Google", kind="oauth"))
        if settings.github_oauth_enabled:
            providers.append(s.SSOProviderInfo(name="github", display_name="GitHub", kind="oauth"))
        for name, config in get_oidc_provider_configs(settings).items():
            providers.append(s.SSOProviderInfo(name=name, display_name=config.display_name, kind="oidc"))

        return s.OAuthConfig(
            google_enabled=settings.google_oauth_enabled,
            github_enabled=settings.github_oauth_enabled,
            authentik_enabled=settings.authentik_oauth_enabled,
            casdoor_enabled=settings.casdoor_oauth_enabled,
            providers=providers,
        )

    @get(
        operation_id="FeatureFlags",
        name="system:features",
        path="/api/features",
        summary="Effective enterprise feature flags",
        description=(
            "The effective EnterpriseFlow feature flags (env override → org "
            "override → default). The client hides gated surfaces from this "
            "map; the server enforces the same evaluator on every gated route."
        ),
    )
    async def get_feature_flags(self, db_session: AsyncSession) -> dict:
        """Effective feature flags + edition metadata for the current org.

        2026-12: the workspace ``template`` (vanilla | default | enterprise)
        and the org ``sprintsDisabled`` gate ride this same boot payload so
        the client's edition gating costs no extra request. camelCase keys
        — the client merges them over its defaults.
        """
        from app.domain.classroom.policy import classroom_enabled
        from app.domain.sprints.policy import get_org_sprints_disabled
        from app.lib.feature_flags import get_feature_flags
        from app.lib.templates import get_template

        flags = await get_feature_flags(db_session)
        return {
            **flags.as_dict(),
            "template": await get_template(db_session),
            "sprintsDisabled": await get_org_sprints_disabled(db_session),
            "classroom": await classroom_enabled(db_session),
        }
