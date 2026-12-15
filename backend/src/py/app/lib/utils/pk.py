"""PK coercion for identity-map-friendly ``Session.get()`` calls.

``Session.get(Model, str_pk)`` never hits the identity map (the map is keyed
on the column-native type, UUID), so EVERY str-pk get re-SELECTs the row and
re-runs the model's whole ``lazy="selectin"`` cascade — measured at 11
statements per ``get(Topic, str)`` (tags + reporter/assignee users with their
roles/teams + stream with its teams). Hot paths that get the same row
repeatedly per request paid that cost every single time (a lobby message
POST ran 76 statements; see the perf saga in docs/agent-history.md).

Coerce to the column-native type first — ``get(UUID)`` is an identity-map
hit (0 statements) once the row is loaded.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID


def coerce_pk(value: Any) -> Any:
    """Return ``value`` as a UUID when it is a uuid-shaped string.

    Non-uuid strings (and anything else) pass through unchanged so callers
    keep their existing not-found/invalid-id semantics.
    """
    if isinstance(value, str):
        try:
            return UUID(value)
        except ValueError:
            return value
    return value
