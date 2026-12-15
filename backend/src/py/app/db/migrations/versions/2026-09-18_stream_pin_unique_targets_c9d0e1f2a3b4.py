"""stream pin unique target indexes

Revision ID: c9d0e1f2a3b4
Revises: b8c9d0e1f2a3
Create Date: 2026-09-18 12:30:00.000000

Idempotency guard for stream pins: proxy-level request retries must not
create duplicate pins for the same target. Adds two partial unique
indexes — one pinned topic per stream, one pinned message per stream.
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

revision = "c9d0e1f2a3b4"
down_revision = "b8c9d0e1f2a3"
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
    # Deduplicate any rows created by proxy retries before constraining.
    op.execute(
        """
        DELETE FROM stream_pin a USING stream_pin b
        WHERE a.id <> b.id
          AND a.stream_id = b.stream_id
          AND a.topic_id IS NOT NULL AND b.topic_id IS NOT NULL
          AND a.topic_id = b.topic_id
        """
    )
    op.execute(
        """
        DELETE FROM stream_pin a USING stream_pin b
        WHERE a.id <> b.id
          AND a.stream_id = b.stream_id
          AND a.message_id IS NOT NULL AND b.message_id IS NOT NULL
          AND a.message_id = b.message_id
        """
    )
    op.create_index(
        "ux_stream_pin_topic",
        "stream_pin",
        ["stream_id", "topic_id"],
        unique=True,
        postgresql_where=sa.text("topic_id IS NOT NULL"),
    )
    op.create_index(
        "ux_stream_pin_message",
        "stream_pin",
        ["stream_id", "message_id"],
        unique=True,
        postgresql_where=sa.text("message_id IS NOT NULL"),
    )


def schema_downgrades() -> None:
    """Schema downgrade migrations go here."""
    op.drop_index("ux_stream_pin_message", table_name="stream_pin")
    op.drop_index("ux_stream_pin_topic", table_name="stream_pin")


def data_upgrades() -> None:
    """Data upgrade migrations go here."""


def data_downgrades() -> None:
    """Data downgrade migrations go here."""
