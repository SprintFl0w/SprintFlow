"""Bot system for SprintFlow.

Bots are automated system actors that post into chat on their own behalf —
slash-command results, system notices, and stream alerts come from a bot
identity instead of from the user who happened to trigger them.

The default (and currently only) bot is **Sprinty**, the system super-pup.
"""

from app.domain.bots.definitions import SYSTEM_BOTS, BotDefinition, Sprinty
from app.domain.bots.services import BotService

__all__ = ["SYSTEM_BOTS", "BotDefinition", "BotService", "Sprinty"]
