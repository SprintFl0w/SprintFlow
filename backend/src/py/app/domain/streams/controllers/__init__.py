"""Stream controllers for SprintFlow.

The controllers live in cohesive sibling modules; this package is a barrel
re-exporting the public names. Route discovery imports the controller
modules directly (a controller class is only discovered in the module that
defines it), so registration is unchanged.
"""

from __future__ import annotations

from app.domain.streams.controllers._crud import StreamController

__all__ = ["StreamController"]
