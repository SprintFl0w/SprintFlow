"""meeting places carry a transcription language (voice pipeline).

`transcription_language` on topics: which language the transcription
pipeline should assume for THIS meeting place. Empty = the general-purpose
model with English (audio.cpp's crisperwhisper family has no auto-detect).
'Burmese' flips the STT model to the BuzzASR/burmese Whisper fine-tune with
``language=my`` (deploy/audiocpp/). The dock's language dialog persists it;
the join response, the worker's state check and the recording pipeline all
read it.

Revision ID: a7b8c9d0e1f2
Revises: c8d9e0f1a2b3
Create Date: 2026-10-19
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a7b8c9d0e1f2"
down_revision: str | None = "c8d9e0f1a2b3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "topic",
        sa.Column("transcription_language", sa.String(length=12), nullable=False, server_default="", comment="Whisper language code for this meeting place's transcription ('' = default model/English)"),
    )


def downgrade() -> None:
    op.drop_column("topic", "transcription_language")
