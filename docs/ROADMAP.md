# SprintFlow — Competitive Analysis & Feature Roadmap

**Purpose:** where SprintFlow stands today (verified against source; rev 3 after the
reactions/search/polls/custom-statuses implementation waves), where it lags Slack and
Linear, and a prioritized feature plan. Companion to `docs/SPECIFICATION.md` (what *is*);
this document describes what *next* — including a build log of what has since shipped.

---

## 1. Positioning

SprintFlow is a **chat-first project manager**: every topic is simultaneously a chat thread
and a task (status / priority / progress / assignee / due date / subtasks / sprint), sprints
auto-maintain a scope doc, and an agentic bot (Sprinty) can execute the whole slash-command
surface. That fusion is the product's moat — Slack has weak tasks, Linear has no chat. The
risk is being out-parity'd on both flanks at once: Slack's chat depth and Linear's PM depth.

**Current inventory (verified in code):**

| Area | What exists |
|---|---|
| Chat | Streams (channels), topics, 1:1 DMs, lobby feed, markdown + code highlighting, mentions (user/team/bot), typing, presence, edits/soft-delete, **4chan-style quote-replies (flat by design — a deliberate product decision)**, attachments (local disk), `Cmd+K` palette, slash commands |
| PM | Topics-as-tasks (S6-4-style IDs), status/priority/progress, subtasks, tags, due dates + reminder jobs, task activity, sprints with auto-synced scope docs and carry-over, teams w/ invitations & roles |
| Realtime | Unified omni WebSocket (topic/stream/user/presence channels), Redis channels in prod, notifications with per-type sounds + service-worker desktop popups |
| Calls | Self-hosted LiveKit voice + meetings, screen share, call dock, lobby/topic/DM surfaces, live-call labels in the bell |
| AI | @Sprinty agentic tool-calling loop (slash commands, RAG search, guarded read-only SQL), offline fallback, OpenAI-compatible + Anthropic endpoints (`SPRINTY_LLM_BASE_URL` → e.g. local vLLM) |
| Integrations | Incoming webhooks (GitHub, Gitea/Forgejo, GitLab, Alertmanager, generic) + HMAC verification; Zulip REST shim incl. interactive-bot long-poll event queues; admin webhook-bot UI |
| Platform | JWT + MFA + OAuth/SSO, audit log, roles, teams, admin panel (users/teams/integrations) |

---

## 2. Head-to-head

### 2.1 vs Slack (the chat flank)

| Capability | State | Note |
|---|---|---|
| Channels, DMs, mentions, typing, presence | ✅ | Solid |
| Replies / discussion structure | ✅ | Flat quote-replies by design; keep. Optional polish *within* the flat model: jump-to-quoted-message, "quoted-by" back-references, quote-aware unread anchors — navigation aids, not thread trees |
| **Message full-text search** | ❌ | `Message.search_vector` column exists, no endpoint; only topic search. → §4.1 design |
| **Reactions as first-class API** | ⚠️ | Table exists, zero REST endpoints (spec §10) |
| Saved items / pin-a-message / reminders & snooze | ❌ | Stream pins exist; task reminders exist; message-level neither |
| Scheduled send, snippets, polls, clips/voice notes | ❌ | |
| **Link previews (unfurling)** | ❌ | Must be fully local — → §4.2 design |
| Custom emoji, emoji picker parity | ⚠️ | |
| DND schedules / out-of-office | ⚠️ | Per-type toggles exist; no schedule |
| Outgoing webhooks / app platform / workflow builder | ❌ | Incoming only |
| Huddles | ✅+ | LiveKit meetings already exceed Slack free-tier huddles (screen share) |
| Shared channels / guests / multi-workspace | ❌ | Deliberate non-goal early |

### 2.2 vs Linear (the PM flank)

