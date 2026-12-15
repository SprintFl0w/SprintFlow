# SprintFlow — Application Specification

**Version:** 2026-09-19 (fresh rewrite) · **rev 2 (late Sep 19):** adds the
alert-surface layer (per-type sounds + service-worker desktop notifications), the
Sprinty agentic bot, and direct messaging (`dm` topics). All sections re-verified
against source and the live system. · **rev 3 (Sep 20):** adds webhook integrations
(`bot` table, `/api/external/{service}` + Zulip `/v1/external` alias, webhook-bot
admin API + UI — §3, §5.10, §8.13, §9, §10).
**Provenance:** learned end-to-end from the running system and its source code — backend
(`backend/src/py/app`, verified against the live OpenAPI schema at `/schema/openapi.json` and
the live Postgres schema), frontend (`frontend/src`, SvelteKit + Svelte 5), and real UI
renders captured in [`docs/mockups/`](mockups/README.md).

**Purpose of this document:** the single baseline for planning future features. Sections
1–9 describe what *is*; Section 10 records known rough edges to consider when planning what
*next*. Historical plans/mockups were deliberately cleared before this rewrite.

---

## 1. Product overview

SprintFlow is a chat-first, sprint-oriented team workspace: streams contain topics (tasks and
docs), topics contain chat threads, and work is organized into sprints with an auto-maintained
scope doc. It follows a Zulip-like chat model crossed with Linear-style task hygiene.

Core loop: **create a stream → capture tasks (from lobby composer, task composer, slash
commands, or chat) → run them in a sprint → chat drives everything in real time.**

Key traits:

- **Chat-first**: every task is also a chat topic; the lobby is a per-stream activity feed.
- **Sprints as documents**: starting a sprint creates a pinned "scope doc" topic that the
  backend continuously re-syncs with the sprint's tasks; closing a sprint carries incomplete
  topics into the next one.
- **Team-scoped access**: a stream with assigned teams is team-restricted; a stream with no
  teams is public to signed-in users.
- **Realtime everywhere**: Litestar channels over WebSocket (topic / stream / user / presence /
  unified omni channels); the frontend treats the REST API as the source of truth and
  refetches on every WebSocket event.
- **Agentic assistant**: @Sprinty mentions (and Sprinty DMs) drive a tool-calling LLM agent
  that can execute every slash command, run RAG search over topics/chat, aggregate via
  guarded read-only SQL, and answer in markdown (admin-only for now).
- **Private one-to-one DMs**: `dm` topics keyed by a canonical user-id pair, visible only to
  their two participants across REST and WebSocket layers.

## 2. Architecture & runtime

| Layer | Tech | Entry |
|---|---|---|
| Backend | Python 3.11+, Litestar, Advanced Alchemy (SQLAlchemy async), PostgreSQL, Redis, granian (uvloop) | `app run --host 0.0.0.0 --port 8000` (`backend/pyproject.toml` script `app = app.__main__:run_cli`) |
| Frontend | SvelteKit, Svelte 5 runes, Vite, vanilla CSS design system | `bun run dev` → `:3006` (`frontend/vite.config.ts`) |
| Realtime | Litestar Channels plugin — memory backend in dev, Redis in prod (`SPRINTFLOW_CHANNELS_MODE`) | `/ws/...` |
| Background jobs | litestar-saq (Redis-backed, lazy plugin) | workers in `app/domain` + `app/workers` |
| Storage | Local disk for attachments (`ATTACHMENT_STORAGE_DIR`, default `backend/storage/attachments`) | `lib/storage.py` |
| Email | litestar-email (SMTP) | `server/plugins.py` |

- App factory: `server/asgi.py` `create_app()`; plugin wiring in `server/core.py` +
  `server/plugins.py` (structlog, SQLAlchemy, SAQ, ProblemDetails, OAuth2, Email, Domain
  auto-routing, optional Vite, Channels). DB pool is pre-warmed at startup (16 conns with
  prepared-statement warmup — a deliberate perf fix).
- API prefix is `/api` (no `/v1`). OpenAPI at `/schema/openapi.json` (Scalar UI).
- Frontend dev server proxies `/api` and `/ws` to the backend with keep-alive agents
  (`frontend/vite.config.ts`).
- First-superuser startup seeds a "Welcome" stream + "Getting Started" topic.

## 3. Data model (30 tables, live DB)

`attachment, audit_log, bot, ddl_version, doc_topic_ref, email_verification_token, message,
message_reaction, notification, password_reset_token, refresh_token, role, sprint, stream,
stream_lobby_read_state, stream_pin, stream_subscription, stream_team, tag, task_activity,
team, team_invitation, team_member, team_tag, topic, topic_read_state, topic_tag,
user_account, user_account_oauth, user_account_role`.

There are **no native PG enums** — status-ish columns are VARCHARs validated/normalized in
app code (`lib/utils/emoji_parser.py`, `TeamRoles`).

Key entities (models in `backend/src/py/app/db/models/`):

- **user_account**: email (unique, used as login identity), name, username, phone,
  hashed_password, avatar_url, is_bot, is_active, is_superuser, is_verified, totp_secret,
  is_two_factor_enabled, backup_codes, login counters and reset-lock fields.
- **team / team_member / team_invitation / team_tag**: membership has `role` (ADMIN|MEMBER)
  and `is_owner`; invitations are email-based with accept flow.
