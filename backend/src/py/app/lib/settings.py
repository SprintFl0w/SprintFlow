"""All configuration via environment.

Take note of the environment variable prefixes required for each
settings class, except `AppSettings`.
"""

from __future__ import annotations

import binascii
import json
import logging
import os
import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

import structlog
from advanced_alchemy.extensions.litestar import AlembicAsyncConfig, AsyncSessionConfig, SQLAlchemyAsyncConfig
from advanced_alchemy.utils.text import slugify
from dotenv import load_dotenv
from litestar.cli._utils import console
from litestar.config.compression import CompressionConfig
from litestar.config.cors import CORSConfig
from litestar.data_extractors import RequestExtractorField, ResponseExtractorField
from litestar.exceptions import NotAuthorizedException, PermissionDeniedException
from litestar.logging.config import LoggingConfig, StructLoggingConfig, default_logger_factory
from litestar.middleware.logging import LoggingMiddlewareConfig
from litestar.plugins.problem_details import ProblemDetailsConfig
from litestar.plugins.structlog import StructlogConfig
from litestar.utils.module_loader import module_to_os_path
from litestar_email import EmailConfig, ResendConfig, SMTPConfig
from litestar_saq import CronJob, QueueConfig, SAQConfig
from litestar_vite import PathConfig, RuntimeConfig, TypeGenConfig, ViteConfig

from app.__metadata__ import __version__ as current_version
from app.utils.env import env_first, get_env

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine

DEFAULT_MODULE_NAME = "app"
BASE_DIR: Final[Path] = module_to_os_path(DEFAULT_MODULE_NAME)
STATIC_DIR = Path(BASE_DIR / "server" / "static" / "web")


@dataclass
class DatabaseSettings:
    ECHO: bool = field(default_factory=get_env("DATABASE_ECHO", False))
    """Enable SQLAlchemy engine logs."""
    ECHO_POOL: bool = field(default_factory=get_env("DATABASE_ECHO_POOL", False))
    """Enable SQLAlchemy connection pool logs."""
    POOL_DISABLED: bool = field(default_factory=get_env("DATABASE_POOL_DISABLED", False))
    """Disable SQLAlchemy pool configuration."""
    POOL_MAX_OVERFLOW: int = field(default_factory=get_env("DATABASE_MAX_POOL_OVERFLOW", 10))
    """Max overflow for SQLAlchemy connection pool"""
    POOL_SIZE: int = field(default_factory=get_env("DATABASE_POOL_SIZE", 5))
    """Pool size for SQLAlchemy connection pool"""
    POOL_TIMEOUT: int = field(default_factory=get_env("DATABASE_POOL_TIMEOUT", 30))
    """Time in seconds for timing connections out of the connection pool."""
    POOL_RECYCLE: int = field(default_factory=get_env("DATABASE_POOL_RECYCLE", 300))
    """Amount of time to wait before recycling connections."""
    POOL_PRE_PING: bool = field(default_factory=get_env("DATABASE_PRE_POOL_PING", False))
    """Optionally ping database before fetching a session from the connection pool."""
    URL: str = field(
        default_factory=get_env("DATABASE_URL", "postgresql+asyncpg://sprintflow:***@localhost:5432/sprintflow")
    )
    """SQLAlchemy Database URL."""
    MIGRATION_CONFIG: str = field(
        default_factory=get_env("DATABASE_MIGRATION_CONFIG", f"{BASE_DIR}/db/migrations/alembic.ini")
    )
    """The path to the `alembic.ini` configuration file."""
    MIGRATION_PATH: str = field(default_factory=get_env("DATABASE_MIGRATION_PATH", f"{BASE_DIR}/db/migrations"))
    """The path to the `alembic` database migrations."""
    MIGRATION_DDL_VERSION_TABLE: str = field(
        default_factory=get_env("DATABASE_MIGRATION_DDL_VERSION_TABLE", "ddl_version")
    )
    """The name to use for the `alembic` versions table name."""
    FIXTURE_PATH: str = field(default_factory=get_env("DATABASE_FIXTURE_PATH", f"{BASE_DIR}/db/fixtures"))
    """The path to JSON fixture files to load into tables."""
    _engine_instance: AsyncEngine | None = None
    """SQLAlchemy engine instance generated from settings."""

    @property
    def engine(self) -> AsyncEngine:
        return self.get_engine()

    def get_engine(self) -> AsyncEngine:
        if self._engine_instance is not None:
            return self._engine_instance
        from app.utils.engine_factory import create_sqlalchemy_engine

        self._engine_instance = create_sqlalchemy_engine(self)
        return self._engine_instance

    def get_config(self) -> SQLAlchemyAsyncConfig:
        """Get SQLAlchemy configuration.

        Returns:
            The SQLAlchemy async configuration.
        """
        return SQLAlchemyAsyncConfig(
            engine_instance=self.get_engine(),
            before_send_handler="autocommit",
            session_config=AsyncSessionConfig(expire_on_commit=False),
            alembic_config=AlembicAsyncConfig(
                version_table_name=self.MIGRATION_DDL_VERSION_TABLE,
                script_config=self.MIGRATION_CONFIG,
                script_location=self.MIGRATION_PATH,
            ),
        )


