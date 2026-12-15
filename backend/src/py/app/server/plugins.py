import contextlib
import os
from functools import cache

from advanced_alchemy.extensions.litestar import SQLAlchemyPlugin
from litestar.plugins.problem_details import ProblemDetailsPlugin
from litestar.plugins.structlog import StructlogPlugin
from litestar_email import EmailPlugin
from litestar_granian import GranianPlugin
from litestar_saq import SAQPlugin

from app import config
from app.utils.domain import DomainPlugin
from app.utils.oauth import OAuth2ProviderPlugin

structlog = StructlogPlugin(config=config.log)
alchemy = SQLAlchemyPlugin(config=config.alchemy)
granian = GranianPlugin()
problem_details = ProblemDetailsPlugin(config=config.problem_details)
oauth2_provider = OAuth2ProviderPlugin()
email = EmailPlugin(config=config.email)
domain = DomainPlugin()

# Vite plugin is optional - only load if bun is available
vite = None
if os.environ.get("SPRINTFLOW_VITE_ENABLED", "true").lower() != "false":
    # Vite plugin is optional — it may fail to load (e.g., bun not found)
    with contextlib.suppress(Exception):
        from litestar_vite import VitePlugin

        vite = VitePlugin(config=config.vite)


@cache
def get_saq_plugin() -> SAQPlugin:
    """Get SAQ plugin lazily to avoid Redis connection during build."""
    return SAQPlugin(config=config.get_saq_config())
