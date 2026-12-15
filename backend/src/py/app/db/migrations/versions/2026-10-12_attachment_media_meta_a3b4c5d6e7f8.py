"""Attachment animated-media metadata — is_animated + duration_ms columns

Lets the frontend honor the "disable animated content / pause between loops"
preferences WITHOUT downloading every image twice: GIF/WebP uploads are
probed (Pillow frame walk) at upload time, videos are marked animated, and
``.webm`` uploads get their true mime sniffed so the chat video player picks
them up. Legacy rows keep NULL and the frontend falls back to a heuristic.

Revision ID: a3b4c5d6e7f8
Revises: f0a1b2c3d4e5
Create Date: 2026-10-12 10:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "a3b4c5d6e7f8"
down_revision = "f0a1b2c3d4e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("attachment", sa.Column("is_animated", sa.Boolean(), nullable=True))
    op.add_column("attachment", sa.Column("duration_ms", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("attachment", "duration_ms")
    op.drop_column("attachment", "is_animated")