@dataclass
class ViteSettings:
    """Vite build tool configurations."""

    DEV_MODE: bool = field(default_factory=get_env("VITE_DEV_MODE", False))
    """Start `vite` development server."""
    BUNDLE_DIR: Path = field(default_factory=get_env("VITE_BUNDLE_DIR", STATIC_DIR))
    """Bundle directory for built assets."""
    ASSET_URL: str = field(default_factory=get_env("ASSET_URL", "/static/"))
    """Base URL for assets."""
    TRUSTED_PROXIES: str | None = field(default_factory=get_env("LITESTAR_TRUSTED_PROXIES", None))
    """Trust X-Forwarded-* headers from these proxies. Use "*" to trust all."""

    def get_config(self, base_dir: Path = BASE_DIR.parent.parent) -> ViteConfig:
        """Get Vite configuration.

        Args:
            base_dir: Base directory for resolving paths.

        Returns:
            The Vite configuration.
        """
        js_home = base_dir / "js" / "svelte-web"
        # `mode="proxy"` / the dev proxy_mode string sit outside the plugin's
        # declared literal union — kept verbatim (values are load-bearing dev
        # config; the plugin treats them as opaque strings at runtime)
        return ViteConfig(
            mode="proxy",  # type: ignore[arg-type]  # Use proxy mode instead of SPA
            dev_mode=self.DEV_MODE,
            runtime=RuntimeConfig(
                proxy_mode="http://localhost:3006" if self.DEV_MODE else "direct",  # type: ignore[arg-type]
                trusted_proxies=self.TRUSTED_PROXIES,
            ),
            paths=PathConfig(
                root=js_home,
                bundle_dir=self.BUNDLE_DIR,
                asset_url=self.ASSET_URL,
            ),
            types=TypeGenConfig(output=Path("src/lib/generated")),
        )


@dataclass
class ServerSettings:
    """Server configurations."""

    APP_LOC: str = "dma.asgi:create_app"
    """Path to app executable or factory."""
    HOST: str = field(default_factory=get_env("LITESTAR_HOST", "0.0.0.0"))  # noqa: S104
    """Server network host."""
    PORT: int = field(default_factory=get_env("LITESTAR_PORT", 8000))
    """Server port."""
    KEEPALIVE: int = field(default_factory=get_env("LITESTAR_KEEPALIVE", 65))
    """Seconds to hold connections open (65 is > AWS lb idle timeout)."""
    RELOAD: bool = field(default_factory=get_env("LITESTAR_RELOAD", False))
    """Turn on hot reloading."""
    RELOAD_DIRS: list[str] = field(default_factory=get_env("LITESTAR_RELOAD_DIRS", [f"{BASE_DIR}"]))
    """Directories to watch for reloading."""