| Capability | State | Note |
|---|---|---|
| Task CRUD, statuses, priorities, assignment, activity | ✅ | |
| Subtasks | ✅ | `parent_topic_id` |
| Sprints | ✅+ | **Ahead of Linear's cycles**: sprints carry an auto-synced scope doc and carry-over |
| **Estimates / story points** | ❌ | No field, no rollups |
| **Velocity / burndown / charts** | ❌ | `SprintDocDashboard` is doc-centric, no metrics |
| **Custom statuses per stream/team** | ❌ | One global vocabulary (no DB enums either, spec §10) |
| **Issue relations** (blocks / blocked-by / relates / duplicates) | ❌ | Only parent/child |
| **Triage inbox / My Issues / saved views & filter DSL** | ❌ | Dashboard groups by status only |
| Projects / epics layer above teams | ❌ | Streams ≈ teams+projects mashed together |
| Roadmap / timeline view | ❌ | |
| **Git state sync** (PR open → task "In Progress", merge → "Done") | ⚠️ | Webhooks post *messages*; they never update task state |
| Import (Jira/Linear/GitHub/CSV) | ❌ | Biggest enterprise-adoption blocker |
| Analytics / Insights | ❌ | |
| Public API + API tokens + outgoing webhooks | ❌ | Zulip shim is bot-scoped only |
| Label colors / keyboard-first parity | ⚠️ | Tags parser is inert (spec §10) |

### 2.3 Where SprintFlow already wins

1. **Chat↔task unity** — a conversation IS an issue; zero copy-paste between tools.
2. **Sprint scope docs** — auto-maintained, pinned, task-synced; nothing like it in either competitor.
3. **Built-in agentic AI with real tools** (Sprinty + SQL rollups + RAG) vs bolt-on copilots.
4. **Self-hostable, fully local-capable single stack** (Litestar + Postgres + Redis + LiveKit + local LLM/STT) vs both competitors' SaaS-only cores.
5. **Zulip-compatible integration surface** — existing Zulip bots/webhooks migrate by swapping hostname.

---

## 3. Recommendations

### Tier 0 — Fix the foundations

| # | Feature | Status | Note |
|---|---|---|---|
| 0.1 | **Reactions REST** (`POST/DELETE /api/messages/{id}/reactions`, aggregated, realtime) | ✅ **SHIPPED** | + reaction chips/picker UI; powers polls |
| 0.2 | **Unified search engine core** (§4.1): messages + topics tsvector/GIN, filter DSL, `GET /api/search` | ✅ **SHIPPED** | `/api/messages/search` + fixed the broken topic search; `/search` page + Cmd+K |
| 0.3 | **Wire `/tags`** (or drop it) + tag colors | 🟡 **backend shipped** (`/api/tags` CRUD in OpenAPI) — no UI consumes it yet: wire tag chips on cards + tag filters into search, or drop | |
| 0.4 | **Webhook outbox**: SAQ delivery, retries w/ backoff, delivery audit log | ✅ **SHIPPED** | `webhook_delivery_outbox` migration + `webhooks/jobs.py`: queued delivery, self-rescheduling exponential backoff, every attempt audited (`webhook.outbox.retry`) |
| 0.5 | **Object storage for attachments** (obstore — S3/MinIO, local fallback) | ✅ **SHIPPED** | `app/lib/storage.py`: `local` (default, filesystem) / `memory` (tests) / `s3` (MinIO, R2, AWS via obstore) behind `ATTACHMENT_STORAGE_BACKEND` |
| 0.6 | **Git state sync**: task_id refs in commits/PRs → update topic status | 🔜 this wave | Gitea/GitHub webhooks already land in-stream (§webhooks) — parse `SF-<topic>` refs and flip statuses |
| 0.7 | Hygiene: `topic.deleted` emitted ✅, DB-enum superseded by custom workflows ✅, **DM omni fail-closed ✅** (guard drops topic channels when the DM lookup fails), demo-credential drift 🔜 | ✅ done (except credential drift) | |

