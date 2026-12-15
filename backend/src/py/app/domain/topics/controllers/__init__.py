"""Topic controllers for SprintFlow.

The controllers live in cohesive sibling modules; this package is a barrel
re-exporting the public names. Route discovery imports the controller
modules directly (a controller class is only discovered in the module that
defines it), so registration is unchanged.
"""

from __future__ import annotations

from app.domain.topics.controllers._crud import TopicController
from app.domain.topics.controllers._shared import (
    TOPIC_LIST_LOAD,
    _coerce_due_date,
    _pagination_params,
    _topic_payload,
)

__all__ = ["TOPIC_LIST_LOAD", "TopicController", "_coerce_due_date", "_pagination_params", "_topic_payload"]
