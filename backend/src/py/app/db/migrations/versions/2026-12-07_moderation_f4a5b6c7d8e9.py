"""Moderation system — stream_user_restriction, stream_ban,
moderation_warning, team_rejoin_request.

Revision ID: f4a5b6c7d8e9
Revises: d1e3f5a7b9c1
Create Date: 2026-12-07 01:55:00.000000

Additive schema only: FKs point AT core tables (stream, user_account, team);
no core table is altered. Every table carries sa_orm_sentinel. The rejoin
table uses a PARTIAL unique index (status='pending') so approved/denied rows
can accumulate across repeat kick→rejoin cycles.
"""

import warnings
from typing import TYPE_CHECKING

import sqlalchemy as sa
from alembic import op
from advanced_alchemy.types import GUID, DateTimeUTC

if TYPE_CHECKING:
    from collections.abc import Sequence  # noqa: F401

__all__ = ("downgrade", "upgrade", "schema_upgrades", "schema_downgrades", "data_upgrades", "data_downgrades")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "f4a5b6c7d8e9"
down_revision = "d1e3f5a7b9c1"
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
    """schema upgrade migrations go here."""
    op.create_table(
        "stream_user_restriction",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("stream_id", sa.UUID(), nullable=False),
        sa.Column("can_post", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("muted_until", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("dm_blocked", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("imposed_by", sa.UUID(), nullable=True),
        sa.Column("imposed_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user_account.id"], name=op.f("fk_stream_user_restriction_user_id_user_account"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["stream_id"], ["stream.id"], name=op.f("fk_stream_user_restriction_stream_id_stream"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["imposed_by"], ["user_account.id"], name=op.f("fk_stream_user_restriction_imposed_by_user_account"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stream_user_restriction")),
        sa.UniqueConstraint("user_id", "stream_id", name=op.f("uq_stream_restriction_user_stream")),
    )
    op.create_index("ix_stream_user_restriction_user_id", "stream_user_restriction", ["user_id"], unique=False)
    op.create_index("ix_stream_user_restriction_stream_id", "stream_user_restriction", ["stream_id"], unique=False)

    op.create_table(
        "stream_ban",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("stream_id", sa.UUID(), nullable=False),
        sa.Column("banned_by", sa.UUID(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user_account.id"], name=op.f("fk_stream_ban_user_id_user_account"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["stream_id"], ["stream.id"], name=op.f("fk_stream_ban_stream_id_stream"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["banned_by"], ["user_account.id"], name=op.f("fk_stream_ban_banned_by_user_account"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_stream_ban")),
        sa.UniqueConstraint("user_id", "stream_id", name=op.f("uq_stream_ban_user_stream")),
    )
    op.create_index("ix_stream_ban_user_id", "stream_ban", ["user_id"], unique=False)
    op.create_index("ix_stream_ban_stream_id", "stream_ban", ["stream_id"], unique=False)

    op.create_table(
        "moderation_warning",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("target_user_id", sa.UUID(), nullable=False),
        sa.Column("issuer_id", sa.UUID(), nullable=True),
        sa.Column("scope_type", sa.String(), nullable=False, server_default="org"),
        sa.Column("scope_id", sa.UUID(), nullable=True),
        sa.Column("reason", sa.String(), nullable=True),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["target_user_id"], ["user_account.id"], name=op.f("fk_moderation_warning_target_user_id_user_account"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["issuer_id"], ["user_account.id"], name=op.f("fk_moderation_warning_issuer_id_user_account"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_moderation_warning")),
    )
    op.create_index("ix_moderation_warning_target_user_id", "moderation_warning", ["target_user_id"], unique=False)
    op.create_index("ix_moderation_warning_scope_type", "moderation_warning", ["scope_type"], unique=False)
    op.create_index("ix_moderation_warning_scope_id", "moderation_warning", ["scope_id"], unique=False)
    op.create_index("ix_moderation_warning_target", "moderation_warning", ["target_user_id", "created_at"], unique=False)

    op.create_table(
        "team_rejoin_request",
        sa.Column("id", sa.GUID(length=16), nullable=False),
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("team_id", sa.UUID(), nullable=False),
        sa.Column("status", sa.String(), nullable=False, server_default="pending"),
        sa.Column("message", sa.String(), nullable=True),
        sa.Column("requested_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("decided_by", sa.UUID(), nullable=True),
        sa.Column("decided_at", sa.DateTimeUTC(timezone=True), nullable=True),
        sa.Column("decision_note", sa.String(), nullable=True),
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTimeUTC(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"], ["user_account.id"], name=op.f("fk_team_rejoin_request_user_id_user_account"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["team_id"], ["team.id"], name=op.f("fk_team_rejoin_request_team_id_team"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["user_account.id"], name=op.f("fk_team_rejoin_request_decided_by_user_account"), ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_team_rejoin_request")),
    )
    op.create_index("ix_team_rejoin_request_user_id", "team_rejoin_request", ["user_id"], unique=False)
    op.create_index("ix_team_rejoin_request_team_id", "team_rejoin_request", ["team_id"], unique=False)
    op.create_index("ix_team_rejoin_request_status", "team_rejoin_request", ["status"], unique=False)
    op.create_index("ix_team_rejoin_team_status", "team_rejoin_request", ["team_id", "status"], unique=False)
    # Partial unique: at most one PENDING request per (user, team).
    op.create_index(
        "uq_team_rejoin_pending",
        "team_rejoin_request",
        ["user_id", "team_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )


def schema_downgrades() -> None:
    """schema downgrade migrations go here."""
    op.drop_table("team_rejoin_request")
    op.drop_table("moderation_warning")
    op.drop_table("stream_ban")
    op.drop_table("stream_user_restriction")


def data_upgrades() -> None:
    """Data upgrades go here."""


def data_downgrades() -> None:
    """Data downgrades go here."""