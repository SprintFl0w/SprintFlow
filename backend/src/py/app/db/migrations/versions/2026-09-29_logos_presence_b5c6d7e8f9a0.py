"""team/stream logos + user presence columns

- ``team.logo_url`` / ``stream.logo_url`` — uploaded brand images (PNG/SVG)
  stored through the attachment storage backend and served from
  ``/api/media/{key}``.
- ``user_account.last_seen_at`` + ``user_account.presence_status`` — user
  presence (Online / Away / Offline). ``last_seen_at`` is refreshed by the
  omni socket ping loop (client pings every 15s; writes coalesced to ≥45s);
  ``presence_status`` holds the client-declared ``online``/``away`` state
  (away = 15 min without user input). ``offline`` is DERIVED — a snapshot
  with ``last_seen_at`` older than 5 minutes (or NULL) is offline.

Revision ID: b5c6d7e8f9a0
Revises: d4e5f6a7b8c9
Create Date: 2026-09-29 12:00:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, ORA_JSONB, DateTimeUTC, PasswordHash, StoredObject
from alembic import op
from sqlalchemy import Text  # pyright: ignore  # noqa: F401
from sqlalchemy.dialects.postgresql import JSONB  # pyright: ignore  # noqa: F401

__all__ = ("downgrade", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore
sa.StoredObject = StoredObject  # pyright: ignore
sa.PasswordHash = PasswordHash  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "b5c6d7e8f9a0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.add_column("team", sa.Column("logo_url", sa.String(length=500), nullable=True))
        op.add_column("stream", sa.Column("logo_url", sa.String(length=500), nullable=True))
        op.add_column(
            "user_account",
            sa.Column("last_seen_at", sa.DateTimeUTC(), nullable=True),
        )
        op.add_column(
            "user_account",
            sa.Column("presence_status", sa.String(length=10), nullable=False, server_default="online"),
        )
        # seed last_seen_at so users who logged in before this migration
        # don't all show "offline" on the first snapshot — they'll refresh
        # from the ping loop within a minute anyway.
        op.execute("UPDATE user_account SET last_seen_at = NOW() WHERE is_active = true AND is_bot = false")


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.drop_column("user_account", "presence_status")
        op.drop_column("user_account", "last_seen_at")
        op.drop_column("stream", "logo_url")
        op.drop_column("team", "logo_url")