@dataclass
class SaqSettings:
    """SAQ (Simple Async Queue) configuration using Redis as broker."""

    REDIS_URL: str = field(
        default_factory=lambda: env_first("SAQ_REDIS_URL", "REDIS_URL", default="redis://localhost:16379/0")
    )
    """Redis URL for the SAQ broker.

    Resolution order: ``SAQ_REDIS_URL`` → the shared ``REDIS_URL`` (same
    valkey the channels backend uses in production) → the docker-compose
    dev default (``redis://localhost:16379/0``).
    """
    PROCESSES: int = field(default_factory=get_env("SAQ_PROCESSES", 1))
    """The number of worker processes to start.

    Default is set to 1.
    """
    CONCURRENCY: int = field(default_factory=get_env("SAQ_CONCURRENCY", 10))
    """The number of concurrent jobs allowed to execute per worker process.

    Default is set to 10.
    """
    WEB_ENABLED: bool = field(default_factory=get_env("SAQ_WEB_ENABLED", True))
    """If true, the worker admin UI is hosted on worker startup."""
    USE_SERVER_LIFESPAN: bool = field(default_factory=get_env("SAQ_USE_SERVER_LIFESPAN", True))
    """Auto start and stop `saq` processes when starting the Litestar application."""

    def get_config(self) -> SAQConfig:
        """Get SAQ configuration.

        Returns:
            The SAQ configuration.
        """
        from app.domain.accounts import jobs as account_jobs
        from app.domain.bots import jobs as bot_jobs
        from app.domain.classroom import jobs as classroom_jobs
        from app.domain.messages import jobs as message_jobs
        from app.domain.scheduling import jobs as scheduling_jobs
        from app.domain.sprints import jobs as sprint_jobs
        from app.domain.system import jobs as system_jobs
        from app.domain.topics import jobs as topic_jobs
        from app.domain.voice import jobs as voice_jobs
        from app.domain.webhooks import jobs as webhook_jobs
        from app.lib.worker import after_process, before_process, on_shutdown, on_startup

        return SAQConfig(
            web_enabled=self.WEB_ENABLED,
            worker_processes=self.PROCESSES,
            use_server_lifespan=self.USE_SERVER_LIFESPAN,
            queue_configs=[
                QueueConfig(
                    name="background-tasks",
                    dsn=self.REDIS_URL,
                    tasks=[
                        system_jobs.cleanup_auth_tokens,
                        account_jobs.refresh_oauth_tokens,
                        topic_jobs.send_task_reminders,
                        topic_jobs.check_overdue_tasks,
                        message_jobs.send_notification_digest,
                        webhook_jobs.deliver_webhook_outbox_task,
                        voice_jobs.voice_summarize_task,
                        voice_jobs.voice_transcribe_recording,
                        bot_jobs.sprinty_agent_task,
                        scheduling_jobs.deliver_due_schedule,
                        sprint_jobs.close_due_sprints,
                        classroom_jobs.classroom_quiz_sweep,
                    ],
                    scheduled_tasks=[
                        CronJob(
                            function=system_jobs.cleanup_auth_tokens,
                            cron="0 * * * *",
                            timeout=6000000,
                            ttl=18000000,
                        ),
                        CronJob(
                            function=account_jobs.refresh_oauth_tokens,
                            cron="*/15 * * * *",
                            timeout=600,
                            ttl=1800,
                        ),
                        CronJob(
                            function=topic_jobs.send_task_reminders,
                            cron="0 * * * *",  # Every hour
                            timeout=600,
                            ttl=1800,
                        ),
                        CronJob(
                            function=sprint_jobs.close_due_sprints,
                            cron="0 * * * *",  # Every hour — announce closings (T-1d), auto-close past grace (T+1d)
                            timeout=600,
                            ttl=1800,
                        ),
                        CronJob(
                            function=scheduling_jobs.deliver_due_schedule,
                            cron="* * * * *",  # Every minute — scheduled messages + agent jobs
                            timeout=120,
                            ttl=600,
                        ),
                        CronJob(
                            function=classroom_jobs.classroom_quiz_sweep,
                            cron="* * * * *",  # Every minute — auto-close quizzes past their window
                            timeout=120,
                            ttl=600,
                        ),
                        CronJob(
                            function=topic_jobs.check_overdue_tasks,
                            cron="0 9 * * *",  # Daily at 9 AM
                            timeout=600,
                            ttl=1800,
                        ),
                        CronJob(
                            function=message_jobs.send_notification_digest,
                            cron="0 9 * * *",  # Daily at 9 AM
                            timeout=600,
                            ttl=1800,
                        ),
                    ],
                    concurrency=self.CONCURRENCY,
                    startup=on_startup,
                    shutdown=on_shutdown,
                    before_process=before_process,
                    after_process=after_process,
                )
            ],
        )


