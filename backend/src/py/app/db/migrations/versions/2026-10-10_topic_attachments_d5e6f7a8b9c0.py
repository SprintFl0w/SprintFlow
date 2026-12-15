"""Topic attachments — files attached directly to a task

``Attachment.topic_id`` lets every topic (task) carry its own file list in
the detail panel, independent of the thread's messages (a task's description
is a message, but a task's DOCUMENTS are not chat). Nullable FK with
CASCADE delete — removing a topic removes its files' rows (stored bytes are
orphan-cleaned the same way message attachment rows are).

Revision ID: d5e6f7a8b9c0
Revises: c4d5e6f7a8b9
Create Date: 2026-10-10 12:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "d5e6f7a8b9c0"
down_revision = "c4d5e6f7a8b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "attachment",
        sa.Column("topic_id", sa.GUID(length=16), nullable=True),
    )
    op.create_foreign_key(
        op.f("fk_attachment_topic_id_topic"),
        "attachment",
        "topic",
        ["topic_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index(op.f("ix_attachment_topic_id"), "attachment", ["topic_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_attachment_topic_id"), table_name="attachment")
    op.drop_constraint(op.f("fk_attachment_topic_id_topic"), "attachment", type_="foreignkey")
    op.drop_column("attachment", "topic_id")
