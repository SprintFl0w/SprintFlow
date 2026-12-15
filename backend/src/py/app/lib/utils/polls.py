"""Reactions-powered polls for SprintFlow.

A poll is a topic (``topic_type='poll'``) whose first message renders the
question and numbered options; votes are message reactions with the option's
emoji. There is no dedicated poll storage — the message-reaction REST surface
IS the vote ledger, so live tallies ride the same realtime events.

Syntax:
    /poll "Question" "Option A" "Option B" "Option C"
    /poll Question | Option A | Option B | Option C
"""

from __future__ import annotations

import re

# Keycap digit emojis — one per option, in order. Multi-codepoint strings
# (digit + variation selector + combining keycap); the reaction API treats
# them as opaque strings of at most 50 chars, so they are safe as values.
POLL_OPTION_EMOJIS = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣"]

MAX_POLL_OPTIONS = len(POLL_OPTION_EMOJIS)
MIN_POLL_OPTIONS = 2


def parse_poll_args(rest: str) -> tuple[str | None, list[str]]:
    """Parse ``/poll`` arguments into (question, options).

    Returns options == [] when the input cannot form a valid poll (the
    caller answers with a usage hint).
    """
    rest = (rest or "").strip()
    if not rest:
        return None, []

    # Quoted form: /poll "Question" "Option A" "Option B"
    quoted = [q.strip() for q in re.findall(r'"([^"]+)"', rest) if q.strip()]
    if len(quoted) >= MIN_POLL_OPTIONS + 1:
        return quoted[0], quoted[1:]

    # Pipe form: /poll Question | Option A | Option B
    parts = [p.strip() for p in rest.split("|") if p.strip()]
    if len(parts) >= MIN_POLL_OPTIONS + 1:
        return parts[0], parts[1:]

    # Single quoted question with options appended unquoted — best effort:
    # treat the first quoted segment as the question, the remainder as text.
    if len(quoted) == 1:
        tail = rest.replace(f'"{quoted[0]}"', "").strip().strip(",").strip()
        opts = [o.strip() for o in re.split(r"\s{2,}|\s*,\s*", tail) if o.strip()]
        if len(opts) >= MIN_POLL_OPTIONS:
            return quoted[0], opts
        return quoted[0], []

    return None, []


def build_poll_markdown(question: str, options: list[str]) -> str:
    """Render the poll's first message — the vote surface users react to."""
    lines = [f"📊 **{question}**", ""]
    for emoji, option in zip(POLL_OPTION_EMOJIS, options, strict=False):
        lines.append(f"{emoji} {option}")
    lines += ["", "_Vote by reacting with an option's emoji — one vote per emoji._"]
    return "\n".join(lines)


def parse_poll_options_from_markdown(content: str) -> tuple[str | None, list[tuple[str, str]]]:
    """Extract (question, [(emoji, option), …]) from a poll first message.

    Used by renderers that only have the message content (e.g. after a
    refetch) — mirrors ``build_poll_markdown`` exactly.
    """
    question: str | None = None
    options: list[tuple[str, str]] = []
    for line in (content or "").splitlines():
        text = line.strip()
        if question is None:
            if text.startswith("📊"):
                question = text.lstrip("📊").strip().lstrip("*").rstrip("*").strip() or None
            continue
        for emoji in POLL_OPTION_EMOJIS:
            if text.startswith(emoji):
                option = text[len(emoji) :].strip()
                if option:
                    options.append((emoji, option))
                break
        else:
            if text.startswith(("_", "*")):
                break
    return question, options
