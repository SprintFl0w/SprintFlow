"""Slash-command vocabulary: type aliases + emoji/natural-language alias tables."""

from __future__ import annotations

from typing import Literal

StatusType = Literal["not_started", "in_progress", "checked-in", "completed", "blocked", "cancelled"]
PriorityType = Literal["urgent", "high", "normal", "low", "trivial"]
ProgressType = Literal["empty", "started", "progressing", "mostly_done", "complete"]

# Aliases for natural language
STATUS_ALIASES: dict[str, StatusType] = {
    # Status emojis
    "☀️": "not_started",
    "🛠️": "in_progress",
    "🔳": "checked-in",
    "✅": "completed",
    "🚫": "blocked",
    "❌": "cancelled",
    # Natural language
    "new": "not_started",
    "planned": "not_started",
    "todo": "not_started",
    "start": "in_progress",
    "started": "in_progress",
    "working": "in_progress",
    "review": "checked-in",
    "checkin": "checked-in",
    "check-in": "checked-in",
    "checking": "checked-in",
    "testing": "checked-in",
    "done": "completed",
    "complete": "completed",
    "finished": "completed",
    "block": "blocked",
    "stuck": "blocked",
    "waiting": "blocked",
    "cancel": "cancelled",
    "canceled": "cancelled",
    "drop": "cancelled",
    "deploy": "completed",
    "live": "completed",
    "shipped": "completed",
    # Short forms
    "ns": "not_started",
    "ip": "in_progress",
    "r": "checked-in",
    "c": "completed",
    "b": "blocked",
    "x": "cancelled",
    "d": "completed",
}

PROGRESS_ALIASES: dict[str, ProgressType] = {
    # Progress emojis
    "⬜": "empty",
    "🟨": "started",
    "🟧": "progressing",
    "🟦": "mostly_done",
    "🟩": "complete",
    # Canonical names (so a bare value without a task id is recognized)
    "empty": "empty",
    "started": "started",
    "progressing": "progressing",
    "mostly_done": "mostly_done",
    "complete": "complete",
    # Percentage-based
    "0%": "empty",
    "0": "empty",
    "none": "empty",
    "25%": "started",
    "50%": "progressing",
    "75%": "mostly_done",
    "100%": "complete",
    "100": "complete",
    "ready": "mostly_done",
    "done": "complete",
    # Spoken fractions (LLM toolcalls)
    "quarter": "started",
    "half": "progressing",
    "three_quarter": "mostly_done",
    # Short forms
    "e": "empty",
    "p": "started",
    "c": "complete",
}

PRIORITY_ALIASES: dict[str, PriorityType] = {
    # Priority emojis
    "🔴": "urgent",
    "🟠": "high",
    "🟡": "normal",
    "🟢": "low",
    "⚪": "trivial",
    # Natural language
    "critical": "urgent",
    "emergency": "urgent",
    "p0": "urgent",
    "p1": "urgent",
    "high": "high",
    "important": "high",
    "p2": "high",
    "normal": "normal",
    "medium": "normal",
    "med": "normal",
    "p3": "normal",
    "low": "low",
    "nice": "low",
    "nice-to-have": "low",
    "p4": "low",
    "trivial": "trivial",
    "cosmetic": "trivial",
    "p5": "trivial",
    # Short forms
    "u": "urgent",
    "h": "high",
    "n": "normal",
    "l": "low",
    "t": "trivial",
}
