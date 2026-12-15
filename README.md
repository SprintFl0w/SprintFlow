# SprintFlow Community

Chat-first project management: streams, topics, task boards, sprints,
calls, docs and a full realtime layer — in one self-hostable stack.

- **Backend**: Litestar (Python 3.12+) + Advanced Alchemy + PostgreSQL 18 (pgvector) + Valkey
- **Frontend**: SvelteKit (Svelte 5) + Vite
- **Realtime**: one unified WebSocket (`/ws/omni/...`) with client-driven keepalive
- **Calls & meetings**: LiveKit (optional) with transcription and recordings
- **SSO**: OIDC/OAuth2 (Authentik, Casdoor, or any standard provider)

## Editions

This is the **Community** edition. It contains the complete core product.
The commercial **Enterprise** edition adds timesheets & checking, gamification
points and payroll — in the Community edition those surfaces show as
**Enterprise only** in the admin UI, and their APIs are not present.

| | Community | Enterprise |
|---|---|---|
| Streams, topics, chat, DMs | ✅ | ✅ |
| Task boards, sprints, planning | ✅ | ✅ |
| Calls, meetings, whiteboards, transcripts | ✅ | ✅ |
| Files, attachments, crop & annotation | ✅ | ✅ |
| Bots (Sprinty) & slash commands | ✅ | ✅ |
| Webhooks (GitHub/Gitea/GitLab/…), Zulip shim | ✅ | ✅ |
| Timesheet & checking | — | ✅ |
| Gamification points | — | ✅ |
| Payroll | — | ✅ |

## Quick start (development)

```bash
# 1. infrastructure (postgres+pgvector, valkey, mailpit, storage, caddy)
docker compose up -d db cache mailpit storage

# 2. backend
cd backend
cp .env.example .env        # adjust DATABASE_URL etc.
uv sync
uv run app database upgrade       # create/migrate schema
uv run app run --host 0.0.0.0 --port 8000

# 3. frontend
cd ../frontend
bun install
bun run dev                       # http://localhost:3006
```

Create the first superuser:

```bash
cd backend && uv run app users create-user --email you@example.com --superuser
```

## Self-hosting (docker compose)

The bundled `docker-compose.yml` runs the whole stack — Postgres (pgvector),
Valkey, Mailpit (dev SMTP), S3-compatible storage, the backend, worker,
migrations and a caddy-fronted web tier serving the SPA:

```bash
cp backend/.env.example backend/.env   # set SECRET_KEY at minimum
docker compose -f docker-compose.yml up -d db cache mailpit storage
docker compose -f docker-compose.yml run --rm migrator   # schema
docker compose -f docker-compose.yml up -d app worker web
# → http://localhost:8080 (web tier serves the SPA + proxies /api,/ws)
```

Images build from `Dockerfile.app` (backend, runs from source via
`python -m app`) and `frontend/Dockerfile` (bun SPA build + caddy with
`Caddyfile.selfhost`). Create the first superuser:

```bash
docker compose exec app python -m app users create-user \
    --email admin@example.com --name Admin --password '...' --superuser
```

For HTTPS put any TLS proxy in front of the web tier (or adapt
`frontend/Caddyfile.selfhost` to your domain). See `docs/SPECIFICATION.md`
for the full architecture and `docs/PROTOCOL.md` for the realtime wire contract.

### Optional integrations

- **LiveKit** — set `LIVEKIT_URL` / `LIVEKIT_KEY` / `LIVEKIT_SECRET` in the
  backend env; without them the calls UI is simply hidden (`/api/calls/config`
  → `enabled: false`).
- **SSO** — configure an OIDC provider; the login page auto-offers it.
- **Analytics** — self-hosted Umami; leave `VITE_UMAMI_WEBSITE_ID` empty to
  ship no tracker at all.

## Repository layout

```
backend/
  src/py/app/
    domain/            # feature modules (streams, topics, messages, calls, …)
    lib/               # settings, db, websocket (omni listener), feature flags
    server/            # app assembly (core, plugins, security)
    db/migrations/     # alembic-style migration chain
frontend/
  src/
    lib/components/    # ChatBox, TaskCard, StreamLobby, CallDock, …
    lib/stores/        # Svelte 5 runes stores
    routes/            # SvelteKit routes ((dashboard), admin, auth)
  static/              # ffmpeg.wasm assets, service worker, favicon
docs/                  # SPECIFICATION, PROTOCOL, ROADMAP, SSO, LIVEKIT, …
docker-compose.yml     # infra for local dev / small self-hosts
```

## Documentation

- [SPECIFICATION.md](docs/SPECIFICATION.md) — architecture & feature map
- [PROTOCOL.md](docs/PROTOCOL.md) — REST + WebSocket wire contract
- [ATTACHMENTS.md](docs/ATTACHMENTS.md) — universal attachment system
- [SSO.md](docs/SSO.md) — identity provider integration
- [LIVEKIT.md](docs/LIVEKIT.md) — calls & meetings
- [EDITIONS.md](docs/EDITIONS.md) — Community vs Enterprise

## Contributing

Issues and pull requests are welcome. Keep changes consistent with the
existing patterns (coalesced API reads, WS payload patching, AA filter
params — `searchString`/`pageSize`, never `search`/`limit`).

## License

Copyright © SprintFlow contributors.

This project is licensed under the **GNU Affero General Public License v3.0**
— see [LICENSE](LICENSE). By contributing you agree that your contributions
are licensed under the same terms.

**Relicensing commitment:** the copyright holders intend to relicense this
project under the **MIT License** once cumulative commercial revenue from the
SprintFlow Enterprise edition reaches the threshold set by the maintainers.
That grant applies to the Community edition source as published in this
repository; until the threshold is reached, AGPL-3.0 applies. The Enterprise
edition remains proprietary and is not covered by this commitment.