@dataclass
class EmailSettings:
    """Email configuration.

    Set EMAIL_BACKEND to:
    - "console" (default) - prints emails to stdout (development)
    - "memory" - stores in memory (testing)
    - "smtp" - sends via SMTP server
    - "resend" - sends via Resend API (production)
    """

    BACKEND: str = field(default_factory=get_env("EMAIL_BACKEND", "console"))
    """Email backend: console, memory, smtp, resend."""
    FROM_EMAIL: str = field(default_factory=get_env("EMAIL_FROM_ADDRESS", "noreply@localhost"))
    """Default from email address."""
    FROM_NAME: str = field(default_factory=get_env("EMAIL_FROM_NAME", "Litestar App"))
    """Default from name."""
    # SMTP settings (only used when BACKEND="smtp")
    SMTP_HOST: str = field(default_factory=get_env("EMAIL_SMTP_HOST", "localhost"))
    """SMTP server hostname."""
    SMTP_PORT: int = field(default_factory=get_env("EMAIL_SMTP_PORT", 587, int))
    """SMTP server port."""
    SMTP_USER: str = field(default_factory=get_env("EMAIL_SMTP_USER", ""))
    """SMTP username."""
    SMTP_PASSWORD: str = field(default_factory=get_env("EMAIL_SMTP_PASSWORD", ""))
    """SMTP password."""
    USE_TLS: bool = field(default_factory=get_env("EMAIL_USE_TLS", True))
    """Use TLS for SMTP connection."""
    USE_SSL: bool = field(default_factory=get_env("EMAIL_USE_SSL", False))
    """Use SSL for SMTP connection."""
    TIMEOUT: int = field(default_factory=get_env("EMAIL_TIMEOUT", 30, int))
    """SMTP connection timeout in seconds."""
    # Resend settings (only used when BACKEND="resend")
    RESEND_API_KEY: str = field(default_factory=get_env("RESEND_API_KEY", ""))
    """Resend API key for production email sending."""

    def get_config(self) -> EmailConfig:
        """Return EmailConfig for the litestar-email plugin.

        As of litestar-email v0.3.0, the backend parameter accepts either
        a string ("console", "memory") or a config object (SMTPConfig,
        ResendConfig).

        Returns:
            The email configuration.
        """
        backend: str | SMTPConfig | ResendConfig = self.BACKEND
        if self.BACKEND == "smtp":
            backend = SMTPConfig(
                host=self.SMTP_HOST,
                port=self.SMTP_PORT,
                username=self.SMTP_USER,
                password=self.SMTP_PASSWORD,
                use_tls=self.USE_TLS,
                use_ssl=self.USE_SSL,
                timeout=self.TIMEOUT,
            )
        elif self.BACKEND == "resend":
            backend = ResendConfig(api_key=self.RESEND_API_KEY)
        return EmailConfig(
            backend=backend,
            from_email=self.FROM_EMAIL,
            from_name=self.FROM_NAME,
        )


