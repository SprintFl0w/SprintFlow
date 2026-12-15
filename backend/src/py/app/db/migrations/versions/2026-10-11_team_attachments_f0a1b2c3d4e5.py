"""Team-description attachments — files embedded in team descriptions

``Attachment.team_id`` lets a team's description carry images and files. The
description composers upload detached (owner-less) rows that are claimed onto
the team at create time; team members read them through the raw endpoint's
team-membership rule.

Revision ID: f0a1b2c3d4e5
Revises: e8f9a0b1c2d3
Create Date: 2026-10-11 12:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "f0a1b2c3d4e5"
down_revision = "e8f9a0b1c2d3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "attachment",
        sa.Column("team_id", sa.GUID(length=16), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_attachment_team_id_team"),
        "attachment",
        "team",
        ["team_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(op.f("ix_attachment_team_id"), "attachment", ["team_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_attachment_team_id"), table_name="attachment")
    op.drop_constraint(op.f("fk_attachment_team_id_team"), "attachment", type_="foreignkey")
    op.drop_column("attachment", "team_id")
