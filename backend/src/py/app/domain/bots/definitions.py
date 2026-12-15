"""Bot service definitions for SprintFlow.

Each bot is backed by a real ``user_account`` row (``is_bot=True``) so the
existing ``Message.sender_id`` / ``Notification.actor_id`` foreign keys keep
working unchanged. Bots never log in: no password, inactive for auth.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BotDefinition:
    """Static identity of a system bot."""

    key: str
    name: str
    username: str
    email: str
    tagline: str
    description: str


SPRINTY_TAGLINE = "Your sprint super-pup 🐾⚡"

Sprinty = BotDefinition(
    key="sprinty",
    name="Sprinty",
    username="sprinty",
    email="sprinty@sprintflow.system",
    tagline=SPRINTY_TAGLINE,
    description=(
        "I'm **Sprinty** — SprintFlow's system pup, bred for lightning-fast "
        "sprints. I report every command result, status change and alert in "
        "chat so you never miss a beat. Type **/help** to see my tricks."
    ),
)

#: Registry of all system bots, keyed by bot key.
SYSTEM_BOTS: dict[str, BotDefinition] = {Sprinty.key: Sprinty}
