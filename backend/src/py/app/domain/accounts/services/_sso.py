"""SSO / OpenID Connect provider registry + group→team sync.

Authentik and Casdoor are both standard OIDC providers: each is configured
with a client id/secret plus a base URL, and every endpoint (authorize,
token, userinfo) is discovered from ``{BASE_URL}/.well-known/openid-configuration``
via :class:`httpx_oauth.clients.openid.OpenID`.

Provider slugs used in URLs and the ``user_account_oauth.oauth_name`` column:
``authentik``, ``casdoor``.
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass
from typing import TYPE_CHECKING

import structlog
from httpx_oauth.clients.openid import OpenID, OpenIDConfigurationError
from litestar.exceptions import HTTPException
from litestar.status_codes import HTTP_400_BAD_REQUEST, HTTP_404_NOT_FOUND
from sqlalchemy import select

from app.db import models as m

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.db.models._user import User
    from app.lib.settings import AppSettings

logger = structlog.get_logger()

OIDC_DEFAULT_SCOPES = ["openid", "email", "profile"]

#: Claims checked for group memberships, in order (Authentik: ``groups``,
#: Casdoor: ``roles``/``groups`` depending on the token format).
GROUP_CLAIMS = ("groups", "roles")


@dataclass(frozen=True, slots=True)
class OIDCProviderConfig:
    """One configured OIDC provider (Authentik / Casdoor)."""

    name: str
    display_name: str
    client_id: str
    client_secret: str
    discovery_url: str


def _discovery_url(base_url: str) -> str:
    """Normalize a provider base URL into its discovery document URL.

    Accepts either the application endpoint root
    (``https://host/application/o/app``) or a full discovery URL.
    """
    base = (base_url or "").strip().rstrip("/")
    if base.endswith("/.well-known/openid-configuration"):
        return base
    return f"{base}/.well-known/openid-configuration"


def get_oidc_provider_configs(settings: AppSettings) -> dict[str, OIDCProviderConfig]:
    """All configured OIDC providers (Authentik / Casdoor), keyed by slug."""
    configs: dict[str, OIDCProviderConfig] = {}
    if settings.authentik_oauth_enabled:
        configs["authentik"] = OIDCProviderConfig(
            name="authentik",
            display_name="Authentik",
            client_id=settings.AUTHENTIK_OAUTH2_CLIENT_ID,
            client_secret=settings.AUTHENTIK_OAUTH2_CLIENT_SECRET,
            discovery_url=_discovery_url(settings.AUTHENTIK_OAUTH2_BASE_URL),
        )
    if settings.casdoor_oauth_enabled:
        configs["casdoor"] = OIDCProviderConfig(
            name="casdoor",
            display_name="Casdoor",
            client_id=settings.CASDOOR_OAUTH2_CLIENT_ID,
            client_secret=settings.CASDOOR_OAUTH2_CLIENT_SECRET,
            discovery_url=_discovery_url(settings.CASDOOR_OAUTH2_BASE_URL),
        )
    return configs


def get_oidc_provider_config(settings: AppSettings, name: str) -> OIDCProviderConfig:
    """Resolve one provider by slug, raising clean HTTP errors.

    Unknown slug → 404; known but unconfigured → 400 (the login UI hides
    unconfigured providers, this guards direct URL access).
    """
    known = {"authentik": "Authentik", "casdoor": "Casdoor"}
    if name not in known:
        raise HTTPException(status_code=HTTP_404_NOT_FOUND, detail=f"Unknown SSO provider '{name}'")
    config = get_oidc_provider_configs(settings).get(name)
    if config is None:
        raise HTTPException(
            status_code=HTTP_400_BAD_REQUEST,
            detail=f"{known[name]} SSO is not configured on this server",
        )
    return config


def build_oidc_client(config: OIDCProviderConfig) -> OpenID:
    """Build an OIDC client for the provider (discovers endpoints once).

    Raises:
        HTTPException: 502 when the provider's discovery document is
            unreachable/invalid — surfaced to the user instead of a 500.
    """
    try:
        return OpenID(
            client_id=config.client_id,
            client_secret=config.client_secret,
            openid_configuration_endpoint=config.discovery_url,
            name=config.name,
            base_scopes=list(OIDC_DEFAULT_SCOPES),
        )
    except OpenIDConfigurationError as exc:
        logger.warning("sso.discovery_failed: provider=%s error=%s", config.name, exc)
        raise HTTPException(
            status_code=HTTP_400_BAD_REQUEST,
            detail=f"Could not reach the {config.display_name} SSO endpoint ({config.discovery_url})",
        ) from exc


def groups_from_profile(profile: dict) -> list[str]:
    """Extract group memberships from an OIDC userinfo/profile payload.

    Authentik exposes ``groups``; Casdoor commonly exposes ``roles`` (and
    may include ``groups``). Only flat string lists are considered —
    dict-shaped claims (e.g. Casdoor's ``groups`` mapping objects) are
    flattened by their keys so admins can express team names either way.
    """
    groups: list[str] = []
    for claim in GROUP_CLAIMS:
        value = profile.get(claim)
        if not value:
            continue
        if isinstance(value, list):
            for item in value:
                if isinstance(item, str) and item.strip():
                    groups.append(item.strip())
                elif isinstance(item, dict):
                    groups.extend(key.strip() for key in item if isinstance(key, str) and key.strip())
        elif isinstance(value, dict):
            groups.extend(key.strip() for key in value if isinstance(key, str) and key.strip())
        elif isinstance(value, str):
            groups.extend(g.strip() for g in value.split(",") if g.strip())
    # preserve order, drop duplicates (case-insensitive)
    seen: set[str] = set()
    unique: list[str] = []
    for group in groups:
        key = group.lower()
        if key not in seen:
            seen.add(key)
            unique.append(group)
    return unique


async def sync_user_teams_from_groups(
    session: AsyncSession,
    user: User,
    group_names: list[str],
    *,
    auto_create: bool = False,
) -> list[m.Team]:
    """Map provider groups onto SprintFlow teams by name (case-insensitive).

    Adds the user as a MEMBER of matching teams they are not already in.
    Never removes existing memberships — leaving a group on the provider
    does not strip local access (admins manage removal explicitly).
    With ``auto_create`` (SSO_AUTO_CREATE_TEAMS), group names without a
    matching team create it, with the syncing user as its owner-member.

    Returns the teams the user belongs to after the sync (new memberships
    included). Best-effort: errors are logged, never raised — SSO login
    must not fail over team sync.
    """
    joined: list[m.Team] = []
    if not group_names:
        return joined
    try:
        wanted = {g.lower(): g for g in group_names}
        rows = (await session.execute(select(m.Team).where(m.Team.is_active.is_(True)))).scalars().all()
        by_name = {t.name.lower(): t for t in rows}
        created_team_ids: set[str] = set()

        for key, original in wanted.items():
            team = by_name.get(key)
            if team is None:
                if not auto_create:
                    logger.info("sso.team_sync.no_match: group=%r", original)
                    continue
                # TeamService.create runs the slug pipeline (slug is NOT NULL);
                # the first synced member owns the auto-created team
                from app.domain.teams.services import TeamService

                team = await TeamService(session=session).create(
                    {"name": original, "is_active": True, "owner_id": user.id}
                )
                await session.flush([team])
                by_name[key] = team
                created_team_ids.add(str(team.id))
                logger.info("sso.team_sync.created_team: name=%r", original)

            member = (
                await session.execute(
                    select(m.TeamMember).where(
                        m.TeamMember.team_id == team.id,
                        m.TeamMember.user_id == user.id,
                    )
                )
            ).scalar_one_or_none()
            if member is None:
                session.add(
                    m.TeamMember(
                        user_id=user.id,
                        team_id=team.id,
                        role=m.TeamRoles.MEMBER,
                        # first synced member of an auto-created team manages it
                        is_owner=str(team.id) in created_team_ids,
                    )
                )
                logger.info("sso.team_sync.member_added: user=%s team=%s", user.id, team.name)
            joined.append(team)

        if joined:
            await session.commit()
            await session.refresh(user)
    except Exception as exc:  # noqa: BLE001 - sync must never break SSO login
        logger.warning("sso.team_sync.failed: %r", exc)
        with contextlib.suppress(Exception):
            await session.rollback()
    return joined


async def ensure_sso_superuser(session: AsyncSession, user: m.User, settings: AppSettings) -> bool:
    """Promote allow-listed emails to superuser at SSO login (idempotent).

    Checked against ``SSO_SUPERUSER_EMAILS`` (case-insensitive). The flag is
    persisted BEFORE the session token is minted, so the very login that
    matched carries superuser claims. Empty email or a non-listed user is a
    no-op; an existing superuser is left untouched.

    Returns:
        True when the account is (or already was) a superuser.
    """
    email = (user.email or "").strip().lower()
    if not email or email not in settings.sso_superuser_emails:
        return False
    if not user.is_superuser:
        user.is_superuser = True
        user.is_verified = True
        session.add(user)
        await session.commit()
        await session.refresh(user)
        logger.info("sso.superuser.granted: email=%s", email)
    return True
