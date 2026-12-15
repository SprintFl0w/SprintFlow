"""Self-hosted Umami analytics, proxied same-origin.

Route plan (the browser never learns an internal URL):

    GET  /script.js    the Umami tracker script
    POST /api/send     the Umami collect endpoint

WHY PROXIED: a strict ``script-src 'self'`` CSP stays untouched — no third-
party origin is ever named. With ``UMAMI_INTERNAL_URL`` unset both routes
answer 404 and the deployment behaves exactly as before analytics existed
(opt-in by env alone; no cookies, no personal data — aggregate only).

CONFIG (env, read lazily so deployments toggle without code changes):

    UMAMI_INTERNAL_URL   e.g. http://umami:3000 (docker) or
                         http://127.0.0.1:3001 (native infra) — empty disables
    UMAMI_RATE_PER_MIN   collect-endpoint rate limit per client IP (default 120)

See docs/ANALYTICS.md for the full contract and verification steps.
"""

from __future__ import annotations

import os
import time
from collections import defaultdict

import httpx
from litestar import Request, Response, get, post

# A pageview is one small payload per page. 120/min per client is far above
# honest traffic and well below what an abusive loop could write.
MAX_SEND_BODY_BYTES = 16 * 1024  # umami collect payloads are a few hundred B
RATE_PER_MIN_DEFAULT = 120

_client: httpx.AsyncClient | None = None


def _internal_url() -> str:
    """Empty disables the proxy routes entirely (they answer 404)."""
    return os.environ.get("UMAMI_INTERNAL_URL", "").strip().rstrip("/")


def _rate_per_min() -> int:
    try:
        return max(1, int(os.environ.get("UMAMI_RATE_PER_MIN", RATE_PER_MIN_DEFAULT)))
    except (TypeError, ValueError):
        return RATE_PER_MIN_DEFAULT


def configured() -> bool:
    return bool(_internal_url())


async def open_client() -> None:
    """Create the pooled upstream client (no-op when analytics is disabled)."""
    global _client  # noqa: PLW0603
    if not configured() or _client is not None:
        return
    _client = httpx.AsyncClient(
        base_url=_internal_url(),
        timeout=httpx.Timeout(5.0, connect=2.0),
        limits=httpx.Limits(max_connections=10, max_keepalive_connections=4),
    )


async def close_client() -> None:
    global _client  # noqa: PLW0603
    client, _client = _client, None
    if client is not None:
        await client.aclose()


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _not_found() -> Response:
    """Same body shape the app's problem-details handler emits for unknown routes."""
    return Response(
        content=b'{"error":{"code":"not_found"}}',
        status_code=404,
        media_type="application/json",
    )


def _unavailable() -> Response:
    return Response(
        content=b'{"error":{"code":"analytics_unavailable"}}',
        status_code=503,
        media_type="application/json",
    )


# ── Minimal per-IP token bucket (analytics only; no shared deps) ────────────
_buckets: dict[str, list[float]] = defaultdict(list)


def _allow(ip: str) -> bool:
    now = time.monotonic()
    window = 60.0
    hits = [t for t in _buckets.get(ip, ()) if now - t < window]
    if len(hits) >= _rate_per_min():
        _buckets[ip] = hits
        return False
    hits.append(now)
    _buckets[ip] = hits
    # Keep the map bounded: drop stale buckets when it grows past 10k IPs.
    if len(_buckets) > 10_000:
        for key in [k for k, v in _buckets.items() if not v or now - v[-1] > window]:
            _buckets.pop(key, None)
    return True


@get("/script.js", include_in_schema=False, opt={"tag": "analytics"})
async def analytics_script() -> Response:
    """Serve Umami's tracker script from this origin.

    Cached hard: the script changes only on umami upgrades and every page
    loads it — an unchanged copy should not traverse the network per pageview.
    """
    if not configured() or _client is None:
        return _not_found()
    try:
        upstream = await _client.get("/script.js")
    except (httpx.HTTPError, OSError):
        return _unavailable()
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        media_type="application/javascript; charset=utf-8",
        headers={"cache-control": "public, max-age=3600"},
    )


@post("/api/send", include_in_schema=False, opt={"tag": "analytics"})
async def analytics_collect(request: Request) -> Response:
    """Forward one batched event payload to Umami's collect endpoint."""
    if not configured() or _client is None:
        return _not_found()
    if not _allow(_client_ip(request)):
        return Response(
            content=b'{"error":{"code":"rate_limited"}}',
            status_code=429,
            media_type="application/json",
            headers={"retry-after": "60"},
        )
    body = await request.body()
    if len(body) > MAX_SEND_BODY_BYTES:
        return Response(
            content=b'{"error":{"code":"too_large"}}',
            status_code=413,
            media_type="application/json",
        )
    try:
        # Umami v3 reads the website identity from x-umami-* request HEADERS
        # (the official tracker sends them) — the proxy MUST forward them or
        # real browser events are silently dropped (200 but 0 rows).
        forward = {
            key: value
            for key, value in request.headers.items()
            if key.lower().startswith("x-umami-")
        }
        upstream = await _client.post(
            "/api/send",
            content=body,
            headers={
                "content-type": request.headers.get("content-type", "application/json"),
                "x-forwarded-for": _client_ip(request),
                "user-agent": request.headers.get("user-agent", ""),
                **forward,
            },
        )
    except (httpx.HTTPError, OSError):
        # Analytics must never disturb the page the visitor is on: a failed
        # beacon is dropped silently, not surfaced as an error page.
        return Response(content=b"", status_code=204, headers={"cache-control": "no-store"})
    return Response(
        content=b"",
        status_code=upstream.status_code,
        headers={"cache-control": "no-store"},
    )
