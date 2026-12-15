"""Base types for webhook integration payload parsers.

Every integration turns one vendor webhook payload into a list of
:class:`WebhookMessage` items (Zulip-style markdown content plus an optional
topic hint). The dispatcher then delivers each one into a stream/topic.

Contract:
- return ``None``  → payload not recognised by this integration (400 error)
- return ``[]``    → recognised but nothing worth posting (e.g. ``ping``)
- otherwise        → one :class:`WebhookMessage` per chat message to post
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

#: Hard cap for one chat message (mirrors Zulip's max message size).
MAX_CONTENT_LENGTH = 10_000

#: Hard cap for list items (commits, comments…) rendered per message.
MAX_LIST_ITEMS = 10


@dataclass(slots=True)
class WebhookMessage:
    """One chat message produced from a webhook payload."""

    content: str
    topic: str | None = None
    stream: str | None = None
    extra: dict = field(default_factory=dict)


#: Handler signature: ``(payload, headers) -> messages | None``
WebhookHandler = Callable[[dict, Mapping[str, str]], list[WebhookMessage] | None]


def md_link(text: str, url: str | None) -> str:
    """``[text](url)`` when there is a URL, bare text otherwise."""
    text = (text or "").strip()
    if url:
        return f"[{text}]({url})"
    return text


def truncate(text: str | None, limit: int = 300) -> str:
    """Trim long text to ``limit`` chars with an ellipsis (None → "")."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


def cap_items(lines: list[str], limit: int = MAX_LIST_ITEMS) -> list[str]:
    """Keep at most ``limit`` lines, appending a ``+N more`` summary."""
    if len(lines) <= limit:
        return lines
    kept = lines[:limit]
    kept.append(f"…and {len(lines) - limit} more")
    return kept


def finalize(message: WebhookMessage) -> WebhookMessage:
    """Enforce the message size cap (Zulip refuses oversized content)."""
    if len(message.content) > MAX_CONTENT_LENGTH:
        message.content = message.content[: MAX_CONTENT_LENGTH - 1].rstrip() + "…"
    return message


def first_line(text: str | None) -> str:
    """First non-empty line of a commit message / body."""
    for line in (text or "").splitlines():
        line = line.strip()
        if line:
            return line
    return ""


def event_header(headers: Mapping[str, str], *names: str) -> str | None:
    """Read an event header case-insensitively (``X-GitHub-Event``, …)."""
    wanted = {name.lower() for name in names}
    for key, value in headers.items():
        if key.lower() in wanted:
            return value.lower()
    return None


def repo_short_name(payload: dict) -> str:
    """Best-effort repository display name across GitHub/Gitea/GitLab shapes."""
    repo = payload.get("repository") or {}
    for key in ("full_name", "path_with_namespace", "name"):
        value = repo.get(key)
        if value:
            return str(value)
    project = payload.get("project") or {}
    if project.get("path_with_namespace"):
        return str(project["path_with_namespace"])
    return "unknown repo"


def repo_link(payload: dict) -> str:
    """The ``[owner/name]`` house prefix as a DIRECT LINK to the repo.

    Vendors carry ``repository.html_url`` (GitHub/Gitea/Forgejo/Gogs) or
    ``repository.web_url`` (GitLab) — when present the bracketed name links
    to the repo page; without a URL it degrades to the plain prefix, so
    generic payloads keep rendering exactly as before.
    """
    name = repo_short_name(payload)
    url = repo_url(payload)
    if url:
        return md_link(f"[{name}]", url)
    return f"[{name}]"


def repo_url(payload: dict) -> str | None:
    """Best-effort repository web URL across vendor payload shapes."""
    repo = payload.get("repository") or {}
    for key in ("html_url", "web_url", "url"):
        value = repo.get(key)
        if value:
            return str(value)
    project = payload.get("project") or {}
    for key in ("web_url", "html_url", "url"):
        value = project.get(key)
        if value:
            return str(value)
    return None


def actor_name(payload: dict) -> str:
    """Best-effort human/actor name across vendor payload shapes."""
    for key in ("sender", "pusher", "user_name", "event_user", "user"):
        candidate = payload.get(key)
        if isinstance(candidate, dict):
            name = (
                candidate.get("full_name")
                or candidate.get("name")
                or candidate.get("login")
                or candidate.get("username")
            )
            if name:
                return str(name)
        elif isinstance(candidate, str) and candidate:
            return candidate
    for key in ("user_full_name", "user_username", "user"):
        value = payload.get(key)
        if isinstance(value, str) and value:
            return value
    return "someone"