- **stream**: name, description(500), slug (unique), is_private, is_active, owner_id.
  `stream_team` (stream_id, team_id, is_default) assigns teams; `stream_subscription`
  (user_id, stream_id, is_muted, is_topically_unsubscribed) is the per-user membership;
  `stream_lobby_read_state` (user_id, stream_id, last_seen_at) powers lobby unread counts.
- **topic**: stream_id, subject, task_id, task_type, status (default `not_started`),
  priority (default `normal`), progress (default `empty`), assignee_id, reporter_id,
  due_date, last_activity_at, topic_type (`task` | `doc` | `lobby` | `dm`), sprint_id,
  parent_topic_id, first_message_id, search_vector.
  A `dm` topic's subject is the canonical, lexicographically-sorted
  `{userA-id}-{userB-id}` pair (reporter = one participant, assignee = the other); all DMs
  live in the hidden host stream `slug=direct-messages`.
  - status values: `not_started, in_progress, checked-in, completed, blocked, cancelled`
    (+ review/deployed reserved); priority: `urgent, high, normal, low, trivial`;
    progress: `empty, started, progressing, mostly_done, complete`.
- **message**: topic_id, sender_id, content (+ rendered_content cache), sender_type,
  is_edited/edited_at, is_deleted (soft), is_first_message, search_vector.
  `message_reaction` (message_id, user_id, emoji) has no REST surface; reactions are
  serialized into message responses.
- **attachment**: message_id?, stream_id?, uploader_id, filename, mime_type, size_bytes,
  storage_key (`YYYY/mm/<uuid>/<safe-name>`), width/height, thumb_key, preview_kind
  (drives image/video/pdf/audio previews).
- **sprint**: stream_id, name(80), doc_topic_id (the pinned scope doc), starts_at, ends_at,
  status (`planned | active | closed`).
- **task_activity**: topic_id, user_id, activity_type (field_update, status_change, …),
  field_changed, old_value, new_value, message_id — feeds the scope doc, velocity, timelines.
- **stream_pin**: stream_id + target (topic_id or message_id), pinned_by, position, label(120);
  one pin per target; ordered list per stream.
- **notification**: user_id, actor_id, type, title(200), body, resource_type/resource_id,
  topic_id, stream_id, is_read. Realtime `notification.created` pings carry `body` and
  `actor_id` so clients can render desktop popups without a round-trip.
- **topic_read_state**: per-user topic read tracking (unread topic list).
- **bot**: registered webhook bots (see 5.10) — name, slug (unique), service
  (`github | gitea | forgejo | gitlab | generic | …`), api_key_hash (sha256, unique —
  lookup + constant-time compare), api_key_enc/secret_enc (Fernet-encrypted columns),
  user_id (1:1 backing `is_bot` identity), owner_id, default_stream_id,
  default_topic_subject, is_active.
- **doc_topic_ref**: references between doc topics and other topics (docs domain).

## 4. Authentication & security

- `POST /api/access/login` — `application/x-www-form-urlencoded` with `username` (an email)
  and `password` (`AccountLogin` schema, `domain/accounts/controllers/_access.py`).
  Returns `{access_token, token_type:"bearer"}` + HttpOnly `refresh_token` cookie
  (path `/api`, ~10y sliding, rotated on every refresh). TOTP-enabled users get an MFA
  challenge response instead.
- JWT (HS256, `SECRET_KEY`): `sub` = email, exp = 7 days, jti, extras
  `{user_id, is_superuser, is_verified, auth_method, amr}` (`guards.py`).
- `POST /api/access/refresh` rotates the cookie token; `GET/DELETE /api/access/sessions`
  manage sessions; `POST /api/access/logout`; signup/forgot/reset password flows exist;
  OAuth2 (Google/GitHub) plugins configured via env.
- Guards: `requires_active_user`, `requires_verified_user`, `requires_superuser`
  (superuser flag or a `SUPERUSER_ACCESS_ROLE` role). Admin endpoints are superuser-only.
- WS auth (`lib/websocket/auth.py`): `Authorization: Bearer` header or `?token=` query
  param; invalid token ⇒ anonymous connection (presence requires identity, else close 4002).
- No CSRF plugin; CORS via `ALLOWED_CORS_ORIGINS` (credentials allowed).
- Frontend stores `token` (JWT string) and `user` (`/api/me` JSON) in `localStorage`;
  refresh cookie is used transparently (`credentials: "include"`).

## 5. Domains & HTTP API

All request/response field conventions and gotchas live in `AGENTS.md`; here is the domain
map with the important rules (routes verified against live OpenAPI).

### 5.1 Streams (`domain/streams`, tag *Streams*)
- CRUD: `GET/POST /api/streams`, `GET/PUT/DELETE /api/streams/{id}` (read guarded by
  `requires_stream_team_membership`), `GET /api/streams/{id}/activity`.
- Access model: **assigned teams ⇒ team-restricted; no teams ⇒ public**
  (`is_public_stream`, `services/subscriptions.py`).
- Membership: `POST /{id}/join` (auto-subscribes; allowed for superuser / public /
  shared-team members), `POST /{id}/leave`, `GET /{id}/subscription` (caller state:
  is_subscribed/can_join/can_manage/is_public), `GET /{id}/subscribers`,
  `POST /{id}/subscriptions` (invite `{team_ids?, user_ids?}` — auto-subscribes + notifies
  `stream_added`), `DELETE /{id}/subscriptions/{user_id}`.
- Assigning a team to a stream auto-subscribes that team's active members.
- Pins: `GET/POST /api/streams/{id}/pins`, `DELETE /api/pins/{pin_id}`,
  `PATCH /api/streams/{id}/pins/order`.
