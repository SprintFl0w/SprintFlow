"""Timesheet pure-span counting: auto check-in defaults OFF.

The timesheet counts from check-in to check-out — nothing else. The
heartbeat/active-idle pedometer is gone from every surface and the
auto-checkout no longer caps the recorded span.

This revision flips the stored org knob ``auto_checkin`` to FALSE: the
seeded default was ``true`` (the 2026-10-05 revision merged it
unconditionally, so no org ever deliberately chose it), and the clock
must only start when the USER checks in. The check-in PROMPT still fires
(and can still auto-fill when a superuser re-enables the knob — the user
is notified whenever it does). Pure data change; no schema change.
"""

from __future__ import annotations

import warnings

from alembic import op

revision = "b3e7f9a1c5d6"
down_revision = "c0d1e2f3a4b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.execute(
            """
            UPDATE system_setting
               SET value = jsonb_set(value, '{auto_checkin}', 'false'::jsonb, true),
                   updated_at = NOW()
             WHERE key = 'timesheet'
            """
        )


def downgrade() -> None:
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=UserWarning)
        op.execute(
            """
            UPDATE system_setting
               SET value = jsonb_set(value, '{auto_checkin}', 'true'::jsonb, true),
                   updated_at = NOW()
             WHERE key = 'timesheet'
            """
        )
