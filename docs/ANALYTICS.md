# Self-hosted analytics (Umami) — architecture + ops

SprintFlow measures overall pageviews with **self-hosted Umami** (cookieless,
aggregate-only), proxied **same-origin** so the strict CSP never widens and no
third-party origin is ever named to the browser.

## The one architectural decision

**Proxy the tracker through the backend — never load it from an analytics
origin.** The browser talks only to the app origin:

```
Browser → https://<site>/script.js   → backend /script.js route → umami:3000
Browser → https://<site>/api/send    → backend /api/send route  → umami:3000
```

Three promises this design keeps:

1. The strict CSP never widens — no new directive, no new origin.
2. No cookies, no personal data — Umami v3 is cookieless, aggregates only
   (page path, referrer, approximate country, browser/device class, and a
   salted daily hash of the IP that is never stored raw).
3. **Opt-in and invisible when off** — `UMAMI_INTERNAL_URL` unset ⇒ both
   routes answer 404, no tag in the served HTML, deployment byte-identical
   to pre-analytics.

## Deployments

| deployment | analytics | how |
|---|---|---|
| **self-host (docker compose)** | ON | set `VITE_UMAMI_WEBSITE_ID` in `frontend/.env` before building + `UMAMI_*` runtime vars, then `docker compose up -d umami umami-db` |
| **any other host** | ON | provision umami, point `UMAMI_INTERNAL_URL` at it, bake the website id into the SPA build |
| **local dev** | OFF | `vite dev` uses `.env.development*` — no `VITE_UMAMI_WEBSITE_ID` ⇒ no tag, routes 404 |

## The components

| # | Component | Where |
|---|---|---|
| 1 | Compose services (`umami` + `umami-db`) | `docker-compose.yml` |
| 2 | Same-origin proxy routes | `backend/src/py/app/lib/analytics.py` (wired in `server/asgi.py`) |
| 3 | Tracker tag | `frontend/src/routes/+layout.svelte` (behind `VITE_UMAMI_WEBSITE_ID`) |
| 4 | Build-time env | `VITE_UMAMI_WEBSITE_ID` must be in `frontend/.env` **at build time** |

## Environment variables — the complete contract

```bash
# ── server side (runtime; read by compose + backend) ─────────────────────
UMAMI_INTERNAL_URL=http://umami:3000   # docker: service name; native: http://127.0.0.1:3001
UMAMI_DB_PASSWORD=<openssl rand -hex 16>       # BEFORE first umami-db start
UMAMI_APP_SECRET=<openssl rand -hex 32>        # mandatory on umami v3
UMAMI_ADMIN_PASSWORD=<record only — umami does not read it>
UMAMI_RATE_PER_MIN=120                 # collect-endpoint rate limit per client IP

# ── build side (baked into the static artifact at frontend build) ────────
VITE_UMAMI_WEBSITE_ID=<uuid from provisioning>   # empty ⇒ tag not emitted
```

**Rebuild rules:** changing `UMAMI_*` needs only a restart. Changing
`VITE_UMAMI_WEBSITE_ID` requires a **frontend rebuild** (it is baked into the
artifact at build time).

## Provisioning (first time per server)

```bash
# 1. credentials first, then start (docker deployments)
docker compose up -d umami

# 2. change the default admin password (admin/umami)
docker exec <project>-umami-1 node -e '<login + POST /api/me/password>'
#   login:  POST /api/auth/login {username:"admin", password:"umami"} → {token}
#   change: POST /api/me/password {currentPassword:"umami", newPassword}
#           (NOT /api/auth/change-password — that returns the SPA HTML 200)

# 3. create the website, capture the id
#      POST /api/websites {name, domain}   authorization: Bearer <token>
#      → 200 {id: "<uuid>", ...}

# 4. id into the build env, rebuild the frontend
```

For **native-infra containers** (no docker — keyring quota), umami runs from
`/opt/umami` with the container's native postgres (`umami` database) and is
served by tmux/systemd on `127.0.0.1:3001`.

## Gotchas (all of these bit once — see the umami-analytics skill)

- Umami v3 has **NO SQLite image**; pair with `postgres:16-alpine`.
- `APP_SECRET` unset ⇒ boot-loop (`APP_SECRET must be set to a non-empty secret`).
- Umami v3 reads identity from `x-umami-website-id` / `x-umami-hostname`
  **HEADERS** — the proxy forwards all `x-umami-*` or events are dropped
  silently (200 `{"beep":"boop"}` but 0 rows).
- Bot filtering is UA-based: test with a full Chrome UA string, never curl's default.
- `/api/auth/change-password` returns SPA HTML with 200 — the working pair is
  `POST /api/me/password` + identity at `GET /api/me`.
- `VITE_UMAMI_WEBSITE_ID=` blank is not the same as absent — check the value.

## Verification (all five)

```bash
# 1. tracker tag baked into the artifact
curl -s https://<site>/ | grep -o '<script[^>]*script\.js[^>]*>'
# 2. proxy serves the tracker with the right type
curl -sI https://<site>/script.js | head -3          # 200 application/javascript
# 3. collect endpoint proxies (400 from umami = route WORKS; 404 = proxy off)
curl -s -X POST https://<site>/api/send -H 'content-type: application/json' -d '{}'
# 4. a real event lands in the DB (full Chrome UA; x-umami-* headers)
# 5. automated: node frontend/analytics-e2e.tmp.mjs (against a running stack)
```

## What "off" must mean (test this exact state)

`UMAMI_INTERNAL_URL` unset + `VITE_UMAMI_WEBSITE_ID=` empty, frontend rebuilt:
`/script.js` + `/api/send` → 404, zero `data-website-id` occurrences in served
HTML, site builds and serves green otherwise.