- Lobby: `GET/POST /api/streams/{id}/lobby-read` (unread tracking),
  `GET /api/streams/{id}/lobby-topic` (auto-created `(lobby)` chat topic; cannot be created
  manually — `POST /api/topics` rejects `topic_type=lobby`).
- Admin (superuser): `GET /api/admin/streams/{id}/members`,
  `POST /api/admin/streams/{id}/teams`, `DELETE .../teams/{team_id}`,
  `POST .../users`, `DELETE .../users/{user_id}`.

### 5.2 Topics = tasks & docs (`domain/topics`, tag *Topics*)
- CRUD: `GET /api/topics` (+filters), `GET/POST /api/topics`, `PATCH /api/topics/{id}`
  (field updates write `task_activity` rows, publish `topic.updated` per field, notify new
  assignees), `PATCH /{id}/status`, `PATCH /{id}/description`.
- Read state & discovery: `POST /{id}/read`, `GET /api/topics/unread`,
  `GET /api/topics/presence`, `GET /api/topics/search`, `GET /api/topic-templates[/type]`,
  `GET /api/streams/{id}/participants`, `GET /{id}/activity` (timeline).
- Sprints: `POST /api/topics/{id}/sprint`, `POST /api/topics/bulk-sprint` (join topics to
  the active sprint of their stream).
- `topic_type=dm` privacy: DM threads never appear in topic **lists** — `GET /api/topics`
  (stream-scoped or global) excludes them entirely; the dedicated `GET /api/dms` is their
  only list surface (sidebar DIRECT MESSAGES section). `GET /api/topics/search` still
  surfaces a participant's own DMs (jump-to via omnibar), and `GET /api/topics/{id}`
  404s for anyone but the two participants (404 — existence is hidden, not 403). The
  hidden host stream (`slug=direct-messages`) is filtered out of the sidebar STREAMS list.

### 5.3 Messages, reactions, attachments (`domain/messages`, tags *Messages*/*Attachments*)
- `GET/POST /api/messages/topics/{topic_id}`, `GET/PUT/DELETE /api/messages/{id}`
  (delete = soft). Creating a message notifies reporter+assignee (`message_new`) and
  mentioned users (`mention`); the mention notification ping carries `body` + `actor_id`.
- DM guard: reading, creating, editing or deleting messages in a `dm` topic 404s for
  non-participants. In a Sprinty DM the message skips slash-command execution entirely —
  everything is routed to the agent (see 5.8).
- `POST /api/attachments` (multipart upload → attachment row + storage), `GET
  /api/attachments/{id}/raw`, `DELETE /api/attachments/{id}`,
  `GET /api/messages/{id}/attachments`, `GET /api/streams/{id}/attachments`.

### 5.4 Sprints (`domain/sprints`, tag *Sprints*)
- `POST /api/streams/{id}/sprints` — starts a sprint: creates the scope-doc topic, pins it
  as "{name} — Scope (doc)", syncs its content, notifies all stream participants
  (`sprint_started`), publishes `sprint.started`.
- `PATCH /api/sprints/{id}` — extend `ends_at`, or `{"status":"closed"}` → closes the
  sprint: incomplete topics carry over into the next planned sprint, a review is posted into
  the doc, `sprint.closed` published with a summary.
- `GET /api/streams/{id}/sprints`, `GET /api/streams/{id}/sprints/current`.
- Joining/leaving a sprint is active-sprint-only, same-stream, docs excluded; each change
  posts a system chat line and re-syncs the scope doc.

### 5.5 Notifications (`domain/notifications`, tag *Notifications*)
- Types: `mention, stream_added, sprint_started, message_new, topic_assigned,
  topic_status_changed`.
- `notify()` dedupes recipients, never notifies the actor or inactive users, and publishes
  `notification.created` on the recipient's `user:{id}` channel.
- Mentions (`lib/mentions.py`): canonical `[@Name](user:<uuid>)` / `[@Name](team:<uuid>)`
  (team mentions expand to active members); legacy span badges are normalized.
- Endpoints: `GET /api/notifications`, `GET /api/notifications/unread-count`,
  `POST /api/notifications/{id}/read`, `POST /api/notifications/read-all`,
  `POST /api/notifications/test/mention`, `POST /api/notifications/test/task-assignment`.

### 5.6 Accounts/teams/admin, tags, docs, files, system
- Users & teams: `GET /api/me`; admin user CRUD and team CRUD under `/api/admin/*`
  (superuser); team membership modify/add/remove; team invitations.
- Tags: tag entities with `team_tag`/`topic_tag` associations (admin-managed).
- Docs: `doc_topic_ref` reference graph between doc topics and tasks
  (`doc.created` / `doc.refs.updated` events).
- Bots, system/health, email-verification, OAuth account linking, audit_log for sensitive
  mutations.

### 5.7 Slash commands (`domain/slash_commands`, `frontend/src/lib/utils/chat-commands.ts`)
- REST: `POST /api/messages/commands`, `POST /api/slash-commands/parse`,
  `POST /api/slash-commands/execute`; also executable over WS (`slash_command` inbound →
  `command_result`).
- Chat-scoped commands (topic-scope): `/done, /working, /checkin, /block, /cancel,
  /reopen, /status <s>, /progress [v|+], /priority <level>, /assign <user>, /unassign,
  /due <date|clear>, /title <text>, /desc <text>, /sprint (+ /sprint remove), /move <project>`.
