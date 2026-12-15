"""Sprinty SQL tool: guarded, strictly read-only queries for superusers."""

from __future__ import annotations

import re

from sqlalchemy import text as sql_text

from app.domain.bots.agent.tools._context import AgentContext, _plain

# ── tool: query_database (strictly read-only SQL) ──────────────────────
_SQL_FORBIDDEN = {
    "insert",
    "update",
    "delete",
    "drop",
    "alter",
    "create",
    "truncate",
    "grant",
    "revoke",
    "copy",
    "vacuum",
    "analyze",
    "analyse",
    "call",
    "do",
    "listen",
    "notify",
    "reindex",
    "cluster",
    "comment",
    "lock",
    "merge",
    "commit",
    "rollback",
    "savepoint",
    "release",
    "set",
    "reset",
    "begin",
    "prepare",
    "execute",
    "deallocate",
    "import",
    "abort",
}
_SQL_MAX_ROWS = 500  # 10× bump (2026-10): was 50
# Cap every query_database statement in wall-clock seconds (kills pg_sleep /
# runaway-aggregation DoS). 0 disables.
_SQL_STATEMENT_TIMEOUT_S = 5


def _validate_readonly_sql(sql: str) -> tuple[str, str | None]:
    """Normalize and guard a statement. Returns (sql, error)."""
    candidate = re.sub(r"--[^\n]*", " ", sql or "")
    candidate = re.sub(r"/\*.*?\*/", " ", candidate, flags=re.DOTALL)
    candidate = re.sub(r"\s+", " ", candidate).strip().rstrip(";").strip()

    if not candidate:
        return "", "Empty SQL statement."

    if not re.match(r"^(select|with)\b", candidate, re.IGNORECASE):
        return (
            "",
            "Only single SELECT / WITH queries are allowed (read-only access).",
        )

    tokens = re.findall(r"[A-Za-z_]+", candidate)
    for token in tokens:
        if token.lower() in _SQL_FORBIDDEN:
            return "", f"Keyword `{token.upper()}` is not allowed (read-only access)."

    if ";" in candidate:
        return "", "Multiple statements are not allowed — run one query."

    if not re.search(r"\blimit\s+\d+\b", candidate, re.IGNORECASE):
        if re.match(r"^with\b", candidate, re.IGNORECASE):
            return (
                "",
                "Add a LIMIT clause to your WITH query (e.g. `LIMIT 500`) to keep results bounded.",
            )
        # `candidate` passed _validate_readonly_sql (SELECT/WITH only) and runs under the sprinty_readonly role
        candidate = f"SELECT * FROM ({candidate}) AS _sprinty_bounded LIMIT {_SQL_MAX_ROWS}"  # noqa: S608

    return candidate, None


async def tool_query_database(ctx: AgentContext, sql: str) -> str:
    """Run a guarded, read-only SQL query against the SprintFlow schema.

    Security (2026-09-30): the statement executes under the dedicated
    ``sprinty_readonly`` role (``SET LOCAL ROLE``, scoped to this single
    transaction). That role is a non-superuser, so file-system functions
    (``pg_read_file``/``pg_read_binary_file``/``pg_ls_dir``/``pg_stat_file``),
    large-object writes (``lo_import``/``lo_export``), ``COPY … FROM
    PROGRAM``, ``dblink`` exfiltration and backend-control functions
    (``pg_terminate_backend``) all fail at the DATABASE level with
    ``permission denied`` even if a query slips past the SQL keyword gate.
    Least privilege (2026-10 audit): the role holds explicit per-table
    grants ONLY (reporting tables; ``user_account`` limited to identity
    columns) — never ``pg_read_all_data``, so credential columns, tokens
    and notifications are unreadable even to this tool.
    Provision the role with ``backend/scripts/create_sprinty_readonly_role.py``
    (idempotent, also wired into the deploy workflow AFTER migrations).
    ``SPRINTY_SQL_ROLE`` selects the role name; an empty value disables the
    guard.
    """
    from app.domain.bots.agent.config import load_agent_config
    from app.lib.settings import get_settings

    guarded, error = _validate_readonly_sql(sql)
    if error:
        return f"Query rejected: {error}"

    role = load_agent_config().sql_role
    if role and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", role):
        role = ""  # never interpolate a misconfigured name into SQL

    engine = get_settings().db.get_engine()
    try:
        async with engine.connect() as conn:
            conn = await conn.execution_options(postgresql_readonly=True)
            async with conn.begin():
                if role:
                    try:
                        await conn.execute(sql_text(f'SET LOCAL ROLE "{role}"'))
                    except Exception as exc:  # noqa: BLE001 - fail closed
                        return (
                            "Query rejected: read-only database role is "
                            f"unavailable (`{role}`: {exc}). An admin must run "
                            "backend/scripts/create_sprinty_readonly_role.py."
                        )
                if _SQL_STATEMENT_TIMEOUT_S > 0:
                    await conn.execute(sql_text(f"SET LOCAL statement_timeout = '{_SQL_STATEMENT_TIMEOUT_S}s'"))
                result = await conn.execute(sql_text(guarded))
                columns = list(result.keys())
                rows = result.fetchmany(_SQL_MAX_ROWS + 1)
    except Exception as exc:  # noqa: BLE001 - return errors to the model
        return f"SQL error: {exc}"

    more = len(rows) > _SQL_MAX_ROWS
    rows = rows[:_SQL_MAX_ROWS]
    if not rows:
        return "Query executed: 0 rows."

    data = [{col: _plain(val) for col, val in zip(columns, row, strict=False)} for row in rows]
    import json

    header = f"Query executed: {len(rows)} row(s)"
    if more:
        header += f" (showing first {_SQL_MAX_ROWS} — refine with LIMIT)"
    return header + ":\n```json\n" + json.dumps(data, indent=1, default=str) + "\n```"