**Shipped since rev 2 (build log):** reactions REST + UI, reactions-powered `/poll` topics
with PollCard voting, message full-text search (operators + `/search` page + palette) +
topic-search repair, custom per-stream status workflows end-to-end (validation, semantic
shortcut mapping, pickers/labels/grouping, workflow editor).

**Shipped since rev 3 (build log):**
- Lobby parity: keyboard quick keys (chat convention, entry at newest), pinned-message
  section at the top of the lobby feed, reaction/save/pin actions on lobby rows
  (activity feed now carries per-message reactions), reply/edit/delete parity fixes.
- Streams list: **Activity sort by default** + Created / Topics / Active-sprints sorts
  (backend now returns `last_activity_at` + `active_sprint_count`).
- Realtime UX: typing indicators for **everyone** (composer broadcasts; user + bot
  pills; self filtered), persistent "N new since your last visit" unread banner.
- Calls: mute fix (mic toggle never muted — double inversion), live camera tiles
  (self + remote previews via per-participant track registry), camera-grant hardening.
- Chrome: Saved/Inbox icons beside the bell (info icon removed), `/inbox` + `/saved`
  render inside the app shell, "Message Sprinty" always opens/focuses the Sprinty DM.
- Search: narrow-operator autocomplete dropdown **shown by default** on focus
  (from/in/stream/topic/mention/has), new `mention:me|@name` operator (backend parse +
  mention-ref content filter).
- Task cards: flat rows (no bordered boxes), front-cluster icon order STATUS →
  PROGRESS → PRIORITY.
- Legacy cleanup: removed the legacy `/ws/topic/{id}` listener (omni is the only
  client transport), removed the render-time legacy mention-span shim (replaced by a
  one-time DB migration rewriting stored spans), removed the theme-id and
  slash-command `user_id` compat fallbacks.
- CI/CD hardening: CI is frontend-only with zero database operations; deploy runs
  additive migrations only (production-host incident remediation).
- Board: the sticky capture bar + group/sort toolbar got an opaque full-bleed surface —
  rows scrolling underneath no longer show through it.
- Bell dropdown: fixed chrome collapsed from ~500px to ~143px (alert preferences behind
  a one-line "⚙ Alerts · Sounds on · Desktop on" summary; HTTPS explainer → tooltip;
  test buttons inside the panel; footer merged into the header). Saved/Inbox shortcuts
  are toggleable between the bell and the search bar (persisted).
- Legacy cleanup, wave 2: mention-span render shim replaced by migration
  `d4e5f6a7b8c9` (rewrote all stored legacy spans); legacy `/ws/topic/{id}` listener
  deleted; theme-id + slash-command `user_id` compat fallbacks removed.
- Whiteboard (2026-10-30→31): composer doodle at meeting-board parity (14 tools —
  shapes, labelled arrows/boxes, free text, snapping connectors, select/move/delete),
  canvas size presets (700×450 → 1400×900, 16:9/4:3/square) and now **inserted images**
  (chunked over the doodle wire, corner-resizable), **selection recolor**,
  **paper color** (presets + color wheel, synced on the shared board) and
  **staged-image annotation** (✎ on any staged image chip → draw over the upload →
  `-annotated.png` swaps the row). One engine behind all surfaces — `docs/WHITEBOARD.md`.

### Tier 1 — Parity features users will demand on day one

**Chat (Slack-shaped):**
- **Inbox / Activity view** — ✅ **SHIPPED**: full `/inbox` page (mentions, assignments, calls; tabs + mark-read + deep links + quick keys), opens inside the app shell from the tray icon beside the bell.
- **Saved items & pin-message** — ✅ **SHIPPED**: save any message (bookmark icon → `/saved` page); pin messages within a topic (topic pins bar with jump-to-message) AND pin lobby messages to the top of the stream lobby (stream-scope pins, click-to-open). Lobby rows carry the full action set now (reactions / save / pin / reply / edit / delete).
- **Scheduled send** + **DND schedule** — small scheduler jobs on the existing SAQ queue.
- **Local link unfurler** (§4.2) — server-side, fully self-hosted, no third-party preview services.
- **Polls** as a slash command — ✅ **SHIPPED** (`/poll`, reactions-powered, PollCard).
- **Custom emoji** + full emoji picker.

