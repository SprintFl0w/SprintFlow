---
version: 1
updated: 2026-11-13
status: descriptive spec of the shipped wire protocol
source-of-truth: backend/src/py/app/domain/realtime/controllers/omni_handler.py
                 frontend/src/lib/services/websocket.ts
---

# SprintFlow Wire Protocol

The SprintFlow protocol is for teams whose members mostly trust each other and
their server. There is no federation, no global identity, and no end-to-end
encryption: the server is the authority on identity, membership, history, and
authorization. A client is a renderer with UX enhancements — it treats the REST
API as the source of truth and the WebSocket as a change-notification fan, and
it refetches rather than replaying.

The protocol has two halves over two transports:

- **Requests** travel over HTTPS REST (`/api/...`). One request, one response.
- **Change notifications** travel over **one** WebSocket (the *omni socket*).
  The client multiplexes every resource it cares about — the open stream, the
  open topic, its own notification channel, and up to twenty subscribed
  streams — over that single connection.

A minimal client (or bot) needs: one login request, one socket, `ping`/`pong`,
and refetch-on-event. Everything else degrades gracefully.

Example of a valid session:

```jsonc
// -> sign in (note: the field is `username`, not `email`)
POST /api/access/login
{"username": "ada@example.com", "password": "..."}

// <- OAuth2-style token response
{"access_token": "eyJ...", "token_type": "bearer"}

// -> open ONE socket; the path lists every channel to subscribe, auth rides
//    the query string (an `Authorization: Bearer` header works too)
GET /ws/omni/stream/{sid}/topic/{tid}/user/{uid}?token=eyJ...

// <- server greeting, sent only AFTER the subscriptions are live:
//    receiving it guarantees later publishes on those channels are delivered
{"type": "connection.established", "resource_path": "stream/{sid}/topic/{tid}/user/{uid}",
 "channels": ["stream:{sid}", "topic:{tid}", "user:{uid}", "presence:all"],
 "user_id": "{uid}", "email": "ada@example.com"}

// -> keepalive: the CLIENT pings every 15s; the server answers each ping
//    with exactly one pong and nothing else
{"type": "ping"}
// <-
{"type": "pong"}

// -> someone posts a message (REST, not the socket)
POST /api/messages
{"topic_id": "{tid}", "content": "hello"}

// <- the broadcast reaches every socket subscribed to topic:{tid} or stream:{sid}
{"type": "message.created", "message_id": "{mid}", "topic_id": "{tid}",
 "stream_id": "{sid}", "sender_id": "{uid}", "content": "hello", ...}

// -> navigate to another topic? do NOT reconnect — swap channels in place
{"type": "resubscribe", "resource_path": "stream/{sid}/topic/{tid2}/user/{uid}"}
// <- new channels subscribed BEFORE old ones dropped; zero delivery gap
{"type": "resubscribed", "resource_path": "stream/{sid}/topic/{tid2}/user/{uid}",
 "channels": ["stream:{sid}", "topic:{tid2}", "user:{uid}", "presence:all"]}
```

---

## 1. Transport & framing

### 1.1 Requests (REST)

