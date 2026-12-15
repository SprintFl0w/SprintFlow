"""Accounts domain services."""

from app.domain.accounts.services._email_verification import EmailVerificationTokenService
from app.domain.accounts.services._password_reset import PasswordResetService
from app.domain.accounts.services._refresh_token import RefreshTokenService
from app.domain.accounts.services._role import RoleService
from app.domain.accounts.services._sso import (
    OIDC_DEFAULT_SCOPES,
    OIDCProviderConfig,
    build_oidc_client,
    ensure_sso_superuser,
    get_oidc_provider_config,
    get_oidc_provider_configs,
    groups_from_profile,
    sync_user_teams_from_groups,
)
from app.domain.accounts.services._user import UserService
from app.domain.accounts.services._user_oauth_account import UserOAuthAccountService
from app.domain.accounts.services._user_role import UserRoleService

__all__ = (
    "OIDC_DEFAULT_SCOPES",
    "EmailVerificationTokenService",
    "OIDCProviderConfig",
    "PasswordResetService",
    "RefreshTokenService",
    "RoleService",
    "UserOAuthAccountService",
    "UserRoleService",
    "UserService",
    "build_oidc_client",
    "ensure_sso_superuser",
    "get_oidc_provider_config",
    "get_oidc_provider_configs",
    "groups_from_profile",
    "sync_user_teams_from_groups",
)