**PM (Linear-shaped):**
- **Estimates** (points or T-shirt) on topics — 🔜 (no estimate fields on topics yet). **Sprint velocity** — ✅ shipped (sprint stats + header strip show ⚡ velocity); burndown charts remain.
- **Relations** — ✅ **SHIPPED**: `blocks / blocked_by / relates_to / duplicates` (`/api/topics/{id}/relations`) with the `TopicRelations` panel wired into the topic header (add/remove/link browsing). Blocker badges on sprint-doc cards remain as polish.
- **Custom statuses per stream** — ✅ **SHIPPED** end-to-end (validation, semantic mapping, pickers/labels/grouping, workflow editor).
- **Triage + saved views**: named filters with the search DSL (§4.1) reused over topics; "My Issues" as the default landing.
- **Importers**: CSV + Jira/Linear/GitHub Issues JSON → streams/tags/users. #1 enterprise onboarding blocker.
- **Roadmap / timeline** view across sprints.

### Tier 2 — Differentiators (win, don't match)

1. **Message→task fluidity** (§4.3): deterministic one-click conversion + Sprinty bulk assist, with bidirectional `message_topic_ref` links.
2. **Voice→task pipeline, fully local** (§4.4) — ✅ SprintFlow side SHIPPED (ingestion API, live transcript docs, SAQ summarize, LLM action items, worker scaffold `deploy/voice/`); achetronic/parakeet ASR server DEPLOYED (LXC on 0x.pw, docs/PARAKEET.md). Remaining: run the LiveKit worker against real calls: LiveKit + **taresh18/livekit-parakeet** (LiveKit STT plugin) talking to an **achetronic/parakeet** ASR server (Go, OpenAI Whisper-compatible `POST /v1/audio/transcriptions` over NVIDIA Parakeet TDT 0.6B ONNX — CPU int8 or `-cuda` image) → live transcript → Sprinty/custom-LLM action-item extraction → tasks.
3. **Sprinty for everyone + proactive mode** — 🔜 this wave (read-only first): verified still **admin-only** in `bots/agent/service.py` (non-admins get the polite denial). Lift the gate; non-admin users get visibility-scoped read-only PM tools (search, topic context, sprint overview, read-only slash commands); mutating tools stay admin-gated. Proactive SAQ jobs (standup digest, sprint-risk report, changelog) follow.
4. **Semantic search (pgvector)**: embed topics/messages; powers "find that discussion about X", related-task suggestions, duplicate detection at triage. Natural upgrade of the §4.1 engine.
5. **Unified Inbox done right** — 🟡 **v1 shipped**: `/inbox` page (mentions / assignments / calls tabs, filters, mark-read, deep links, quick keys, opens in-shell). Remaining for "done right": surface live call invitations as actionable rows and roll webhook alerts (Alertmanager) into the triage stream.
6. **Public API + tokens + outgoing webhooks**: freeze the REST contract, publish OpenAPI clients (schema exists), per-token scopes, outbound `topic.updated`/`message.created` subscriptions.

### Tier 3 — Scale & enterprise (only after Tiers 0–2)

- Multi-tenancy / workspaces with per-workspace SSO (OAuth exists; add SCIM provisioning).
- RBAC polish on the existing `role` tables; guest/billing roles if commercialized.
- Compliance pack: audit-log export, data retention policies, backup/restore docs.
- Mobile: the service worker + notification plumbing is already PWA-shaped — ship an installable PWA before native shells.
- E2EE DMs and self-host key management as the self-hosted differentiator.

### Explicit non-goals (for now)

Workflow builder UI, shared channels/Slack Connect, an app directory, native mobile apps,
and enterprise-grid org trees — all high-cost, low-differentiation while core parity gaps
remain. **Full CRM is also a non-goal for core** — see §5.

---

