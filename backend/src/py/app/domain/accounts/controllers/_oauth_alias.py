"""Legacy SSO callback aliases.

Some OIDC providers were registered (on the provider side) with callback
paths that predate SprintFlow's canonical OIDC routes
(`/api/auth/oauth/oidc/{provider}/callback`). Until those registrations
are updated, these aliases forward the provider's browser redirect —
`?code=...&state=...` intact — to the canonical handler.

The alias is a pure 302 hop: no state is consumed, no DB touched, and the
token exchange still happens on the canonical route, whose computed
redirect_uri matches the registered one via the per-provider override
(`AUTHENTIK_OAUTH2_REDIRECT_URL`).

MUST be a `litestar.Controller` subclass: the domain auto-discovery only
registers Controller subclasses defined in `domain.*.controllers/`
(`find_controllers_in_module` silently skips plain classes).

NOTE: these paths sit OUTSIDE `/api`, so a production reverse proxy must
route them to the backend (see the Caddy config note in docs/SSO.md).
"""

from __future__ import annotations

from typing import Any

from litestar import Controller, Request, get
from litestar.response import Redirect
from litestar.status_codes import HTTP_302_FOUND


class OAuthCallbackAliasController(Controller):
    """302 aliases for legacy OIDC callback paths (absolute route paths)."""

    tags = ["OAuth Authentication"]

    @get(
        "/user/oauth2/authentik/callback",
        name="oauth:oidc:alias:authentik",
        exclude_from_auth=True,
        security=[],
        include_in_schema=False,
    )
    async def authentik_callback(self, request: Request[Any, Any, Any]) -> Redirect:
        """Authentik (per-tenant instances) — forward to the canonical OIDC handler."""
        query = request.url.query
        target = "/api/auth/oauth/oidc/authentik/callback" + (f"?{query}" if query else "")
        return Redirect(path=target, status_code=HTTP_302_FOUND)

    @get(
        "/user/oauth2/legacy-auth/callback",
        name="oauth:oidc:alias:legacy-auth",
        exclude_from_auth=True,
        security=[],
        include_in_schema=False,
    )
    async def legacy_auth_callback(self, request: Request[Any, Any, Any]) -> Redirect:
        """Authentik was registered with this callback — forward to the canonical OIDC handler."""
        query = request.url.query
        target = "/api/auth/oauth/oidc/authentik/callback" + (f"?{query}" if query else "")
        return Redirect(path=target, status_code=HTTP_302_FOUND)
