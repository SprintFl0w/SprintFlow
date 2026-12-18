# pylint: disable=[invalid-name,import-outside-toplevel]
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, TypeVar
from uuid import UUID

import asyncio

# References for fire-and-forget startup tasks — an unreferenced task can
# be garbage-collected before the event loop runs it ("Task was destroyed
# but it is pending" on multi-worker boots, 2026-12).
_INIT_TASKS: list[asyncio.Task] = []

from advanced_alchemy.exceptions import DuplicateKeyError, RepositoryError
from httpx_oauth.oauth2 import OAuth2Token
from litestar.di import Provide
from litestar.enums import RequestEncodingType
from litestar.openapi.config import OpenAPIConfig
from litestar.openapi.plugins import ScalarRenderPlugin
from litestar.params import Body
from litestar.plugins import CLIPluginProtocol, InitPluginProtocol
from litestar.security.jwt import OAuth2Login, Token
from litestar_email import EmailService

from app import config
from app.__metadata__ import __version__
from app.db import models as m
from app.domain.accounts.guards import auth, provide_user
from app.domain.realtime.controllers.handlers import (
    PresenceWebSocketListener,
    StreamWebSocketListener,
)
from app.domain.realtime.controllers.omni_handler import OmniWebSocketListener
from app.lib.email import AppEmailService
from app.lib.exceptions import (
    ApplicationClientError,
    ApplicationError,
    exception_to_http_response,
)
from app.lib.settings import AppSettings, get_settings, provide_app_settings
from app.lib.validation import ValidationError
from app.lib.websocket.plugin import create_channels_plugin, get_channels_mode
from app.server import plugins

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from click import Group
    from litestar.config.app import AppConfig
    from litestar.datastructures import State


T = TypeVar("T")


class ApplicationCore(InitPluginProtocol, CLIPluginProtocol):
    """Application core configuration plugin.

    This class is responsible for configuring the main Litestar application with our routes, guards, and various plugins

    """

    __slots__ = ("app_slug",)
    app_slug: str

    def on_cli_init(self, cli: Group) -> None:
        from app.cli.bots import bots_group
        from app.cli.commands import user_management_group
        from app.cli.editions import editions_group

        settings = get_settings()
        self.app_slug = settings.app.slug
        cli.add_command(user_management_group)
        cli.add_command(bots_group)
        cli.add_command(editions_group)

    def on_app_init(self, app_config: AppConfig) -> AppConfig:
        """Configure application for use with SQLAlchemy.

        Args:
            app_config: The :class:`AppConfig <litestar.config.app.AppConfig>` instance.

        Returns:
            The configured app config.
        """
        settings = get_settings()
        self.app_slug = settings.app.slug
        app_config.debug = settings.app.DEBUG
        app_config.openapi_config = OpenAPIConfig(
            title=settings.app.NAME,
            version=__version__,
            components=[auth.openapi_components],
            security=[auth.security_requirement],
            render_plugins=[ScalarRenderPlugin(version="latest")],
        )
        app_config = auth.on_app_init(app_config)
        app_config.cors_config = config.cors

        app_config.plugins.extend(
            [
                plugins.structlog,
                plugins.granian,
                plugins.alchemy,
                plugins.get_saq_plugin(),
                plugins.problem_details,
                plugins.oauth2_provider,
                plugins.email,
                plugins.domain,
            ],
        )

        # Register event listeners for WebSocket broadcasting

        # Add Vite plugin only if available
        if plugins.vite:
            app_config.plugins.append(plugins.vite)

        # Add ChannelsPlugin for real-time messaging
        channels_plugin = create_channels_plugin(mode=get_channels_mode())
        app_config.plugins.append(channels_plugin)

        # Store channels plugin in app state for WebSocket handlers to access
        app_config.state.update({"channels_plugin": channels_plugin})

        import asyncio
        import os

        from structlog import get_logger

        from app.domain.accounts.services import UserService
        from app.domain.streams.services import StreamService
        from app.lib.deps import create_service_provider, provide_services

        async def initialize_default_data() -> None:
            """Initialize default data on startup."""
            logger = get_logger()
            try:
                # Skip initialization in test environment
                if os.environ.get("PYTEST_CURRENT_TEST"):
                    await logger.ainfo("Skipping default data initialization in test environment")
                    return

                await asyncio.sleep(2)
                provide_users_service = create_service_provider(UserService)
                provide_streams_service = create_service_provider(StreamService)
                async with provide_services(provide_users_service, provide_streams_service) as (
                    users_service,
                    streams_service,
                ):
                    superusers = await users_service.list(is_superuser=True)
                    if not superusers:
                        await logger.ainfo("No superuser found, skipping default data initialization")
                        return
                    superuser = superusers[0]
                    superuser_id = superuser.id

                    # The canonical seed (app/db/seed_data.py): the MIXED
                    # Welcome stream + the Task-Topic-ONLY examples stream
                    # with the guided sprint examples. Idempotent — safe on
                    # every boot.
                    from app.db.seed_data import seed_default_workspace

                    await seed_default_workspace(streams_service.repository.session, superuser_id)
                    await logger.ainfo("Default data initialization completed")
            except Exception as e:  # noqa: BLE001 — a failed decoration must not crash the startup task
                await logger.ainfo(f"Error initializing default data: {e}", exc_info=True)
                await logger.ainfo("This is expected in test environments without a superuser")

        # Schedule initialization after app starts (skip in tests)
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            # Hold a module-level reference: an unreferenced task can be
            # GC'd before the loop runs it — the "Task was destroyed but
            # it is pending" warning seen on multi-worker boots (2026-12).
            _INIT_TASKS.append(asyncio.get_event_loop().create_task(initialize_default_data()))
        app_config.signature_namespace.update(
            {
                "Token": Token,
                "OAuth2Login": OAuth2Login,
                "RequestEncodingType": RequestEncodingType,
                "Body": Body,
                "m": m,
                "UUID": UUID,
                "datetime": datetime,
                "OAuth2Token": OAuth2Token,
                "AppSettings": AppSettings,
                "User": m.User,
                "AppEmailService": AppEmailService,
                "EmailService": EmailService,
            },
        )
        app_config.exception_handlers = {
            ApplicationError: exception_to_http_response,
            ApplicationClientError: exception_to_http_response,
            ValidationError: exception_to_http_response,
            RepositoryError: exception_to_http_response,
            DuplicateKeyError: exception_to_http_response,
        }

        app_config.dependencies.update(
            {
                "current_user": Provide(provide_user, sync_to_thread=False),
                "settings": Provide(provide_app_settings, sync_to_thread=False),
                "app_mailer": Provide(get_mailer_dependency),
            }
        )
        # Add WebSocket routes for real-time messaging
        app_config.route_handlers.extend(
            [
                StreamWebSocketListener,  # /ws/stream/{stream_id} - stream only
                OmniWebSocketListener,  # /ws/omni/{resource_type}/{resource_id} - unified listener
                PresenceWebSocketListener,  # /ws/presence/{user_id} - presence tracking
            ]
        )
        return app_config


async def get_mailer_dependency(state: State) -> AsyncGenerator[AppEmailService, None]:
    """Provide the app email service.

    Args:
        state: The application state.

    Yields:
        The configured AppEmailService.
    """
    email_config = state.mailer
    async with email_config.provide_service() as mailer:
        yield AppEmailService(mailer=mailer)
