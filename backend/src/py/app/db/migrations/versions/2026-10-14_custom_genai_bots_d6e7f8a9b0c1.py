"""Custom GenAI bots — admin-configured OpenAI-compatible agents

Custom bots (2026-10): superusers and team admins can create their own
GenAI bots on any OpenAI-compatible endpoint, each with a custom system
prompt and its own tool allow/deny lists. The `custom_bot` table stores
the configuration (API key Fernet-encrypted at rest); the bot's chat
identity is a real `user_account` row (`is_bot=True`) created alongside
it, so @mentions and DMs route through the normal message paths.

Revision ID: d6e7f8a9b0c1
Revises: c5d6e7f8a9b0
Create Date: 2026-10-14 14:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from advanced_alchemy.types import EncryptedString  # pyright: ignore  # noqa: F401
from alembic import op
from sqlalchemy.dialects import postgresql as pg

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "d6e7f8a9b0c1"
down_revision = "c5d6e7f8a9b0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "custom_bot",
        # ⚠ Every AA table carries the mapper's sentinel column — omitting
        # it 500s the first SELECT (`column custom_bot.sa_orm_sentinel does
        # not exist`).
        sa.Column("sa_orm_sentinel", sa.Integer(), nullable=True),
        sa.Column("id", pg.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("base_url", sa.String(length=500), nullable=False),
        sa.Column(
            "api_key_enc",
            EncryptedString(key=_secret_key()),
            nullable=False,
            comment="Encrypted API key (never returned by the API).",
        ),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("temperature", sa.Float(), nullable=False),
        sa.Column("max_iterations", sa.Integer(), nullable=False),
        sa.Column("system_prompt", sa.Text(), nullable=False),
        sa.Column("allowed_tools", pg.JSONB(), nullable=False),
        sa.Column("denied_tools", pg.JSONB(), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column(
            "user_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_by_id",
            pg.UUID(as_uuid=True),
            sa.ForeignKey("user_account.id", ondelete="SET NULL"),
            nullable=True,
        ),
        # UUIDv7AuditBase standard columns
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("slug", name="uq_custom_bot_slug"),
        sa.UniqueConstraint("user_id", name="uq_custom_bot_user"),
    )
    op.create_index("ix_custom_bot_slug", "custom_bot", ["slug"], unique=False)
    op.create_index("ix_custom_bot_user_id", "custom_bot", ["user_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_custom_bot_user_id", table_name="custom_bot")
    op.drop_index("ix_custom_bot_slug", table_name="custom_bot")
    op.drop_table("custom_bot")


def _secret_key() -> str:
    from app.lib.settings import get_settings

    return get_settings().app.SECRET_KEY
