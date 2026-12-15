"""Sprinty external-web tools — curl-style HTTP + agent-browser automation.

DANGER-ZONE GATED (see ``agent/danger.py``):

- ``web_request`` — registered only when ``web_access`` is ``read`` or
  ``full``. Guards, in order: scheme (http/https only), the domain
  allow/deny lists, DNS resolution + private-address blocking (SSRF —
  re-checked on every manual redirect hop), method by access level,
  response size cap, timeout.
- ``browser_run`` — registered only when ``allow_browser`` is on. Runs
  the vercel-labs ``agent-browser`` CLI one command at a time
  (``asyncio.create_subprocess_exec`` — never a shell), refusing any
  subcommand not on the admin allow-list.

Both tools resolve their config from the run's open session, so a
superuser flipping the danger zone takes effect on the next run without
a redeploy.
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import shlex
import socket
from pathlib import Path
from urllib.parse import urlparse

import structlog

from app.domain.bots.agent.tools._context import AgentContext

logger = structlog.get_logger()

#: Manual-redirect ceiling (we re-validate every hop for SSRF safety).
_MAX_REDIRECTS = 5

#: Header names forwarded with the result (response side).
_INTERESTING_RESPONSE_HEADERS = (
    "content-type",
    "content-length",
    "location",
    "allow",
    "retry-after",
    "server",
    "date",
)

#: Browser working dir — screenshots etc. land here (kept out of the repo).
_BROWSER_TMP_DIR = Path("/tmp/sprintflow-browser")


# ── URL guards ─────────────────────────────────────────────────────────


class WebPolicyError(ValueError):
    """A request the danger-zone policy refuses (surfaced verbatim to the model)."""


def _validate_url(url: str, danger) -> tuple[str, str]:
    """Scheme + domain policy check. Returns (clean_url, host)."""
    raw = (url or "").strip()
    if not raw:
        raise WebPolicyError("A url is required.")
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    if parsed.scheme not in ("http", "https"):
        raise WebPolicyError("Only http(s) URLs are allowed.")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise WebPolicyError("The URL has no host.")
    if not danger.domain_allowed(host):
        raise WebPolicyError(
            f"Host `{host}` is not allowed by the Sprinty web policy "
            "(domain allow/deny lists in the danger zone)."
        )
    if parsed.username or parsed.password:
        raise WebPolicyError("URLs with embedded credentials are not allowed.")
    return raw, host


def _is_private_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return True  # unparseable → treat as unsafe
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


async def _assert_public_host(host: str, danger) -> None:
    """DNS-resolve every address and refuse private targets (unless allowed)."""
    if danger.web_allow_private_addresses:
        return
    try:
        infos = await asyncio.to_thread(
            socket.getaddrinfo, host, None, proto=socket.IPPROTO_TCP
        )
    except OSError as exc:
        raise WebPolicyError(f"DNS lookup failed for `{host}`: {exc}") from exc
    for info in infos:
        ip = str(info[4][0])
        if _is_private_ip(ip):
            raise WebPolicyError(
                f"`{host}` resolves to a private address ({ip}) — internal "
                "networks are blocked by the Sprinty web policy."
            )


# ── web_request ────────────────────────────────────────────────────────


async def tool_web_request(
    ctx: AgentContext,
    url: str,
    method: str = "GET",
    headers: dict | None = None,
    query: dict | None = None,
    body: str | None = None,
    timeout_s: float | None = None,
    max_chars: int | None = None,
) -> str:
    """Curl-style external HTTP request, guarded by the danger zone."""
    import httpx

    from app.domain.bots.agent.danger import (
        WEB_READ,
        resolve_danger_config,
    )

    # the run-resolved config wins (single source per run); session fallback
    # covers direct handler tests / the scheduling sweep's fresh contexts
    danger = ctx.danger or await resolve_danger_config(ctx.session)
    if not danger.web_enabled:
        return "Web access is disabled in the Sprinty danger zone."

    method = (method or "GET").upper()
    if not danger.web_method_allowed(method):
        level_note = (
            "read-only (GET/HEAD)" if danger.web_access == WEB_READ else "off"
        )
        return (
            f"Method `{method}` is not allowed — external web access is "
            f"{level_note} in the Sprinty danger zone."
        )

    try:
        clean_url, host = _validate_url(url, danger)
        await _assert_public_host(host, danger)
    except WebPolicyError as exc:
        return f"Blocked by web policy: {exc}"

    safe_headers = {
        str(k).strip(): str(v)
        for k, v in (headers or {}).items()
        if str(k).strip() and str(k).strip().lower() not in ("host", "content-length")
    }
    try:
        timeout = min(60.0, max(2.0, float(timeout_s or danger.web_timeout_s)))
    except (TypeError, ValueError):
        timeout = danger.web_timeout_s

    clip_at = danger.web_max_response_chars
    if max_chars:
        try:
            clip_at = min(clip_at, max(200, int(max_chars)))
        except (TypeError, ValueError):
            pass

    current_url = clean_url
    try:
        async with httpx.AsyncClient(
            follow_redirects=False,
            timeout=timeout,
            headers={"User-Agent": "SprintFlow-Sprinty/1.0 (+web_request)", **safe_headers},
        ) as client:
            for _hop in range(_MAX_REDIRECTS + 1):
                response = await client.request(
                    method,
                    current_url,
                    params=query or None,
                    content=body if method not in ("GET", "HEAD") else None,
                )
                if response.is_redirect:
                    if _hop >= _MAX_REDIRECTS:
                        return f"Stopped after {_MAX_REDIRECTS} redirects (last: {response.status_code})."
                    location = response.headers.get("location", "")
                    if not location:
                        return f"Redirect {response.status_code} without a Location header."
                    next_url = str(response.next_request.url) if response.next_request else location
                    # Re-validate every hop: a redirect must never become an SSRF hop.
                    try:
                        _, hop_host = _validate_url(next_url, danger)
                        await _assert_public_host(hop_host, danger)
                    except WebPolicyError as exc:
                        return f"Blocked by web policy on redirect: {exc}"
                    current_url = next_url
                    continue
                break
    except httpx.TimeoutException:
        return f"Request to `{host}` timed out after {timeout:.0f}s."
    except httpx.HTTPError as exc:
        return f"Request failed: {type(exc).__name__}: {str(exc)[:200]}"

    resp_headers = {k: v for k, v in response.headers.items() if k.lower() in _INTERESTING_RESPONSE_HEADERS}
    content_type = response.headers.get("content-type", "")
    text = response.text or ""
    truncated = len(text) > clip_at
    if truncated:
        text = text[:clip_at] + "…\n[truncated — narrow the request (filters/fields/ranges) instead of retrying]"

    lines = [
        f"HTTP {response.status_code} {response.reason_phrase}".strip(),
        f"url: {str(response.request.url)}",
    ]
    if resp_headers:
        lines.append("headers: " + ", ".join(f"{k}={v[:120]}" for k, v in resp_headers.items()))
    if not truncated and not text and response.status_code < 400:
        lines.append("(empty body)")
    if text:
        lines.append(f"content-type: {content_type or 'unknown'}")
        lines.append("body:")
        lines.append(text)
    if response.status_code == 429:
        lines.append("NOTE: rate-limited — do not retry this host more than once.")
    return "\n".join(lines)


# ── browser_run ────────────────────────────────────────────────────────


async def tool_browser_run(
    ctx: AgentContext,
    args: list[str],
    stdin: str | None = None,
    timeout_s: float | None = None,
) -> str:
    """Run ONE agent-browser CLI command (vercel-labs/agent-browser)."""
    from app.domain.bots.agent.danger import resolve_danger_config

    danger = ctx.danger or await resolve_danger_config(ctx.session)
    if not danger.allow_browser:
        return "Browser access is disabled in the Sprinty danger zone."

    argv = [str(a) for a in (args or []) if str(a).strip()]
    if not argv:
        return "Pass args — e.g. [\"open\", \"https://example.com\"] or [\"snapshot\", \"-i\"]."
    command = argv[0].strip().lower()
    if command not in {c.lower() for c in danger.browser_allowed_commands}:
        return (
            f"`{command}` is not on the browser allow-list (Sprinty danger zone). "
            "Allowed: " + ", ".join(sorted({c.lower() for c in danger.browser_allowed_commands}))
        )

    browser_bin = danger.browser_bin or "agent-browser"
    _BROWSER_TMP_DIR.mkdir(parents=True, exist_ok=True)
    try:
        timeout = min(180.0, max(3.0, float(timeout_s or 90.0)))
    except (TypeError, ValueError):
        timeout = 90.0

    try:
        process = await asyncio.create_subprocess_exec(
            browser_bin,
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.PIPE if stdin else asyncio.subprocess.DEVNULL,
            cwd=str(_BROWSER_TMP_DIR),
        )
    except FileNotFoundError:
        return (
            f"`{browser_bin}` is not installed on this host. Install it with "
            "`npm install -g agent-browser && agent-browser install` (admin task)."
        )
    except PermissionError:
        return f"`{browser_bin}` is not executable on this host (permissions)."

    try:
        out_bytes, _ = await asyncio.wait_for(
            process.communicate(input=stdin.encode() if stdin else None),
            timeout=timeout,
        )
    except TimeoutError:
        with contextlib.suppress(Exception):
            process.kill()
        return f"agent-browser command timed out after {timeout:.0f}s — break it into smaller commands."
    except Exception as exc:  # noqa: BLE001 — surfaced to the model
        return f"agent-browser failed to run: {exc}"

    output = (out_bytes or b"").decode("utf-8", errors="replace").strip()
    # Screenshots/PDFs land in the tmp dir; point the model at actual files.
    output = output.replace(str(_BROWSER_TMP_DIR), "[browser-tmp]")
    clip = 12000
    if len(output) > clip:
        output = output[:clip] + "…\n[truncated — use narrower commands (get text @ref, --filter, …)]"
    status = "ok" if process.returncode == 0 else f"exit {process.returncode}"
    quoted = " ".join(shlex.quote(a) for a in argv)
    return f"[agent-browser {status}] {quoted}\n{output}" if output else (
        f"[agent-browser {status}] {quoted} (no output)"
    )