## 4. Feature designs

### 4.1 Search — Discord/Zulip-style (Tier 0) — ✅ **SHIPPED** (engine + `/search` page + palette; operators `from: in:/stream: topic: has: mention:` with a default operator autocomplete dropdown on the search page)

Users get one `Cmd+K` palette entry + a `/search` page. Zulip contributes the operator
grammar; Discord contributes the `has:`/time filters. Free text uses Postgres
`websearch_to_tsquery` (quoted phrases, OR, minus-words).

**Operator grammar (v1):**

| Operator | Meaning | Notes |
|---|---|---|
| `stream:foo` `-stream:foo` | restrict/exclude stream | name or slug |
| `topic:bar` | restrict to topic subject | substring match |
| `sender:me` / `sender:@name` / `sender:bot:sprinty` | author filter | `from:` alias |
| `mentions:me` / `mentions:@name` | messages mentioning someone | reuses mention parsing |
| `has:link` `has:image` `has:file` `has:reaction` `has:code` | content-type filters | from attachment/markdown/fence detection at index time |
| `status:` `priority:` `assignee:` `tag:` `sprint:` `type:task\|doc\|dm` | task-side filters | same grammar powers Tier-1 saved views over topics |
| `before:` `after:` `during:YYYY-MM-DD` / `on:` | time filters | |
| `is:first` | task-description messages | `is_first_message` |
| `sort:new\|old\|relevant` | ordering | default relevant |

**Backend implementation:**

1. **Indexing:** replace the plain-string `search_vector` columns with real `tsvector`
   generated columns + GIN indexes (`simple` config for code-like tokens; store
   `重量级`-free `setweight` A/B by title vs body). For messages, compute at write time via
   trigger or in `MessageService.create/update` — no external indexer needed at v1.
   Add `pg_trgm` GIN on content for prefix/fuzzy fallback (short queries < 3 chars).
2. **Query path:** one `GET /api/search?q=…` → parse DSL (small hand-rolled parser, same
   style as the slash-flag parser) → SQL with permission guards (stream membership
   predicates, DM pair membership) → `ts_rank_cd` + recency decay → `ts_headline` snippets.
3. **Scope results by surface:** messages / topics / docs / files tabs with per-tab counts.
4. **Index maintenance:** SAQ job backfills on deploy; live rows are always current via the
   write-path update. Rate-limit per user; global `search` audit counters optional.
5. **Frontend:** palette shows operator hints + recent searches; results page reuses
   `MarkdownRenderer`; jump-to-message scrolls the topic and highlights the hit
   (anchor exists via message ids).
6. **Upgrade path:** §3 Tier-2 pgvector embeddings slot in beside tsvector — hybrid
   ranking (BM25-ish + cosine) without changing the DSL.

### 4.2 Local link unfurler (Tier 1)

**Constraint honored:** no third-party unfurl/preview SaaS (no Embedly/iframely/microlink);
everything runs inside the SprintFlow stack.

1. **Capture:** on `message.created`, extract URLs (reuse the same link regex as `has:link`
   indexing); enqueue an SAQ unfurl job per unique URL (dedupe by URL hash).
2. **Fetcher with SSRF hardening** (the unfurler fetches attacker-supplied URLs, so this is
   security-critical): resolve DNS first and refuse private/link-local/multicast/reserved
   ranges (RFC1918, 169.254/16, ::1, ULA, 0.0.0.0) — re-check after every redirect; 3–5s
   timeout, 512KB body cap, `Content-Type` allowlist (`text/html`, `image/*`), no cookies,
   generic UA, per-domain rate limit, admin blocklist/allowlist. If the backend runs in
   Docker, additionally guard against the container's own internal network.
3. **Parse & store:** OG / Twitter-card / `<title>` / favicon / canonical; strip all markup
   and store a **structured card** (title, site, description, image ref, state enum) in a
   `link_preview` cache table with TTL — never store raw scraped HTML.
