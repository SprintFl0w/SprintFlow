"""Account domain guards and authentication."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from litestar.exceptions import PermissionDeniedException
from litestar.security.jwt import OAuth2PasswordBearerAuth, Token
from uuid_utils import uuid4

from app.db import models as m
from app.domain.accounts import deps
from app.lib import constants
from app.lib.deps import provide_services
from app.lib.settings import get_settings

if TYPE_CHECKING:
    from typing import Any

    from litestar.connection import ASGIConnection, Request
    from litestar.handlers.base import BaseRouteHandler

settings = get_settings()
# 2026-12 (team report: "avatars losing after some time" + dead realtime
# after a while): 7 days was shorter than it needed to be — every token
# expiry window (access JWT, its `token` cookie, the WS ?token= query
# param) broke at once unless the tab happened to be open at the 3.5-day
# refresh threshold. 30 days with the frontend refreshing at 25 days
# keeps the whole chain aligned and sessions sticky.
ACCESS_TOKEN_EXPIRATION = timedelta(days=30)
AUTH_TOKEN_URL = "/api/access/login"  # noqa: S105


def provide_user(request: Request[m.User, Token, Any]) -> m.User:
    """Get the user from the connection.

    Args:
        request: current connection.

    Returns:
        User
    """
    return request.user


def requires_active_user(connection: ASGIConnection[Any, m.User, Token, Any], _: BaseRouteHandler) -> None:
    """Request requires active user.

    Verifies the connection user is active.

    Args:
        connection (ASGIConnection): Request/Connection object.
        _ (BaseRouteHandler): Route handler.

    Raises:
        PermissionDeniedException: Not authorized
    """
    if connection.user.is_active:
        return
    msg = "Inactive account"
    raise PermissionDeniedException(msg)


def requires_verified_user(connection: ASGIConnection[Any, m.User, Token, Any], _: BaseRouteHandler) -> None:
    """Verify the connection user is verified.

    Args:
        connection (ASGIConnection): Request/Connection object.
        _ (BaseRouteHandler): Route handler.

    Raises:
        PermissionDeniedException: Not authorized
    """
    if connection.user.is_verified:
        return
    raise PermissionDeniedException(detail="User account is not verified.")


def requires_superuser(connection: ASGIConnection[Any, m.User, Token, Any], _: BaseRouteHandler) -> None:
    """Verify the connection user is a superuser.

    Args:
        connection (ASGIConnection): Request/Connection object.
        _ (BaseRouteHandler): Route handler.

    Raises:
        PermissionDeniedException: Not authorized
    """
    if connection.user.is_superuser:
        return
    if any(
        assigned_role.role_name
        for assigned_role in connection.user.roles
        if assigned_role.role_name == constants.SUPERUSER_ACCESS_ROLE
    ):
        return
    raise PermissionDeniedException(detail="Insufficient privileges")


async def current_user_from_token(token: Token, connection: ASGIConnection[Any, Any, Any, Any]) -> m.User | None:
    """Lookup current user from local JWT token.

    Fetches the user information from the database

    Args:
        token (str): JWT Token Object
        connection (ASGIConnection[Any, Any, Any, Any]): ASGI connection.

    Returns:
        User: User record mapped to the JWT identifier
    """
    # perf(2026-10): per-request auth cache. EVERY authenticated request
    # (each REST poll from every tab: participants, read, presence,
    # notifications, unread-count, runs …) used to pay a dedicated session
    # checkout + 4 SELECTs (user + roles + teams + oauth) — at 30 concurrent
    # users that is ~1500 extra queries/s and twice the pool churn, and it
    # was the dominant latency on every small endpoint (measured: p50
    # 200-400ms at 30 users vs 20-40ms for one). The JWT itself is trusted
    # for up to ACCESS_TOKEN_EXPIRATION (7 days) with NO server-side
    # revocation, so a short-TTL cache of the same row changes the
    # staleness window from "none" to TTL seconds for active/role/team
    # flips — strictly tighter than the token's own lifetime semantics.
    cached = _user_cache_get(token.sub)
    if cached is not None:
        return cached if cached.is_active else None

    # perf(2026-10-21): cold-boot single-flight. A fresh page-open fires its
    # whole request burst at once — without this, every concurrent request
    # for the same user raced its own user+roles+teams+oauth lookup before
    # the first one could populate the cache (measured with the burst probe:
    # a 26-request cold boot paid 26 misses and ran ~2× the warm p95; the
    # 30-user stampede multiplied that by every user). While the first
    # holder looks up, the rest of the burst awaits here and then hits the
    # cache — one lookup per user per cold window instead of N.
    async with _auth_inflight_lock(token.sub):
        cached = _user_cache_get(token.sub)
        if cached is not None:
            return cached if cached.is_active else None

        # NOTE: Do NOT pass `connection=` here. That path grabs the plugin's
        # request-scoped session via `provide_session()`, which is only closed by
        # Litestar's DI cleanup — and that cleanup never runs for this manual call
        # path. Every token lookup (each authenticated request and each WebSocket
        # auth/heartbeat) leaked one pooled connection, exhausting the pool
        # (5 + 10 overflow) within minutes and stalling the whole app with
        # `QueuePool limit reached` / `idle in transaction` connections.
        # The session-less branch uses `alchemy.get_session()`, which closes
        # properly on exit.
        async with provide_services(deps.provide_users_service) as (service,):
            # F7 v3 perf: the User model's `lazy="selectin"` relationships cascade
            # exponentially (teams → members → users → …, activity_logs, reactions)
            # — every authenticated request paid ~40-60 queries. Load exactly what
            # request code reads: roles (guards), teams (team_id scalars), oauth.
            from sqlalchemy import select
            from sqlalchemy.orm import joinedload, noload, selectinload

            stmt = (
                select(m.User)
                .where(m.User.email == token.sub)
                .options(
                    noload("*"),
                    selectinload(m.User.roles).options(joinedload(m.UserRole.role, innerjoin=True)),
                    # teams carry an association proxy (team_name) that reads
                    # through to the team row — load it, cascade-pruned.
                    selectinload(m.User.teams).options(selectinload(m.TeamMember.team).options(noload("*"))),
                    selectinload(m.User.oauth_accounts).options(noload("*")),
                )
            )
            user = (await service.repository.session.execute(stmt)).scalar_one_or_none()
            if user is None:
                return None
            # Detach from the auth session so the instance can be shared across
            # requests for the TTL window (all consumed attributes are loaded;
            # nothing mutates the request user in place — verified: handlers
            # mutate separate rows, presence writes go through record_user_activity).
            service.repository.session.expunge(user)
            _user_cache_set(token.sub, user)
            return user if user.is_active else None


# ── auth user TTL cache (per worker process) ────────────────────────────
# Keyed by token subject (the user's email — stable per account). Bounded:
# stale entries evicted oldest-first once AUTH_USER_CACHE_MAX entries live.
# Set SPRINTFLOW_AUTH_USER_CACHE_TTL=0 to disable entirely.

import asyncio
import os
import time as _time

_AUTH_USER_CACHE_TTL = float(os.getenv("SPRINTFLOW_AUTH_USER_CACHE_TTL", "10"))
_AUTH_USER_CACHE_MAX = 1024
_user_cache: dict[str, tuple[float, m.User]] = {}

# Cold-boot single-flight locks (one per token subject, created lazily; a
# Lock is a few dozen bytes, bounded by the active-user count per worker).
_auth_inflight: dict[str, asyncio.Lock] = {}


def _auth_inflight_lock(sub: str) -> asyncio.Lock:
    lock = _auth_inflight.get(sub)
    if lock is None:
        lock = asyncio.Lock()
        _auth_inflight[sub] = lock
    return lock


def _user_cache_get(sub: str) -> m.User | None:
    if _AUTH_USER_CACHE_TTL <= 0:
        return None
    entry = _user_cache.get(sub)
    if entry is None:
        return None
    cached_at, user = entry
    if _time.monotonic() - cached_at > _AUTH_USER_CACHE_TTL:
        _user_cache.pop(sub, None)
        return None
    return user


def _user_cache_set(sub: str, user: m.User) -> None:
    if _AUTH_USER_CACHE_TTL <= 0:
        return
    if len(_user_cache) >= _AUTH_USER_CACHE_MAX:
        # evict the oldest ~10% (dicts preserve insertion order)
        for key in list(_user_cache.keys())[: _AUTH_USER_CACHE_MAX // 10]:
            _user_cache.pop(key, None)
    _user_cache[sub] = (_time.monotonic(), user)


def invalidate_user_cache(sub: str | None = None) -> None:
    """Drop the auth cache (one user, or all) — call after account
    mutations that must be visible immediately (tests, admin deactivations
    that cannot wait out the TTL)."""
    if sub is None:
        _user_cache.clear()
    else:
        _user_cache.pop(sub, None)


def create_access_token(
    user_id: str,
    email: str,
    is_superuser: bool = False,
    is_verified: bool = False,
    auth_method: str = "password",
    amr: list[str] | None = None,
) -> str:
    """Create a JWT access token.

    Args:
        user_id: User ID
        email: User email
        is_superuser: Whether user is superuser
        is_verified: Whether user email is verified
        auth_method: Authentication method used
        amr: Authentication methods reference for the token

    Returns:
        JWT token string
    """
    if amr is None:
        amr = ["pwd"] if auth_method == "password" else [auth_method]
    token = Token(
        sub=email,
        exp=datetime.now(UTC) + ACCESS_TOKEN_EXPIRATION,
        jti=str(uuid4()),
        extras={
            "user_id": user_id,
            "is_superuser": is_superuser,
            "is_verified": is_verified,
            "auth_method": auth_method,
            "amr": amr,
        },
    )
    return token.encode(secret=settings.app.SECRET_KEY, algorithm=settings.app.JWT_ENCRYPTION_ALGORITHM)


def set_access_token_cookie(response: Any, token: str, secure: bool = False) -> None:
    """Mirror ``OAuth2PasswordBearerAuth.login()``'s ``token`` cookie.

    Browser-native requests — ``<img>`` / ``<object>`` / ``<iframe>`` /
    direct links such as attachment previews at
    ``/api/attachments/{id}/raw`` — carry no ``Authorization`` header;
    they authenticate via this HttpOnly cookie (the JWT middleware falls
    back to ``cookies["token"]``). ``auth.login()`` sets it on the
    password/MFA/refresh paths; token-issuing paths that build their own
    response (OAuth/SSO redirect callbacks) MUST call this or every
    native request 401s for those sessions.

    Args:
        response: Litestar response (redirect or otherwise) to attach the cookie to.
        token: Encoded JWT access token (raw, without the Bearer prefix).
        secure: True in production (HTTPS) — matches ``settings.app.COOKIE_SECURE``.
    """
    response.set_cookie(
        key="token",  # litestar OAuth2PasswordBearerAuth default cookie key
        value=auth.format_auth_header(token),
        max_age=int(ACCESS_TOKEN_EXPIRATION.total_seconds()),
        httponly=True,
        secure=secure,
        samesite="lax",
        path="/",
    )


auth = OAuth2PasswordBearerAuth[m.User](
    retrieve_user_handler=current_user_from_token,
    token_secret=settings.app.SECRET_KEY,
    token_url=AUTH_TOKEN_URL,
    default_token_expiration=ACCESS_TOKEN_EXPIRATION,
    exclude=[
        "/health",
        "/script.js",  # self-hosted analytics tracker, same-origin proxied (docs/ANALYTICS.md)
        "/api/send",  # analytics collect endpoint, same-origin proxied
        "/api/access/login",
        "/api/access/logout",
        "/api/access/signup",
        "/api/access/refresh",
        "/api/access/forgot-password",
        "/api/access/reset-password",
        "/api/email-verification/*",
        "/api/auth/oauth/*",
        "/api/external/*",  # incoming webhooks self-authenticate via bot API key
        "/api/voice/*",  # voice→task transcript ingestion self-authenticates via bot API key
        "/v1/external/*",  # Zulip-compatible webhook alias path
        "/api/v1/*",  # Zulip REST API compat — basic auth with bot API keys
        "/ws/omni/*",  # Exclude all WebSocket routes from authentication
        "^/schema",
        "^/public/",
    ],
)
"""OAuth2 JWT Authentication."""

__all__ = (
    "auth",
    "create_access_token",
    "current_user_from_token",
    "invalidate_user_cache",
    "provide_user",
    "requires_active_user",
    "requires_superuser",
    "requires_verified_user",
    "set_access_token_cookie",
)
