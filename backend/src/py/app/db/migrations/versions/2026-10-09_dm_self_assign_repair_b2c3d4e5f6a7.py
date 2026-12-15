"""Repair DM topics whose assignee was overwritten (self-DM corruption)

Regression (2026-10, "the DM channel turned into the sender's name and the
recipient sees Topic not found"): several surfaces could hand a DM thread to
task-assignment flows that had no DM guard — the ChatBox quick-verbs (plain
``a`` = assign-me, fires whenever the composer is unfocused and no message is
selected, e.g. right after a deploy-refresh) and the omnibar/bot slash
``/assign``. PATCHing ``assignee_id`` on a DM overwrote the PEER participant
with the sender:

- the thread became a self-DM (reporter == assignee == sender),
- the real peer lost participant status — every read path 404s ("Topic not
  found") and their socket authorization refuses ``topic:{id}``,
- ``dm.message`` fan-out (keyed on ``{reporter_id, assignee_id}``) never
  reached them again,
- the sender's own sidebar row + thread header showed the sender's name
  (``list_for_user`` computes "other" as assignee-when-reporter).

The canonical subject still holds the ORIGINAL pair — ``dm_subject(a, b)``
is two 36-char uuids joined by one dash (73 chars) — and ``reporter_id`` is
immutable through the API (no write path touches it). So the intended peer
is recoverable exactly: the subject half that is not the reporter.

This migration restores ``assignee_id`` from the subject for every DM row
where it drifted (NULL, == reporter, or any third user). Healthy threads
(assignee == subject peer) are untouched; rows whose subject is not a
canonical uuid pair (cannot be reasoned about) are skipped. Idempotent: the
second run matches nothing.

Revision ID: b2c3d4e5f6a7
Revises: a9b8c7d6e5f4
Create Date: 2026-10-09 10:00:00.000000

"""
import sqlalchemy as sa  # pyright: ignore  # noqa: F401
from alembic import op

__all__ = ("downgrade", "upgrade")

# revision identifiers, used by Alembic.
revision = "b2c3d4e5f6a7"
down_revision = "a9b8c7d6e5f4"
branch_labels = None
depends_on = None

# Two canonical uuids joined by one dash — the dm_subject() shape. The
# explicit 8-4-4-4-12 shape per half guarantees both ::uuid casts succeed.
_UUID_PAIR = (
    "^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
    "-"
    "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)

_CANDIDATES_CTE = f"""
WITH candidates AS (
    SELECT
        t.id AS topic_id,
        CASE
            WHEN lower(substring(t.subject FROM 1 FOR 36)) = lower(t.reporter_id::text)
                THEN substring(t.subject FROM 38 FOR 36)::uuid
            ELSE substring(t.subject FROM 1 FOR 36)::uuid
        END AS peer
    FROM topic t
    WHERE t.topic_type = 'dm'
      AND length(t.subject) = 73
      AND substring(t.subject FROM 37 FOR 1) = '-'
      AND t.subject ~ '{_UUID_PAIR}'
      -- exactly one half is the reporter (immutable through the API):
      -- the other half is the peer the thread was opened with
      AND (
          (
              lower(substring(t.subject FROM 1 FOR 36)) = lower(t.reporter_id::text)
              AND lower(substring(t.subject FROM 38 FOR 36)) <> lower(t.reporter_id::text)
          )
          OR (
              lower(substring(t.subject FROM 38 FOR 36)) = lower(t.reporter_id::text)
              AND lower(substring(t.subject FROM 1 FOR 36)) <> lower(t.reporter_id::text)
          )
      )
)
"""

# Only restore assignees that reference a LIVE user_account. Found in the
# first prod run (deploy failed with fk_topic_assignee_id_user_account): a
# DM whose subject peer no longer exists — a deleted/recreated account
# (e.g. an old bot seed). The subject half stays dangling because the
# subject is plain text (no FK); such a thread cannot be repaired to a
# valid participant and the missing user could not read it anyway. Skip.
_REPAIR_SQL = _CANDIDATES_CTE + """
UPDATE topic t
SET assignee_id = c.peer
FROM candidates c
WHERE t.id = c.topic_id
  AND (t.assignee_id IS NULL OR t.assignee_id <> c.peer)
  AND EXISTS (SELECT 1 FROM user_account u WHERE u.id = c.peer)
"""

# Diagnostics: drifted DM rows we are deliberately leaving alone.
_MISSING_PEER_SQL = _CANDIDATES_CTE + """
SELECT count(*) AS n FROM candidates c
WHERE NOT EXISTS (SELECT 1 FROM user_account u WHERE u.id = c.peer)
"""


def upgrade() -> None:
    # ⚠ op.execute() returns None (it is not a result-bearing API) — under
    # the async env (connection.run_sync) results come from the bind
    # connection. The first prod run crashed here with
    # AttributeError: 'NoneType' object has no attribute 'scalar_one'.
    bind = op.get_bind()
    missing = bind.execute(sa.text(_MISSING_PEER_SQL)).scalar_one()
    if missing:
        print(
            f"dm_self_assign_repair: skipping {missing} drifted DM topic(s) "
            "whose subject peer no longer has a user account"
        )
    result = bind.execute(sa.text(_REPAIR_SQL))
    repaired = result.rowcount or 0
    if repaired:
        print(f"dm_self_assign_repair: restored assignee on {repaired} DM topic(s)")


def downgrade() -> None:
    # Data repair — the corrupted state is not worth restoring.
    pass