4. **Images stay local too:** cards reference a backend proxy route
   (`/api/unfurl/image/{hash}`) that fetches, size-caps, caches to the object store, and
   serves the image — clients never open a direct connection to the third party, so user
   IPs never leak.
5. **Render:** new card renderer in `ChatMessageBody` (CSP-safe, no raw HTML injection),
   one per message, collapsed duplicates ("3 links in this message").
6. **Rich local cards first:** for Gitea/GitHub/GitLab/Alertmanager URLs, skip scraping and
   build stateful cards from the webhook parsers we already have (PR/issue state colors,
   alert status) — most links inside SprintFlow teams are exactly these.

### 4.3 One-click message→task (Tier 2)

Two layers — the deterministic one is the product; Sprinty is the assist.

**Layer 1 — deterministic, zero-AI:**
1. Hover action on any message: **"Create task"** → opens the topic composer pre-filled:
   subject auto-derived (first sentence, trimmed), description = blockquoted original
   message + permalink, stream/context carried, assignee defaulted to the mentioned user
   if any.
2. On create, insert a `message_topic_ref` row (exact pattern of the existing
   `doc_topic_ref`): the message renders a small task chip ("→ S6-42"), and the task's
   detail panel shows the source message with jump-link. Activity records the conversion.
3. Also support quote-mode: select text → "task from selection" (the description quotes the
   selection, still linked to the message).

**Layer 2 — Sprinty bulk assist:**
1. `@Sprinty triage` (or a topic-header button "Suggest tasks from discussion"): the agent
   pulls the thread via its existing `get_topic_context`/`search_messages` tools, then uses
   the LLM endpoint (already configurable to any local vLLM/OpenAI-compatible server via
   `SPRINTY_LLM_BASE_URL`) to propose a **draft task list** — title, rationale, suggested
   assignee (inferred from mentions/replies), suggested priority.
2. Drafts render as a confirmation card; the user ticks/edits/deletes, then confirms →
   bulk `TopicService.create` with `message_topic_ref` back to each source message.
3. Optional proactive variant (off by default): after N unanswered action-shaped messages
   ("can you…", "we need to…"), Sprinty offers the suggestion card once per topic.

### 4.4 Voice→task pipeline, fully local — build: **taresh18/livekit-parakeet**

Goal: meetings produce artifacts, not memories — with **zero external calls**.

```
LiveKit room (existing, self-hosted)
  └─ sf-transcriber  (new: LiveKit Agents worker, runs beside the backend)
       ├─ per-participant audio tracks  → speaker labels for free (no diarization)
       ├─ STT: livekit-parakeet plugin (CanarySTT / ParakeetSTT)
       │    └─ talks to a LOCAL NVIDIA NeMo STT server: taresh18/parakeet-FastAPI
       │       (Parakeet <100ms / Canary <150ms on an RTX GPU — user-supplied host)
       └─ transcripts → POST /api/voice/transcripts (internal bot auth)
            → broadcast transcript.appended on topic:{id} → live transcript panel
            → persisted into a doc-type topic when the call ends
                 (same pattern as sprint scope docs)
  └─ call.ended webhook (already wired) → SAQ summarize job:
       transcript → Sprinty LLM path (SPRINTY_LLM_BASE_URL — local vLLM / any
       OpenAI-compatible server) → decisions, blockers, action items
       (assignees inferred from speaker names & "I'll…")
       → proposed-task confirmation card (same UI as §4.3) → topics created
```

**Components (all open source, self-hosted):** LiveKit (already deployed),
`livekit-agents` worker + the `livekit-parakeet` plugin, and an **achetronic/parakeet**
server (`ghcr.io/achetronic/parakeet:latest`, OpenAI Whisper-compatible API on :5092,
models bundled; `-cuda` image for GPU) — deployed as its own LXC container (`PARAKEET_STT_URL`).
The SprintFlow side (ingestion API, transcript doc persistence, summarize job,
action-item proposal flow, live transcript UI) runs anywhere; only the STT server
wants a GPU (CPU int8 works).

