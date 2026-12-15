"""System domain schemas."""

from app.domain.system.schemas._health import OAuthConfig, SSOProviderInfo, SystemHealth

__all__ = (
    "OAuthConfig",
    "SSOProviderInfo",
    "SystemHealth",
)
