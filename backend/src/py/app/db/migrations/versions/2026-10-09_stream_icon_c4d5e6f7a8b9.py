"""Add stream.icon — persisted emoji identity for streams

The create dialog always collected an emoji icon but silently dropped it
(``StreamCreate`` had no ``icon`` field and the sidebar derives its glyph
from the UUID hue instead). Streams now carry an optional emoji identity
shown in the sidebar/rail/dialogs/admin table; NULL keeps the hue-tinted
hash/lock glyph as the fallback.

Revision ID: c4d5e6f7a8b9
Revises: b2c3d4e5f6a7
Create Date: 2026-10-09 12:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "c4d5e6f7a8b9"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("stream", sa.Column("icon", sa.String(length=16), nullable=True))


def downgrade() -> None:
    op.drop_column("stream", "icon")
