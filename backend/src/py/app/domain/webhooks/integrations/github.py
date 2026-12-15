"""GitHub webhook payload parser (Zulip-style output).

Dispatches on the ``X-GitHub-Event`` header. Handles: ``push``, ``ping``,
``pull_request``, ``issues``, ``issue_comment``, ``pull_request_review``,
``release``, ``star`` and ``fork``. Unhandled event types are ignored
``[]`` — vendors keep adding event types and unknown ones must never 500.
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
    repo_short_name,
    truncate,
)


def _branch(ref: str | None) -> str:
    """``refs/heads/main`` → ``main``."""
    if ref and ref.startswith("refs/heads/"):
        return ref[len("refs/heads/") :]
    return ref or "?"


def _push(payload: dict) -> list[WebhookMessage]:
    repo = repo_short_name(payload)
    actor = actor_name(payload)
    branch = _branch(payload.get("ref"))
    url = payload.get("compare") or (payload.get("head_commit") or {}).get("url")

    if payload.get("deleted"):
        return [WebhookMessage(content=f"[{repo}] {actor} deleted branch `{branch}`", topic=branch)]
    if payload.get("created"):
        return [WebhookMessage(content=f"[{repo}] {actor} created branch [`{branch}`]({url})", topic=branch)]

    commits = payload.get("commits") or []
    if not commits:
        # non-commit pushes (e.g. tag) — only speak up when we know what happened
        return []

    lines = [f"[{repo}] {actor} pushed **{len(commits)}** commit(s) to `{branch}`"]
    for commit in commits:
        sha = str(commit.get("id", ""))[:7] or "?"
        lines.append(
            "* "
            + md_link(f"`{sha}`", commit.get("url"))
            + f" {truncate(first_line(commit.get('message')), 120)}"
            + (f" (by {commit.get('author', {}).get('name')})" if (commit.get("author") or {}).get("name") else "")
        )
    lines = cap_items(lines)
    if url:
        lines.append(f"[Compare]({url})")
    return [WebhookMessage(content="\n".join(lines), topic=branch)]


def _pull_request(payload: dict) -> list[WebhookMessage]:
    action = payload.get("action")

    if action not in ("opened", "closed", "reopened", "assigned", "unassigned"):
        return []

    pr = payload.get("pull_request") or {}

    if not pr.get("title"):
        return []

    repo = repo_short_name(payload)
    actor = actor_name(payload)

    #
    # Fix PR URLs that incorrectly point to localhost.
    #
    # Example:
    #   PR URL:
    #     http://localhost:3000/owner/repo/pulls/12
    #
    #   Repository URL:
    #     https://git.example.com/owner/repo
    #
    #   Result:
    #     https://git.example.com/owner/repo/pulls/12
    #
    pr_url = pr.get("html_url")
    repo_url = (payload.get("repository") or {}).get("html_url")

    if pr_url and repo_url:
        from urllib.parse import urlparse, urlunparse

        parsed_pr = urlparse(pr_url)
        parsed_repo = urlparse(repo_url)

        if parsed_pr.hostname in ("localhost", "127.0.0.1"):
            pr_url = urlunparse(
                (
                    parsed_repo.scheme,
                    parsed_repo.netloc,
                    parsed_pr.path,
                    parsed_pr.params,
                    parsed_pr.query,
                    parsed_pr.fragment,
                )
            )

    title = md_link(
        f"PR #{payload.get('number')} {truncate(pr.get('title'), 150)}",
        pr_url,
    )

    if action == "closed":
        verb = "was **merged**" if pr.get("merged") else "was **closed**"

    elif action == "reopened":
        verb = "was **reopened**"

    elif action == "assigned":
        assignees = ", ".join(u.get("login", "?") for u in pr.get("assignees") or [])

        return [
            WebhookMessage(
                content=(f"[{repo}] {title} was assigned to {assignees or 'someone'} by {actor}"),
                topic=f"PR #{payload.get('number')}",
            )
        ]

    elif action == "unassigned":
        return []

    else:
        verb = "was **opened**"

    content = f"[{repo}] Pull request {title} {verb} by {actor}"

    body = first_line(pr.get("body"))

    if body:
        content += f"\n> {truncate(body)}"

    return [
        WebhookMessage(
            content=content,
            topic=f"PR #{payload.get('number')}",
        )
    ]


def _issues(payload: dict) -> list[WebhookMessage]:
    action = payload.get("action")
    if action not in ("opened", "closed", "reopened"):
        return []
    issue = payload.get("issue") or {}
    if not issue.get("title"):
        return []
    repo = repo_short_name(payload)
    actor = actor_name(payload)
    title = md_link(f"#{issue.get('number')} {truncate(issue.get('title'), 150)}", issue.get("html_url"))
    verb = {"opened": "was **opened**", "closed": "was **closed**", "reopened": "was **reopened**"}[action]
    content = f"[{repo}] Issue {title} {verb} by {actor}"
    body = first_line(issue.get("body"))
    if body:
        content += f"\n> {truncate(body)}"
    return [WebhookMessage(content=content, topic=f"Issue #{issue.get('number')}")]


def _issue_comment(payload: dict) -> list[WebhookMessage]:
    if payload.get("action") != "created":
        return []
    issue = payload.get("issue") or {}
    comment = payload.get("comment") or {}
    if not comment:
        return []
    repo = repo_short_name(payload)
    commenter = (comment.get("user") or {}).get("login") or actor_name(payload)
    issue_ref = md_link(f"#{issue.get('number')} {truncate(issue.get('title'), 120)}", issue.get("html_url"))
    content = f"[{repo}] {commenter} commented on issue {issue_ref}:\n> {truncate(comment.get('body'))}"
    return [WebhookMessage(content=content, topic=f"Issue #{issue.get('number')}")]


def _pull_request_review(payload: dict) -> list[WebhookMessage]:
    if payload.get("action") != "submitted":
        return []
    review = payload.get("review") or {}
    pr = payload.get("pull_request") or {}
    if not review:
        return []
    repo = repo_short_name(payload)
    reviewer = (review.get("user") or {}).get("login") or actor_name(payload)
    state = review.get("state", "commented")
    verb = {
        "approved": "**approved** ✅",
        "changes_requested": "**requested changes** ⚠️",
        "commented": "commented on",
    }.get(state, f"reviewed ({state})")
    pr_ref = md_link(f"PR #{pr.get('number')} {truncate(pr.get('title'), 120)}", pr.get("html_url"))
    content = f"[{repo}] {reviewer} {verb} {pr_ref}"
    body = first_line(review.get("body"))
    if body:
        content += f"\n> {truncate(body)}"
    return [WebhookMessage(content=content, topic=f"PR #{pr.get('number')}")]


def _release(payload: dict) -> list[WebhookMessage]:
    if payload.get("action") != "published":
        return []
    release = payload.get("release") or {}
    repo = repo_short_name(payload)
    actor = actor_name(payload)
    name = release.get("name") or release.get("tag_name") or "release"
    content = f"[{repo}] {actor} released " + md_link(
        f"**{name}** ({release.get('tag_name')})", release.get("html_url")
    )
    body = first_line(release.get("body"))
    if body:
        content += f"\n> {truncate(body)}"
    return [WebhookMessage(content=content)]


def _star(payload: dict) -> list[WebhookMessage]:
    if payload.get("action") != "created":
        return []
    repo = repo_short_name(payload)
    return [WebhookMessage(content=f"[{repo}] ⭐ {actor_name(payload)} starred the repository")]


def _fork(payload: dict) -> list[WebhookMessage]:
    forkee = payload.get("forkee") or {}
    repo = repo_short_name(payload)
    fork_ref = md_link(forkee.get("full_name", "a fork"), forkee.get("html_url"))
    return [WebhookMessage(content=f"[{repo}] 🍴 {actor_name(payload)} forked the repo → {fork_ref}")]


_HANDLERS = {
    "push": _push,
    "ping": lambda _payload: [],
    "pull_request": _pull_request,
    "issues": _issues,
    "issue_comment": _issue_comment,
    "pull_request_review": _pull_request_review,
    "release": _release,
    "star": _star,
    "fork": _fork,
}


def handle_github(payload: object, headers: Mapping[str, str]) -> list[WebhookMessage] | None:
    """Parse a GitHub webhook payload into chat messages."""
    if not isinstance(payload, dict):  # parsed JSON may be any value — accept dicts only
        return None
    event = event_header(headers, "X-GitHub-Event")
    handler = _HANDLERS.get(event or "")
    if handler is None:
        # recognised GitHub envelope but unhandled event type → stay quiet
        return []
    return handler(payload)
