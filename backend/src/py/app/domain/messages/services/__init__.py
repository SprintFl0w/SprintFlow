"""Message service for SprintFlow using litestar-fullstack pattern.

This service handles message CRUD operations. WebSocket events are emitted
via event listeners that hook into the signal system.

The service is composed from cohesive sibling modules — ``_messages.py``
(repository wiring + CRUD core), ``_reactions.py``, and the slash-command
executor modules (``_commands.py`` dispatch over ``_commands_tasks.py`` /
``_commands_misc.py``, sharing ``_commands_support.py``). The public name is
unchanged.
"""

from __future__ import annotations

from app.domain.messages.services._commands import MessageCommandsMixin
from app.domain.messages.services._messages import MessageServiceBase
from app.domain.messages.services._move import MessageMoveMixin
from app.domain.messages.services._reactions import MessageReactionsMixin


class MessageService(
    MessageReactionsMixin,
    MessageCommandsMixin,
    MessageMoveMixin,
    MessageServiceBase,
):
    """Service for message operations using Repository pattern."""


__all__ = ("MessageService",)