@dataclass
class AppSettings:
    """Application configuration"""

    NAME: str = field(default_factory=lambda: "Litestar Fullstack Template")
    """Application name."""
    VERSION: str = field(default=f"v{current_version}")
    """Current application"""
    CONTACT_NAME: str = field(default="Admin")
    """Application contact name"""
    CONTACT_EMAIL: str = field(default="admin@localhost")
    """Application contact email"""
    WEBHOOK_OUTBOX_MODE: str = field(default_factory=get_env("WEBHOOK_OUTBOX_MODE", "queue"))
    """External webhook delivery: ``queue`` (SAQ outbox + retries + audit) or
    ``sync`` (legacy inline delivery with realtime broadcast)."""
    URL: str = field(default_factory=get_env("APP_URL", "http://localhost:8000"))
    """The frontend base URL"""
    DEBUG: bool = field(default_factory=get_env("LITESTAR_DEBUG", False))
    """Run `Litestar` with `debug=True`."""
    SECRET_KEY: str = field(
        default_factory=get_env("SECRET_KEY", binascii.hexlify(os.urandom(32)).decode(encoding="utf-8")),
    )
    """Application secret key."""
    JWT_ENCRYPTION_ALGORITHM: str = "HS256"
    """JWT Algorithm to use"""
    ALLOWED_CORS_ORIGINS: list[str] | str = field(
        default_factory=get_env(
            "ALLOWED_CORS_ORIGINS",
            [
                "http://localhost:8000",
                "http://localhost:3006",
                "http://192.168.1.133:3006",
                "https://localhost",
            ],
            list[str],
        )
    )
    """Allowed CORS Origins"""
    COOKIE_SECURE: bool = field(default_factory=get_env("COOKIE_SECURE", False))
    """Use secure cookies (set to True in production with HTTPS)"""
    STATIC_DIR: Path = field(default_factory=get_env("STATIC_DIR", STATIC_DIR))
    """Default URL where static assets are located."""
    STATIC_URL: str = field(default_factory=get_env("STATIC_URL", "/static/web/"))
    """URL Location for Static assets."""
    BASE_URL: str | None = None
    """Fully qualified path to optional use for URL generation."""
    DEV_MODE: bool = field(default_factory=get_env("VITE_DEV_MODE", False))
    """Toggle dev mode flag.  This can be used enable extra processes during development."""
    ENABLE_INSTRUMENTATION: bool = False
    """Enable OpenTelemetry instrumentation"""
    GOOGLE_OAUTH2_CLIENT_ID: str = field(default_factory=get_env("GOOGLE_OAUTH2_CLIENT_ID", ""))
    """Google Client ID"""
    GOOGLE_OAUTH2_CLIENT_SECRET: str = field(default_factory=get_env("GOOGLE_OAUTH2_CLIENT_SECRET", ""))
    """Google Client Secret"""
    GITHUB_OAUTH2_CLIENT_ID: str = field(default_factory=get_env("GITHUB_OAUTH2_CLIENT_ID", ""))
    """GitHub Client ID"""
    GITHUB_OAUTH2_CLIENT_SECRET: str = field(default_factory=get_env("GITHUB_OAUTH2_CLIENT_SECRET", ""))
    """GitHub Client Secret"""
    AUTHENTIK_OAUTH2_CLIENT_ID: str = field(default_factory=get_env("AUTHENTIK_OAUTH2_CLIENT_ID", ""))
    """Authentik (OIDC) client ID — from the application's OAuth2/OpenID provider config"""
    AUTHENTIK_OAUTH2_CLIENT_SECRET: str = field(default_factory=get_env("AUTHENTIK_OAUTH2_CLIENT_SECRET", ""))
    """Authentik (OIDC) client secret"""
    AUTHENTIK_OAUTH2_BASE_URL: str = field(default_factory=get_env("AUTHENTIK_OAUTH2_BASE_URL", ""))
    """Authentik OIDC application endpoint base, e.g. https://authentik.tld/application/o/sprintflow
    (discovery: {BASE_URL}/.well-known/openid-configuration)"""
    CASDOOR_OAUTH2_CLIENT_ID: str = field(default_factory=get_env("CASDOOR_OAUTH2_CLIENT_ID", ""))
    """Casdoor (OIDC) client ID"""
    CASDOOR_OAUTH2_CLIENT_SECRET: str = field(default_factory=get_env("CASDOOR_OAUTH2_CLIENT_SECRET", ""))
    """Casdoor (OIDC) client secret"""
    CASDOOR_OAUTH2_BASE_URL: str = field(default_factory=get_env("CASDOOR_OAUTH2_BASE_URL", ""))
    """Casdoor origin, e.g. https://casdoor.tld (discovery: {BASE_URL}/.well-known/openid-configuration)"""
    SSO_TEAM_SYNC: bool = field(default_factory=get_env("SSO_TEAM_SYNC", True))
    """On SSO login, map provider groups to SprintFlow teams by name (adds memberships, never removes)"""
    SSO_AUTO_CREATE_TEAMS: bool = field(default_factory=get_env("SSO_AUTO_CREATE_TEAMS", False))
    """When SSO team sync is on, create missing teams from provider group names instead of skipping them"""
    SSO_SUPERUSER_EMAILS: str = field(
        default_factory=get_env("SSO_SUPERUSER_EMAILS", "")
    )
    """Comma-separated emails auto-promoted to superuser at SSO login (case-insensitive).

    Idempotent: evaluated on every SSO login, the account is promoted BEFORE
    the session token is minted so the login itself carries superuser claims.
    Set to an empty string to disable the default list entirely."""
    AUTHENTIK_OAUTH2_REDIRECT_URL: str = field(default_factory=get_env("AUTHENTIK_OAUTH2_REDIRECT_URL", ""))
    """Optional redirect_uri override for the Authentik OIDC flow.

    Must EXACTLY match the callback registered on the Authentik provider.
    Use when the provider was registered with a legacy path (e.g.
    https://host/user/oauth2/<slug>/callback) instead of the canonical
    /api/auth/oauth/oidc/authentik/callback — pair it with the matching
    alias route so the provider's browser redirect still lands on us."""
    CASDOOR_OAUTH2_REDIRECT_URL: str = field(default_factory=get_env("CASDOOR_OAUTH2_REDIRECT_URL", ""))
    """Optional redirect_uri override for the Casdoor OIDC flow (see AUTHENTIK_OAUTH2_REDIRECT_URL)."""
    LIVEKIT_URL: str = field(default_factory=get_env("LIVEKIT_URL", ""))
    """Public LiveKit server URL clients connect to, e.g. ws://localhost:7880 or wss://livekit.tld"""
    LIVEKIT_API_URL: str = field(default_factory=get_env("LIVEKIT_API_URL", ""))
    """Server-to-server LiveKit HTTP API URL (defaults to LIVEKIT_URL with ws->http)"""
    LIVEKIT_API_KEY: str = field(default_factory=get_env("LIVEKIT_API_KEY", ""))
    """LiveKit API key (matches the server config / --dev default 'devkey')"""
    LIVEKIT_API_SECRET: str = field(default_factory=get_env("LIVEKIT_API_SECRET", ""))
    """LiveKit API secret (matches the server config / --dev default 'secret')"""
    TRANSCRIBE_AGENT_NAME: str = field(default_factory=get_env("TRANSCRIBE_AGENT_NAME", ""))
    """LiveKit agent dispatched into every call room for live transcription.

    Must match the ``TRANSCRIBE_AGENT_NAME`` the sf-transcriber worker
    (deploy/voice/worker.py) registers under. When set, every call join token
    (voice + meeting, topics + DMs + lobby) carries a ``roomConfig.agents``
    dispatch, so LiveKit spawns the transcriber into the room as soon as the
    call starts. Empty = transcription disabled (tokens carry no dispatch)."""
    SPRINTFLOW_VOICE_URL: str = field(default_factory=get_env("SPRINTFLOW_VOICE_URL", ""))
    """Ingestion endpoint URL for the voice pipeline (``/api/voice/transcript``).

    Read by BOTH the sf-transcriber worker (external) and the recording
    transcription job (in-process — the SAQ worker POSTs the meeting
    recording's segments through the same bot-authenticated endpoint, so
    doc filing + `transcript.appended` relay + the summarize chain all
    ride the tested path). Defaults to the local dev backend when empty."""
    SPRINTFLOW_BOT_EMAIL: str = field(default_factory=get_env("SPRINTFLOW_BOT_EMAIL", ""))
    """Email/slug of the transcriber webhook bot (Basic-auth username).

    Seeded by ``app bots seed-transcriber``; the deploy pipeline syncs the
    plaintext key into this .env for the sf-transcriber worker — the
    recording job reads the same pair."""
    SPRINTFLOW_BOT_API_KEY: str = field(default_factory=get_env("SPRINTFLOW_BOT_API_KEY", ""))
    """Plaintext API key of the transcriber webhook bot (Basic-auth password)."""
    AUDIOCPP_STT_URL: str = field(default_factory=get_env("AUDIOCPP_STT_URL", ""))
    """Base URL of a self-hosted audio.cpp server (0xShug0/audio.cpp).

    Serves the whisper models behind meeting-recording transcription AND
    (when the sf-transcriber worker gets the same URL) live transcription
    in non-English languages: ``POST {base}/v1/audio/transcriptions``
    multipart ``model``/``file``/``language``. Model ids must match the
    server's config (``whisper-large-v3`` general purpose + ``burmese``
    for BuzzASR/burmese — see deploy/audiocpp/). Empty = recorded-meeting
    transcription is unavailable and live STT stays on the parakeet
    server."""
    AUDIOCPP_STT_KEY: str = field(default_factory=get_env("AUDIOCPP_STT_KEY", ""))
    """Optional Bearer key — audio.cpp itself has no auth; set this only
    when the server sits behind an authenticating proxy."""
    RECORDING_MAX_BYTES: int = field(default_factory=get_env("RECORDING_MAX_BYTES", 1610612736))
    """Upload cap for meeting recordings (default 1.5 GiB — ~2h at the
    dock's 1.2 Mbps canvas bitrate). Independent of the 150 MB attachment
    cap, which is tuned for chat files."""
    ENV_SECRETS: str = field(default_factory=get_env("ENV_SECRETS", "runtime-secrets"))
    """Path to environment secrets."""

    @property
    def google_oauth_enabled(self) -> bool:
        """Check if Google OAuth is configured.

        Returns:
            True if Google OAuth credentials are set.
        """
        return bool(self.GOOGLE_OAUTH2_CLIENT_ID and self.GOOGLE_OAUTH2_CLIENT_SECRET)

    @property
    def github_oauth_enabled(self) -> bool:
        """Check if GitHub OAuth is configured.

        Returns:
            True if GitHub OAuth credentials are set.
        """
        return bool(self.GITHUB_OAUTH2_CLIENT_ID and self.GITHUB_OAUTH2_CLIENT_SECRET)

    @property
    def authentik_oauth_enabled(self) -> bool:
        """Authentik SSO is configured (client id/secret/base URL all set)."""
        return bool(
            self.AUTHENTIK_OAUTH2_CLIENT_ID and self.AUTHENTIK_OAUTH2_CLIENT_SECRET and self.AUTHENTIK_OAUTH2_BASE_URL
        )

    @property
    def casdoor_oauth_enabled(self) -> bool:
        """Casdoor SSO is configured (client id/secret/base URL all set)."""
        return bool(
            self.CASDOOR_OAUTH2_CLIENT_ID and self.CASDOOR_OAUTH2_CLIENT_SECRET and self.CASDOOR_OAUTH2_BASE_URL
        )

    @property
    def sso_superuser_emails(self) -> set[str]:
        """Parsed SSO auto-superuser allow-list (lowercased, whitespace-stripped)."""
        return {e.strip().lower() for e in self.SSO_SUPERUSER_EMAILS.split(",") if e.strip()}

    @property
    def livekit_enabled(self) -> bool:
        """Voice/meeting calls are configured (URL + API key + secret all set)."""
        return bool(self.LIVEKIT_URL and self.LIVEKIT_API_KEY and self.LIVEKIT_API_SECRET)

    @property
    def slug(self) -> str:
        """Return a slugified name.

        Returns:
            `self.NAME`, all lowercase and hyphens instead of spaces.
        """
        return slugify(self.NAME)

    def get_compression_config(self) -> CompressionConfig:
        return CompressionConfig(backend="gzip")

    def get_cors_config(self) -> CORSConfig:
        # 2026-10-21: normalize scheme-less entries. An HTTP origin ALWAYS
        # carries a scheme, so a bare "localhost:3006" in ALLOWED_CORS_ORIGINS
        # can never match the browser's "http://localhost:3006" — every
        # browser-served page got silent CORS rejections (the dev .env shipped
        # exactly that). Normalize instead of serving dead config.
        origins = [
            origin if origin.startswith(("http://", "https://", "capacitor://")) else f"http://{origin}"
            for origin in cast("list[str]", self.ALLOWED_CORS_ORIGINS)
        ]
        if "https://localhost" not in origins:
            origins.append("https://localhost")
        if "capacitor://localhost" not in origins:
            origins.append("capacitor://localhost")
        return CORSConfig(allow_origins=origins, allow_credentials=True)

    def get_problem_details_config(self) -> ProblemDetailsConfig:
        return ProblemDetailsConfig(enable_for_all_http_exceptions=True)

    def __post_init__(self) -> None:
        # Check if the ALLOWED_CORS_ORIGINS is a string.
        if isinstance(self.ALLOWED_CORS_ORIGINS, str):
            # Check if the string starts with "[" and ends with "]", indicating a list.
            if self.ALLOWED_CORS_ORIGINS.startswith("[") and self.ALLOWED_CORS_ORIGINS.endswith("]"):
                try:
                    # Safely evaluate the string as a Python list.
                    self.ALLOWED_CORS_ORIGINS = json.loads(self.ALLOWED_CORS_ORIGINS)  # pyright: ignore[reportConstantRedefinition]
                except (SyntaxError, ValueError):
                    # Handle potential errors if the string is not a valid Python literal.
                    msg = "ALLOWED_CORS_ORIGINS is not a valid list representation."
                    raise ValueError(msg) from None
            else:
                # Split the string by commas into a list if it is not meant to be a list representation.
                self.ALLOWED_CORS_ORIGINS = [host.strip() for host in self.ALLOWED_CORS_ORIGINS.split(",")]  # pyright: ignore[reportConstantRedefinition]


