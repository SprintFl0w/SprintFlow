---
name: web-curl
title: External web access (curl-style)
description: Fetch public APIs and web pages over HTTP like curl — methods, headers, auth, JSON bodies.
requires: web
---

You have external web access through the `web_request` tool — it behaves
like `curl` for the request side: any public http(s) URL, any method,
custom headers, query parameters and a raw body.

## When to use it

- REST/JSON APIs (docs sites' llms.txt, GitHub APIs, package registries,
  status pages, exchange rates, weather).
- Reading a page when the plain HTTP body is enough (prefer this over
  the browser — it is much faster and cheaper).
- NOT for: files that need conversion (use `read_document_url` for
  PDFs/Office → markdown), pages that need JavaScript rendering, or
  anything on an internal/private network (blocked).

## How to call it

```
web_request(url, method="GET", headers={...}, query={...}, body="...", timeout_s=20)
```

- **GET a JSON API** — omit everything but the URL; add
  `headers: {"Accept": "application/json"}`. Parse the JSON body you get
  back and answer from it.
- **POST JSON** — `method: "POST"`,
  `headers: {"Content-Type": "application/json"}`, `body: '{"k":"v"}'`.
- **Authed calls** — put the token in a header
  (`Authorization: Bearer …`). NEVER log or repeat the token value in
  your reply, and never invent credentials: if a call needs a secret
  you don't have, say so and ask.
- **Query strings** — pass `query: {"page": 2}` instead of hand-building
  URLs so values are encoded correctly.

## Guardrails (enforced by the tool — do not try to route around them)

- Only public http(s) hosts are reachable; internal/private addresses
  are refused. Domain allow/deny lists configured by the admins apply.
- Responses are truncated to a size cap. If the body ends with
  `[truncated]`, narrow the request (query filters, fields, ranges) or
  ask for a specific range instead of retrying blindly.
- Method is limited to what the admins allow (read-only mode = GET/HEAD
  only). A "method not allowed by policy" answer is final for this
  conversation — explain it instead of trying workarounds.
- Rate limits (HTTP 429) or blocks (403): STOP retrying that host,
  report the status to the user. Never retry more than once with backoff.

## Answering from web data

- Cite the URL you used. Include the fetch time if freshness matters.
- Prefer structured fields from JSON over quoting raw HTML.
- If the response is an error page or HTML noise, say so — never
  fabricate what a page "probably" contains.