- Requests are HTTPS to `/api/...`. There is **no** `/api/v1/` version prefix —
  endpoints are stable paths ([§6](#6-requests-rest-conventions)). One legacy
  external alias (`/api/v1/external`) exists for webhook integrations only.
- Bodies and responses are JSON unless a file upload requires multipart.
- Every request except login and refresh carries `Authorization: Bearer <jwt>`.
- A request that fails with `401` is retried **once** after a token refresh
  ([§6.4](#64-errors)). Any other failure is surfaced, not retried.
- Requests that re-fire from reactive surfaces (boot paths, pollers) MUST be
  coalesced client-side: one in-flight promise + a short TTL cache. A boot
  sequence SHOULD stay under ~26 requests per user.

### 1.2 Realtime frames (WebSocket)

The omni socket is `GET /ws/omni/{resource_path}` — one listener handles every
subscription shape. Older single-resource listeners (`/ws/stream/{id}`,
`/ws/presence/{user_id}`) still exist but the omni socket is the only one
clients should open.

- A **frame** is one JSON object: one WebSocket text message in either
  direction. Every frame has a `type` string.
- `type` names are dotted lowercase: `message.created`, `topic.updated`,
  `presence.updated`. Control frames are single words: `ping`, `pong`,
  `resubscribe`, `resubscribed`.
- Receivers MUST ignore frames with unknown `type` values (log, don't crash).
  This is what makes the protocol incrementally extensible: a newer server may
  add event types an older client silently drops, and vice versa.
- A non-JSON text frame sent by a client is interpreted as
  `{"type": "message", "content": <raw text>}` — a plain-text convenience for
  dumb bots.
- The server answers an unknown client frame type with
  `{"type": "unknown", "message": "Unknown message type"}`. The client
  ignores it. Unknown *server* frames get no reply at all.
- There is no request id, no correlation, and no error envelope on the socket.
  The socket is notification-only plus a handful of ack'd control frames
  ([§4](#4-client--server-frames)); anything that needs a reply belongs on
  REST. Where a control frame can fail, its ack carries `ok: false` and a
  `reason`.
- Frames are delivered to **every channel** the socket subscribes to. An event
  is not "addressed" — the server publishes it to `topic:{id}` and/or
  `stream:{id}` / `user:{id}`, and each subscribed socket receives one copy
  **per channel**, in order per connection.

### 1.3 Keepalive — client-driven, one answer per ping

Keepalive is CLIENT-driven ONLY:

1. The client sends `{"type": "ping"}` every **15 s**.
2. The server answers each ping with exactly `{"type": "pong"}` and nothing
   else — no extra frames, no noise, no server-side ping timer.
3. If no pong arrives within the ping interval plus a **10 s** grace — i.e.
   ~25 s since the last pong — the client force-closes the socket and
   reconnects (the *pong timeout*).
4. For symmetry, a server MAY send `{"type": "ping"}`; the client answers
   `{"type": "pong"}`. Clients MUST NOT treat a server ping as a sign of
   trouble.

Each client ping doubles as a presence heartbeat: the server refreshes the
user's `last_seen_at` (coalesced to ≥45 s), so a live socket is proof of
activity. A ping answer MUST NOT be delayed by presence bookkeeping.

### 1.4 Reconnect — never give up

- Reconnects NEVER stop. Linear backoff: `3 s × attempt`, capped at **30 s**.
- Crossing 5 consecutive failures emits a one-time local
  `max_reconnect_reached` so UI can flag "realtime degraded" — the retries
  continue regardless.
- On `online` or `visibilitychange` (tab visible again), the client drops the
  backoff timer and reconnects **immediately**. Users come back exactly when
  their network does.
- **Reconnect windows drop publishes** (channels carry no history), so the
  client's `connected` handler re-fetches volatile state (unread counts,
  lists) rather than assuming the socket missed nothing.
- A token refresh mid-session MUST re-open the socket with the fresh token —
  a socket running on expired credentials silently degrades to no channels.

### 1.5 History: zero

Subscriptions are live-only (`history=0`). A replayed event is a stale
duplicate: it re-triggers notification beeps on page load or resurrects
deleted messages. Consequence: **events are hints, not state.** Clients hold
state in REST responses and treat each frame as "something changed — refetch
(or patch from the payload) now". Payloads are rich enough to patch directly
when convenient, but a client is never *wrong* to refetch.

---

## 2. Identifiers & conventions

### 2.1 IDs

- All resource ids are **UUID strings** on the wire (`"6f0a..."`). Clients
  compare ids as strings — normalizing to `str` before set membership is how
  a UUID-vs-string comparison bug once silently denied every subscriber.
- Messages also have a **short id** for human reply affordances (`#a1b2`);
  it is display-only and never a wire key.
- Bots have user identities with ids like `"bot:sprinty"`; mention resolution
  compares raw mention targets against these ids. Bots are `is_active=False`
  accounts and are skipped by user-mention fanout.

### 2.2 Casing

The wire mixes two casings by domain — clients must read per surface, not
globally:

| surface | casing | example |
|---|---|---|
| streams, topics, messages, pins, subscriptions, notifications, sprints, timesheet, dms | **snake_case** both ways | `stream_id`, `is_typing`, `checkin_prompt` |
| user/account and admin/management structs | **camelCase** both ways | `allowDms`, `hasApiKey`, `isActive` |
| event `type` names | dotted lowercase | `topic.status_changed` |

⚠️ A camelCase body sent to a snake_case endpoint (or vice versa) does not
error — it **silently no-ops**. When a PATCH "does nothing", check casing
first. The split is per-DTO, not per-domain-blind: a few profile DTOs
(`UserResponse`) are plain snake_case structs while their siblings camelize —
when in doubt, read the struct's base class.

### 2.3 Timestamps

- REST payloads carry ISO-8601 strings.
- Event frames generally carry **no** timestamp — the client stamps arrival
  (or refetches the entity to read its canonical time).

---

## 3. Channels & access control

### 3.1 Channels

| channel | carries | who may subscribe |
|---|---|---|
| `topic:{id}` | everything about one topic: messages, edits, typing, calls, presence, pins | DM/self-note: the two participants only; other topics: anyone who can access the owning stream |
| `stream:{id}` | the stream-wide feed: lobby messages, membership, sprints, call raids | superuser, owner, assigned-team member, public (no teams, not private), direct subscriber |
| `user:{id}` | personal notification pings | the user themselves, **only** |
| `presence:all` | `presence.updated` for all users (id + status, no content) | every authenticated socket, automatically |

`presence:all` is added to every authenticated socket without asking — its
events carry no content, so authentication itself authorizes it.

### 3.2 Resource paths

The subscription set is encoded in the URL path; segments may repeat and are
deduped (first occurrence wins, order preserved):

```
stream/{sid}                              → [stream:{sid}]
topic/{tid}                               → [topic:{tid}]
user/{uid}                                → [user:{uid}]
stream/{sid}/topic/{tid}/user/{uid}       → [stream:{sid}, topic:{tid}, user:{uid}]
```

Unknown path segments are skipped, not errors. The client's path builder
composes: **current route first** (its channels must never be crowded out),
then up to **20** subscribed streams, then fixed extra topics (e.g. the Sprinty
assistant DM), then its own `user/{id}` — notification pings always ride
along. The personal `user/{id}` channel is included even when it also appears
mid-path.

### 3.3 Authorization — fail closed

Channels are authorized at connect and at every resubscribe, **before** the
greeting: if the access lookup itself fails (DB unavailable), every
stream/topic channel is dropped — we cannot prove the right to listen, so we
don't. The REST guards remain the hard wall for data; this closes the
realtime side.

- Anonymous sockets get **no** channels. The socket may open; it receives
  nothing.
- `user:{id}` ≠ own id → denied (checked without a DB hit).
- Unknown topic id → denied (a nonexistent channel is not a subtle probe).
- Stream access is resolved in **one batched round of queries** (a dashboard
  socket subscribes 20+ streams; per-stream queries delay the greeting past
  the client's 10 s pong window).
- Ids are normalized to `str` before set membership (see §2.1).

### 3.4 The greeting is a guarantee

`connection.established` is sent **after** all channel subscriptions are live.
A client that reacts to it (or to the raw handshake) may publish immediately —
the event will be delivered. Before the greeting there is no such guarantee:
there is no queue and no replay to catch a gap, so anything published into it
is silently dropped.

### 3.5 In-band resubscription

Navigation MUST NOT tear the socket down: every reconnect is a publish-drop
window that silently eats agent replies, typing stops, and pings. Instead the
client sends:

```jsonc
{"type": "resubscribe", "resource_path": "stream/{sid}/topic/{tid2}/user/{uid}"}
```

The server re-authorizes the new path exactly like a fresh connect, then:

1. subscribes the **new** channels first (zero delivery gap),
2. drops the old channels the new path no longer wants,
3. acks `{"type": "resubscribed", "resource_path": "...", "channels": [...]}`
   or answers
   `{"type": "resubscribe_failed", "resource_path": "...", "reason": "..."}`.

Any failure leaves the old subscriptions intact. On `resubscribe_failed`, or
no ack within **3 s** (old backend, dead socket), the client falls back to a
full reconnect. A newer `resubscribe` supersedes an in-flight one; the ack for
the superseded request is ignored.

---

## 4. Client → server frames

| frame | fields | effect |
|---|---|---|
| `ping` | — | one `pong`; refreshes presence |
| `pong` | — | accepted (legacy symmetric keepalive) |
| `resubscribe` | `resource_path` | swap channels in place ([§3.5](#35-in-band-resubscription)) |
| `presence` | `status: "online" \| "away"` | client-declared presence transition; publishes `presence.updated` to `presence:all`; invalid status → `{"type":"presence","ok":false}` |
| `presence.heartbeat` | `topic_id` | "I am viewing this topic" (sent every 15 s from the topic page); records a 60 s-TTL viewer; acks `{type, topic_id, viewers, ttl}`; publishes throttled `topic.presence.updated` (≥5 s apart, or on viewer-set change) |
| `typing` | `topic_id`, `stream_id?`, `is_typing`, `timestamp?` (ignored) | relayed to every channel of the socket as `typing` — and echoed back to the sender |
| `message` | `content` | generic relay to all channels of the socket (bot convenience; not persisted — posting is REST) |
| `slash_command` | `command` | parsed server-side; publishes `command_result` with `{command, args, user_id}` |

Notes:

- The socket does **not** persist messages. `message` frames are an ephemeral
  relay; the durable write path is `POST /api/messages`.
- `presence.heartbeat` falls back to the socket's first `topic:` channel when
  `topic_id` is omitted.
- The server identifies the sender from the socket's authenticated user —
  client-supplied `user_id` fields in these frames are never trusted.

---

## 5. Server → client events

The event catalog. Payloads list every key a client may rely on; `?` marks
optional. Ids are UUID strings ([§2.1](#21-ids)).

### 5.1 Lifecycle

| type | payload | meaning |
|---|---|---|
| `connection.established` | `resource_path`, `channels[]`, `user_id?`, `email?` | greeting; subscriptions are live ([§3.4](#34-the-greeting-is-a-guarantee)) |
| `pong` | — | keepalive answer |
| `resubscribed` / `resubscribe_failed` | see [§3.5](#35-in-band-resubscription) | in-band swap ack |
| `presence.updated` | `user_id`, `status: "online"\|"away"\|"offline"` | presence of any user; `offline` fires when the server believes it was the user's last socket (other workers' pings keep `last_seen` fresh — clients verify a surprising offline against the REST snapshot) |

### 5.2 Messages, reactions & DMs

| type | payload | channels |
|---|---|---|
| `message.created` | `message_id`, `topic_id`, `stream_id`, `is_dm`, `sender_id`, `content`, `is_first_message`, `message?` (full payload), `attachments?` — bot/post-agent variants add `sender_type: "bot"`, `sender_name` | `topic:{tid}` + non-DM `stream:{sid}` |
| `message.edited` | `message_id`, `topic_id`, `stream_id`, `sender_id`, `content`, `message?`, `attachments?` | `topic:{tid}` (+ non-DM `stream:{sid}`) |
| `message.deleted` | `message_id`, `topic_id`, `stream_id` (null for DMs) | `topic:{tid}` (+ non-DM `stream:{sid}`) |
| `message.moved` | `message_id`, `from_topic_id`, `to_topic_id`, `from_stream_id`, `to_stream_id`, `message?` | **both** topic channels + non-DM stream channels |
| `message.pinned` / `message.unpinned` | `message_id`, `topic_id`, `stream_id` (null for DM), `pinned_by?`, `pinned_by_name?` | topic + stream |
| `message.saved` / `message.unsaved` | `message_id`, `user_id` | `user:{id}` of the saver only |
| `reaction.added` / `reaction.removed` | `message_id`, `topic_id`, `stream_id`, `emoji`, `user_id`, `user_name`, `reactions[]` (full list), `aggregated: [{emoji, count, users, user_ids}]` — clients swap reactions in place, no refetch | topic + stream |
| `poll.created` | `topic_id`, `stream_id`, `created_by`, `question`, `options`, `topic` | topic + stream |
| `dm.message` | `message_id`, `topic_id`, `stream_id`, `sender_id`, `sender_type: "user"\|"bot"`, `sender_name`, `content_preview` (≤140 chars), `created_at` | `user:{id}` of **each** participant |
| `dm.created` | `topic_id`, `stream_id`, `participants: [2 ids]` | `user:{id}` of both participants |
| `dm.deleted` | `topic_id`, `stream_id` (hard delete; also emits a `topic.deleted` copy on the DM channel) | participants' `user:{id}` + `topic:{tid}` |
| `dm.hidden` | `topic_id`, `stream_id` | `user:{id}` of the affected user — thread left their sidebar (close / delete-for-me) |

`dm.message` exists so participants' sidebars update even with the thread
closed; an open thread's socket is on `topic:{id}` **and** `user:{id}`, so
`message.created` for DMs is suppressed to avoid double delivery. DM traffic
never touches stream channels. `publish_dm_message` (the `dm.message` choke
point) is also what reopens a closed thread — the reopen rides the event's
publish path.

### 5.3 Topics

| type | payload |
|---|---|
| `topic.created` | `topic_id`, `stream_id`, `subject`, `status`, `priority`, `progress`, `reporter_id`, `task_id?`, `task_type?`, optional `topic` (full payload) — primarily `stream:{sid}` |
| `topic.deleted` | `topic_id`, `stream_id`, `subject` (lobby topics refuse deletion; DM delete emits this + `dm.deleted`) |
| `topic.updated` | `topic_id`, `stream_id`, `field`, `old_value?`, `new_value?`, `updated_by`, optional `topic` — **one event per changed field** (observed `field`s: `tags`, `progress`, `priority`, `assignee_id`, `due_date`, `subject`, `description`, `topic_type`) |
| `topic.status_changed` | `topic_id`, `stream_id`, `old_status?`, `new_status`, `updated_by`, optional `topic` |
| `topic.read` | `user_id`, `topic_id`, `stream_id`, `topic_type`, `last_read_message_id?`, `last_read_at?` — a read watermark moved; published to `user:{id}` of the reader only, and only when it moved |
| `topic.moved` | `topic_id`, `old_stream_id`, `new_stream_id`, `subject`, `topic` — both stream channels + the topic channel |
| `topic.sprint_changed` | `topic_id`, `stream_id`, `sprint_id` (string or null), `updated_by` |
| `topic.relation_added` / `topic.relation_removed` | `topic_id`, `target_id`, `relation` — to both sides' topic + stream channels |
| `topic_assigned` | `topic_id`, `assignee_id`, … |
| `topic.presence.updated` | `topic_id`, `viewers: [{user_id, name?, email?}]` (60 s TTL, throttled ≥5 s) |
| `note.created` | `topic_id`, `stream_id`, `subject` — to `user:{id}` of the owner (self-note) |
| `doc.created` | `stream_id`, `topic_id`, `subject` — to `stream:{sid}` |
| `doc.refs.updated` | `doc_id`, `added[]`, `removed[]` — to `topic:{doc_id}` |

### 5.4 Streams & membership

| type | payload |
|---|---|
| `stream.created` | `stream_id`, `name`, `owner_id` — to `stream:{sid}` plus `user:{id}` of the owner and each assigned-team member (their sockets predate the stream) |
| `stream.updated` | `stream_id`, `name`, `description`, `is_private`, `icon?`, `is_active`, `mode`, `lobby_enabled`, `lobby_read_only`, `allow_simple_topics`, `field_changed?`, `old_value?`, `new_value?` — sidebars re-render without refetch |
| `stream.deleted` | `stream_id`, `name` |
| `stream.joined` / `stream.left` | `stream_id`, `user_id`, `user_name?` — `stream:{sid}` |
| `stream.subscription_added` | `stream_id`, `stream_name?`, `invited_by?`, `users[]`, `teams[]` — to `stream:{sid}` plus a personal copy to each recipient's `user:{id}` |
| `stream.subscription_removed` | `stream_id`, `user_id`, `removed_by` |
| `stream.teams_assigned` | `stream_id`, plus `teams[]`/`assigned_by` (admin path) or `team_ids[]`/`team_names[]` (agent path) |
| `stream.pinned` / `stream.unpinned` | `stream_id`, `user_id` — `user:{id}` of the pinning user (personal sidebar) |
| `stream.muted` / `stream.unmuted` | `stream_id`, `user_id` — `user:{id}` of the muting user |
| `stream.read_all` | `stream_id`, `user_id`, `topics[]` (touched topic ids) — to `user:{id}` of the reader |
| `stream.library_changed` | `stream_id`, `action: "added"\|"removed"`, `item_id`, `kind` — refetch library |
| `pin.created` / `pin.removed` / `pin.reordered` | `stream_id`, `pin_id?` (stream pins, max 3) — `stream:{sid}` |

### 5.5 Sprints

All published to `stream:{sid}`:

- `sprint.started` — `stream_id`, `sprint_id`, `name`. Also announced as a
  bell to the same audience (subscribers ∪ assigned teams).
- `sprint.planned` — `stream_id`, `sprint_id`, `name`, `goal?`, `starts_at`,
  `ends_at`, `planned_by`.
- `sprint.updated` — `stream_id`, `sprint_id`, `name`, `goal?`, `status`,
  `starts_at`, `ends_at`, `updated_by`; the automation-toggle variant instead
  carries `stream_id`, `auto_add_tasks`, `auto_done_checked_in`, `wip_limit`.
- `sprint.closed` — `stream_id` + the close summary: `sprint_id`, `name`,
  `completed`, `carried`, `carried_topic_ids[]`, `next_sprint_id?`,
  `velocity`, `points` (manual or SAQ auto-close).
- `sprint.deleted` — `stream_id`, `sprint_id`, `name?`, `deleted_by`.

### 5.6 Calls & voice

| type | payload |
|---|---|
| `call.raid` | `stream_id`, `stream_name`, `actor_id`, `actor_name`, `mode` (always `"meeting"` for raids), `calls_enabled`, `room` — to `stream:{sid}`; recipients are subscribers ∪ assigned teams minus the initiator; `calls_enabled` tells receivers whether a Join can connect media (no media server needed to *ring*) |
| `call.active` | `room`, `mode`, `actor_id`, `actor_name`, `direct: bool`, `label` (viewer-relative), plus `topic_id?`/`stream_id?`/`stream_name`/`is_dm` — resource channels for the feed, `direct: false` copies to participants' `user:{id}` for badges, `direct: true` copies ring DMs |
| `call.participants` | `room`, `count` — LiveKit webhook join/leave relay for roster sync |
| `call.ended` | `room`, `ended_by`, `ended_by_id` — **authoritative** end (endpoint, webhook `room_finished`, or everyone-left); clients tombstone the call |
| `transcript.appended` | `topic_id`, `stream_id`, `room`, `message_id`, `at` ("HH:MM"), `segments` (≤50), `final: bool` — live transcript lines; `message.created` is NOT broadcast for these |
| `transcription.toggled` | `topic_id`, `stream_id`, `room`, `enabled`, `updated_by` |
| `transcription.language_changed` | `topic_id`, `stream_id`, `room`, `language`, `stt_model`, `updated_by` |

### 5.7 Notifications, agent & jobs (personal channel, `user:{id}`)

| type | payload |
|---|---|
| `notification.created` | `notification_id`, `user_id`, `title`, `body`, `actor_id?`, `actor_name?`, `notification_type`, `resource_type?`, `resource_id?`, `topic_id?`, `stream_id?` — rich enough to render a desktop notification without a REST round-trip. `notification_type` vocabulary (open set): `mention`, `stream_added`, `sprint_started`, `message_new`, `topic_assigned`, `topic_status_changed`, `sprint_closing`, `sprint_closing_unchecked`, `sprint_checkin_request`, `sprint_auto_done`, `call_raid`, … |
| `timesheet.checkin_prompt` | `prompt_id`, `topic_id?`, `subject?`, `stream_id?`, `trigger`, `prompted_at`, `grace_minutes`, `auto_checkin` — re-armed, never stacked |
| `timesheet.prompt_stale` | `prompt_id`, `topic_id?` — prompt expired (auto check-in off) |
| `timesheet.auto_checked_in` | `prompt_id`, `entry_id`, `topic_id?`, `subject?`, `stream_id?`, `check_in_at` |
| `sprinty.progress` | `topic_id`, `job_id?`, `status: "running"`, `stage`, `detail?`, `progress?` — live agent-run progress on `topic:{tid}` (typing pills ride `typing` with `sender_type: "bot"`) |

Client-side alias: `typing` frames are also emitted as `typing_indicator`
(a legacy listener name kept alive). Two look-alikes that are NOT wire events:
`mfa_challenge` (a JWT `aud` value on login) and the `type` field carried
inside REST activity rows.

---

## 6. Requests: REST conventions

### 6.1 URLs

- Every domain controller lives under `/api/`: `/api/streams`,
  `/api/topics`, `/api/messages`, `/api/dms`, `/api/sprints`,
  `/api/notifications`, `/api/teams`, `/api/access/*`, `/api/admin/*`,
  `/api/timesheet`, `/api/payroll`, `/api/calls`, `/api/bots`, …
- There is no version prefix. Breaking changes are avoided; when a body/param
  shape must change, the endpoint grows (or a query flag) rather than moving.
- Reserved framework names (`scope`) are avoided as query-param names — use
  `mode`, `view`, `filter`, …

### 6.2 Authentication

- `POST /api/access/login` with `{"username": "<email>", "password": "..."}` →
  OAuth2-shaped `{access_token, token_type}`. **The field is `username`** —
  sending `email` fails.
- Refresh: `POST /api/access/refresh` (rotating refresh token in an
  HttpOnly cookie) → `{access_token}`. Presenting a just-rotated refresh token
  revokes the whole family — clients serialize refresh across tabs with a
  lock, and refresh once the access token is older than **half** its 7-day
  TTL so a session in use slides forward forever.
- Access tokens are JWTs; the same token authenticates the socket via
  `?token=` or the `Authorization` header.
- Mobile builds send an `x-sprintflow-mobile: 1` flag header, which alters
  the login response shape (`mfaRequired`).

### 6.3 Pagination

Collection endpoints use Advanced-Alchemy offset pagination:

```
GET /api/topics?currentPage=1&pageSize=50
→ {"items": [...], "limit": 50, "offset": 0, "total": 1400}
```

- `currentPage` is 1-indexed; array query params ride as **repeated** keys
  (`?ids=a&ids=b`), never CSV blobs.
- Walk pages until `page ≥ ceil(total / pageSize)` — **never** stop on a short
  page: endpoints that filter rows after the paginated query (visibility
  filters) return short pages long before the end.
- Walks are deduped and throttled client-side; a walk per visit is a bug
  smell (realtime frames patch the tree in between).

### 6.4 Errors

- `401` → refresh once, retry once; a second `401` ends the session.
- `403` → authenticated but not allowed (role/feature gates).
- `404` → **not found, existence hidden.** The house style for anything
  privacy-sensitive (DMs, pins, payslips, attachments): a stranger gets the
  same `404` as a nonexistent id — confirming existence is a leak. Never
  answer `403` where a `404` house rule applies.
- `400` → validation/business rejection (the most common code); `409` →
  conflicts/duplicates. The measured distribution across the tree: 400 ≫ 404
  > 403 > 401 > 409 — validation and existence-hiding dominate; plain 403s
  are rare and ownership-shaped ("You can only edit your own messages").
- `DELETE` endpoints default to `204 No Content`; a handler that returns a
  body sets `200` explicitly.
- Exception responses render as RFC 9457 problem+json; human-readable reason
  lives in the `title` (e.g. a DM-policy rejection explains *why* there).
- Feature-gated endpoints respond `403` with an explanatory problem body;
  the client checks `GET /api/features` / `GET /api/dms/policy` /
  `GET /api/calls/config` to hide the surface proactively ([§7](#7-capabilities)).

---

## 7. Capabilities

A deployment is one trusted server; optional features are advertised, not
negotiated. A client probes once at boot and degrades gracefully:

| probe | absent/disabled → | adds when enabled |
|---|---|---|
| `GET /api/calls/config` → `{enabled}` | no call buttons anywhere | LiveKit calls, meetings, screen share, `call.*` events |
| `GET /api/features` → `{timesheet, points, payroll}` | hide the corresponding surfaces (work signals, payouts die with their flag) | timesheet check-ins, points, payroll |
| `GET /api/dms/policy` | opening a DM → `403` with reason in `title`; reading is never revoked | DMs |
| transcription worker health (`/health` of the deploy's worker) | recording/transcript UI shows a warning, never silently no-ops | transcripts, summaries |
| `GET /api/bots` | no agent | `@Sprinty` mentions, Sprinty DM, `/ask` |

Rules:

- An advertised feature can still deny an individual request (server policy);
  capability ≠ permission.
- A disabled capability's *data* remains readable (e.g. historical payslips
  render; new runs are refused).
- Unknown probes are ignored — a client written for the core still works.

---

## 8. Conformance

### 8.1 A minimal client

1. `POST /api/access/login`; store the token; refresh on `401`-once and at
   half-TTL ([§6.2](#62-authentication)).
2. Open ONE omni socket: `stream/{sid}/topic/{tid}/user/{uid}`; treat
   `connection.established` as "subscriptions live".
3. Ping every 15 s; reconnect on 10 s of pong silence, with never-ending
   linear backoff capped at 30 s and instant retry on wake.
4. Resubscribe in place on navigation; fall back to reconnect on failure.
5. Refetch (or patch from payload) on every known event; ignore unknown
   `type`s and unknown keys.
6. Read casing per surface ([§2.2](#22-casing)); treat `404` as "not for
   you" — never probe.

### 8.2 A minimal bot

1. `POST /api/access/login` (or present a token); open
   `/ws/omni/topic/{tid}`.
2. Send raw text frames — they arrive to the topic channel as
   `{"type": "message", "content": ...}` relays.
3. Post replies via `POST /api/messages`; emit `typing` frames around long
   runs (`is_typing` true on start, false before the reply lands).
4. Never publish durable content over the socket — it is a relay, not a log
   ([§4](#4-client--server-frames)).

### 8.3 A minimal server (informative, for embedders)

An embedder that wants SprintFlow-compatible realtime (e.g. a bridge) must:
authorize channels fail-closed per §3.3 before the greeting; send
`connection.established` only after subscriptions are live; answer each ping
with one pong; publish each event to every relevant channel of the socket;
and answer `resubscribe` atomically (new channels first, old dropped second).
Everything durable rides REST.

---

## Appendix A — Wire fixture (informative)

A transcript of one session, annotated. Implementations may test against it.

```jsonc
// C → S: open /ws/omni/stream/{sid}/topic/{tid}/user/{uid}?token=...
// S → C:
{"type": "connection.established", "resource_path": "stream/{sid}/topic/{tid}/user/{uid}",
 "channels": ["stream:{sid}", "topic:{tid}", "user:{uid}", "presence:all"],
 "user_id": "{uid}", "email": "ada@example.com"}

// C → S: keepalive loop (15s)
{"type": "ping"}
// S → C:
{"type": "pong"}

// C → S: user navigated to another topic
{"type": "resubscribe", "resource_path": "stream/{sid}/topic/{tid2}/user/{uid}"}
// S → C:
{"type": "resubscribed", "resource_path": "stream/{sid}/topic/{tid2}/user/{uid}",
 "channels": ["stream:{sid}", "topic:{tid2}", "user:{uid}", "presence:all"]}

// C → S: viewing heartbeat + presence
{"type": "presence.heartbeat", "topic_id": "{tid2}"}
{"type": "presence", "status": "away"}
// S → C (presence:all):
{"type": "presence.updated", "user_id": "{uid}", "status": "away"}
// S → C (topic + stream):
{"type": "topic.presence.updated", "topic_id": "{tid2}",
 "viewers": [{"user_id": "{uid}", "name": "Ada", "email": "ada@example.com"}]}

// C → S: composer activity
{"type": "typing", "topic_id": "{tid2}", "stream_id": "{sid}", "is_typing": true}
// S → C (all channels of the sender's socket shape):
{"type": "typing", "is_typing": true, "user_id": "{uid}",
 "topic_id": "{tid2}", "stream_id": "{sid}"}

// REST: POST /api/messages {"topic_id": "{tid2}", "content": "hello"}
// S → C (topic + stream):
{"type": "message.created", "message_id": "{mid}", "topic_id": "{tid2}",
 "stream_id": "{sid}", "is_dm": false, "sender_id": "{uid}",
 "content": "hello", "is_first_message": false,
 "message": {"id": "{mid}", "content": "hello", "sender_id": "{uid}", "...": "..."}}

// REST: a notification is created for someone
// S → C (user:{uid}):
{"type": "notification.created", "notification_id": "{nid}", "user_id": "{uid}",
 "title": "Ada mentioned you", "body": "hello", "actor_id": "{uid}",
 "actor_name": "Ada", "notification_type": "mention",
 "resource_type": "topic", "resource_id": "{tid2}",
 "topic_id": "{tid2}", "stream_id": "{sid}"}
```

## Appendix B — Design notes (the tradeoffs)

- **Rich payloads over compactness.** Events carry the full entity (message
  payload with attachments, notification with actor) so clients patch without
  a refetch. Small self-hosted teams make the bandwidth trade an easy yes.
- **One socket over many.** One omni connection multiplexes all channels with
  in-band resubscription — no socket churn per navigation, no battery-draining
  fan of connections. The cost: reconnect windows drop publishes, which is why
  keepalive is aggressive (15 s/10 s) and catch-up refetches ride `connected`.
- **Events are hints, REST is truth.** With `history=0` there is no replay to
  reconcile; a client that misses an event is merely stale, never corrupted.
  This keeps servers trivially simple (no per-connection cursors, no seqnos).
- **Existence is a privilege.** `404` over `403` wherever a stranger could
  infer something; channels fail closed on lookup errors; personal channels
  are self-only. The realtime layer was once a free eavesdrop — the fail-closed
  batched authorizer is the fix, and its rules are normative here.
- **Casing is history, not malice.** Two DTO generations coexist; the table in
  §2.2 is the contract until a deliberate migration collapses them.

---

*This document describes the shipped protocol as of 2026-11-13. When behavior
in `omni_handler.py` / `websocket.ts` and this document disagree, fix the code
or the document — the disagreement is the bug. Protocol-affecting changes
append to the front matter's `updated` date and bump `version`.*