@dataclass
class LogSettings:
    """Logger configuration"""

    # https://stackoverflow.com/a/1845097/6560549
    EXCLUDE_PATHS: str = r"\A(?!x)x"
    """Regex to exclude paths from logging."""
    INCLUDE_COMPRESSED_BODY: bool = False
    """Include 'body' of compressed responses in log output."""
    LEVEL: int = field(default_factory=get_env("LOG_LEVEL", 30))
    """Stdlib log levels.

    Only emit logs at this level, or higher.
    """
    OBFUSCATE_COOKIES: set[str] = field(default_factory=lambda: {"session", "XSRF-TOKEN"})
    """Request cookie keys to obfuscate."""
    OBFUSCATE_HEADERS: set[str] = field(default_factory=lambda: {"Authorization", "X-API-KEY", "X-XSRF-TOKEN"})
    """Request header keys to obfuscate."""
    REQUEST_FIELDS: list[RequestExtractorField] = field(
        default_factory=get_env(
            "LOG_REQUEST_FIELDS",
            [
                "path",
                "method",
                "query",
                "path_params",
            ],
            list[RequestExtractorField],
        ),
    )
    """Attributes of the [Request][litestar.connection.request.Request] to be
    logged."""
    RESPONSE_FIELDS: list[ResponseExtractorField] = field(
        default_factory=get_env(
            "LOG_RESPONSE_FIELDS",
            ["status_code"],
            type_hint=list[ResponseExtractorField],
        )
    )
    """Attributes of the [Response][litestar.response.Response] to be
    logged."""
    SAQ_LEVEL: int = field(default_factory=get_env("SAQ_LOG_LEVEL", 50))
    """Level to log SAQ logs."""
    SQLALCHEMY_LEVEL: int = field(default_factory=get_env("SQLALCHEMY_LOG_LEVEL", 30))
    """Level to log SQLAlchemy logs."""
    ASGI_ACCESS_LEVEL: int = field(default_factory=get_env("ASGI_ACCESS_LOG_LEVEL", 20))
    """Level to log uvicorn access logs."""
    ASGI_ERROR_LEVEL: int = field(default_factory=get_env("ASGI_ERROR_LOG_LEVEL", 20))
    """Level to log uvicorn error logs."""

    def get_structlog_config(self) -> StructlogConfig:
        from app.lib import log as log_conf

        return StructlogConfig(
            enable_middleware_logging=False,
            structlog_logging_config=StructLoggingConfig(
                log_exceptions="always",
                processors=log_conf.structlog_processors(as_json=not log_conf.is_tty()),
                logger_factory=default_logger_factory(as_json=not log_conf.is_tty()),
                disable_stack_trace={404, 401, 403, NotAuthorizedException, PermissionDeniedException},
                standard_lib_logging_config=LoggingConfig(
                    log_exceptions="always",
                    disable_stack_trace={404, 401, 403, NotAuthorizedException, PermissionDeniedException},
                    root={"level": logging.getLevelName(self.LEVEL), "handlers": ["queue_listener"]},
                    formatters={
                        "standard": {
                            "()": structlog.stdlib.ProcessorFormatter,
                            "processors": log_conf.stdlib_logger_processors(as_json=not log_conf.is_tty()),
                        },
                    },
                    loggers={
                        "saq": {
                            "propagate": False,
                            "level": self.SAQ_LEVEL,
                            "handlers": ["queue_listener"],
                        },
                        "sqlalchemy.engine": {
                            "propagate": False,
                            "level": self.SQLALCHEMY_LEVEL,
                            "handlers": ["queue_listener"],
                        },
                        "sqlalchemy.pool": {
                            "propagate": False,
                            "level": self.SQLALCHEMY_LEVEL,
                            "handlers": ["queue_listener"],
                        },
                        "opentelemetry.sdk.metrics._internal": {
                            "propagate": False,
                            "level": 40,
                            "handlers": ["queue_listener"],
                        },
                        "httpx": {
                            "propagate": False,
                            "level": max(self.LEVEL, logging.WARNING),
                            "handlers": ["queue_listener"],
                        },
                        "httpcore": {
                            "propagate": False,
                            "level": max(self.LEVEL, logging.WARNING),
                            "handlers": ["queue_listener"],
                        },
                        "_granian": {
                            "propagate": False,
                            "level": self.ASGI_ERROR_LEVEL,
                            "handlers": ["queue_listener"],
                        },
                        "granian.server": {
                            "propagate": False,
                            "level": self.ASGI_ERROR_LEVEL,
                            "handlers": ["queue_listener"],
                        },
                        "granian.access": {
                            "propagate": False,
                            "level": self.ASGI_ACCESS_LEVEL,
                            "handlers": ["queue_listener"],
                        },
                    },
                ),
            ),
            middleware_logging_config=LoggingMiddlewareConfig(
                request_log_fields=self.REQUEST_FIELDS,
                response_log_fields=self.RESPONSE_FIELDS,
            ),
        )