- Project/navigation commands: `/task <title>` (create task in project), `/tasks` (list
  project tasks), `/my` (my open tasks), `/project <name>` (create stream + notifies),
  `/projects`, `/me <action>`, `/create-topic <subject>`, `/sprinty` (bot easter egg),
  `/help`.
- Omnibar-only UI commands (TopBar): `/create-topic, /create-stream, /create-user,
  /create-team, /search, /goto, /help` + backend passthroughs `/list-streams`,
  `/list-topics`; plain text = debounced cross-search of streams+topics.
- `/task` flag parsing accepts `--flag value`, `--flag=value` and `--flag: value`
  (space/colon separators), stops before the next flag, and normalizes unicode dashes
  (`–`/`—` → `--`); task-creation results include the new topic id.
- `/tags` has a parser (`lib/utils/slash_commands.py`) but is **not wired** into
  `parse_slash_command` or the executor — the command is inert today.
- The Sprinty agent executes these commands as the requesting user via
  `MessageService.execute_command(post_result=False)` (see 5.8).

### 5.8 Bots & the Sprinty agent (`domain/bots`, `domain/bots/agent/`)

- **Identity**: system bots are real `user_account` rows (`is_bot=True`, `is_active=False`
  — never authenticate). Sprinty (`sprinty@sprintflow.system`) posts command results and
  alerts through `BotService` (`sender_type="bot"`); `GET /api/bots` exposes bots with
  their live user ids (frontend merges them into every @mention autocomplete). Registered
  webhook bots (5.10) share exactly this identity pattern.
- **Dispatch**: a message whose raw @mention targets Sprinty — or **any** message inside a
  Sprinty DM — spawns a background task (`asyncio.create_task`, fresh session from
  `get_settings().db.get_engine()`; the HTTP request returns immediately). Non-superusers
  get a polite markdown denial (admin-only for now).
- **Agent loop** (`agent/agent.py`): system prompt (persona + live topic/stream context +
  recent messages) → LLM with tools attached → execute tool calls → repeat (max
  `SPRINTY_LLM_MAX_ITERATIONS`) → final markdown answer posted via `BotService`.
- **LLM providers** (`agent/llm.py`, httpx only): OpenAI-compatible Chat Completions
  (OpenAI/Groq/DeepSeek/Ollama/vLLM/…) and Anthropic Messages; tool-calling normalized.
  Config env: `SPRINTY_LLM_PROVIDER` (auto-detected from `SPRINTY_LLM_API_KEY` /
  `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`), `SPRINTY_LLM_BASE_URL`, `SPRINTY_LLM_API_KEY`,
  `SPRINTY_LLM_MODEL`, `SPRINTY_LLM_TEMPERATURE`, `SPRINTY_LLM_MAX_ITERATIONS`,
  `SPRINTY_AGENT_TIMEOUT_S`, `SPRINTY_AGENT_ENABLED`. With **no key** the agent falls back
  to offline mode (executes slash commands found in the mention + keyword search summaries).
- **Tools** (`agent/tools.py`): `run_slash_command` (the full slash-command API executed as
  the requester; optional `topic_id` targets one-shot state commands at a specific task —
  context-form commands always apply to the chat topic), `search_topics` /
  `search_messages` (ILIKE RAG over subjects, first-message descriptions and chat history),
  `get_topic_context` (topic + last ~25 messages), `sprint_overview`, and `query_database`
  — strictly read-only SQL: single `SELECT`/`WITH…SELECT`, keyword blocklist, one
  statement, LIMIT enforced + `postgresql_readonly` connection option.
- Live-verified against GLM-5.3-Flash-EXL3 on vLLM (sprint reports, one-shot task creation
  with flags, SQL rollups, self-verification).

### 5.9 Direct messages (`domain/dms`, tag *Direct Messages*)

- DM surfaces suppress stream/task chrome entirely: the stream-members panel
  (`UserListPanel`) and its TopBar toggle are hidden on `dm` topics (no join /
  invite / subscribers there), and the topic header keeps only the stream
  crumb + the other participant's name (resolved from `GET /api/dms`) — the
  priority/progress/status emoji menus, presence chip, participants, assignee,
  due/sprint chips, activity time, edit and details toggles are all hidden
  (a DM is a conversation, not a task surface).
- `POST /api/dms/{user_id}` — find-or-create the canonical DM thread between the caller
  and the target (bots are valid targets — DMing Sprinty opens the assistant thread).
  Returns `{topic_id, stream_id, created}`. `GET /api/dms` — the caller's threads with the
  other participant's `{other_user_name, other_user_email, is_bot}`.
- Publishes `dm.created` to **both participants'** `user:{id}` channels (sidebar refresh).
- Privacy model (see 5.2/5.3 and §6): REST 404s for non-participants; the omni WebSocket
  drops DM topic channels for non-participants; DM messages never mirror to stream
  channels; lobby feeds and stream topic-count badges exclude `dm` topics.

### 5.10 Webhook integrations (`domain/webhooks`, tags *Webhooks*)

Zulip-compatible **incoming webhooks**: external services post into streams/topics as
registered bots (see `docs/` AGENTS.md "Webhook Integrations" for the full contract).

- **Endpoints**: `POST /api/external/{service}` (primary) and the literal Zulip path alias
  `POST /v1/external/{service}` (hidden from OpenAPI) — existing Zulip integration URLs
  work by swapping the hostname. Both excluded from JWT (`auth.exclude`); they
  self-authenticate.
