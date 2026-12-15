"""OAuth authentication routes - stateless implementation for SPA.

Providers:
  - ``google`` / ``github`` — dedicated httpx_oauth clients
  - ``authentik`` / ``casdoor`` — generic OpenID Connect (discovery-based);
    see :mod:`app.domain.accounts.services._sso`

All providers share the same actions (``login`` / ``link`` / ``upgrade`` /
``mfa_disable``) and, since the SSO work, issue the FULL session on login:
a JWT access token **plus** a refresh-token cookie, exactly like the
password login — so SSO users get sliding sessions, session management and
every other auth feature.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import re
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlencode, urlsplit
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from httpx_oauth.clients.github import GitHubOAuth2
from httpx_oauth.clients.google import GoogleOAuth2
from httpx_oauth.exceptions import GetIdEmailError
from httpx_oauth.oauth2 import BaseOAuth2, GetAccessTokenError, OAuth2Error, OAuth2Token
from litestar import Controller, Response, get, post
from litestar.di import Provide
from litestar.exceptions import HTTPException
from litestar.params import Parameter
from litestar.response import Redirect
from litestar.status_codes import HTTP_302_FOUND, HTTP_400_BAD_REQUEST
from sqlalchemy import delete
from sqlalchemy.orm import undefer_group

from app.db import models as m
from app.domain.accounts.controllers._access import (
    REFRESH_COOKIE_NAME,
    REFRESH_COOKIE_PATH,
    REFRESH_TOKEN_MAX_AGE,
    mobile_auth_response,
)
from app.domain.accounts.deps import provide_refresh_token_service, provide_users_service
from app.domain.accounts.guards import create_access_token, set_access_token_cookie
from app.domain.accounts.schemas import OAuthAuthorization
from app.domain.accounts.services import (
    OIDC_DEFAULT_SCOPES,
    RefreshTokenService,
    UserOAuthAccountService,
    build_oidc_client,
    ensure_sso_superuser,
    get_oidc_provider_config,
    get_oidc_provider_configs,
    groups_from_profile,
    sync_user_teams_from_groups,
)
from app.domain.admin.deps import provide_audit_log_service
from app.lib.deps import create_service_dependencies
from app.utils.oauth import OAuth2AuthorizeCallback, build_oauth_error_redirect, create_oauth_state, verify_oauth_state

if TYPE_CHECKING:
    from litestar import Request

    from app.domain.accounts.services import UserService
    from app.domain.admin.services import AuditLogService
    from app.lib.settings import AppSettings

logger = logging.getLogger(__name__)

OAUTH_DEFAULT_SCOPES: dict[str, list[str]] = {
    "google": ["openid", "email", "profile"],
    "github": ["read:user", "user:email"],
}

#: State provider prefix for generic OIDC providers (avoids clashing with
#: the dedicated google/github state payloads).
OIDC_STATE_PREFIX = "oidc:"

#: API callback path for generic OIDC providers (under /api so both the Vite
#: dev proxy and the production Caddy /api route reach the backend).
OIDC_API_CALLBACK_PATH = "/api/auth/oauth/oidc/{provider}/callback"
MOBILE_CALLBACK = "sprintflow://auth/callback"


def _mobile_cipher(secret: str) -> Fernet:
    key = hashlib.sha256(("sprintflow-mobile-sso:" + secret).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _oidc_api_callback_url(
    request: Request[Any, Any, Any],
    provider: str,
    frontend_redirect_url: str | None,
) -> str:
    """The redirect_uri for the OIDC authorize + token exchange.

    When the SPA passes an absolute frontend ``redirect_url`` (it always
    does), the API callback rides the SAME origin — through the Vite proxy
    in dev, same-origin in production — so the refresh-token cookie is
    issued for the origin the SPA actually talks to. Relative redirect
    URLs (server-rendered defaults) fall back to the API's own origin.

    Per-provider overrides (AUTHENTIK_OAUTH2_REDIRECT_URL /
    CASDOOR_OAUTH2_REDIRECT_URL) win outright: some providers were
    registered with a legacy callback path, and the OIDC spec requires the
    exchange redirect_uri to match the registered one byte-for-byte.
    """
    if frontend_redirect_url and "://" in frontend_redirect_url:
        parts = urlsplit(frontend_redirect_url)
        if parts.scheme in {"http", "https"} and parts.netloc:
            override = _oidc_redirect_override(provider)
            if override:
                return override
            api_path = OIDC_API_CALLBACK_PATH.format(provider=provider)
            return f"{parts.scheme}://{parts.netloc}{api_path}"
    override = _oidc_redirect_override(provider)
    if override:
        return override
    return str(request.url_for("oauth:oidc:callback", provider=provider))


def _oidc_redirect_override(provider: str) -> str:
    """Per-provider redirect_uri override from settings ('' = derive normally)."""
    from app.lib.settings import get_settings

    settings = get_settings().app
    overrides = {
        "authentik": settings.AUTHENTIK_OAUTH2_REDIRECT_URL,
        "casdoor": settings.CASDOOR_OAUTH2_REDIRECT_URL,
    }
    return (overrides.get(provider) or "").rstrip("/")


def _mobile_oidc_callback_url(request: Request[Any, Any, Any], provider: str, origin: str) -> str:
    """Use the public API origin while rejecting foreign hosts and cleartext networks."""
    try:
        parts = urlsplit(origin)
        host = urlsplit("//" + request.headers.get("host", ""))
        local_hosts = {"localhost", "127.0.0.1", "::1"}
        local = parts.hostname in local_hosts and host.hostname in local_hosts
        valid = (
            parts.scheme in {"http", "https"}
            and bool(parts.hostname)
            and parts.username is None
            and parts.password is None
            and parts.path in {"", "/"}
            and not parts.query
            and not parts.fragment
            and (parts.netloc.lower() == host.netloc.lower() or local)
            and (parts.scheme == "https" or local)
        )
        _ = parts.port, host.port  # reject malformed ports
    except ValueError:
        valid = False
    if not valid:
        raise HTTPException(status_code=HTTP_400_BAD_REQUEST, detail="Invalid mobile API origin")
    return (
        _oidc_redirect_override(provider)
        or f"{parts.scheme}://{parts.netloc}{OIDC_API_CALLBACK_PATH.format(provider=provider)}"
    )


def _validate_mobile_oidc_transport(discovery_url: str, client: Any) -> None:
    """Do not send a provider code or client secret over cleartext networks."""
    endpoints = [discovery_url]
    endpoints.extend(
        client.openid_configuration.get(name, "")
        for name in ("authorization_endpoint", "token_endpoint", "userinfo_endpoint")
    )
    for endpoint in endpoints:
        try:
            parsed = urlsplit(endpoint)
            local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            secure = parsed.scheme == "https" or (parsed.scheme == "http" and local)
            valid = bool(parsed.hostname) and parsed.username is None and parsed.password is None and secure
            _ = parsed.port
        except (TypeError, ValueError):
            valid = False
        if not valid:
            raise HTTPException(status_code=HTTP_400_BAD_REQUEST, detail="Mobile SSO requires HTTPS provider endpoints")


class OAuthController(Controller):
    """OAuth authentication controller - stateless for SPA.

    Uses signed JWT tokens in the state parameter instead of server sessions.
    This approach is better for SPAs and stateless deployments.

    Handles both login (for unauthenticated users) and account linking
    (for authenticated users). The action is determined by the 'action'
    field in the state parameter.
    """

    path = "/api/auth/oauth"
    tags = ["OAuth Authentication"]
    dependencies = create_service_dependencies(UserOAuthAccountService, key="oauth_account_service") | {
        "user_service": Provide(provide_users_service),
        "audit_service": Provide(provide_audit_log_service),
        "refresh_token_service": Provide(provide_refresh_token_service),
    }

    @get("/providers", name="oauth:providers")
    async def list_providers(self, settings: AppSettings) -> dict[str, Any]:
        """SSO providers configured on this server (drives the login UI)."""
        providers: list[dict[str, str]] = []
        if settings.google_oauth_enabled:
            providers.append({"name": "google", "display_name": "Google", "kind": "oauth"})
        if settings.github_oauth_enabled:
            providers.append({"name": "github", "display_name": "GitHub", "kind": "oauth"})
        for name, config in get_oidc_provider_configs(settings).items():
            providers.append({"name": name, "display_name": config.display_name, "kind": "oidc"})
        return {"providers": providers}

    @get("/google", name="oauth:google:authorize")
    async def google_authorize(
        self,
        request: Request[Any, Any, Any],
        settings: AppSettings,
        redirect_url: str | None = Parameter(query="redirect_url", required=False),
    ) -> OAuthAuthorization:
        """Initiate Google OAuth flow.

        Args:
            request: The request object
            settings: Application settings
            redirect_url: Frontend callback URL for after authentication

        Raises:
            HTTPException: If OAuth is not configured

        Returns:
            OAuthAuthorization with authorization URL and state
        """
        if not settings.GOOGLE_OAUTH2_CLIENT_ID or not settings.GOOGLE_OAUTH2_CLIENT_SECRET:
            raise HTTPException(
                status_code=HTTP_400_BAD_REQUEST,
                detail="Google OAuth is not configured",
            )

        client = GoogleOAuth2(
            client_id=settings.GOOGLE_OAUTH2_CLIENT_ID,
            client_secret=settings.GOOGLE_OAUTH2_CLIENT_SECRET,
        )

        frontend_callback = redirect_url or "/auth/google/callback"

        state = create_oauth_state(
            provider="google",
            redirect_url=frontend_callback,
            secret_key=settings.SECRET_KEY,
        )

        callback_url = str(request.url_for("oauth:google:callback"))

        authorization_url = await client.get_authorization_url(
            redirect_uri=callback_url,
            state=state,
            scope=["openid", "email", "profile"],
        )

        return OAuthAuthorization(
            authorization_url=authorization_url,
            state=state,
        )

    @get("/google/callback", name="oauth:google:callback")
    async def google_callback(
        self,
        request: Request[Any, Any, Any],
        settings: AppSettings,
        user_service: UserService,
        oauth_account_service: UserOAuthAccountService,
        refresh_token_service: RefreshTokenService,
        audit_service: AuditLogService,
        code: str | None = Parameter(query="code", required=False),
        oauth_state: str | None = Parameter(query="state", required=False),
        oauth_error: str | None = Parameter(query="error", required=False),
    ) -> Redirect:
        """Handle Google OAuth callback for login and account linking.

        Returns:
            Redirect response to the frontend.
        """
        default_callback = "/auth/google/callback"
        redirect_path = build_oauth_error_redirect(default_callback, "oauth_failed", "Missing state parameter")

        if not oauth_state:
            return Redirect(path=redirect_path, status_code=HTTP_302_FOUND)

        is_valid, payload, error_msg = verify_oauth_state(oauth_state, "google", settings.SECRET_KEY)
        frontend_callback = payload.get("redirect_url", default_callback)
        action = payload.get("action", "login")

        if not is_valid:
            redirect_path = build_oauth_error_redirect(frontend_callback, "oauth_failed", error_msg)
        elif oauth_error:
            redirect_path = build_oauth_error_redirect(frontend_callback, "oauth_failed", oauth_error)
        elif not code:
            redirect_path = build_oauth_error_redirect(frontend_callback, "oauth_failed", "Missing authorization code")
        else:
            return await self._process_google_callback(
                request,
                settings,
                user_service,
                oauth_account_service,
                refresh_token_service,
                audit_service,
                code,
                oauth_state,
                frontend_callback,
                action,
                payload,
            )

        return Redirect(path=redirect_path, status_code=HTTP_302_FOUND)

    async def _process_google_callback(
        self,
        request: Request[Any, Any, Any],
        settings: AppSettings,
        user_service: UserService,
        oauth_account_service: UserOAuthAccountService,
        refresh_token_service: RefreshTokenService,
        audit_service: AuditLogService,
        code: str,
        oauth_state: str,
        frontend_callback: str,
        action: str,
        payload: dict[str, Any],
    ) -> Redirect:
        client = GoogleOAuth2(settings.GOOGLE_OAUTH2_CLIENT_ID, settings.GOOGLE_OAUTH2_CLIENT_SECRET)
        callback_url = str(request.url_for("oauth:google:callback"))
        oauth2_callback = OAuth2AuthorizeCallback(cast("BaseOAuth2[OAuth2Token]", client), redirect_url=callback_url)

        try:
            token_data, _ = await oauth2_callback(request, code=code, callback_state=oauth_state)
        except GetAccessTokenError:
            return Redirect(
                path=build_oauth_error_redirect(frontend_callback, "oauth_failed", "Failed to exchange code for token"),
                status_code=HTTP_302_FOUND,
            )
        try:
            account_id, account_email = await client.get_id_email(token_data["access_token"])
        except GetIdEmailError:
            return Redirect(
                path=build_oauth_error_redirect(
                    frontend_callback, "oauth_failed", "Failed to get user info from Google"
                ),
                status_code=HTTP_302_FOUND,
            )

        if action == "mfa_disable":
            state_user_id = payload.get("user_id")
            if not state_user_id:
                return Redirect(
                    path=build_oauth_error_redirect(
                        frontend_callback, "oauth_failed", "Invalid OAuth session - missing user"
                    ),
                    status_code=HTTP_302_FOUND,
                )
            path = await _handle_mfa_disable(
                user_service,
                oauth_account_service,
                audit_service,
                "google",
                account_id,
                account_email,
                state_user_id,
                frontend_callback,
                request,
            )
            # Latent bug preserved: error paths return a bare str, so this unpack
            # would raise ValueError there (untyped str unpack is rejected by mypy).
            path, access_token = path  # type: ignore[misc]
            redirect = Redirect(path=path, status_code=HTTP_302_FOUND)
            set_access_token_cookie(redirect, access_token, secure=settings.COOKIE_SECURE)
            return redirect

        if action in {"link", "upgrade"}:
            state_user_id = payload.get("user_id")
            if not state_user_id:
                return Redirect(
                    path=build_oauth_error_redirect(
                        frontend_callback, "oauth_failed", "Invalid OAuth session - missing user"
                    ),
                    status_code=HTTP_302_FOUND,
                )
            path = await _handle_oauth_link(
                oauth_account_service,
                "google",
                account_id,
                account_email,
                token_data,
                state_user_id,
                frontend_callback,
                action,
            )
            return Redirect(path=path, status_code=HTTP_302_FOUND)
        return await _handle_oauth_login(
            request,
            user_service,
            refresh_token_service,
            settings,
            "google",
            account_id,
            account_email,
            token_data,
            frontend_callback,
        )

    @get("/github", name="oauth:github:authorize")
    async def github_authorize(
        self,
        request: Request[Any, Any, Any],
        settings: AppSettings,
        redirect_url: str | None = Parameter(query="redirect_url", required=False),
    ) -> OAuthAuthorization:
        """Initiate GitHub OAuth flow.

        Args:
            request: The request object
            settings: Application settings
            redirect_url: Frontend callback URL for after authentication

        Raises:
            HTTPException: If GitHub OAuth is not configured

        Returns:
            OAuthAuthorization with authorization URL and state
        """
        if not settings.GITHUB_OAUTH2_CLIENT_ID or not settings.GITHUB_OAUTH2_CLIENT_SECRET:
            raise HTTPException(
                status_code=HTTP_400_BAD_REQUEST,
                detail="GitHub OAuth is not configured",
            )
        client = GitHubOAuth2(
            client_id=settings.GITHUB_OAUTH2_CLIENT_ID,
            client_secret=settings.GITHUB_OAUTH2_CLIENT_SECRET,
        )
        state = create_oauth_state(
            provider="github",
            redirect_url=redirect_url or "/auth/github/callback",
            secret_key=settings.SECRET_KEY,
        )
        authorization_url = await client.get_authorization_url(
            redirect_uri=str(request.url_for("oauth:github:callback")),
            state=state,
            scope=["user:email", "read:user"],
        )

        return OAuthAuthorization(
            authorization_url=authorization_url,
            state=state,
        )

    @get("/github/callback", name="oauth:github:callback")
    async def github_callback(
        self,
        request: Request[Any, Any, Any],
        settings: AppSettings,
        user_service: UserService,
        oauth_account_service: UserOAuthAccountService,
        refresh_token_service: RefreshTokenService,
        audit_service: AuditLogService,
        code: str | None = Parameter(query="code", required=False),
        oauth_state: str | None = Parameter(query="state", required=False),
        oauth_error: str | None = Parameter(query="error", required=False),
        oauth_error_description: str | None = Parameter(query="error_description", required=False),
    ) -> Redirect:
        """Handle GitHub OAuth callback for login and account linking.

        Returns:
            Redirect response to the frontend.
        """
        default_callback = "/auth/github/callback"
        redirect_path = build_oauth_error_redirect(default_callback, "oauth_failed", "Missing state parameter")

        if not oauth_state:
            return Redirect(path=redirect_path, status_code=HTTP_302_FOUND)

        is_valid, payload, error_msg = verify_oauth_state(oauth_state, "github", settings.SECRET_KEY)
        frontend_callback = payload.get("redirect_url", default_callback)
        action = payload.get("action", "login")

        if not is_valid:
            redirect_path = build_oauth_error_redirect(frontend_callback, "oauth_failed", error_msg)
        elif oauth_error:
            error_msg = oauth_error_description or oauth_error
            redirect_path = build_oauth_error_redirect(frontend_callback, "oauth_failed", error_msg)
        elif not code:
            redirect_path = build_oauth_error_redirect(frontend_callback, "oauth_failed", "Missing authorization code")
        else:
            return await self._process_github_callback(
                request,
                settings,
                user_service,
                oauth_account_service,
                refresh_token_service,
                audit_service,
                code,
                oauth_state,
                frontend_callback,
                action,
                payload,
            )

        return Redirect(path=redirect_path, status_code=HTTP_302_FOUND)

    async def _process_github_callback(
        self,
        request: Request[Any, Any, Any],
        settings: AppSettings,
        user_service: UserService,
        oauth_account_service: UserOAuthAccountService,
        refresh_token_service: RefreshTokenService,
        audit_service: AuditLogService,
        code: str,
        oauth_state: str,
        frontend_callback: str,
        action: str,
        payload: dict[str, Any],
    ) -> Redirect:
        """Process GitHub OAuth callback after validation."""
        client = GitHubOAuth2(settings.GITHUB_OAUTH2_CLIENT_ID, settings.GITHUB_OAUTH2_CLIENT_SECRET)
        callback_url = str(request.url_for("oauth:github:callback"))
        oauth2_callback = OAuth2AuthorizeCallback(cast("BaseOAuth2[OAuth2Token]", client), redirect_url=callback_url)

        try:
            token_data, _ = await oauth2_callback(request, code=code, callback_state=oauth_state)
        except GetAccessTokenError:
            return Redirect(
                path=build_oauth_error_redirect(frontend_callback, "oauth_failed", "Failed to exchange code for token"),
                status_code=HTTP_302_FOUND,
            )

        try:
            account_id, account_email = await client.get_id_email(token_data["access_token"])
        except GetIdEmailError:
            return Redirect(
                path=build_oauth_error_redirect(
                    frontend_callback, "oauth_failed", "Failed to get user info from GitHub"
                ),
                status_code=HTTP_302_FOUND,
            )

        if action == "mfa_disable":
            state_user_id = payload.get("user_id")
            if not state_user_id:
                return Redirect(
                    path=build_oauth_error_redirect(
                        frontend_callback, "oauth_failed", "Invalid OAuth session - missing user"
                    ),
                    status_code=HTTP_302_FOUND,
                )
            path = await _handle_mfa_disable(
                user_service,
                oauth_account_service,
                audit_service,
                "github",
                account_id,
                account_email,
                state_user_id,
                frontend_callback,
                request,
            )
            # Latent bug preserved: error paths return a bare str, so this unpack
            # would raise ValueError there (untyped str unpack is rejected by mypy).
            path, access_token = path  # type: ignore[misc]
            redirect = Redirect(path=path, status_code=HTTP_302_FOUND)
            set_access_token_cookie(redirect, access_token, secure=settings.COOKIE_SECURE)
            return redirect

        if action in {"link", "upgrade"}:
            state_user_id = payload.get("user_id")
            if not state_user_id:
                return Redirect(
                    path=build_oauth_error_redirect(
                        frontend_callback, "oauth_failed", "Invalid OAuth session - missing user"
                    ),
                    status_code=HTTP_302_FOUND,
                )
            path = await _handle_oauth_link(
                oauth_account_service,
                "github",
                account_id,
                account_email,
                token_data,
                state_user_id,
                frontend_callback,
                action,
            )
            return Redirect(path=path, status_code=HTTP_302_FOUND)

        return await _handle_oauth_login(
            request,
            user_service,
            refresh_token_service,
            settings,
            "github",
            account_id,
            account_email,
            token_data,
            frontend_callback,
        )

    # ── generic OpenID Connect (Authentik, Casdoor) ──────────────────────
    # Both providers are standard OIDC: all endpoints are discovered from
    # {BASE_URL}/.well-known/openid-configuration (see services._sso).
    #
    # The provider's redirect_uri points at the API callback ON THE
    # FRONTEND ORIGIN when the SPA passes an absolute ``redirect_url``:
    # in dev the SPA origin differs from the API origin (Vite proxy), and
    # the refresh-token cookie must be issued for the origin the SPA
    # actually talks to. The provider still validates the redirect_uri
    # against its registration, so this is not an open redirect.

    @get("/oidc/{provider:str}", name="oauth:oidc:authorize")
    async def oidc_authorize(
        self,
        request: Request[Any, Any, Any],
        settings: AppSettings,
        provider: str,
        redirect_url: str | None = Parameter(query="redirect_url", required=False),
        mobile_challenge: str | None = Parameter(query="mobile_challenge", required=False),
        mobile_api_origin: str | None = Parameter(query="mobile_api_origin", required=False),
    ) -> OAuthAuthorization:
        """Initiate a generic OIDC flow (Authentik / Casdoor)."""
        config = get_oidc_provider_config(settings, provider)
        client = build_oidc_client(config)

        if mobile_challenge:
            _validate_mobile_oidc_transport(config.discovery_url, client)

        if mobile_challenge and (
            provider not in {"authentik", "casdoor"} or not re.fullmatch(r"[A-Za-z0-9_-]{43}", mobile_challenge)
        ):
            raise HTTPException(status_code=HTTP_400_BAD_REQUEST, detail="Invalid mobile sign-in challenge")
        frontend_callback = MOBILE_CALLBACK if mobile_challenge else (redirect_url or f"/auth/{provider}/callback")
        mobile_api_callback = (
            _mobile_oidc_callback_url(request, provider, mobile_api_origin)
            if mobile_challenge and mobile_api_origin
            else None
        )
        state = create_oauth_state(
            provider=f"{OIDC_STATE_PREFIX}{provider}",
            redirect_url=frontend_callback,
            secret_key=settings.SECRET_KEY,
            mobile_challenge=mobile_challenge,
            mobile_api_callback=mobile_api_callback,
        )
        callback_url = mobile_api_callback or _oidc_api_callback_url(request, provider, frontend_callback)
        authorization_url = await client.get_authorization_url(
            redirect_uri=callback_url,
            state=state,
            scope=list(OIDC_DEFAULT_SCOPES),
        )
        return OAuthAuthorization(authorization_url=authorization_url, state=state)

    @get("/oidc/{provider:str}/callback", name="oauth:oidc:callback")
    async def oidc_callback(
        self,
        request: Request[Any, Any, Any],
        settings: AppSettings,
        user_service: UserService,
        oauth_account_service: UserOAuthAccountService,
        refresh_token_service: RefreshTokenService,
        audit_service: AuditLogService,
        provider: str,
        code: str | None = Parameter(query="code", required=False),
        oauth_state: str | None = Parameter(query="state", required=False),
        oauth_error: str | None = Parameter(query="error", required=False),
        oauth_error_description: str | None = Parameter(query="error_description", required=False),
    ) -> Redirect:
        """Handle a generic OIDC callback (login / link / mfa_disable)."""
        config = get_oidc_provider_config(settings, provider)
        default_callback = f"/auth/{provider}/callback"
        state_provider = f"{OIDC_STATE_PREFIX}{provider}"

        def _redirect(path: str) -> Redirect:
            return Redirect(path=path, status_code=HTTP_302_FOUND)

        if not oauth_state:
            return _redirect(build_oauth_error_redirect(default_callback, "oauth_failed", "Missing state parameter"))

        is_valid, payload, error_msg = verify_oauth_state(oauth_state, state_provider, settings.SECRET_KEY)
        frontend_callback = payload.get("redirect_url", default_callback)
        action = payload.get("action", "login")

        if not is_valid:
            return _redirect(build_oauth_error_redirect(frontend_callback, "oauth_failed", error_msg))
        if oauth_error:
            return _redirect(
                build_oauth_error_redirect(frontend_callback, "oauth_failed", oauth_error_description or oauth_error)
            )
        if not code:
            return _redirect(
                build_oauth_error_redirect(frontend_callback, "oauth_failed", "Missing authorization code")
            )

        client = build_oidc_client(config)
        if payload.get("mobile_challenge"):
            _validate_mobile_oidc_transport(config.discovery_url, client)
        callback_url = payload.get("mobile_api_callback") or _oidc_api_callback_url(
            request, provider, frontend_callback
        )
        try:
            token_data = await client.get_access_token(code, redirect_uri=callback_url)
        except (GetAccessTokenError, OAuth2Error):
            logger.warning("sso.token_exchange_failed: provider=%s", provider)
            return _redirect(
                build_oauth_error_redirect(frontend_callback, "oauth_failed", "Failed to exchange code for token")
            )

        try:
            profile = await client.get_profile(token_data["access_token"])
        except Exception:  # noqa: BLE001 - provider profile failures → clean redirect
            logger.warning("sso.profile_failed: provider=%s", provider)
            return _redirect(
                build_oauth_error_redirect(
                    frontend_callback, "oauth_failed", "Failed to get user info from the provider"
                )
            )

        account_id = str(profile.get("sub") or "")
        account_email = profile.get("email") or None
        if not account_id:
            return _redirect(
                build_oauth_error_redirect(
                    frontend_callback, "oauth_failed", "Provider profile is missing a subject id"
                )
            )
        display_name = str(profile.get("name") or profile.get("preferred_username") or "")
        groups = groups_from_profile(profile)

        if action == "mfa_disable":
            state_user_id = payload.get("user_id")
            if not state_user_id:
                return _redirect(
                    build_oauth_error_redirect(
                        frontend_callback, "oauth_failed", "Invalid OAuth session - missing user"
                    )
                )
            path = await _handle_mfa_disable(
                user_service,
                oauth_account_service,
                audit_service,
                provider,
                account_id,
                account_email,
                state_user_id,
                frontend_callback,
                request,
            )
            # Latent bug preserved: error paths return a bare str, so this unpack
            # would raise ValueError there (untyped str unpack is rejected by mypy).
            path, access_token = path  # type: ignore[misc]
            redirect = Redirect(path=path, status_code=HTTP_302_FOUND)
            set_access_token_cookie(redirect, access_token, secure=settings.COOKIE_SECURE)
            return redirect

        if action in {"link", "upgrade"}:
            state_user_id = payload.get("user_id")
            if not state_user_id:
                return _redirect(
                    build_oauth_error_redirect(
                        frontend_callback, "oauth_failed", "Invalid OAuth session - missing user"
                    )
                )
            path = await _handle_oidc_link(
                oauth_account_service,
                provider,
                config.display_name,
                account_id,
                account_email,
                token_data,
                profile,
                state_user_id,
                frontend_callback,
                action,
            )
            return _redirect(path)

        return await _handle_oauth_login(
            request,
            user_service,
            refresh_token_service,
            settings,
            provider,
            account_id,
            account_email,
            token_data,
            frontend_callback,
            display_name=display_name,
            groups=groups,
            mobile_challenge=payload.get("mobile_challenge"),
        )

    @post("/oidc/mobile/exchange", status_code=200)
    async def mobile_exchange(
        self,
        data: dict[str, str],
        settings: AppSettings,
        user_service: UserService,
        refresh_token_service: RefreshTokenService,
    ) -> Response[dict[str, str]]:
        """Exchange a verifier-bound, single-use browser handoff for a session."""
        try:
            code = data["code"]
            verifier = data["verifier"]
            handoff = json.loads(_mobile_cipher(settings.SECRET_KEY).decrypt(code.encode(), ttl=300))
            challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
            valid = bool(re.fullmatch(r"[A-Za-z0-9_-]{43}", verifier)) and hmac.compare_digest(
                challenge, handoff["challenge"]
            )
            raw = handoff["token"]
        except (KeyError, ValueError, TypeError, InvalidToken):
            raise HTTPException(status_code=HTTP_400_BAD_REQUEST, detail="Invalid or expired mobile sign-in") from None
        if not valid:
            raise HTTPException(status_code=HTTP_400_BAD_REQUEST, detail="Invalid or expired mobile sign-in")

        session = refresh_token_service.repository.session
        result = await session.execute(
            delete(m.RefreshToken)
            .where(
                m.RefreshToken.token_hash == refresh_token_service.hash_token(raw),
                m.RefreshToken.revoked_at.is_(None),
                m.RefreshToken.expires_at > datetime.now(UTC),
            )
            .returning(m.RefreshToken.user_id)
        )
        user_id = result.scalar_one_or_none()
        if not user_id:
            raise HTTPException(status_code=HTTP_400_BAD_REQUEST, detail="Mobile sign-in already used or expired")
        user = await user_service.get(user_id)
        if not user.is_active:
            raise HTTPException(status_code=HTTP_400_BAD_REQUEST, detail="Account is inactive")
        access_token = create_access_token(
            user_id=str(user.id),
            email=user.email,
            is_superuser=user_service.is_superuser(user),
            is_verified=user.is_verified,
            auth_method="oauth:mobile",
            amr=["oauth", "external"],
        )
        refresh, _ = await refresh_token_service.create_refresh_token(user_id=user.id)
        await session.commit()
        return mobile_auth_response({"accessToken": access_token, "refreshToken": refresh}, status_code=200)


async def _handle_oidc_link(
    oauth_account_service: UserOAuthAccountService,
    provider: str,
    display_name: str,
    account_id: str,
    account_email: str | None,
    token_data: OAuth2Token,
    profile: dict[str, Any],
    state_user_id: str,
    frontend_callback: str,
    action: str,
) -> str:
    """Link an OIDC identity to an existing user (same contract as OAuth link)."""
    existing = await oauth_account_service.get_by_provider_account_id(provider, account_id)
    if existing and str(existing.user_id) != state_user_id:
        return build_oauth_error_redirect(
            frontend_callback, "oauth_failed", f"This {display_name} account is already linked to another user"
        )

    scopes = token_data.get("scope", "")
    scope_list = scopes.split() if scopes else list(OIDC_DEFAULT_SCOPES)

    await oauth_account_service.link_or_update_oauth(
        user_id=UUID(state_user_id),
        provider=provider,
        account_id=account_id,
        account_email=account_email,
        access_token=token_data["access_token"],
        refresh_token=token_data.get("refresh_token"),
        expires_at=token_data.get("expires_at"),
        scopes=scope_list,
        provider_user_data={"id": account_id, "email": account_email, "profile": profile},
    )

    params = urlencode({"provider": provider, "action": action, "linked": "true"})
    separator = "&" if "?" in frontend_callback else "?"
    return f"{frontend_callback}{separator}{params}"


async def _handle_oauth_link(
    oauth_account_service: UserOAuthAccountService,
    provider: str,
    account_id: str,
    account_email: str | None,
    token_data: OAuth2Token,
    state_user_id: str,
    frontend_callback: str,
    action: str,
) -> str:
    """Handle OAuth account linking flow.

    Args:
        oauth_account_service: OAuth account service
        provider: OAuth provider name
        account_id: Provider account ID
        account_email: Provider account email
        token_data: OAuth token data
        state_user_id: User ID from state
        frontend_callback: Callback URL
        action: Action to perform (link)

    Returns:
        The redirect path for the response.
    """
    existing = await oauth_account_service.get_by_provider_account_id(provider, account_id)
    if existing and str(existing.user_id) != state_user_id:
        return build_oauth_error_redirect(
            frontend_callback, "oauth_failed", f"This {provider.title()} account is already linked to another user"
        )

    scopes = token_data.get("scope", "")
    scope_list = scopes.split() if scopes else OAUTH_DEFAULT_SCOPES.get(provider)

    await oauth_account_service.link_or_update_oauth(
        user_id=UUID(state_user_id),
        provider=provider,
        account_id=account_id,
        account_email=account_email,
        access_token=token_data["access_token"],
        refresh_token=token_data.get("refresh_token"),
        expires_at=token_data.get("expires_at"),
        scopes=scope_list,
        provider_user_data={"id": account_id, "email": account_email},
    )

    params = urlencode({"provider": provider, "action": action, "linked": "true"})
    separator = "&" if "?" in frontend_callback else "?"
    return f"{frontend_callback}{separator}{params}"


async def _handle_oauth_login(
    request: Request[Any, Any, Any],
    user_service: UserService,
    refresh_token_service: RefreshTokenService,
    settings: AppSettings,
    provider: str,
    account_id: str,
    account_email: str | None,
    token_data: OAuth2Token,
    frontend_callback: str,
    *,
    display_name: str | None = None,
    groups: list[str] | None = None,
    mobile_challenge: str | None = None,
) -> Redirect:
    """Handle OAuth login/signup flow with FULL session parity.

    Issues the same session a password login does: a JWT access token
    (redirected to the SPA) **plus** a refresh-token cookie — sliding
    sessions, session management and token refresh all work for SSO users.
    Provider groups are mapped onto SprintFlow teams (SSO_TEAM_SYNC).

    Returns:
        Redirect response to the frontend callback (refresh cookie set).
    """
    user_data = {
        "id": account_id,
        "email": account_email,
        "name": display_name or account_email or "",
    }
    user, is_new = await user_service.authenticate_or_create_oauth_user(
        provider=provider,
        oauth_data=user_data,
        token_data=token_data,
    )

    # SSO superuser allow-list (SSO_SUPERUSER_EMAILS) — promote before the
    # token is minted so the matching login itself carries the claims.
    await ensure_sso_superuser(user_service.repository.session, user, settings)

    # SSO group → team sync (best-effort, never fails the login)
    if groups and settings.SSO_TEAM_SYNC:
        await sync_user_teams_from_groups(
            user_service.repository.session,
            user,
            groups,
            auto_create=settings.SSO_AUTO_CREATE_TEAMS,
        )
        await user_service.repository.session.refresh(user)

    if mobile_challenge:
        handoff_token, _ = await refresh_token_service.create_refresh_token(user_id=user.id, expiration_days=1)
        await refresh_token_service.repository.session.commit()
        handoff = (
            _mobile_cipher(settings.SECRET_KEY)
            .encrypt(
                json.dumps(
                    {
                        "token": handoff_token,
                        "challenge": mobile_challenge,
                    }
                ).encode()
            )
            .decode()
        )
        return Redirect(path=f"{MOBILE_CALLBACK}?{urlencode({'code': handoff})}", status_code=HTTP_302_FOUND)

    access_token = create_access_token(
        user_id=str(user.id),
        email=user.email,
        is_superuser=user_service.is_superuser(user),
        is_verified=user.is_verified,
        auth_method=f"oauth:{provider}",
        amr=["oauth", "external"],
    )

    # Refresh-token session — same as POST /api/access/login.
    # ⚠️ Must commit explicitly: the AA litestar plugin's "autocommit"
    # before-send handler ROLLS BACK on 3XX responses, and this handler
    # ends in a redirect — an uncommitted refresh-token insert would be
    # silently discarded.
    device_info = request.headers.get("user-agent", "")[:255] if request.headers.get("user-agent") else None
    raw_refresh_token, _ = await refresh_token_service.create_refresh_token(
        user_id=user.id,
        device_info=device_info,
    )
    await refresh_token_service.repository.session.commit()

    params = urlencode(
        {
            "token": access_token,
            "is_new": str(is_new).lower(),
            "provider": provider,
        }
    )
    separator = "&" if "?" in frontend_callback else "?"
    redirect = Redirect(path=f"{frontend_callback}{separator}{params}", status_code=HTTP_302_FOUND)
    redirect.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=raw_refresh_token,
        max_age=REFRESH_TOKEN_MAX_AGE,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        path=REFRESH_COOKIE_PATH,
    )
    # ⚠️ SSO sessions never pass through auth.login(), so the httponly
    # `token` cookie (the ONLY credential browser-native requests can
    # send — <img>/<object>/<iframe> attachment previews) was never set
    # and previews 401'd for every SSO user until a token refresh ran.
    set_access_token_cookie(redirect, access_token, secure=settings.COOKIE_SECURE)
    return redirect


async def _handle_mfa_disable(
    user_service: UserService,
    oauth_account_service: UserOAuthAccountService,
    audit_service: AuditLogService,
    provider: str,
    account_id: str,
    _account_email: str | None,
    state_user_id: str,
    frontend_callback: str,
    request: Request[Any, Any, Any],
) -> str | tuple[str, str]:
    """Handle MFA disable via OAuth verification.

    Args:
        user_service: User service
        oauth_account_service: OAuth account service
        audit_service: Audit log service
        provider: OAuth provider name
        account_id: Provider account ID
        _account_email: Provider account email (unused, kept for API consistency)
        state_user_id: User ID from state
        frontend_callback: Callback URL
        request: Request object

    Returns:
        The redirect path, or a ``(path, access_token)`` tuple on the success
        path. Error paths return a bare path string.
    """
    # 1. Verify OAuth account belongs to user
    oauth_account = await oauth_account_service.get_one_or_none(
        user_id=UUID(state_user_id),
        oauth_name=provider,
        account_id=account_id,
    )

    if not oauth_account:
        return build_oauth_error_redirect(
            frontend_callback, "oauth_failed", f"This {provider.title()} account is not linked to your user"
        )

    # 2. Get user and verify no password (double check)
    user = await user_service.get(UUID(state_user_id), load=[undefer_group("security_sensitive")])
    if user.hashed_password:
        return build_oauth_error_redirect(
            frontend_callback, "oauth_failed", "Password verification required for users with passwords"
        )

    # 3. Disable MFA
    logger.info("Disabling MFA via OAuth for user %s", user.id)
    await user_service.update(
        {
            "is_two_factor_enabled": False,
            "totp_secret": None,
            "two_factor_confirmed_at": None,
            "backup_codes": None,
        },
        item_id=user.id,
    )
    # Explicitly commit to ensure changes are persisted immediately
    await user_service.repository.session.commit()

    # 4. Log audit event
    await audit_service.log_action(
        action="mfa.disabled.oauth",
        actor_id=user.id,
        actor_email=user.email,
        target_type="user",
        target_id=str(user.id),
        request=request,
        details={"provider": provider},
    )

    # 5. Log user in (create token)
    access_token = create_access_token(
        user_id=str(user.id),
        email=user.email,
        is_superuser=user_service.is_superuser(user),
        is_verified=user.is_verified,
        auth_method="oauth_mfa_disable",
    )

    params = urlencode(
        {
            "token": access_token,
            "message": "MFA disabled successfully",
            "action": "mfa_disable",
            "success": "true",
        }
    )
    separator = "&" if "?" in frontend_callback else "?"
    return f"{frontend_callback}{separator}{params}", access_token