**UI (shipped 2026-09):** the call dock renders the pipeline end-to-end —
`transcript.appended` events (which now carry the segments + an HH:MM stamp)
drive a live transcript panel with a blinking REC pill while the transcriber
worker is posting, an "Open doc" deep link to the transcript doc topic
(`Meeting transcript — <topic subject | stream lobby>`, filed in the meeting's
own stream even when the worker sends no `stream_id`), and a final
"Transcribed" state once `final=true` lands (summary + action items follow via
SAQ). Rooms the worker isn't joined to simply show no pill — there is no
per-meeting opt-in yet because the worker is joined externally (implicit
dispatch).

**Guardrails:** explicit per-meeting opt-in toggle + persistent "transcribed" pill
in the call dock; retention setting for transcript docs; transcripts never leave
the host.

---

## 5. Non-tech companies: is CRM overkill?

**Verdict: full CRM = separate product. Lightweight "client workspace" templating = do it now, it's nearly free.**

**Why not CRM-in-core:**
- Different object graph (contacts / companies / deals / pipelines / revenue reports) —
  bolting it onto topics bloats the chat/PM core that is the actual moat.
- Different buyer, sales motion, and compliance surface; pricing/packaging conflicts.
- Crowded field including strong open-source CRMs (Twenty, EspoCRM, Frappe CRM, SuiteCRM,
  Odoo Community) that a half-featured CRM-in-chat would lose to anyway.

**Do now (inside core, cheap):**
1. **Template packs** for stream creation: a "Client Projects" pack sets custom statuses
   (New → In negotiation → Delivered → Won/Lost), renames vocabulary (sprint → engagement),
   pre-creates tags/docs structure. This depends only on Tier-1 custom statuses + a
   vocabulary config — days of work, and it makes SprintFlow genuinely usable by agencies,
   consultancies, and non-tech teams without pretending to be a CRM.
2. **Sprinty as poor-man's CRM queries** — guarded read-only SQL already answers "how many
   open tasks does client X have"; expose that in the pack's marketing copy.

**If demand validates later:** build **SprintFlow CRM** as a separate product/space sharing
the platform core (accounts, teams, realtime, Sprinty, file storage). The only core
investment worth making *now* that a future CRM would inherit is **custom fields on
topics** (typed metadata, JSONB-backed with a field registry) — schedule it Tier 2+, not
sooner.

---

## 6. Suggested sequence (rev 3 — re-scored against what actually shipped)

| Horizon | Focus | Exit criteria |
|---|---|---|
| ✅ Done | reactions, search engine + operators (§4.1), webhook outbox, object storage, inbox, saved/pins (topic + lobby), polls, custom statuses, relations, sprint velocity, voice ingestion + worker scaffold | All Tier-0 foundations except Git sync; chat flank is credible |
| Next (≈4 weeks) | Tier 0 tail + Tier 1 chat remainder: **wire `/tags` into the UI** (chips + tag filters), Git state sync (parse `SF-<topic>` refs from the already-landing webhooks), local link unfurler (§4.2), scheduled send + DND | Commits move task statuses; previews render locally; Slack switchers stop asking for snooze |
| Then (≈6 weeks) | Tier 1 PM remainder: estimates + burndown (velocity exists), triage/saved views over the search DSL, CSV import, template packs (§5), roadmap/timeline view | A non-tech team migrates a real board and runs a "client engagement" without Linear/Jira |
| Differentiators | Tier 2: one-click message→task (§4.3), Sprinty for everyone + proactive digests, run the LiveKit voice worker against real calls (§4.4), pgvector, public API + tokens | Demoable features neither Slack nor Linear can copy quickly: "the meeting became tasks" |

**Sequencing logic:** Tier 0 removes the ceilings on daily-use quality (search/reactions are
table stakes for any chat claim); Tier 1 makes each flank credible against its named
competitor; Tier 2 spends the saved credibility on the fusion features where SprintFlow is
structurally ahead.
