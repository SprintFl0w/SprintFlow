"""Zulip/Discord-style search operators for SprintFlow full-text search.

Supported tokens (case-insensitive keys, quoted or bare values):

    from:me  from:@sarah  from:bot:sprinty      — author filter
    in:project-slug   in:"Project Name"         — stream filter (name or slug)
    topic:"sprint scope"                        — topic subject substring
    mention:me  mentions:@sarah                 — messages mentioning a user
    has:link  has:file                          — content-type filters
    due:today  due:soon  due:overdue  due:none   — task due-date filter
    due:2026-09-30  due:30/09/26  due:5.10.26   — due on a specific date
    status:in_progress  status:done  status:open — task status filter
    priority:high  prio:urgent                  — task priority filter
    progress:mostly_done                        — task progress filter
    assignee:me  assignee:@sarah                — task assignee filter
    is:task  is:doc                             — topic type filter
    seen:yes  seen:no   (alias read:)           — caller's read state (2026-10)
    sprint:current  sprint:none  sprint:"Sep 17" — sprint membership

Aliases: sender:→from, stream:/project:→in, mention:↔mentions:,
deadline:→due, state:→status, prio:→priority, assigned:→assignee.

Everything else is free text (Postgres ``websearch_to_tsquery`` syntax:
quoted phrases, OR, -exclusions).
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any, cast

if TYPE_CHECKING:
    from uuid import UUID

    from sqlalchemy import ColumnElement
    from sqlalchemy.ext.asyncio import AsyncSession

_TOKEN_RE = re.compile(r'([A-Za-z_]+):(?:"([^"]*)"|(\S+))')


def parse_search_operators(q: str) -> tuple[str, dict]:
    """Extract operator tokens from a raw query.

    Returns ``(clean_free_text, filters)`` where filters has the keys
    ``from``, ``in``, ``topic``, ``mention``, ``has`` (list[str]),
    ``due``, ``status``, ``priority``, ``progress``, ``assignee``,
    ``is``, ``seen`` and ``sprint`` (``str | None``). Unknown ``foo:bar``
    tokens stay in the free text — they may be part of code snippets users
    are hunting for.

    STRICT SYNTAX (2026-10 user decision): the value must be GLUED to the
    colon — ``seen:no``, ``status:open``. ``seen: no`` (spaced) is free
    text, NOT the operator; the UI always inserts the glued form (the
    pager-strip unread badge drops `seen:no` in verbatim).
    """
    filters: dict = {
        "from": None,
        "in": None,
        "topic": None,
        "has": [],
        "mention": None,
        "due": None,
        "status": None,
        "priority": None,
        "progress": None,
        "assignee": None,
        "is": None,
        "seen": None,
        "sprint": None,
        "tag": [],
    }

    def _sub(match: re.Match[str]) -> str:
        key = match.group(1).lower()
        value = (match.group(2) or match.group(3) or "").strip()
        if not value:
            return match.group(0)
        if key in ("from", "sender"):
            filters["from"] = value.lstrip("@")
            return " "
        if key in ("in", "stream", "project"):
            filters["in"] = value
            return " "
        if key == "topic":
            filters["topic"] = value
            return " "
        if key in ("mention", "mentions"):
            filters["mention"] = value.lstrip("@")
            return " "
        if key == "has":
            filters["has"].append(value.lower())
            return " "
        if key in ("due", "deadline", "dueon", "due_on"):
            filters["due"] = value.lower()
            return " "
        if key in ("status", "state"):
            filters["status"] = value.lower()
            return " "
        if key in ("priority", "prio"):
            filters["priority"] = value.lower()
            return " "
        if key == "progress":
            filters["progress"] = value.lower()
            return " "
        if key in ("assignee", "assigned"):
            filters["assignee"] = value.lstrip("@")
            return " "
        if key in ("is", "type"):
            filters["is"] = value.lower()
            return " "
        if key in ("seen", "read"):
            # caller's read state — yes = caught up, no = has unread (2026-10)
            filters["seen"] = value.lower()
            return " "
        if key == "sprint":
            filters["sprint"] = value
            return " "
        if key in ("tag", "label"):
            filters["tag"].append(value)
            return " "
        return match.group(0)

    clean = _TOKEN_RE.sub(_sub, q or "")
    return " ".join(clean.split()), filters


# ── Task-field condition builders ──────────────────────────────────────
# Pure helpers shared by the message and topic search endpoints. They take
# the mapped column(s) and the raw operator value and return a SQLAlchemy
# condition (or None when the value should be ignored).

_STATUS_ALIASES: dict[str, tuple[str, ...]] = {
    "done": ("completed",),
    "complete": ("completed",),
    "closed": ("completed", "cancelled"),
    "todo": ("not_started",),
    "wip": ("in_progress",),
    "open": ("not_started", "in_progress", "blocked", "review"),
    "active": ("not_started", "in_progress", "blocked", "review"),
    # Canonical values expand to EVERY legacy spelling the DB may hold —
    # the same expansion the board's per-group server filters use, so a
    # `status:<canonical>` search narrows to exactly the board group's
    # member set (2026-10 pager-strip search icons rely on this).
    "not_started": ("not_started", "not-started", "new"),
    "in_progress": ("in_progress", "in-progress", "started"),
    "checked_in": ("checked-in", "checked_in", "review"),
    "review": ("checked-in", "checked_in", "review"),
    "completed": ("completed",),
    "blocked": ("blocked",),
    "cancelled": ("cancelled",),
    "deployed": ("deployed",),
}

_PRIORITY_ALIASES: dict[str, tuple[str, ...]] = {
    "crit": ("urgent",),
    "critical": ("urgent",),
    "p0": ("urgent",),
    "p1": ("high",),
    "p2": ("normal",),
    "p3": ("low",),
}

_PROGRESS_ALIASES: dict[str, tuple[str, ...]] = {
    "done": ("complete",),
    "half": ("mostly_done",),
    # Canonical values → every legacy spelling (board group parity — see
    # the status table above).
    "empty": ("empty", "not_started", "not-started"),
    "started": ("started", "in_progress", "in-progress", "progress"),
    "progressing": ("progressing", "mid"),
    "mostly_done": ("mostly_done", "mostly-done", "ready"),
    "complete": ("complete", "completed", "done", "finished"),
}


def _norm(value: str) -> str:
    """Lowercase and fold spaces/hyphens to underscores (in-progress → in_progress)."""
    return re.sub(r"[\s\-]+", "_", (value or "").strip().lower())


def _enum_condition(column: Any, value: str, aliases: dict[str, tuple[str, ...]]) -> ColumnElement[bool]:
    col = cast("ColumnElement[Any]", column)
    v = _norm(value)
    if v in aliases:
        return col.in_(aliases[v])
    return col.ilike(f"%{v}%")


def status_condition(column: Any, value: str) -> ColumnElement[bool]:
    """Task status filter — alias words (done/open/wip/…) or substring."""
    return _enum_condition(column, value, _STATUS_ALIASES)


def priority_condition(column: Any, value: str) -> ColumnElement[bool]:
    """Task priority filter — p0..p3/critical aliases or substring."""
    return _enum_condition(column, value, _PRIORITY_ALIASES)


def progress_condition(column: Any, value: str) -> ColumnElement[bool]:
    """Task progress filter — done/half aliases or substring."""
    return _enum_condition(column, value, _PROGRESS_ALIASES)


_DATE_FORMATS_DAY_FIRST = ("%d/%m/%Y", "%d/%m/%y", "%d-%m-%Y", "%d-%m-%y", "%d.%m.%Y", "%d.%m.%y", "%d/%m", "%d-%m")


def parse_due_value(value: str, today: date | None = None) -> tuple[datetime | None, datetime | None, str]:
    """Resolve a ``due:`` value into ``(start_dt, end_dt_exclusive, mode)``.

    mode: ``range`` (start ≤ due < end), ``overdue`` (due < now and not
    completed/cancelled), ``none`` (no due date), ``any`` (has due date)
    or ``""`` for unparseable values (callers skip the filter).

    Bare ``d/m`` values default to the current year; 2-digit years roll
    over at 69 (30/09/26 → 2026-09-30). Day-first everywhere per locale.
    """
    today = today or datetime.now(UTC).date()
    v = _norm(value).replace(" ", "_")
    day0 = time.min

    def day(dt: date) -> tuple[datetime, datetime]:
        # due_date is a tz-aware UTC column — bind aware datetimes.
        return (
            datetime.combine(dt, day0, tzinfo=UTC),
            datetime.combine(dt + timedelta(days=1), day0, tzinfo=UTC),
        )

    if v in ("today",):
        return (*day(today), "range")
    if v in ("tomorrow", "tmr"):
        return (*day(today + timedelta(days=1)), "range")
    if v in ("yesterday",):
        return (*day(today - timedelta(days=1)), "range")
    if v in ("week", "this_week", "soon", "next7", "next_7_days"):
        return (
            datetime.combine(today, day0, tzinfo=UTC),
            datetime.combine(today + timedelta(days=7), day0, tzinfo=UTC),
            "range",
        )
    if v in ("month", "this_month", "next30", "next_30_days"):
        return (
            datetime.combine(today, day0, tzinfo=UTC),
            datetime.combine(today + timedelta(days=30), day0, tzinfo=UTC),
            "range",
        )
    if v in ("overdue", "late"):
        return (None, datetime.combine(today, day0, tzinfo=UTC), "overdue")
    if v in ("none", "never", "no_due", "no_date", "unset"):
        return (None, None, "none")
    if v in ("any", "all", "set", "has_due"):
        return (None, None, "any")

    # Absolute dates — ISO first, then day-first d/m[/y] forms.
    for fmt in ("%Y-%m-%d", *_DATE_FORMATS_DAY_FIRST):
        try:
            # only the date component is consumed — naive is intentional
            d = datetime.strptime(value.strip(), fmt).date()  # noqa: DTZ007
            if fmt in ("%d/%m", "%d-%m"):  # no year in the input — assume current year
                d = d.replace(year=today.year)
            return (*day(d), "range")
        except ValueError:
            continue
    return (None, None, "")


def due_condition(
    due_col: Any,
    status_col: Any,
    value: str,
    now: datetime | None = None,
) -> ColumnElement[bool] | None:
    """Task due-date filter; None when the value is unknown (skip silently)."""
    from sqlalchemy import and_

    col = cast("ColumnElement[Any]", due_col)
    status = cast("ColumnElement[Any]", status_col)

    now = now or datetime.now(UTC)
    start, end, mode = parse_due_value(value, now.date())
    if mode == "range" and start and end:
        return and_(col >= start, col < end)
    if mode == "overdue":
        return and_(
            col < end,
            col.isnot(None),
            status.not_in(("completed", "cancelled")),
        )
    if mode == "none":
        return col.is_(None)
    if mode == "any":
        return col.isnot(None)
    return None


def sprint_condition(sprint_id_col: Any, value: str) -> ColumnElement[bool] | None:
    """Sprint-membership filter on the owning topic.

    ``current``/``active`` → sprints with status='active'; ``none`` → no
    sprint; ``any`` → any sprint; anything else matches the sprint NAME
    as a substring (quote values containing spaces). Unknown values still
    filter by name — an empty result is honest for a name that doesn't
    exist. Returns None only for a blank value.
    """
    from sqlalchemy import select

    from app.db import models as m

    col = cast("ColumnElement[Any]", sprint_id_col)
    v = (value or "").strip()
    if not v:
        return None
    n = _norm(v)
    if n in ("current", "active"):
        return col.in_(select(m.Sprint.id).where(m.Sprint.status == "active"))
    if n in ("none", "no_sprint", "unsprinted"):
        return col.is_(None)
    if n in ("any", "all", "set"):
        return col.isnot(None)
    return col.in_(select(m.Sprint.id).where(m.Sprint.name.ilike(f"%{v}%")))


def tag_condition(topic_id_col: Any, values: list[str]) -> ColumnElement[bool] | None:
    """Tag filter on the owning topic — ANY of the named tags matches.

    Names resolve slug-canonical (`backend` matches a "Backend" tag); a
    value matching NO tag is honest-empty, not ignored. EXISTS over the
    M2M so it composes on both the topic search and the message search
    (which filters through its owning topic).
    """
    from advanced_alchemy.utils.text import slugify

    from sqlalchemy import select

    from app.db import models as m

    slugs = [slugify(v) for v in values if (v or "").strip()]
    slugs = [s_ for s_ in slugs if s_]
    if not slugs:
        return None
    col = cast("ColumnElement[Any]", topic_id_col)
    return col.in_(
        select(m.topic_tags.c.topic_id).where(
            m.topic_tags.c.tag_id.in_(select(m.Tag.id).where(m.Tag.slug.in_(slugs)))
        )
    )


async def resolve_user_id(session: AsyncSession, value: str, current_user_id: UUID | str) -> str | None:
    """Resolve an assignee/from value ("me", name, username or email
    fragment) to a user id; None when nothing matches.
    """
    from sqlalchemy import or_, select

    from app.db import models as m

    q = (value or "").strip().lstrip("@")
    if not q or q.lower() == "me":
        return str(current_user_id)
    like = f"%{q}%"
    row = await session.execute(
        select(m.User.id)
        .where(or_(m.User.name.ilike(like), m.User.username.ilike(like), m.User.email.ilike(like)))
        .limit(1)
    )
    return str(row.scalar_one_or_none())
