"""sprinty bot system: is_bot + sender_type + seed Sprinty

Revision ID: b8c9d0e1f2a3
Revises: a5b6c7d8e9fa
Create Date: 2026-09-17 12:00:00.000000

Introduces the bot messaging system:

- ``user_account.is_bot`` — marks automated system actors (Sprinty).
- ``message.sender_type`` — author kind of a chat message
  (``user`` | ``bot`` | ``system``); bots author command results and alerts.
- Seeds **Sprinty**, the default system bot, as a real ``user_account`` row so
  existing ``message.sender_id`` / ``notification.actor_id`` foreign keys keep
  working unchanged.
"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import (
    GUID,
    ORA_JSONB,
    DateTimeUTC,
    EncryptedString,
    EncryptedText,
    PasswordHash,
    StoredObject,
)
from alembic import op
from sqlalchemy import Text  # pyright: ignore  # noqa: F401

__all__ = ("data_downgrades", "data_upgrades", "downgrade", "schema_downgrades", "schema_upgrades", "upgrade")

sa.GUID = GUID # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore
sa.EncryptedString = EncryptedString  # pyright: ignore
sa.EncryptedText = EncryptedText  # pyright: ignore
sa.StoredObject = StoredObject  # pyright: ignore
sa.PasswordHash = PasswordHash  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "b8c9d0e1f2a3"
down_revision = "a5b6c7d8e9fa"
branch_labels = None
depends_on = None

SPRINTY_EMAIL = "sprinty@sprintflow.system"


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
    # Idempotent guards: a partially-applied run of this migration (schema
    # committed, data step failed) must not explode on re-run.
    inspector = sa.inspect(op.get_bind())
    user_columns = {col["name"] for col in inspector.get_columns("user_account")}
    message_columns = {col["name"] for col in inspector.get_columns("message")}
    user_indexes = {idx["name"] for idx in inspector.get_indexes("user_account")}
    message_indexes = {idx["name"] for idx in inspector.get_indexes("message")}

    if "is_bot" not in user_columns:
        op.add_column(
            "user_account",
            sa.Column("is_bot", sa.Boolean(), nullable=False, server_default=sa.false()),
        )
    if op.f("ix_user_account_is_bot") not in user_indexes:
        op.create_index(op.f("ix_user_account_is_bot"), "user_account", ["is_bot"], unique=False)
    if "sender_type" not in message_columns:
        op.add_column(
            "message",
            sa.Column("sender_type", sa.String(length=20), nullable=False,
                      server_default="user",
                      comment="Author kind: 'user' (human), 'bot' (Sprinty & friends), 'system'"),
        )
    if op.f("ix_message_sender_type") not in message_indexes:
        op.create_index(op.f("ix_message_sender_type"), "message", ["sender_type"], unique=False)

def schema_downgrades() -> None:
    """Schema downgrade migrations go here."""
    op.drop_index(op.f("ix_message_sender_type"), table_name="message")
    op.drop_column("message", "sender_type")
    op.drop_index(op.f("ix_user_account_is_bot"), table_name="user_account")
    op.drop_column("user_account", "is_bot")

def data_upgrades() -> None:
    """Data upgrade migrations go here."""
    import uuid_utils.compat as uuid_compat

    conn = op.get_bind()
    existing = conn.execute(
        sa.text("SELECT id FROM user_account WHERE email = :email"),
        {"email": SPRINTY_EMAIL},
    ).scalar_one_or_none()
    if existing is None:
        # UUIDv7 client-side, matching the app's primary-key convention (the
        # raw-SQL insert bypasses the ORM's uuid7 column default).
        new_id = str(uuid_compat.uuid7())
        conn.execute(
            sa.text(
                """
                INSERT INTO user_account (id, email, name, username, is_bot, is_active,
                                          is_superuser, is_verified, joined_at,
                                          login_count, failed_reset_attempts,
                                          is_two_factor_enabled, created_at, updated_at)
                VALUES (:id, :email, :name, :username, TRUE, FALSE, FALSE, FALSE, CURRENT_DATE,
                        0, 0, FALSE, now(), now())
                """
            ),
            {
                "id": new_id,
                "email": SPRINTY_EMAIL,
                "name": "Sprinty",
                "username": "sprinty",
            },
        )

def data_downgrades() -> None:
    """Data downgrade migrations go here."""
    conn = op.get_bind()
    # remove messages authored by Sprinty, then the bot account itself
    conn.execute(
        sa.text(
            """
            DELETE FROM message WHERE sender_id IN (
                SELECT id FROM user_account WHERE email = :email
            )
            """
        ),
        {"email": SPRINTY_EMAIL},
    )
    conn.execute(
        sa.text("DELETE FROM user_account WHERE email = :email"),
        {"email": SPRINTY_EMAIL},
    )
