"""Gitea / Forgejo webhook payload parser (Zulip-style output).

Gitea and Forgejo share the same webhook payload format; Forgejo sends an
``X-Forgejo-Event`` header, Gitea ``X-Gitea-Event`` (and legacy Gogs sends
``X-Gogs-Event``). One handler serves all three.

Handled events: ``push``, ``create``, ``delete``, ``issues``, ``issue_comment``,
``pull_request`` (+ ``pull_request_approved`` / ``pull_request_rejected``),
``release``, ``fork``. Unknown events are ignored (``[]``).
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
    repo_link,
    repo_short_name,
    truncate,
)

ZERO_SHA = "0000000000000000000000000000000000000000"

#: ``WebhookMessage.extra`` flag — the delivery layer closes the SprintFlow
#: topic this message lands in (``PR #N``) when set, i.e. a MERGED pull
#: request marks its task done. Only set on merged-PR events; the delivery
#: layer additionally refuses to fire when ``?topic=`` overrode the target.
EXTRA_AUTO_CLOSE = "auto_close_topic"


def _branch(ref: str | None) -> str:
    if ref and ref.startswith("refs/heads/"):
        return ref[len("refs/heads/") :]
    return ref or "?"


def _login(user: dict | None) -> str | None:
    if not isinstance(user, dict):
        return None
    return user.get("login") or user.get("username") or user.get("full_name")


def _push_topic(repo: str, branch: str, commit_sha: str | None) -> str:
    """Build a push topic in <repo>/<branch>/<commit> format."""
    safe_repo = repo.replace("/", "-")
    safe_branch = branch.replace("/", "-")
    commit = str(commit_sha or "?")[:7]

    return f"{safe_repo}/{safe_branch}/{commit}"


def _push(payload: dict) -> list[WebhookMessage]:
    prefix = repo_link(payload)
    actor = actor_name(payload)
    branch = _branch(payload.get("ref"))

    before = payload.get("before") or ""
    after = payload.get("after") or ""

    #
    # Branch deleted
    #
    if after == ZERO_SHA:
        topic = _push_topic(
            repo=repo_short_name(payload),
            branch=branch,
            commit_sha=before,
        )

        return [
            WebhookMessage(
                content=f"{prefix} {actor} deleted branch `{branch}`",
                topic=topic,
            )
        ]

    #
    # Branch created
    #
    if before == ZERO_SHA:
        url = payload.get("compare_url") or None

        topic = _push_topic(
            repo=repo_short_name(payload),
            branch=branch,
            commit_sha=after,
        )

        return [
            WebhookMessage(
                content=(f"{prefix} {actor} created branch " + md_link(f"`{branch}`", url)),
                topic=topic,
            )
        ]

    commits = payload.get("commits") or []

    if not commits:
        return []

    lines = [f"{prefix} {actor} pushed **{len(commits)}** commit(s) to `{branch}`"]

    for commit in commits:
        sha = str(commit.get("id", ""))[:7] or "?"

        author = (commit.get("author") or {}).get("name") or (commit.get("author") or {}).get("username")

        lines.append(
            "* "
            + md_link(f"`{sha}`", commit.get("url"))
            + f" {truncate(first_line(commit.get('message')), 120)}"
            + (f" (by {author})" if author else "")
        )

    lines = cap_items(lines)

    if payload.get("compare_url"):
        lines.append(f"[Compare]({payload['compare_url']})")

    #
    # Use the final commit of the push for the topic.
    #
    # Example:
    # backend-api/feature-user-login/29bc114
    #
    topic = _push_topic(
        repo=repo_short_name(payload),
        branch=branch,
        commit_sha=after,
    )

    return [
        WebhookMessage(
            content="\n".join(lines),
            topic=topic,
        )
    ]


def _create(payload: dict) -> list[WebhookMessage]:
    ref = payload.get("ref") or "?"
    ref_type = payload.get("ref_type", "ref")
    icon = "🌿" if ref_type == "branch" else "🏷️" if ref_type == "tag" else "📁"
    return [
        WebhookMessage(
            content=f"{repo_link(payload)} {icon} {actor_name(payload)} created {ref_type} `{ref}`", topic=ref
        )
    ]


def _delete(payload: dict) -> list[WebhookMessage]:
    ref = payload.get("ref") or "?"
    ref_type = payload.get("ref_type", "ref")
    return [WebhookMessage(content=f"{repo_link(payload)} {actor_name(payload)} deleted {ref_type} `{ref}`", topic=ref)]


def _issues(payload: dict) -> list[WebhookMessage]:
    action = payload.get("action")
    if action not in ("opened", "closed", "reopened"):
        return []
    issue = payload.get("issue") or {}
    if not issue.get("title"):
        return []
    actor = actor_name(payload)
    title = md_link(f"#{issue.get('number')} {truncate(issue.get('title'), 150)}", issue.get("html_url"))
    verb = {"opened": "was **opened**", "closed": "was **closed**", "reopened": "was **reopened**"}[action]
    content = f"{repo_link(payload)} Issue {title} {verb} by {actor}"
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
    commenter = _login(comment.get("user")) or actor_name(payload)
    issue_ref = md_link(f"#{issue.get('number')} {truncate(issue.get('title'), 120)}", issue.get("html_url"))
    content = f"{repo_link(payload)} {commenter} commented on issue {issue_ref}:\n> {truncate(comment.get('body'))}"
    return [WebhookMessage(content=content, topic=f"Issue #{issue.get('number')}")]


def _pull_request(payload: dict) -> list[WebhookMessage]:
    action = payload.get("action")
    pr = payload.get("pull_request") or {}
    if not pr.get("title"):
        return []
    actor = actor_name(payload)
    pr_ref = md_link(f"PR #{payload.get('number')} {truncate(pr.get('title'), 150)}", pr.get("html_url"))

    if action in ("approved", "rejected"):
        verb = "**approved** ✅" if action == "approved" else "**requested changes** ⚠️"
        content = f"{repo_link(payload)} {actor} {verb} {pr_ref}"
        body = first_line(pr.get("body"))
        if body:
            content += f"\n> {truncate(body)}"
        return [WebhookMessage(content=content, topic=f"PR #{payload.get('number')}")]

    if action not in ("opened", "closed", "reopened"):
        return []

    if action == "closed":
        merged = bool(pr.get("merged"))
        verb = "was **merged**" if merged else "was **closed**"
    elif action == "reopened":
        verb = "was **reopened**"
    else:
        verb = "was **opened**"

    content = f"{repo_link(payload)} Pull request {pr_ref} {verb} by {actor}"
    body = first_line(pr.get("body"))
    if body:
        content += f"\n> {truncate(body)}"

    extra: dict = {}
    if action == "closed" and pr.get("merged"):
        # The PR's SprintFlow thread (topic "PR #N") is DONE — the delivery
        # layer flips it to the stream's done status when this flag survives
        # to it (see deliver_webhook_messages). Merged only: a plain close
        # (abandoned PR) does NOT complete the task.
        extra[EXTRA_AUTO_CLOSE] = True

    return [WebhookMessage(content=content, topic=f"PR #{payload.get('number')}", extra=extra)]


def _release(payload: dict) -> list[WebhookMessage]:
    if payload.get("action") != "published":
        return []
    release = payload.get("release") or {}
    actor = actor_name(payload)
    name = release.get("name") or release.get("tag_name") or "release"
    content = f"{repo_link(payload)} {actor} released " + md_link(
        f"**{name}** ({release.get('tag_name')})", release.get("html_url")
    )
    body = first_line(release.get("body"))
    if body:
        content += f"\n> {truncate(body)}"
    return [WebhookMessage(content=content)]


def _fork(payload: dict) -> list[WebhookMessage]:
    forkee = payload.get("forkee") or {}
    fork_ref = md_link(forkee.get("full_name", "a fork"), forkee.get("html_url"))
    return [WebhookMessage(content=f"{repo_link(payload)} 🍴 {actor_name(payload)} forked the repo → {fork_ref}")]


_HANDLERS = {
    "push": _push,
    "create": _create,
    "delete": _delete,
    "issues": _issues,
    "issue_comment": _issue_comment,
    "pull_request": _pull_request,
    "pull_request_approved": lambda payload: _pull_request({**payload, "action": "approved"}),
    "pull_request_rejected": lambda payload: _pull_request({**payload, "action": "rejected"}),
    "release": _release,
    "fork": _fork,
}


def handle_gitea(payload: object, headers: Mapping[str, str]) -> list[WebhookMessage] | None:
    """Parse a Gitea/Forgejo/Gogs webhook payload into chat messages."""
    if not isinstance(payload, dict):  # parsed JSON may be any value — accept dicts only
        return None
    event = event_header(headers, "X-Gitea-Event", "X-Forgejo-Event", "X-Gogs-Event")
    handler = _HANDLERS.get(event or "")
    if handler is None:
        return []
    return handler(payload)