- **Auth**: HTTP Basic auth (`user` = bot email or slug, `password` = API key) **or**
  `?api_key=` query param. Key lookup is by sha256 hash + constant-time compare; keys are
  additionally stored Fernet-encrypted for admin display. Optional per-bot HMAC-SHA256
  signing secret (GitHub `X-Hub-Signature-256`, Gitea/Forgejo `X-Gitea-Signature`) —
  when set, a missing/invalid signature is 401. Responses use the Zulip envelope
  `{"result": "success"|"error", "msg": …}` (200/400/401/404).
- **Parsers** (`integrations/`): `github` (X-GitHub-Event: push/ping/pull_request/issues/
  issue_comment/pull_request_review/release/star/fork), `gitea`+`forgejo`+`gogs` (one
  parser, X-Gitea-Event/X-Forgejo-Event: push/create/delete/issues/issue_comment/
  pull_request(+approved/rejected)/release/fork), `gitlab` (X-Gitlab-Event/object_kind:
  Push/Tag Push/Issue/Merge Request/Note/Pipeline), `alertmanager` (Prometheus
  Alertmanager webhooks — one Zulip-style message per alert, 🔥 FIRING / ✅ RESOLVED,
  topic per alertname; verified live against a real `prom/alertmanager` container),
  `generic` (Zulip `{"message": …}` / Slack `{"text": …}` / pretty-printed JSON; honors
  payload `topic`/`stream` hints).
  Contract: return `None` → 400 unrecognized; `[]` → acknowledged, nothing to post
  (unknown vendor event types never error); otherwise one message per item, Zulip-style
  markdown, 10k-char cap, list capped at 10 items.
- **Delivery routing** (`deliver_webhook_messages`): stream = `?stream=` name/slug → bot
  `default_stream_id` → 400; topic = `?topic=` → payload `topic` hint → bot
  `default_topic_subject` → the stream's `(lobby)` topic. Explicit topics are
  found-or-created (exact, then case-insensitive match; reporter = bot identity) so each
  event lands in its Zulip-style thread (`main`, `PR #9`, `Issue #4`). One webhook call =
  one transaction; every message broadcasts `message.created` on `topic:{id}` +
  `stream:{id}` with `sender_type: "bot"` (identical to human/bot message flow).
- **Registration**: superuser-only `POST/GET/DELETE /api/webhook-bots`
  (+ `/{id}/rotate-key|deactivate|activate`; rotate invalidates the old key immediately).
  Each bot gets a unique slug, its backing `is_bot` `user_account`
  (`{slug}@bots.sprintflow.app`), and shows up in `GET /api/bots` (mentionable). UI:
  Admin → Integrations (`/admin/integrations`) — register, copy webhook URL/key,
  rotate, deactivate, delete.
- **Zulip REST API shim** (`/api/v1/*`, hidden from OpenAPI, basic-auth by bot
  email/slug + API key or `?api_key=`): the endpoints third-party tools call natively —
  `POST /api/v1/messages` (`type=stream` → stream/topic send with `to`=stream name and
  `topic`/legacy `subject`; `type=private` → DM thread to `to`=email; form-encoded or
  JSON bodies), `GET /api/v1/messages` (narrow `stream`/`topic`/`sender`/`search`,
  `anchor=newest|<id>` with `num_before`/`num_after`), `GET/PATCH/DELETE
  /api/v1/messages/{id}` (own messages), `GET /api/v1/streams` +
  `/users/me/subscriptions` (public streams + the bot's default), `GET /api/v1/users`,
  `GET /api/v1/users/me`, and the interactive-bot pair `POST /api/v1/register` +
  `GET /api/v1/events` (in-process event queues fed by every message-creation path,
  30s long-poll, `dont_block` supported, FIFO eviction) + `DELETE
  /api/v1/events/{queue_id}`. Message ids are UUID strings (UUIDv7 — time-ordered like
  Zulip ids). Envelopes are Zulip's (`{"result": "success", "msg": "", …}` / 401
  `{"result": "error", …}`), so the zulip CLI/SDK, Zapier-style senders and API-based
  forwarders work unchanged (`zuliprc`: `email=<bot email>`, `key=<api key>`,
  `site=<sprintflow host>`). Known limits: event queues are per-process (dev
  single-worker), GET `content` carries raw markdown typed as `text/html`, and events
  only flow to queues registered against the same process.
- **Verified live** with a real Gitea container (push + issue webhooks → bot messages in
  the stream) and curl Zulip-API sessions (form/JSON sends, narrow fetches, event
  queues, DM mapping, edit/delete); gotcha: Gitea refuses internal webhook targets unless
  `webhook.ALLOWED_HOST_LIST` includes them (see AGENTS.md for the full recipe).

## 6. Realtime (WebSocket) contract

Listeners (all registered in `server/core.py`, manual token auth):

| Route | Channel | Notes |
|---|---|---|
| `/ws/topic/{topic_id}` | `topic:{id}` | legacy per-topic listener, history=1000 |
| `/ws/stream/{stream_id}` | `stream:{id}` | recv-only stream feed, history=100 |
| `/ws/omni/{resource_path}` | parsed multi-subscription | `topic/{id}`, `stream/{id}`, `stream/{id}/topic/{id}` (both); frontend also composes `stream/{s}/topic/{t}/…stream/{subN}…/user/{u}` (every subscribed stream — see `omni-path.ts`); channel duplicates dropped; DM topic channels filtered by participant (anon sockets get none); history=0; 15s server ping |
| `/ws/presence/{user_id}` | `user:{id}` | requires token sub == path user_id (close 4002 otherwise) |

