"""System status schemas."""

from __future__ import annotations

from typing import Literal

import msgspec

from app.__metadata__ import __version__
from app.lib.schema import CamelizedBaseStruct


class SystemHealth(CamelizedBaseStruct, kw_only=True):
    app: str
    database_status: Literal["online", "offline"] = "offline"
    version: str = __version__


class SSOProviderInfo(CamelizedBaseStruct, kw_only=True):
    """One configured SSO/OAuth provider for the login UI."""

    name: str
    display_name: str
    kind: Literal["oauth", "oidc"] = "oauth"


class OAuthConfig(CamelizedBaseStruct, kw_only=True):
    """OAuth provider configuration for frontend."""

    google_enabled: bool = False
    github_enabled: bool = False
    authentik_enabled: bool = False
    casdoor_enabled: bool = False
    providers: list[SSOProviderInfo] = msgspec.field(default_factory=list)
