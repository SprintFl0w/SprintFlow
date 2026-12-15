"""Webhook-bot management CLI.

``app bots seed-transcriber`` provisions the voice-transcription ingestion
bot (``deploy/voice/worker.py``) so deployments need NO manual Admin →
Integrations step: the bot is found-or-created under a stable slug, kept
active, its API key self-heals (rotation on SECRET_KEY mismatch), and the
worker credentials are synced into the backend ``.env`` the transcriber
systemd unit reads.

Env-write etiquette (operator values are never clobbered):
    - ``SPRINTFLOW_BOT_EMAIL`` unset/empty  → write the seeded bot's creds
    - env already points at THIS bot        → refresh the API key (self-heal)
    - env points at a DIFFERENT bot         → leave untouched, say so
"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import anyio
import click
from rich import get_console
from sqlalchemy import select

from app.config import alchemy
from app.db import models as m
from app.domain.webhooks.service import (
    BOT_EMAIL_DOMAIN,
    WebhookBotService,
    hash_api_key,
)

#: Stable slug the deployment pipeline seeds (worker + backend agree on it).
TRANSCRIBER_BOT_SLUG = "sf-transcriber"
TRANSCRIBER_BOT_NAME = "SprintFlow Voice Transcriber"

ENV_BOT_EMAIL_KEY = "SPRINTFLOW_BOT_EMAIL"
ENV_BOT_API_KEY_KEY = "SPRINTFLOW_BOT_API_KEY"


# ── .env helpers (pure, unit-tested) ───────────────────────────────────────


def read_env_keys(path: Path) -> dict[str, str]:
    """KEY=VALUE lines of an env file (last occurrence wins). Missing file → {}."""
    keys: dict[str, str] = {}
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return keys
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line.removeprefix("export ").strip()
        key, _, value = line.partition("=")
        keys[key.strip()] = value
    return keys


def upsert_env_keys(path: Path, updates: dict[str, str]) -> bool:
    """Set KEY=VALUE lines in an env file — replace existing (any state,
    including empty), append missing. Returns True when the file changed.
    Missing directories are created; a missing file is created.
    """
    if not updates:
        return False
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
        if path.parent and str(path.parent):
            path.parent.mkdir(parents=True, exist_ok=True)

    changed = False
    pending = dict(updates)
    out: list[str] = []
    for line in lines:
        stripped = line.strip()
        key = stripped.partition("=")[0].strip() if "=" in stripped and not stripped.startswith("#") else None
        if key is not None and key in pending:
            new_value = pending.pop(key)
            if line != f"{key}={new_value}":
                out.append(f"{key}={new_value}")
                changed = True
            else:
                out.append(line)
        else:
            out.append(line)
    for key, value in pending.items():
        out.append(f"{key}={value}")
        changed = True

    if changed:
        path.write_text("\n".join(out) + "\n", encoding="utf-8")
    return changed


def bot_identities(bot: m.Bot) -> set[str]:
    """Every username the ingestion endpoint accepts for this bot
    (slug, slug@domain, backing user email) — lowercased.
    """
    identities = {bot.slug.lower(), f"{bot.slug.lower()}@{BOT_EMAIL_DOMAIN}"}
    if bot.user is not None and bot.user.email:
        identities.add(bot.user.email.lower())
    return identities


def decide_env_action(current_email: str | None, bot: m.Bot) -> str:
    """``write`` (unset/empty), ``refresh`` (env points at this bot), or
    ``keep`` (env points at a different bot — operator override wins).
    """
    current = (current_email or "").strip()
    if not current:
        return "write"
    if current.lower() in bot_identities(bot):
        return "refresh"
    return "keep"


# ── command ────────────────────────────────────────────────────────────────


@click.group(name="bots", invoke_without_command=False, help="Manage webhook bots.")
def bots_group() -> None:
    """Manage webhook bots."""


async def _pick_owner(service: WebhookBotService) -> m.User | None:
    """Owner for a seeded bot: first superuser, else any user. ``owner_id``
    is a NOT NULL FK, so a userless database cannot seed (yet).
    """
    session = service.repository.session
    row = cast(
        "m.User | None",
        (
            await session.execute(select(m.User).where(m.User.is_superuser.is_(True)).order_by(m.User.id).limit(1))
        ).scalar_one_or_none(),
    )
    if row is not None:
        return row
    return cast(
        "m.User | None",
        (await session.execute(select(m.User).order_by(m.User.id).limit(1))).scalar_one_or_none(),
    )


async def _seed_transcriber(slug: str, name: str, env_file: Path) -> None:
    console = get_console()
    async with WebhookBotService.new(config=alchemy) as service:
        bot = await service.get_one_or_none(slug=slug)

        if bot is None:
            owner = await _pick_owner(service)
            if owner is None:
                console.print(
                    "[yellow]No users exist yet — cannot seed the transcriber bot "
                    "(owner_id is required). Run again after first-run bootstrap; "
                    "the transcriber stays down until then.[/]"
                )
                return
            registered = await service.register(
                name=name,
                service_name="generic",
                owner_id=owner.id,
                description=(
                    "System-seeded ingestion bot for the sf-transcriber voice worker "
                    "(live meeting transcripts + summaries). Managed by "
                    "`app bots seed-transcriber`."
                ),
                slug=slug,
            )
            # register() only flushes — the HTTP request lifecycle commits for
            # it, a CLI session does not. Without this the bot vanishes when
            # the session closes and every deploy would mint a fresh key.
            await service.repository.session.commit()
            bot = registered.bot
            console.print(f"[green]created[/] transcriber bot [bold]{bot.slug}[/] ({bot.user.email})")
        elif not bot.is_active:
            bot.is_active = True
            await service.repository.session.commit()
            console.print(f"[yellow]reactivated[/] previously deactivated transcriber bot {bot.slug}")
        else:
            console.print(f"transcriber bot [bold]{bot.slug}[/] already exists — kept")

        # API key: read the stored (encrypted) copy; rotate only when it can
        # no longer be decrypted under the current SECRET_KEY. Never rotate a
        # healthy key — that would silently break the running worker.
        api_key = await service.get_api_key(bot.id)
        key_state = "stored key reused"
        if api_key is None:
            registered = await service.rotate_key(bot.id)
            api_key = registered.api_key
            key_state = "key ROTATED (stored value was unreadable under this SECRET_KEY)"
            console.print(f"[yellow]{key_state}[/]")

        # env sync — the systemd unit reads /opt/sprintflow/backend/.env
        current = read_env_keys(env_file)
        action = decide_env_action(current.get(ENV_BOT_EMAIL_KEY), bot)
        env_note = {
            "write": "wrote worker credentials",
            "refresh": "refreshed worker credentials",
            "keep": "left worker credentials untouched (env points at a different bot)",
        }[action]
        if action in ("write", "refresh"):
            email = bot.user.email if bot.user is not None and bot.user.email else f"{bot.slug}@{BOT_EMAIL_DOMAIN}"
            changed = upsert_env_keys(
                env_file,
                {ENV_BOT_EMAIL_KEY: email, ENV_BOT_API_KEY_KEY: api_key},
            )
            console.print(f"{env_note} in [bold]{env_file}[/]{' (no change)' if not changed else ''}")
        else:
            console.print(f"{env_note}: {ENV_BOT_EMAIL_KEY}={current.get(ENV_BOT_EMAIL_KEY)}")

        console.print(
            f"✅ transcriber bot ready — slug=[bold]{bot.slug}[/] key={key_state} "
            f"api_key_hash={hash_api_key(api_key)[:12]}…"
        )


@bots_group.command(
    name="seed-transcriber",
    help="Find-or-create the voice transcriber ingestion bot and sync its creds into the backend .env.",
)
@click.option("--slug", default=TRANSCRIBER_BOT_SLUG, show_default=True, help="Stable slug to find-or-create.")
@click.option("--name", default=TRANSCRIBER_BOT_NAME, show_default=True, help="Bot display name (used on creation).")
@click.option(
    "--env-file",
    "env_file",
    # click 8.3's ParamTypePath TypeVar union (str/bytes/PathLike) excludes the
    # pathlib.Path class itself; runtime accepts any type[Any].
    type=click.Path(path_type=Path),  # type: ignore[type-var]
    default=Path(".env"),
    show_default=True,
    help="Backend env file to sync SPRINTFLOW_BOT_EMAIL/API_KEY into.",
)
def seed_transcriber(slug: str, name: str, env_file: Path) -> None:
    """Seed the voice transcriber bot (idempotent, deploy-safe)."""
    anyio.run(_seed_transcriber, slug, name, env_file)