Inbound (topic/omni): `message` echo, `typing`, `slash_command`, `presence.heartbeat`
(≥5s throttle) → broadcast `topic.presence.updated {topic_id, viewers[]}`.

Outbound additions (rev 2):

- `notification.created` pings now carry `body` + `actor_id` (desktop popup previews
  without a REST round-trip).
- `dm.created` → both participants' `user:{id}` channels when a DM thread is opened.
- **DM privacy at the transport layer**: messages in `dm` topics publish only to
  `topic:{id}` — never mirrored to `stream:{id}` (create/edit/delete/bot posts alike) —
  and the omni listener drops DM topic channels for non-participants before confirming
  subscriptions.
- **Omni fan-out**: `omni-path.ts` builds the socket path as current route channels +
  one `stream/{id}` per subscription (`GET /api/streams/subscriptions/mine`) +
  `user/{id}`, so message events for subscribed streams (and their sounds) arrive while
  browsing elsewhere. Backend dedupes channels; `session.ts` reads the session user
  (slot props don't reach every runes-mode layout reliably).

Client-side realtime service (`frontend/src/lib/services/websocket.ts`): singleton omni
connection with `?token=` auth; connect requests are 120ms-debounced (latest wins), ping
every 15s with ~25s pong timeout forcing reconnect, reconnect backoff 3s × max 5 attempts
(then `max_reconnect_reached`); only layouts ever call `connect()` (storm prevention) —
components only `on()`. After a silent token refresh the socket is reopened
(`refreshWithCurrentToken`).

Event families (published via `channels.wait_published`; delivered as JSON strings —
handlers must `send_text`, never `send_json`):

- `topic:{id}` + mirrored on `stream:{id}`: `message.created|edited|deleted`,
  `topic.created|updated|status_changed|sprint_changed|moved`, `typing`, `command_result`,
  `topic.presence.updated`.
- `stream:{id}` only: `stream.joined|left|subscription_added|subscription_removed|teams_assigned`,
  `stream.created` / legacy `event_type:"stream_created|stream_updated"`,
  `pin.created|removed|reordered`, `sprint.started|closed`, `doc.created`, `doc.refs.updated`.
- `user:{id}`: `notification.created`, `presence {user_id, status,…}`, targeted
  `stream.created` (from `/project` command).

Frontend pattern (`frontend/src/lib/services/websocket`): a single centralized connection
(the dashboard layout owns `connect()`; components only subscribe) with connection lock,
rate limiting, and path queuing; every event triggers a REST refetch — the server is the
single source of truth.

## 7. Frontend application

- **Stack**: SvelteKit 2 + Svelte 5 (runes), Vite dev server on `:3006` proxying `/api` + `/ws`,
  vanilla CSS design system (`frontend/src/lib/styles/design-system.css`): dark theme scale
  `#0a0a0c → #2a2a36`, accent `#6e56cf/#7b65e0` family, status colors, 12px base font,
  250px sidebar + 48px topbar shell. Base font is **Space Mono** (Google Fonts import in
  `app.css`); icons are Phosphor (`ph ph-*`). **18 theme presets** (`lib/styles/themes/`:
  linear, zulip, github-dark, one-dark, zenburn, dracula, nord, catppuccin-mocha,
  tokyo-night, monokai-pro, neon-cyberpunk, neon-pirate, neon-glass, obsidian-dark,
  obsidian-vibrant, obsidian-blue, obsidian-dual, classic) applied via `[data-theme]`,
  default `linear`, persisted as `sprintflow-theme` (ThemeSelector offers 17 in its picker).
  Navigation uses View Transitions crossfade (`hooks.client.ts`, reduced-motion aware).
- **Routes**: `/login`; `/dashboard` (legacy self-contained shell: own Sidebar + TopBar +
  TopicView + DetailPanel; hosts `?mode=create-stream|create-topic` inline forms and
  `?search=`); `/streams/[streamId]` (the primary shell layout owning Sidebar/TopBar/panels
  and the single WS connection; `?view=lobby|tasks` is authoritative in the URL, default
  tasks); `/streams/[streamId]/topics/[topicId]` (chat; sprint-hub topics also render the
  sprint doc dashboard); `/admin/users`, `/admin/teams` (own admin shell with
  "Back to Dashboard"). Auth gating is client-only (root + section layouts redirect to
  `/login` without `token`).
- **Auth & client state** (`localStorage`): `token` (JWT), `user` (JSON), `sprintflow-theme`,
  `sprintflow-composer-mode` (compact|fluid), `sprint-dash-expanded`,
  `topic-sort-preference`, `sf-refresh-lock` (cross-tab refresh lock), `sprintflow_settings`
  (alert prefs: `notifications_enabled`, `sound_mention`, `sound_assignment`,
  `sound_message`, `desktop_notifications`), `sprintflow-last-route` (vestigial). API base helpers in
  `$lib/api/config.ts` (`getApiUrl`, `getWsUrl`). Token refresh: access tokens live 7d;
  `lib/services/api.ts` silently refreshes after 3.5d age (single-flight + cross-tab lock,
  10-min interval), `fetchWithAuth` retries once on 401 then hard-redirects to login.
- **API layer** (`lib/services/api.ts`): namespaced `streamsApi, topicsApi, messagesApi,
  authApi, notificationsApi, streamSubscriptionsApi, dmsApi, teamsApi` with `fetchPage` /
  `fetchAllPages` helpers (Advanced Alchemy pagination: `currentPage` 1-indexed +
  `pageSize`, `searchString`/`searchIgnoreCase`; never `search`/`limit`/`offset`).
- **Sidebar**: stream search + sort (Status/Updated/Activity/Progress, persisted
  asc/desc), streams with unread counts; under the active stream a "Stream Lobby" entry
  (eye + live dot), a SPRINTS section (live/planned/past dots, "See more" past 4) and the
  topic list — **sprint-first hierarchy** (rev 2): the active sprint row comes first
  with **its topics nested directly under it**, non-sprint topics follow under a TOPICS
  caption, and **completed tasks are grouped under a "✅ COMPLETED (n)" header** at the
  bottom (struck-through, dimmed, collapsed past 4 with its own see-more). Rows show the
  priority emoji only; each group has its own see-more pagination; admin links
  (superuser only); user card with presence + logout.
- **Stream page**: header with task stats, inline edit, ＋Task, delete; tab switcher
  (Lobby 👁 / Tasks ☰ / pin / ＋Task / close-sprint) reflected in `?view=`; active-sprint
  banner (SprintStrip: name, ACTIVE pill, progress %, done count, days left, velocity,
  dates, Scope doc + Close sprint). **Tasks tab** = GTD quick-capture bar
  (`fix bug !urgent @alice due:tomorrow`, multi-line paste = one task per line, stays
  focused), group by Status/Sprint/Priority, sort + direction, ☑ multi-select bulk bar
  (Complete / Reopen / Sprint / Delete — optimistic, allSettled), PINNED section (cap 5,
  backend-enforced), status-grouped task rows (emoji chip menus for priority/progress/
  status, inline rename, description toggle, sprint picker, due chip, assignee avatar,
  participants/message count), load-more pagination. **Lobby tab** = filter chips
  (All activity / Messages / Status / Sprint), narrow-by-topic, **Live/Paused toggle**
  (paused buffers events, flush on resume), unread divider, activity feed (markdown
  bodies, bot avatars, event chips), scoped "Reply into lobby…" composer with searchable
  topic target, plus browsed-topics and LIVE-viewers rails.
- **Topic page**: header (stream crumb, emoji status/priority/progress menus, inline title
  edit, presence chip ≤3 avatars + "+N", assignee menu, due-date inline edit, sprint chip
  menu, edit modal, panel toggles); message list with day dividers, mention badges,
  attachments (image thumbnail / video / audio / PDF chip, staged uploads, lightbox),
  code-highlighted markdown; right task-details panel (progress %, metadata grid);
  `SprintDocDashboard` on sprint-hub topics (collapsed row ↔ expanded stats + "SCOPE —
  LIVE" task groups + Extend/Close + archived list, expansion persisted); composer with
  kbd hints, attach, mention autocomplete (@ users+teams), slash autocomplete (Tab
  completes; parse → execute via API). NOTE: message reactions exist in the data model
  and payloads but have no live UI editor (only a static mock in the legacy TopicView).
- **Dashboard**: legacy shell (Sidebar + TopBar + TopicView empty state + DetailPanel with
  edit modal); hosts `?mode=create-stream|create-topic` and `?search=` flows from the
  omnibar.
- **Notifications**: bell dropdown — per-type emoji icons (message_new 📩,
  topic_status_changed 🔄, topic_assigned 🙋, mention 💬, stream_added 👥,
  sprint_started 🚀, task_completed ✅, task_blocked 🚫, task_assigned 👤, bot_alert 🔔),
  unread highlighting, click = markRead + navigate, "Mark all read", test-trigger chips
  (Test mention / Test assignment); realtime via the `user:{id}` omni channel.
  **Alert surfaces (rev 2)**: distinct Web-Audio motifs per type (`utils/sound.ts` —
  mention chirp / assignment arpeggio / message pop / generic beep, work in background
  tabs) plus **service-worker desktop notifications** (`static/sw.js`, registered on app
  start; `registration.showNotification`, `notificationclick` deep-links topic→stream)
  for mentions + assignments, shown only while the window is hidden/unfocused.
  The dropdown has an **alert-preferences block**: master toggle, per-type sound toggles
  (mentions / assignments / messages), desktop enable-mute with live permission state
  (persisted in `sprintflow_settings`). Message sounds fire for subscribed streams only
  (self-messages, muted streams and the on-screen topic are suppressed; dual
  topic/stream delivery is deduped by message id). Notification clicks deep-link through
  the worker; `services/desktop-notifications.ts` owns permission + fallback.
- **Direct messages UI**: Sidebar **DIRECT MESSAGES** section (`dmsApi.list` — other
  participant's name, BOT badge, one-click **Message Sprinty** when no bot thread exists,
  live refresh on `dm.created`), 💬 message buttons in the user panels
  (`UserListPanel`), and DM headers show the other participant instead of the uuid-pair
  subject (`TopicHeader`).
- **Admin**: Users (search + status/role filters, table with verified/superuser/active
  pills, add/edit) and Teams (team list + member rows with role select, owner badge,
  remove, add member).
- **Markdown pipeline**: `markdown-it` (`html:false`), highlight.js with fallback
  highlightAuto, mention badges injected post-render, CSS in `code-highlight.css`.

## 8. Feature walkthrough (as implemented)

1. **Login** → JWT + refresh cookie → dashboard shell with sidebar/topbar.
2. **Streams**: create/browse; join public streams or via team membership; subscribe/unsubscribe;
   assign teams (admin) — audience = direct subscribers ∪ assigned-team members.
3. **Lobby**: per-stream activity feed + scoped chat; read-state drives "N new since last
   visit"; filter by activity type; narrow by topic.
4. **Task capture**: inline lobby composer, Tasks-tab quick capture, topic creation modal,
   slash commands (`/project` creates streams, `/move` moves topics…).
5. **Chat**: realtime messages, mentions, attachments with previews + lightbox, editing,
   soft delete, code highlighting, presence viewers, typing indicators. (Reactions are
   modeled + serialized but have no live UI editor yet.)
6. **Task management**: status/priority/progress/assignee/due date, activity timeline,
   unread tracking, detail panel, sprint membership.
7. **Sprints**: start (auto scope doc + pin + notifications), track progress in banner,
   join/leave topics, close (carryover + review).
8. **Docs**: doc topics with reference graph to tasks; pinned docs per stream.
9. **Notifications**: fan-out per type with dedupe; test triggers for pipeline verification;
   alert surfaces — per-type sounds + service-worker desktop popups (background only) with
   per-type toggles under the bell.
10. **Sprinty agent**: @Sprinty in any topic (or just typing in a Sprinty DM) → the agent
    grounds in search/context tools, executes slash commands as you, aggregates via
    read-only SQL, replies with markdown tables; admin-only.
11. **Direct messages**: 💬 from any user panel or "Message Sprinty" → canonical hidden
    thread; only the two participants can read, write or even subscribe.
12. **Admin**: users, teams, stream member/team management, webhook bot registration
    (Admin → Integrations).
13. **Webhook bots**: register a GitHub/Gitea/Forgejo/GitLab bot in Admin → Integrations,
    paste its webhook URL into the vendor repo — pushes, PRs, issues and releases land as
    bot messages in the stream's lobby or per-event threads (`?topic=` to pin one thread);
    Zulip integrations work unchanged by swapping the hostname (see 5.10).

## 9. Testing & tooling

- Playwright suites under `frontend/tests/` (admin, mentions, omnibar, slash-commands,
  subscriptions UI, visual regression, websocket comprehensive, theme selection, …).
- Backend smoke: `backend/scripts/smoke_subscriptions.py`; websocket probe scripts at
  backend root. AGENTS.md documents the Advanced Alchemy/Litestar gotchas and the
  OpenAPI-first field verification workflow.
- **Webhook tests**: `backend/tests/unit/test_webhooks.py` (36 tests — payload parsers
  for github/gitea/gitlab/generic, API-key auth + rotation, delivery routing,
  HMAC signatures). Live Gitea E2E recipe in AGENTS.md ("Webhook Integrations").
- **Feature E2E scripts (rev 2, `frontend/*.tmp.mjs`, need backend `:8010` + dev server
  `:3007` via `SPRINTFLOW_API_TARGET`/`SPRINTFLOW_UI_PORT`):**
  `e2e-notifications.tmp.mjs` (sounds, desktop popups, omni path, toggles — headless
  chromium fakes notification permission; the SW `showNotification` contract stays real),
  `sprinty-e2e.tmp.mjs` (mention autocomplete → agent reply in chat),
  `dm-e2e.tmp.mjs` (DM find-or-create, privacy 404s, Sprinty DM round-trip, admin gate).
  `backend/scripts/mock_llm.tmp.py` is a scripted OpenAI-compatible mock for LLM-free
  agent tests; real-LLM runs use `SPRINTY_LLM_*` env (see 5.8).

## 10. Known gaps & watchlist (input for future planning)

- Login page advertises demo credentials (`demo@sprintflow.local` / `TestPass123!`) that do
  not exist in the DB.
- No native DB enums — status vocabulary is enforced only in app code.
- `message_reaction` has no REST endpoints (reactions ride along in payloads only).
- Legacy vs current event keys coexist on `stream:{id}` (`event_type:` vs `type:`).
- Attachments are local-disk only (no object storage backend wired despite obstore dep).
- Read-state/`last_activity_at` staleness under concurrent edits is untested territory.
- Demo credentials are never recorded in the repository.
- Frontend listens for `topic.deleted` but no backend publisher emits that exact event name
  (deletes surface via other events/refetches today).
- `/tags` has a parser but is unwired end-to-end (inert command) — either wire it or drop
  it from help text.
- `/tasks` inside a Sprinty DM enumerates the DM host stream's conversations as "tasks"
  (cosmetic; the agent is prompted to prefer search/overview tools there).
- Headless chromium reports the Notification API as permanently "denied" — the
  notifications E2E stubs permission; verify real popups manually in a headed browser.
- The omni DM subscription filter fail-opens on DB lookup errors (REST guards remain the
  hard wall) — acceptable but worth a read-state audit if DMs become widely used.
- Webhook delivery is synchronous with the HTTP request — a vendor timeout aborts the
  whole delivery (all-or-nothing transaction), and there is **no retry/outbox**: vendors
  redeliver per their own policy (Gitea reschedules on non-2xx). A delivery audit log /
  rate limiting are the natural next increments (see 5.10).
- Webhook bot management is superuser-only — per-stream owner delegation is not wired yet.

---

*Everything above was verified against the live app on 2026-09-19 (rev 2 sections
re-verified after implementation; §3/§5.10/§8/§9/§10 re-verified on 2026-09-20 with the
webhook integrations); the mockup set in `docs/mockups/` is the visual
companion to this spec — mockups 04b/07/11 cover the alert surfaces, the Sprinty agent
and direct messages.*
