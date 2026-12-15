"""GitLab webhook payload parser (Zulip-style output).

Dispatches on ``X-Gitlab-Event`` / ``object_kind``. Handles ``Push Hook``,
``Tag Push Hook``, ``Issue Hook``, ``Merge Request Hook``, ``Note Hook`` and
``Pipeline Hook``. Unknown hooks are ignored (``[]``).
"""

from __future__ import annotations

from collections.abc import Mapping

from app.domain.webhooks.integrations.base import (
    WebhookMessage,
    actor_name,
    cap_items,
    event_header,
    first_line,
    md_link,
    truncate,
)


def _project(payload: dict) -> str:
    project = payload.get("project") or payload.get("repository") or {}
    return str(project.get("path_with_namespace") or project.get("name") or "unknown repo")


def _branch(ref: str | None) -> str:
    if ref and ref.startswith("refs/heads/"):
        return ref[len("refs/heads/") :]
    return ref or "?"


def _push(payload: dict) -> list[WebhookMessage]:
    project = _project(payload)
    actor = actor_name(payload)
    ref = payload.get("ref") or ""
    branch = _branch(ref)

    if payload.get("after") == "0000000000000000000000000000000000000000":
        return [WebhookMessage(content=f"[{project}] {actor} deleted ref `{branch}`", topic=branch)]

    commits = payload.get("commits") or []
    count = payload.get("total_commits_count", len(commits))
    if ref.startswith("refs/tags/"):
        return [WebhookMessage(content=f"[{project}] 🏷️ {actor} pushed tag `{branch}`", topic=branch)]
    if not commits:
        return []
    lines = [f"[{project}] {actor} pushed **{count}** commit(s) to `{branch}`"]
    for commit in commits:
        sha = str(commit.get("id", ""))[:7] or "?"
        author = (commit.get("author") or {}).get("name")
        lines.append(
            "* "
            + md_link(f"`{sha}` {truncate(first_line(commit.get('message')), 120)}", commit.get("url"))
            + (f" (by {author})" if author else "")
        )
    lines = cap_items(lines)
    return [WebhookMessage(content="\n".join(lines), topic=branch)]


def _issue(payload: dict) -> list[WebhookMessage]:
    attrs = payload.get("object_attributes") or {}
    action = attrs.get("action")
    if action not in ("open", "close", "reopen"):
        return []
    actor = actor_name(payload)
    title = md_link(f"#{attrs.get('iid')} {truncate(attrs.get('title'), 150)}", attrs.get("url"))
    verb = {"open": "was **opened**", "close": "was **closed**", "reopen": "was **reopened**"}[action]
    content = f"[{_project(payload)}] Issue {title} {verb} by {actor}"
    body = first_line(attrs.get("description"))
    if body:
        content += f"\n> {truncate(body)}"
    return [WebhookMessage(content=content, topic=f"Issue #{attrs.get('iid')}")]


def _merge_request(payload: dict) -> list[WebhookMessage]:
    attrs = payload.get("object_attributes") or {}
    action = attrs.get("action")
    if action not in ("open", "close", "reopen", "merge"):
        return []
    actor = actor_name(payload)
    title = md_link(f"MR #{attrs.get('iid')} {truncate(attrs.get('title'), 150)}", attrs.get("url"))
    verb = {
        "open": "was **opened**",
        "close": "was **closed**",
        "reopen": "was **reopened**",
        "merge": "was **merged**",
    }[action]
    content = f"[{_project(payload)}] Merge request {title} {verb} by {actor}"
    body = first_line(attrs.get("description"))
    if body:
        content += f"\n> {truncate(body)}"
    return [WebhookMessage(content=content, topic=f"MR #{attrs.get('iid')}")]


def _note(payload: dict) -> list[WebhookMessage]:
    attrs = payload.get("object_attributes") or {}
    note = attrs.get("note")
    if not note:
        return []
    actor = actor_name(payload)
    noteable_type = attrs.get("noteable_type", "issue")
    if noteable_type == "MergeRequest":
        mr = payload.get("merge_request") or {}
        target = md_link(f"MR #{mr.get('iid')} {truncate(mr.get('title'), 120)}", mr.get("url") or attrs.get("url"))
    else:
        issue = payload.get("issue") or {}
        target = md_link(
            f"Issue #{issue.get('iid')} {truncate(issue.get('title'), 120)}", issue.get("url") or attrs.get("url")
        )
    return [
        WebhookMessage(
            content=f"[{_project(payload)}] {actor} commented on {target}:\n> {truncate(note)}",
            topic=f"Issue #{(payload.get('issue') or {}).get('iid')}"
            if noteable_type != "MergeRequest"
            else f"MR #{(payload.get('merge_request') or {}).get('iid')}",
        )
    ]


def _pipeline(payload: dict) -> list[WebhookMessage]:
    attrs = payload.get("object_attributes") or {}
    status = attrs.get("status")
    if status not in ("success", "failed"):
        return []
    icon = "✅" if status == "success" else "❌"
    branch = attrs.get("ref") or "?"
    url = attrs.get("url")
    content = f"[{_project(payload)}] {icon} Pipeline on `{branch}` " + md_link(f"**{status}**", url)
    return [WebhookMessage(content=content, topic=branch)]


_HOOK_HANDLERS = {
    "push": _push,
    "tag_push": _push,
    "issue": _issue,
    "merge_request": _merge_request,
    "note": _note,
    "pipeline": _pipeline,
}


def handle_gitlab(payload: object, headers: Mapping[str, str]) -> list[WebhookMessage] | None:
    """Parse a GitLab webhook payload into chat messages."""
    if not isinstance(payload, dict):  # parsed JSON may be any value — accept dicts only
        return None
    kind = event_header(headers, "X-Gitlab-Event") or ""
    # header uses "Push Hook" style; payload object_kind uses "push" style
    normalized = kind.replace(" ", "_").lower()
    handler = _HOOK_HANDLERS.get(normalized) or _HOOK_HANDLERS.get(payload.get("object_kind", ""))
    if handler is None:
        return []
    return handler(payload)
