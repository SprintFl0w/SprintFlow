"""rewrite legacy pre-rendered mention spans to canonical syntax

Older composers stored mention badges in message content as literal HTML:
``<span class="mention-badge-user" data-mention-id="<uuid>" data-mention-type="user">👤 Name</span>``
The frontend carried a render-time shim (normalizeMentionSpans) converting
those back to ``[@Name](user:<id>)`` on every render — that shim is removed
with this migration, which rewrites the stored content once, properly.

Revision ID: d4e5f6a7b8c9
Revises: d4e5f6a7b8c1
Create Date: 2026-09-25 09:00:00.000000

"""
import re
import warnings

from alembic import op
import sqlalchemy as sa

__all__ = ("data_downgrades", "data_upgrades", "downgrade", "schema_downgrades", "schema_upgrades", "upgrade")

# revision identifiers, used by Alembic.
revision = "d4e5f6a7b8c9"
down_revision = "d4e5f6a7b8c1"
branch_labels = None
depends_on = None

_SPAN_RE = re.compile(
    r'<span[^>]*class="mention-badge-(user|team)"[^>]*data-mention-id="([^"]*)"[^>]*>([\s\S]*?)</span>',
    re.IGNORECASE,
)


def _rewrite(content: str) -> str:
    def sub(match: re.Match) -> str:
        mtype, mid, inner = match.group(1).lower(), match.group(2), match.group(3)
        name = re.sub(r"[\U0001F464\U0001F465]", "", inner).strip()
        return f"[@{name}]({mtype}:{mid})"

    return _SPAN_RE.sub(sub, content)


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        conn = op.get_bind()
        rows = conn.execute(
            sa.text(
                "SELECT id, content FROM message "
                "WHERE content LIKE '%mention-badge-%' AND is_deleted = false"
            )
        ).fetchall()
        for row_id, content in rows:
            rewritten = _rewrite(content or "")
            if rewritten != content:
                conn.execute(
                    sa.text("UPDATE message SET content = :c WHERE id = :i"),
                    {"c": rewritten, "i": str(row_id)},
                )


def downgrade() -> None:
    # one-way data normalization — nothing to restore
    pass
