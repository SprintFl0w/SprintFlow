"""Message controllers for SprintFlow.

The controllers live in cohesive sibling modules; this package is a barrel
re-exporting the public names. Route discovery imports the controller
modules directly (a controller class is only discovered in the module that
defines it), so registration is unchanged. ``topic_visible_for_user`` and
the private payload helpers are re-exported explicitly with ``as`` because
the files/streams/topics controllers import them from THIS package.
"""

from __future__ import annotations

from app.domain.messages.controllers._messages import CommandExecute as CommandExecute
from app.domain.messages.controllers._messages import MessageController as MessageController
from app.domain.messages.controllers._shared import (
    _attachments_map as _attachments_map,
)
from app.domain.messages.controllers._shared import (
    _message_event_payload as _message_event_payload,
)
from app.domain.messages.controllers._shared import (
    _message_payload as _message_payload,
)
from app.domain.messages.controllers._shared import (
    topic_visible_for_user as topic_visible_for_user,
)

__all__ = [
    "CommandExecute",
    "MessageController",
    "_attachments_map",
    "_message_event_payload",
    "_message_payload",
    "topic_visible_for_user",
]