@dataclass
class Settings:
    app: AppSettings = field(default_factory=AppSettings)
    db: DatabaseSettings = field(default_factory=DatabaseSettings)
    vite: ViteSettings = field(default_factory=ViteSettings)
    server: ServerSettings = field(default_factory=ServerSettings)
    saq: SaqSettings = field(default_factory=SaqSettings)
    log: LogSettings = field(default_factory=LogSettings)
    email: EmailSettings = field(default_factory=EmailSettings)

    @classmethod
    @lru_cache(maxsize=1, typed=True)
    def from_env(cls, dotenv_filename: str = ".env") -> Settings:
        logger = structlog.get_logger()
        _secret_id = os.environ.get("ENV_SECRETS", None)  # use this to load secrets in a container
        env_file = Path(f"{os.curdir}/{dotenv_filename}")
        env_file_exists = env_file.is_file()
        if env_file_exists:
            console.print(f"[yellow]Loading environment configuration from {dotenv_filename}[/]")
            load_dotenv(env_file, override=False)  # Env vars take precedence over .env file
        try:
            db: DatabaseSettings = DatabaseSettings()
            server: ServerSettings = ServerSettings()
            saq: SaqSettings = SaqSettings()
            vite: ViteSettings = ViteSettings()
            app: AppSettings = AppSettings()
            log: LogSettings = LogSettings()
        except Exception as e:  # noqa: BLE001
            logger.fatal("Could not load settings. %s", e)
            sys.exit(1)
        return Settings(app=app, db=db, vite=vite, server=server, saq=saq, log=log)


def get_settings(dotenv_filename: str = ".env") -> Settings:
    return Settings.from_env(dotenv_filename)


def provide_app_settings() -> AppSettings:
    """Return application settings for dependency injection.

    Returns:
        The application settings instance.
    """
    return get_settings().app
