"""stream.lobby_read_only — read-only lobby switch

One nullable-safe boolean column on `stream`. When ON, the lobby's
topic/status activity feed keeps flowing exactly as usual (those ride
`topic_activity` rows, not messages) but HUMAN chat is disabled: the
composer renders disabled and direct message posts into the lobby topic
are refused (403). Bots (Sprinty announcements, transcripts, webhook
events), the stream owner, superusers and team ADMINs of teams assigned
to the stream keep posting — see ``app/domain/streams/policy.py``.

A COLUMN (not a table) — no ``sa_orm_sentinel`` needed.

Revision ID: c0d1e2f3a4b5
Revises: f1a2b3c4d5e6
Create Date: 2026-10-26 15:20:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, DateTimeUTC
from alembic import op
from sqlalchemy import Text  # pyright: ignore  # noqa: F401

__all__ = ("data_downgrades", "data_upgrades", "downgrade", "schema_downgrades", "schema_upgrades", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "c0d1e2f3a4b5"
down_revision = "f1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        with op.get_context().autocommit_block():
            schema_upgrades()
            data_upgrades()


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        with op.get_context().autocommit_block():
            data_downgrades()
            schema_downgrades()


def schema_upgrades() -> None:
    """Schema upgrade migrations go here."""
    with op.batch_alter_table("stream", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "lobby_read_only",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("false"),
                comment=(
                    "Read-only lobby: activity feed keeps flowing, human chat "
                    "disabled (bots/owner/superuser/team-admins still post)"
                ),
            )
        )


def schema_downgrades() -> None:
    """Schema downgrade migrations go here."""
    with op.batch_alter_table("stream", schema=None) as batch_op:
        batch_op.drop_column("lobby_read_only")


def data_upgrades() -> None:
    """Data upgrade migrations go here."""


def data_downgrades() -> None:
    """Data downgrade migrations go here."""
