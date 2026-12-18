"""Workspace edition templates — CLI.

``app editions apply <template>`` applies a one-shot preset (vanilla /
default / enterprise / classroom); ``app editions show`` prints the current
one. Used by the multi-host deploy kit (``sf-deploy edition set``) and handy
for air-gapped installs where the admin UI is not reachable yet.
"""

from __future__ import annotations

from typing import Any, cast

import anyio
import click
from rich import get_console

from app.config import alchemy


@click.group(name="editions", invoke_without_command=False, help="Workspace edition templates (vanilla/default/enterprise/classroom).")
def editions_group() -> None:
    """Manage workspace edition templates."""


@editions_group.command(name="apply")
@click.argument("template")
def apply_cmd(template: str) -> None:
    """Apply an edition template preset (one-shot, NOT a lock)."""
    anyio.run(_apply, template)


async def _apply(template: str) -> None:
    from sqlalchemy import select

    from app.db import models as m
    from app.lib.templates import TEMPLATES, apply_template

    console = get_console()
    if template not in TEMPLATES:
        console.print(f"[red]Unknown template {template!r} — one of: {', '.join(TEMPLATES)}[/red]")
        raise SystemExit(1)

    async with alchemy.get_session() as session:
        actor_id = (await session.execute(select(m.User.id).where(m.User.is_superuser.is_(True)).limit(1))).scalar_one_or_none()
        result = await apply_template(session, template, actor_id=actor_id)

    console.print(f"[green]applied[/green] template {result['template']}")
    console.print(f"  features: {result['features']}")
    console.print(f"  sprints_disabled: {result['sprints_disabled']}")


@editions_group.command(name="show")
def show_cmd() -> None:
    """Print the current edition template + effective flags."""
    anyio.run(_show)


async def _show() -> None:
    from sqlalchemy import select

    from app.db import models as m
    from app.lib.feature_flags import get_feature_flags
    from app.lib.templates import TEMPLATES, get_template

    async with alchemy.get_session() as session:
        template = await get_template(session)
        flags = await get_feature_flags(session)
        sprints_disabled = (
            await session.execute(
                select(m.SystemSetting.value).where(m.SystemSetting.key == "sprints")
            )
        ).scalar_one_or_none()

    console = get_console()
    console.print(f"template: {template}")
    console.print(f"features: {flags}")
    sprints = (sprints_disabled or {}).get("disabled") if isinstance(sprints_disabled, dict) else None
    console.print(f"sprints.disabled: {sprints}")
    console.print(f"(known templates: {', '.join(TEMPLATES)})")
