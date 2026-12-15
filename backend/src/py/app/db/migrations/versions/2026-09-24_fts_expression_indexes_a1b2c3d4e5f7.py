"""full-text search expression indexes (message + topic)

Message search runs ``to_tsvector('simple', content) @@ websearch_to_tsquery(...)``
and topic search the same over ``subject``. The legacy ``search_vector`` text
columns were never populated (0 rows set on both tables), so search expressions
are what the queries actually evaluate — GIN-index them.

Revision ID: a1b2c3d4e5f7
Revises: c8d4e5f6a7b8
Create Date: 2026-09-24 06:00:00.000000

"""
import warnings

import sqlalchemy as sa
from advanced_alchemy.types import GUID, ORA_JSONB, DateTimeUTC, PasswordHash, StoredObject
from alembic import op
from sqlalchemy import Text  # pyright: ignore  # noqa: F401

__all__ = ("data_downgrades", "data_upgrades", "downgrade", "schema_downgrades", "schema_upgrades", "upgrade")

sa.GUID = GUID  # pyright: ignore
sa.DateTimeUTC = DateTimeUTC  # pyright: ignore
sa.ORA_JSONB = ORA_JSONB  # pyright: ignore
sa.StoredObject = StoredObject  # pyright: ignore
sa.PasswordHash = PasswordHash  # pyright: ignore

# revision identifiers, used by Alembic.
revision = "a1b2c3d4e5f7"
down_revision = "c8d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.create_index(
            "ix_message_content_fts",
            "message",
            [sa.text("to_tsvector('simple', content)")],
            unique=False,
            postgresql_using="gin",
        )
        op.create_index(
            "ix_topic_subject_fts",
            "topic",
            [sa.text("to_tsvector('simple', subject)")],
            unique=False,
            postgresql_using="gin",
        )


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.drop_index("ix_topic_subject_fts", table_name="topic")
        op.drop_index("ix_message_content_fts", table_name="message")
