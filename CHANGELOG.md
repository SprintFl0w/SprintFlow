# Changelog

All notable changes to SprintFlow are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [1.3.0] — 2026-12-18

### Added

**CodeMirror 6 markdown composer — every compose surface**
- All composers (chat, lobby, direct messages, message edit, task/stream/team
  descriptions) now edit through CodeMirror 6 with GFM syntax highlighting:
  headings, bold/italic, strikethrough, task lists and links style as you
  type, and fenced code blocks highlight for 130+ languages using the app's
  theme token palette.
- **Ctrl/Cmd+Enter** continues markdown structure — list, task (`- [ ]`) and
  quote markers carry to the next line (a blank marker line exits instead);
  **Backspace** right after markup removes it. **Enter always sends**;
  **Ctrl/Cmd+Shift+E** expands the composer in place to a 60vh writing
  surface. All autocompletes are preserved: `@user`/`@team`, `#stream`,
  `#Stream>Topic`, `>>message` and `/` slash commands.
- The in-place message editor gained the same treatment: preview/cancel/save
  moved under the input, Enter saves, Esc cancels.

**Attachments compose into the message body**
- Uploading a file splices its markdown reference into the draft at the
  caret: images embed inline, videos embed an inline player, other files
  stay links — so the sender chooses where media appears. The attachment
  tray keeps a compact pill per upload (icon, name, size) and every pill
  opens the full preview on click; nothing is attached "invisibly" anymore.

**Popups snap to the composer**
- The slash-command panel, the mention/reply pickers and the typing
  indicator now pop out ABOVE the compose box, anchored to its top edge,
  instead of overlapping it or pushing content around.

**One task inspector (board + chat)**
- The board's card-click details and the chat page's right dock are now the
  same panel — description (live editor), links, files, recordings and
  activity in one place. Width presets 500/600/800 plus a drag handle
  (440–880px), persisted per user.

**Education tooling**
- Lessons as a first-class board grouping with drag-to-file, class
  scheduling on topics, quiz builder with grade-at-close, attendance from
  call joins, course filters on the calendar and dashboard, and the
  recording pipeline (LiveKit SFU + egress worker) with playback on the
  lesson.

### Changed

- **Responsive medium-band layouts everywhere** — sidebars, panels, docks and
  the call dock squeeze the viewport long before it narrows; every surface
  now keys its layout ladders off the width it actually has (container
  queries) instead of the viewport. Taskboard rows collapse to one stable
  row per task with a hover toolbar; headers, stats and the sprint strip
  degrade gracefully.
- **Lobby** — auto-reply-to-last-thread is enable-only (Shift+R or the chip;
  a manual target pick takes control back), the "N new — jump to latest"
  pill rides the composer's real height and jumps instantly, and the lobby
  composer gained the full autocomplete set (`>>` reply picker included).

### Fixed

- The detail dock rendered BELOW the chat instead of beside it.
- Moderation: `/api/api` double-prefix 404s, camelCase bodies, stale call
  roster self-heals.
- Classroom work derivation starved dashboards for enrolled students.
- SSR-time localStorage access crashed the board's default grouping.
- Egress integration against livekit-server/egress v1.14 (four API
  corrections) — recordings, transcripts and attachments flow end to end.
- Login redirects preserve the `?next=` target across SSO round-trips.

### Timesheet (2026-12-14)

**Auto check-in on login / auto check-out on logout**
- Two new org switches in Admin → Settings → *Timesheet & checking* (both OFF
  by default — the clock still only starts on the member's own action until an
  org opts in): `auto_checkin_on_login` opens a member's work period as part of
  a successful sign-in (password, MFA, SSO — web and mobile) unless one is
  already open, recorded as `source="auto_login"`; `auto_checkout_on_logout`
  closes the open period on an explicit logout, recorded as
  `close_reason="auto_logout"`. Any logout closes it — a period left open on
  another device is ended too (the idle sweep stays the safety net).
- The hooks run best-effort inside the auth controllers: a timesheet failure
  can never fail a login/logout, and bots never check in.
- **Fixed:** web logout never called `/api/access/logout` — the refresh-token
  family stayed valid after "logout". The sidebar logout button now revokes the
  server session first (which is also what makes the auto check-out hook fire).

## [1.2.0] — 2026-12-12

**First production-ready release — go-to-market edition.** Seven brand-new
ambient frost themes (Eventide 🌅, Sunlit Shallows 🌊, Firefly Hollow 🪰,
Kaleido Drift 🪞, Silk Mesh 🪟, Rainfall Glass 🌧, Abyssal Glow 🪼) joined the
existing animated engine (WebGPU → WebGL2 → Canvas2D renderer chain, 30 fps
cap), the Hexcode brand set grew (Hexcode Duality ⬡, Hexcode Cherenkov ⬡),
and the marketing site gallery shipped with real
product screenshots in 10+ themes, ambient-theme demo videos, and photo
montages. Under the hood: user profile cards on every surface, direct nudge
rings, board bucket-switch drag + card-click inspector, ask-once check-in
prompts, Sprinty stop/resend + always-on-worker, edition templates
(vanilla/default/enterprise) and the org sprint gate. **Fixed:** signup,
forgot/reset-password, email verification and team invitations 500'd since
June 2026 — dead `app.emit` calls (listeners removed in 25d69949) raised
on every call; the emits are removed and the mailer dependency dropped.

### Added

**Sprinty ALWAYS runs on the SAQ worker — no in-process option (2026-12-07)**
- Removed the `SPRINTY_USE_WORKER` knob (`auto|always|off`) entirely —
  `AgentConfig` no longer carries `use_worker`, `.env` lost the var, and a
  stray env value can no longer re-introduce an in-process run. Both
  dispatchers (`dispatch_sprinty_mention` + `dispatch_custom_bot_mention`)
  ALWAYS enqueue on `background-tasks`; only an unreachable queue at
  dispatch time degrades to the legacy in-process task (outage resilience,
  seed-if-missing so stop/resend stay blind-proof) — that is failure
  handling, not configuration.

**Sprinty flow control — Stop + Resend (2026-12-07)**
- `POST /api/bots/sprinty/runs/stop` (`{"topic_id"}` or `{"job_id"}`) —
  cooperative cancellation: a redis flag (`sprinty:cancel:{job_id}`, TTL 1h)
  the agent loop polls before each LLM round and each tool call (works
  cross-process for the SAQ worker path AND the in-process fallback). A
  stopped run raises `SprintyCancelled`, posts NO reply, and records a new
  terminal status `stopped` (distinct from `failed`) — plus a final gate
  before `_post_reply` so a stop landing during the last LLM round still
  withholds the answer. `request_stop` refuses to touch already-terminal
  runs (their recorded status is never corrupted back to `stopping`).
- `POST /api/bots/sprinty/runs/resend` (`{"topic_id"}` or `{"job_id"}`) —
  re-dispatches the ORIGINAL request (content, triggering message,
  asked-from stream, custom bot — recorded on the run hash by
  `create_run`) as a NEW run without writing a duplicate user message.
  Both endpoints are requester/superuser-only and topic-access-gated
  (shared `authorize_topic_access`, strangers get 403/404 per house
  style); every run now also carries a job id on the in-process fallback
  path so stop/resend work there too.
- Frontend: the Sprinty typing pill (ChatBox, call thread, AskSprinty)
  gains a Stop button while a run is live, and a "Sprinty was stopped /
  couldn't finish — Resend" row appears for `stopped`/`failed` runs;
  `watchSprintyRuns` treats `stopping` as active (polls until terminal)
  and the `ChatTypingStore` tracks the live run id + last terminal run,
  scoped per topic so finished-run rows never leak across switches.

**Mobile CI/CD — Android APK pipeline (`.gitea/workflows/mobile-apk.yml`)**
- Gitea Actions workflow that builds the `sprintflowCapacitor` shell into
  installable APKs on the instance's shared runner: writes
  `frontend/.env.mobile` (public values from secrets, defaults to
  production), builds the SPA in `mobile` mode, `bun run sync:android`,
  Gradle assemble, sha256 + artifact upload. Triggered by
  `workflow_dispatch` (variant `debug`/`release`/`both`, a `server_url`
  input that points the APK at any server origin — `/api` + `wss://…/ws`
  derived, server slug in the artifact filenames — and version overrides)
  and `v*` tag pushes (release build, versionName from the tag, versionCode
  = commit count).
- **Runner-safe toolchain install — no `tar -x` on the runner** (root cause
  strace-verified 2026-11-13): the sprintflow runner container hosts kernel
  5.4 (no `openat2`) while Ubuntu 24.04's GNU tar 1.35 extracts through
  `openat2`, so every `tar -x` dies with "Function not implemented" —
  `setup-node`/`setup-java`/`actions/cache` all extract via tar and are
  therefore absent from the pipeline. The JDK 21 unpacks via python3
  tarfile, the Android SDK via unzip, and the job runs on
  `runs-on: sprintflow-host` (a docker-mode runner round-robins on the
  generic `ubuntu-latest` label) where `$HOME` persists between runs, so
  skip-if-exists guards replace actions/cache. The web build + `cap sync`
  run under bun (it shims the `node` binary for package scripts — verified
  with node absent from PATH); `build:mobile` no longer shells out to npm;
  `sprintflowCapacitor` gets a `sync:android` script and a committed
  `bun.lock` (migrated from `package-lock.json` — same pins) so CI
  installs are frozen.
- Tag builds attach the APKs to a **Gitea release** (prerelease flag for
  `-rc`/`-beta`/`-alpha`); the release upload uses `APK_RELEASE_TOKEN` (or
  the automatic `GITHUB_TOKEN`) and skips with a warning when absent.
- **Optional release signing via secrets** (`APK_KEYSTORE_BASE64` +
  passwords/alias): `android/app/build.gradle` now reads
  `APK_KEYSTORE_FILE`/`APK_KEYSTORE_PASSWORD`/`APK_KEY_ALIAS`/
  `APK_KEY_PASSWORD` from the env and signs the release build; without
  them it behaves exactly as before (unsigned release). Keystores are
  gitignored under `android/app/`.
- Debug APKs stay **signature-stable** across CI runs via a cached CI debug
  keystore, so testers can upgrade without uninstalling. Gradle + Android
  SDK + bun caches keep repeat builds fast.

**Ion Stream ambient theme**
- New frost + animated theme (Settings → Appearance → Frost & Glass):
  three undulating streams of ionized plasma — ion cyan, indigo and
  violet — with traveling ion packets, streaming ion motes and faint
  ionization sparks over deep-space frost. A new `ion` scene in the
  ambient engine: the GLSL (WebGL2), WGSL (WebGPU) and Canvas2D
  renderers share the lane math (streamlines at 28% / 50% / 72% of the
  height), `cssFilter: false` (all glow is baked into the shader math)
  and the 30 fps cap is unchanged.

**Cherenkov Pond ambient theme**
- New frost + animated theme (Settings → Appearance → Frost & Glass):
  the reactor cooling pool at night — an electric-blue Cherenkov glow
  pool with a hotter core under concentric ripples that widen and fade
  as they spread from three emitters (the pool, a fixed drop, a
  drifting drop), over a warped watery surface: crossing wave trains
  refract the pool light and ripple radii and their sharp crests catch
  the light, plus a moving surface sheen and mist motes over deep
  water. A new `cherenkov` scene in the ambient engine: the GLSL
  (WebGL2), WGSL (WebGPU) and Canvas2D renderers share the emitter /
  ripple / wave math, `cssFilter: false`, 30 fps cap unchanged.

**Photon Duality ambient theme**
- New frost + animated theme (Settings → Appearance → Frost & Glass):
  wave-particle duality — yellow and blue photons drift over a
  near-black field, each on its own slow cycle between a collapsed
  localized point and a spread standing-wave packet (particles become
  waves, waves become particles): the CPU motion model writes the morph
  (radius + alpha) and the GLSL / WGSL / Canvas2D renderers draw the
  photon core plus crest-only wave fringes from it. `cssFilter: false`,
  30 fps cap unchanged.

**Hexcode brand variants + pacing pass**
- **Hexcode Cherenkov ⬡** and **Hexcode Duality ⬡** (Settings →
  Appearance → Frost & Glass): brand variants of the two living
  pool/photon themes — the mark's own palette, electric red `#e53935`
  lead with electric blue `#1e88e5` center. The pond's red ripple
  structure radiates from a blue hot core with red/blue mist; the
  duality photons wear red and blue. Same scenes, new palettes
  (`styles/themes/obsidian-variants.css`).
- **Pacing pass** on Cherenkov Pond + Photon Duality (user feedback:
  "too fast, about half the speed and more smoothness"): every
  temporal rate halved — ring expansion (~22s lifecycle), wave trains,
  surface sheen, drifting drop, duality cycle (~18s), crest travel and
  mote drift — in the GLSL, WGSL and Canvas2D renderers alike; ripple
  rings gained a birth fade (`smoothstep` at the emitter) so they
  emerge instead of popping at full brightness.

### Removed

**Theme catalog prune (user mandate)**
- Removed the six experimental scene types and their ten themes
  (petal / rain / meteor / fireworks / fireflies / moonsea scenes —
  Sakura Drift (Light), First Snow, April Showers, Meteor Shower, New
  Year Fireworks, Fireflies, Moonlit Sea, Rose Nebula, Witching Hour,
  Hearth Glow), along with the palette generator that emitted them.
- Removed the Warhammer 40K theme set for copyright hygiene: the two
  surviving deep-space scenes remain under neutral sci-fi titles —
  **Void Tempest** (the warp vortex, formerly Immaterium) and **Astral
  Beacon** (the golden light column, formerly Golden Throne) — in a
  new "SciFi" category.
- Removed the experimental Neon Glass theme and its category.
- Harness note: `ambient-engine-check.tmp.mjs` still samples the
  canvas at 4-px steps (the old 4000-point lattice undersampled thin
  scenes to exactly zero).

### Fixed

**Performance — str-pk `session.get()` identity-map misses (lobby send ~600ms)**
- Every `session.get(Model, str_pk)` missed the identity map (keyed on the
  column-native UUID) and re-ran the model's whole `selectin` cascade —
  measured at 11 statements per `get(Topic, str)`, re-paid on every repeat
  get in the same request. A lobby message POST ran **76 statements**
  (prod p50 130-270ms with spikes to ~660ms).
- Hot-path gets now coerce to the column-native UUID
  (`app/lib/utils/pk.py::coerce_pk`): `MessageService._get_topic` + the
  lobby-gate author + the post-insert topic get, `policy._stream_of`,
  `NotificationService.notify`, and the read-state controller/service.
  Measured: POST **76 → 16 statements**, `MessageService.create` 19.8ms →
  2.0ms, POST p50 38 → 14ms locally; read-marks 40 → 14 statements.

## [1.1.0-RC-1] — 2026-10-26

Release candidate — the meeting overhaul and read-only lobbies.

### Added

**Meeting overhaul (calls)**
- **"📞 Meeting call started" channel announcements**: the join that
  starts a call has Sprinty post into the meeting place's channel (topic
  or stream lobby) — by whom, with a click-to-join link
  (`?call=meeting` auto-join). The message anchors the meeting thread
  (`message.meta` JSONB + partial index); every join response and
  `call.active` event carries the id, so starter, late joiners and
  reconnects all reply in-thread.
- **Maximized meeting view**: big active-speaker avatar that switches
  with the conversation (LiveKit `ActiveSpeakersChanged`), the meeting
  thread in the middle (your last message as a pinned hero + all
  `>>ref` replies), and a compose box that defaults to
  `>>{shortId}`-replies to the meeting message — sent straight to the
  channel, live anywhere in the app (one in-band omni resubscribe).
- **Doodles**: multiplayer whiteboard + screen-share annotation over
  LiveKit data tracks (`sf-doodle`) — pen/highlighter/eraser, undo,
  clear, drawing hints; strokes are normalized so every client scales
  them, capped at 2000 and wiped when the call ends. The standalone
  board opens from the dock's ✏️ button; the "Annotate" chip arms
  drawing over the shared screen (and the fullscreen zoom).
- **Media share**: stream local video/audio/image/HTML docs to everyone
  WITHOUT screen sharing — published as named `sf-media` tracks that
  ride the existing stage; the presenter controls play/pause/seek/
  rate/volume and switches playlist tracks; viewers see a live
  status strip. PDF is refused with a clear message until page
  rendering ships (no pdf.js dependency added).

**Streams**
- **Read-only lobby**: per-stream broadcast mode — the lobby's
  topic/status activity feed keeps flowing exactly as usual, but the
  chatbox is disabled and direct posts are refused with a readable 403.
  The stream owner, team admins, superusers and system bots
  (announcements, transcripts, webhooks) can still post; scheduled
  sends into a since-read-only lobby fail with the same reason. Managed
  from the stream modals or via Sprinty; the lobby composer disables
  live when the switch flips.

**2 new database migrations** (applied by the deploy's
`app database upgrade`).

## [1.0.0] — 2026-10-19

First stable release.

767 commits since [v0.8.0] (2026-09-22) — 567 non-merge — by Phyo Arkar Lwin,
The SprintFlow team. Ships **29 new database
migrations** (applied automatically by the deploy pipeline's
`app database upgrade`).

### Added

**Calls & meetings (self-hosted LiveKit)**
- Call buttons on every surface — sprint topic headers, Stream Lobby, DMs —
  with a single MEETING mode (mic + camera + screen share) and the legacy
  voice mode kept for old invite links.
- The floating CallDock: camera tiles (true 16:9 frames), maximized theater
  with a collapsible participant roster, live-transcription panel, timer,
  copy-invite links (`?call=`), and multi-call awareness — every live call is
  listed with Join-to-switch while you are on one.
- 👑 superuser oversight toggle: `GET /api/calls/active?view=all` shows every
  live room on the server, with DM peer anonymity preserved; regular users are
  clamped to their own scope.
- END MEETING: hang up for everyone (LiveKit DeleteRoom) — caller or
  superuser only, two-stage confirm in the dock.
- RAIDCALL: a pure SprintFlow ring to every stream participant that needs no
  media server (`POST /api/calls/stream/{id}/raid`), used as the fallback
  button when LiveKit is not configured; long-press on the lobby camera
  button raids too.
- Call sounds: ringback at the caller, ring at the callee, stop-on-join;
  blink indicators on sidebar topic rows; joinable ongoing-call list grouped
  in the notification bar; boot ring for returning users.
- AI noise suppression (DeepFilterNet) with a dock toggle.
- `/api/calls/active` is filtered by stream access — private and
  team-restricted rooms no longer leak to the bell.

**Voice → task pipeline**
- Live transcription during topic and DM calls: blinking REC pill, live
  subtitle panel fed by `transcript.appended`, meeting transcripts filed as
  docs, end-of-meeting summary + action items via SAQ + LLM.
- External `sf-transcriber` worker (LiveKit Agents + Parakeet STT,
  `deploy/voice/`) — every join token dispatches it into the room
  automatically. Lobby calls are never transcribed (product decision).

**Sprinty — the agentic bot**
- 10× input/output context limits; session resume — pick any past Sprinty
  conversation and continue it.
- Danger zone tools: external web (curl-style), agent-browser, skills, and
  schedule tools, all governed from web settings.
- Hard DM privacy scope: `dm_context` only in DM runs.
- `sprinty_readonly` least-privilege database grants (F1/F2 audit).

**Scheduling**
- Scheduled messages and scheduled agent jobs on an SAQ sweep: one row per
  schedule, daily/weekly/weekdays/monthly recurrence re-armed from the
  original slot (late deliveries never shift the clock), FOR UPDATE SKIP
  LOCKED claiming + stall recovery.
- `/schedule` slash command and a schedule-send composer popover; Sprinty
  can queue sends on your behalf. Master switch (`allow_scheduling`) gates
  creation and runs.

**Direct messages**
- Slack-style lifecycle: close (hides until the next message), delete for
  me (sticky tombstone), delete for everyone (hard delete + `dm.deleted`).
- Per-thread activity feed in the right sidebar DM panel.
- Per-family DM sound (`dm.message` on the personal channel — DM traffic
  never rides stream channels).
- Policy switches: team admins can disable DMs per team, superusers
  org-wide (`PATCH /api/admin/settings`) — opening and posting are gated,
  reading is never revoked. Clients read the same value via
  `GET /api/dms/policy`.
- Dangling-peer repair migration and the DM self-assign corruption fix
  (DM threads can no longer be edited as tasks).

**Sprint lifecycle**
- End-of-sprint sweep: bell announcement T-1 day, auto-close T+1 day with
  points payout, unfinished topics carry over, and the next PLANNED sprint
  (or a fresh same-interval one) starts automatically.

**Task board**
- Full board overhaul (phases 1+2): single task-board container, tight row
  gaps, flat cards, progress grouping + progress-first rows, opaque capture
  bar, featured pager strip with group search and unread sort, scope-doc
  unread badges on the board + sprint strip.

**Chat & messaging**
- 4chan-style reply references with quotes, `#shortId` backlinks with a
  guaranteed map back to full ids, and more quick keys.
- Edit and delete your own messages in place; send waits for uploads.
- Quick mentions everywhere + DM presence dots; `> ` after an inserted
  mention no longer re-opens the picker.
- Cross-references between chatbox messages; strict and space-tolerant
  operator syntax for filters (`seen:yes|no`, `due:`, …) on client and
  server, with the unread badge driving the filter as a lens.

**Streams, sidebar & navigation**
- The bare stream route IS the Lobby (`?view=lobby` dropped,
  `?view=tasks` remembered); the Reading Room aggregates everything
  readable in the stream.
- Sidebar: per-stream unread lens, FLIP-animated move-to-top + synced
  scroll glide, selectable open behavior, collapsible active tree, stream
  ⋮ menu, per-row pin/mute menu, archived streams hidden, composite topic
  badge (status emoji + progress border + priority color), sprint rows
  with unread badges and a SPRINTS caption.
- Personal stream mute (hide from your own sidebar; searchable, un-mutable);
  lock glyphs cover private AND team-restricted streams.
- Grouped member roster with per-UUID avatar and stream-icon colors;
  unique initials-avatar palette everywhere.

**Timesheet & attendance**
- Attendance rework with auto check-in duties, idle detection, a day
  divider powered by the opening stamp, duty-log infinite scroll, points
  card pinned to the calendar; payroll attach-dialog and salary collapse
  fixes.

**Notifications & sounds**
- One button per family in the top bar (@ mentions / bell / calls) sharing
  a single popover; per-category unread badges.
- Per-family sound cues (mention, assignment, sprint started, stream added,
  DM, generic) with a picker in settings; message and call pings stay
  silent where a second cue would double-ring.

**Themes & visual identity**
- Ambient background engine: WebGPU/WebGL2 + Canvas2D renderer families with
  a theme registry — Star Field, SprintFlow Flow (compact slanted trench),
  Aurora Frost, orbital links, data-flow signals, Spice
  Flow and Warhammer 40K sets, plus static glass variants of every animated
  theme.
- Reusable dialog-based Select/Combo, themed scrollbars, top-layer modal
  dialogs with opaque popups, external links in a new tab, settings fonts
  (Oxygen Mono, Iosevka Mono), new bolt-S orbit logo.
- The date-chip contract: every rendered date/time chip reveals the full
  ISO datetime on hover.

**Enterprise**
- SSO via Authentik and Casdoor (OIDC) with the legacy callback alias
  registered; enterprise flow with tabbed team status.
- Zulip-compatible webhook integrations and Gitea webhooks with
  repo/branch/commit topic format, PR links, and merged-PR auto-close;
  per-stream read-all.

**Admin & platform**
- Persistent app shell/chrome on profile and admin pages; users table at
  full width with sticky header and mobile-responsive filters; AdminPulse
  dashboard card.
- Attachment storage moved to silo (S3-compatible object storage) with an
  idempotent deploy bootstrap; `storage/` is never rsync-deleted.
- PWA push-notification test button.

### Performance

- Killed the ORM `selectin` cascades that made every entity query drag full
  histories — the "lobby hangs with many messages" root cause (a 50-message
  chat page went 95 queries → 2; the bell dropdown 231 → 2).
- Read receipts roll up for the whole audience in one query; mark-read is a
  single `INSERT .. ON CONFLICT` monotonic watermark that only broadcasts
  when it moves.
- Per-worker auth-user cache (10s TTL, invalidated on mutations) replaced
  four SELECTs per request; partial index on unread notifications.
- 30- and 100-concurrent-user load-probe verified: participants 214ms →
  10ms p50 at 30 users; 4 workers × small pools halved the tail vs 2
  workers × big pools. Production defaults to `WEB_CONCURRENCY=4` with
  pools sized to ≤ ~70% of `max_connections`.
- Frontend: shared Dialog shell + UI atoms (net −1,704 lines), slim hljs
  build, O(n) short-id maps, memoized markdown rendering, coalesced
  topics/participants/notification fetches, deduped boot requests.

### Security

- Every omni WebSocket channel is authorized now (streams by access,
  topics by participation, `user:{id}` self-only), batched and fail-closed;
  sockets subscribe before `connection.established`.
- DM privacy model: the hidden host stream resolves for participants but is
  never listed; strangers get 404 (not 403) on every DM-adjacent surface.
- CI stripped to frontend-only — CI jobs must never touch host databases;
  the deploy pipeline self-heals the DB role password.
- Gitea Actions deploys keep production CI/CD-only (no SSH/LXC).

### Fixed

- Every call join 500ing (CallSession schema missing
  `transcription_enabled`); joins never fail silently; ringing stops once
  you answer.
- The realtime outage trifecta: Caddy streaming config for `/ws/*`
  (zero buffering), valkey channels backend required for multi-worker
  (in-memory drops publishes across processes), and the shared
  WebsocketListener instance that starved every socket but the last.
- Omni sockets answer client pings — reconnect churn no longer eats
  publishes into unsubscribe windows.
- External links open in a new tab; edit-composer cursor jump; send
  blocked until uploads finish; DM date divider repeated on every message.
- A dev DB behind on migrations made message POSTs 500 — run
  `app database upgrade` before probing.

### Upgrade notes

- 29 new migrations; the deploy pipeline runs `app database upgrade`
  automatically. For local environments: `app database upgrade`.
- The backend and frontend versions now move together (both 1.0.0,
  managed by `bump-my-version` in `backend/pyproject.toml`).
- Multi-worker production REQUIRES `SPRINTFLOW_CHANNELS_MODE=prod` +
  `REDIS_URL` — in-memory channels drop publishes across processes.

### Full commit log

<details>
<summary>All 767 commits since v0.8.0 (click to expand)</summary>

- d937d9d feat(ui): date-chip contract everywhere — hover reveals the full ISO datetime
- 978c64c Merge feature/reading-room-aggregate: reading room aggregates everything readable
- 47d8010 Merge feature/sprinty-scheduler-web-tools: keep ?view=tasks + remembered surface
- 9a04979 fix(routing): keep ?view=tasks + restore the remembered stream surface
- b13c9d3 Merge feature/sprinty-scheduler-web-tools: bare stream route opens the Lobby
- a41f36a feat(reading-room): aggregate everything readable in the stream
- deaeed1 feat(routing): the bare stream route IS the Lobby — ?view=lobby dropped
- 02be8fa Merge feature/sprinty-scheduler-web-tools: Sprinty session resume
- 56e4fc0 feat(sessions): resume support — pick any past Sprinty conversation and continue it
- a653cde Merge feature/sprinty-scheduler-web-tools: /schedule slash command
- 0fd32eb feat(slash): /schedule — queue a send from any composer
- f79e51f Merge feature/sprinty-scheduler-web-tools: scheduled messaging (SAQ), Sprinty schedule tools, danger zone (web/browser), skills
- 252de78 feat(web): schedule-send composer UI + Sprinty danger-zone settings
- 52e74b9 feat(agent): danger zone — external web (curl-style), agent-browser, skills, schedule tools
- cb47737 feat(scheduling): scheduled messages + scheduled agent jobs on an SAQ sweep
- 2a2a907 feat(agent): DM privacy scope — dm_context only in DM runs + hard privacy rule
- f12b14d fix(mentions): > after an inserted stream mention opens its topic picker
- 8d5b15a feat(mentions): quick mentions everywhere + DM presence dots
- a61ab00 feat(board): scope-doc unread badges on the board + sprint strip
- 17c8eb9 feat(sidebar): unread badges on sprint rows + SPRINTS caption
- 80dc6c7 fix(sidebar): stream-name toggle on topic/lobby routes; fly duration up to the 300ms cap
- 3658f07 merge: strict operator syntax — no space after the colon
- 39a4e65 fix(filters): STRICT operator syntax — no space after the colon
- dfbff14 fix(sidebar): built-in Svelte transitions only; name-click toggles again; smooth big trees
- 2ca1da4 merge: space-tolerant filter operators (zero-results fix)
- 35d46d2 fix(filters): space after the colon — every operator, client + server
- 59bba40 fix(sidebar): restore open/close animations — tree slide + animated rail collapse
- 5779f27 feat(topbar,sidebar): Home glyph in the TopBar; stream pin/mute move into a per-row ⋯ menu
- 9c5d3d1 feat(sidebar): STREAMS header tools collapse into one vertical ⋮ menu
- 6037ba5 revert(topbar): restore ☰ = go home — the streams dropdown was not what the user asked for
- a09ec67 merge: DM lifecycle (close/delete/activity + DM right panel), board column alignment, ☰ streams menu, stream-name solo-accordion, palette stacking fix
- 7c0ce4a fix(dms): boot-safe delete route + reserved-param rename; session-aware reopen; verify harness
- df8a05c feat(dms,sidebar,board): DM close/delete/activity + DM right panel; board column alignment; ☰ streams menu; stream-name solo-accordion
- 5f26fa6 merge: per-stream sidebar unread lens + notification deep links land on the topic view
- ed7e1b4 fix(sidebar,notifications): per-stream unread lens; noti deep links land on the topic view
- 208dfaa feat(profile): duty-log infinite scroll pane, points card pinned to the calendar
- 5e839b3 feat(sprints): end-of-sprint sweep — announce T-1d, auto-close T+1d, roll next
- 321d3a7 merge: seen: space tolerance + unread badge drives the filter
- 5ffc1c4 fix(filters): seen: tolerates a space; strip unread badge drives the filter
- 1ba856c merge: seen:yes|no filter operator + sidebar unread lens
- ae7900c feat(filters): seen:yes|no operator + sidebar unread lens
- 2135303 merge: unread badge → unread-only board lens
- 3fb322b feat(board): unread badge becomes an unread-only lens
- a19f96f feat(profile): dashboard-parity timesheet tiles + check-in control
- 20523b7 fix(timesheet): profile sheet reads the same numbers as the dashboard
- d673354 fix(chat): crossref popup is OPAQUE — joins the frost opaque-popup rule
- 0c1b301 merge: taskboard featured pager strip — group search, real navigator, unread sort
- 5cc0b8e feat(board): featured pager strip — group search, real pager navigator, unread sort
- 168a4da merge: chatbox cross-refs + big-dims caps + sidebar deep-link sync
- 77ea4bc fix(sidebar): sync FULLY with the current route — deep links reveal the topic
- 50e34fb fix(chat): cap image dimensions — big-dims test verdict
- d052059 feat(chat): cross-ref backlinks, ref-hover previews, mixed-attachment file thumbnails
- 312a22e merge: settings fonts — Oxygen Mono + Iosevka Mono
- 4479817 feat(settings): Oxygen Mono + Iosevka Mono UI font options
- 0d02e83 merge: taskboard overhaul — phases 1+2
- 466e9c4 feat(tags): board UI wiring — chips on cards, capture-bar parsing, tag: filters
- 6907118 fix(bots): include the CustomBot model file
- d3a438d docs: taskboard phase-2 conventions (sprint names, tags, agent config, custom bots)
- 19bf953 feat(admin): /admin/bots management page for custom GenAI bots
- 5361de8 feat(bots): custom GenAI bots — own model, prompt and tool lists
- 20798c3 feat(admin): runtime Sprinty model configuration + tool governance
- dc1eea9 feat(tags): task tagging — names in, chips out, filterable by tag
- 1ca2f8d feat(sprints): default sprint name to 'Sprint <start> - <end>'
- 24d06da docs(agents): taskboard overhaul conventions + board/omnibox e2e scripts
- e36dadc feat(search,sprinty): default scope to the place you are in
- 3772c75 feat(sprints): SprintStrip becomes the sprint planner
- f00b711 feat(board): replace Load-more with per-group page numbers + planning actions
- ef0ca58 feat(api-client): group-page fetches, sprint planning calls, ask context
- e8fb35f fix(topics,sprints): e2e-driven corrections to the overhaul surface
- 4680add feat(sprinty): asked-from stream context for DM dispatches
- f1ef1b2 feat(sprints): sprint planning — plan next sprints, edit, activate, delete
- ee0c11b feat(topics): list endpoint gains sprint/multi-status/progress/id filters
- df48cfe chore: branch point for taskboard overhaul
- 1bf57ff feat(board): capture bar gains a Task ⇄ Sprinty destination switch
- 62159af feat(commands): grouped slash-command menu + /ask straight into the Sprinty DM
- 70229ce fix(sidebar): clicking the currently opened stream toggles its topic tree
- d165d34 feat(media): cache uploaded images/videos in a service-worker Cache API store
- 79aed26 fix(theme): Codex quotes move to a DOM overlay — real text on every backend
- 8dae191 fix(theme): Ultramarines GPU emblem completes + quotes surface
- d2d6e98 fix(sidebar): stream unread badges include the lobby + '?' pill on See-more
- c7fc828 feat(theme): Ultramarines scene redrawn — the official insignia in 3D gold
- b88d519 fix(theme): Fortress strikes the NEAR face at the upper middle of Cadia
- cb93ec4 feat(theme): Fortress approaches in 3D — looms from the camera, recedes into Cadia
- 6cb0053 feat(theme): Cadian Stands strike cycle — fortress dives, fissure breathes and parts
- b7efea1 feat(theme): Cadia burns and fires back — flames, molten core, surface guns
- b195723 feat(theme): Ultramarines sigil reworked — 3D glowing gold omega + flying quotes
- d104c04 feat(theme): Blackstone Fortress slams into Cadia — smaller + impact debris
- ade519b feat(theme): rework Cadia scene per references + Ultramarines sigil
- b11ccb6 feat(theme): animate Cadian Stands, Cogitator Amber, Ultramarines — 3 new scenes
- 003dd55 fix(settings): render theme categories dynamically — WH40K section was invisible
- 60f0ea6 merge: Spice Flow + Warhammer 40K theme sets
- 423ce92 feat(theme): Warhammer 40K set — 5 authored animated scenes + 3 classic themes
- 45ad08e feat(theme): add Spice Flow — animated DUNE-inspired eclipse theme
- c47178f fix(sidebar): Lobby unread badge wears the shared accent UnreadBadge pill
- 1c0b26b fix(chat): date divider renders once per calendar day, never per message
- ea0b479 fix(chat): message payloads carry attachments — uploads no longer go blank
- fb30f18 fix(composer): staged attachments send without a draft — Enter AND click
- d36b046 fix(avatars): flex-shrink 0 on the avatar wrapper — no more ovals
- 1d9b07c fix(avatars): size the wrapper from the size prop — no more giant blanks
- b9903ac fix(ui): declare the radius tokens — they were never defined at runtime
- 7ff1aa4 style(avatars): drop message avatars to a 30px square slot
- 0cb83a8 fix(avatars): force a square slot so the clip circle never elongates
- 0bf6cda fix(calls): keep DM meetings silent for admins/SUs; stop re-ringing deliberate leavers
- 2d4d258 fix: elongated avatars
- 268f8d0 feat(theme): avatar glow for lava-lamp
- 75257d7 fix(avatars): decouple image avatars from global/theme .avatar rules
- 1f1fc9e fix(avatars): disable the accent backdrop on message avatars (user report)
- 6f69a0a fix(avatars): zoom-crop baked-in decorative rings out of avatar art
- 378b941 fix(send): Enter during an in-flight upload sends WITH the attachment
- f10e4e0 refactor(calls): ONE desktop popup per call/raid — call-join owns the OS surface
- 2d84b62 fix(notifications): server call_raid row no longer double-pops the raid popup
- c5316b7 Merge branch 'master' into feature/desktop-notifications-silent-killer
- 072e064 fix(chatbox): frozen attachments lose the eternal pending box; avatars lose the backdrop disc
- ae2d34f feat(notifications): desktop popups for messages/DMs/calls/raids + WS reconnect never gives up
- a0984aa Merge remote-tracking branch 'origin/master' into feature/desktop-notifications-silent-killer
- d32b2e7 fix(chatbox): frozen attachments lose the eternal pending box; avatars lose the backdrop disc
- 9bb6c8f Merge pull request 'Feat: adding test button for native push notification' (#135) from feature/pwa-push-notification into master
- d9662d4 Feat: adding test button for native push notification
- b6b02db fix(avatars): commit the frontend motion-prefs fixes that missed the last push
- 7778f6c ops(capacity): 4 granian workers as prod default + 100-user pool profile
- 9c36835 fix(server): prewarm_db_pool respects configured pool size
- c779da0 fix(avatars): motion prefs honored on EVERY avatar surface + grace-window delete
- be97eb2 perf(concurrency): fix 30-user latency storm on hot REST endpoints
- 9e05fa4 ci(deploy): make the avatar WebP backfill non-fatal + retrigger pipeline
- 75a7dbc fix(avatars): convert GIF avatars to WebP + paint frozen canvases
- 097a768 Merge remote-tracking branch 'origin/master'
- 893d120 feat(media): video→WebM conversion runs in-browser via WASM ffmpeg
- 7742795 feat(motion): real-app animated-media e2e + session avatar normalization
- d8e4e2e fix(animated-webp): verified container assembly against Chrome's demuxer
- 921c4c8 docs: animated-media/motion-preference conventions; ReadingRoom 150MB copy
- dae0f32 feat(motion): animated-media preferences, avatar loop-pause, shy chat media, browser gif->webp conversion
- 0929b19 feat(attachments): 150MB cap, animation metadata probe, webm mime sniff, ffmpeg convert endpoint
- 2177f29 Merge pull request 'feat: new branch + update from pwa' (#134) from feature/new-pwa into master
- 26dd11d feat: new branch + update from pwa
- 3718b6d refactor(composer): description composers reuse the chat upload pipeline
- 11013db fix(ui): priority colors = the exact emoji circle colors
- 32e555e fix(ui): task dropdown + sidebar badge review fixes
- 9ca6bba fix(lobby): composer focus across send, typing pills, topic chips open topics
- de8b02f feat(descriptions): image + file upload in every description composer
- 78716ba feat(notes-ui): /notes command, NOTES groups, Note to Self, note-aware chrome
- c38d1b6 Merge remote-tracking branch 'origin/master' into feature/note-topics
- 9e4db6b feat(notes): backend core — note topic type, self-note thread, guards, conversion
- df31b37 Merge pull request 'fix: improve Safari LiveKit call audio and notifications' (#132) from fix/safari-mac-notification-audio into master
- c8f9c31 fix: improve Safari LiveKit call audio and notifications
- c4735b0 Merge pull request 'fix: improve desktop notification content and Safari call alerts' (#131) from fix/safari-mac-notification-audio into master
- 69e26ad fix: improve desktop notification content and Safari call alerts
- a1a7dfe Merge pull request 'Fix/safari mac notification audio' (#130) from fix/safari-mac-notification-audio into master
- 6010261 fix: resolve Safari audio context typecheck
- 9250893 fix: improve Safari notification sound handling
- 86d3ec9 feat(notifications): Open action + deep-link URL on desktop popups
- 73f4e04 refactor(slash+agent): every remaining status/progress surface obeys the matrix
- 85b0d3a fix(slash): /progress and /status obey the linked-transition matrix
- 9d88282 style(sidebar): badge shape default back to circle (user final ruling)
- 046eade Merge branch 'refactor/modularize-and-typecheck': full modularization + type/lint clean + realtime UX
- 679a2d6 chore: remove scratch hot-board check script
- 697b41b feat(notifications): desktop popups for every family + favicon flash + denied guidance
- cb0a925 feat(topics+ux): two more link rulings + flashing tab title on notifications
- 14f83d5 test(e2e): fix square-badge assertion (missing return) + square default
- d6ee511 feat(sidebar+dashboard): badge-shape setting; composite badge in MyWork; gap revert
- 0b7b176 style(sidebar): topic badge dash thickness 3 → 2px
- e969e97 style(sidebar): +1px icon-to-border gap; square progress borders by default
- 3d13afe fix(ui): unread badges all wear the accent — never the status hue
- 010b7e9 feat(topics): linked status ⇄ progress transitions (user-approved matrix)
- 5a0a900 feat(ux): hot-sort interaction hold + FLIP animations
- 528b4e8 feat(board+sidebar): unread on section headers & cards; Hot sorting on the board
- 3ea7870 feat(sidebar): Hot sort + one-row surface toggles with unread badges; cache-audit fixes
- 9bf7b13 fix(sidebar): unread badges — read-state writes invalidate the list cache
- 67ef031 fix(sidebar): realtime progress badge — stop stale refetch rollback
- c780ad6 fix(badge-preview): type the shape loop as BadgeShape union
- fcd915c Merge branch 'feature/sidebar-topic-status-badge': composite topic badge (status emoji + progress border + priority color)
- 21b5ba6 docs(sidebar): badge design review artifacts + /badge-preview sheet
- a7a5708 chore(backend): ruff zero — final test-file fixes + repo-wide format
- 776d683 refactor(backend): remaining domains mypy → 0 (full app, 391 files), ruff scope clean
- 961d562 refactor(backend): bots+sprints+topics+streams mypy 135 → 0, ruff 80 → 0
- 538de02 refactor(backend): lib+realtime+webhooks mypy 149 → 0, ruff 108 → 0
- 9c9ccdc feat(sidebar): dashed 4×25% progress border, pure CSS, roomier cell
- 0da7977 refactor(messages): domain mypy 183 → 0, ruff clean, zero behavior change
- 79ba8c4 feat(sidebar): composite topic badge — status emoji + progress border + priority color
- 90da595 refactor: ImageCropModal 1029 → 734 + ReadingRoom 1024 → 589
- ef5a4cc refactor(lobby): LobbyFeed 1480 → 870 — interactions/scroll/activity split
- afe3c07 refactor(admin): modularize payroll page 1168 → 799
- eecb531 refactor(task): modularize TaskCard 1251 → 784
- 015d33c refactor(admin): modularize admin users page 1405 → 534
- dcf1cb8 refactor(lobby): phase 4 script diet — StreamLobby 1185 → 358
- 5ceba31 refactor(engine): modularize ambient-background 2287 → 50-line barrel
- de6b018 refactor(topic): TopicHeader 1790 → 797 — phase 2 extractions
- ecee533 refactor(panel): modularize UserListPanel 1735 → 526
- 132d53a refactor(stream): modularize the stream route page 2299 → 938
- 6f54b32 refactor(lobby): StreamLobby 3435 → 1185 across three extraction phases
- 1fc968a refactor(topic): TopicHeader modularization phase 1 (2023 → 1790)
- 0821d05 refactor(topbar): finish modularization — regression fix + omnibox split
- 19de3cf refactor(topbar): modularize TopBar.svelte 2480 → ~522 lines
- 73b1289 refactor(bots): modularize agent tools.py (3887) into a tools/ package
- eb43eff docs(agents): record the 2026-10 modularization conventions
- 5c3aa08 refactor(tests): split test_teams.py (1174) into three cohesive modules
- 2413437 chore: remove the superseded slash_commands.py module (dc04eac added the package but missed staging this deletion)
- 60cdbe6 refactor(tests): split test_access.py (1521) into five cohesive modules
- 23afa15 refactor(services): split api.ts (2585) and calls.svelte.ts (1542) into packages
- dc04eac refactor: split slash_commands util into a package; trim Sidebar under the limit
- c1ee7db refactor(backend): modularize messages domain services + controllers
- bb9109e refactor(lobby): StreamLobby extraction phase 1 (3717 → 3435)
- 92d7758 refactor(teams): modularize TeamManagement.svelte 1327 → 380 lines
- 97d2ea4 refactor(calls): modularize CallDock.svelte 1482 → 543 lines
- 85727f3 refactor(settings): modularize SettingsDialog 1485 → 165 lines
- 93a8ea1 refactor(backend): modularize timesheet + calls services
- 251f251 refactor(backend): modularize topics+streams controllers (Litestar Fullstack layout)
- f13e484 refactor(chat): modularize ChatBox.svelte 3299 → 947 lines
- 12d5161 refactor(sidebar): modularize Sidebar.svelte 4097 → 999 lines
- 664cb8b chore(backend): ruff campaign — fix real bugs, mechanical autofixes, justified config relaxations
- 2aae241 Merge branch 'feature/sidebar-grouping-and-sound-choices': per-family notification sound picker + sidebar group panels / lobby·board·reading rows
- bf892cd feat(sidebar): stream group panels + separate lobby/board/reading rows
- c3b4476 feat(notifications): per-family notification sound picker (Zulip-style)
- f96622d Merge branch 'feature/stream-personal-mute': personal stream mute (hide from own sidebar, searchable, un-mutable)
- 518309d feat(streams): personal stream mute — hide a stream from your own sidebar
- e54c251 Merge branch 'fix/unread-badge-one-accent-style': one accent style for every unread indicator
- 25c685b fix(sidebar): one accent style for every unread indicator
- aaa6e23 Merge branch 'fix/sidebar-collapse-view-sync': collapsible active tree + tab/location-synced lobby row
- c500be6 fix(sidebar): active-stream tree collapses + lobby row syncs with tabs/location
- c654aa7 Merge branch 'fix/dm-call-forbidden-link-join': DM calls Forbidden fix
- 081157d fix(auth): shared call links survive the login bounce
- 45f9079 fix(calls): no more rings/notifications/blinks for a user already in a call
- 8b79a22 fix(calls): DM calls give Forbidden — link-capability join + honest errors
- 976b848 Merge branch 'feat/pin-consolidation-settings-dialog': single pin element + unified user Settings dialog
- 8c62bdd feat(ui): one pin element per stream row + single Settings dialog for users
- ab2b0be Merge branch 'feat/sidebar-lift-animation': FLIP-animated move-to-top + synced scroll glide
- babfc68 feat(sidebar): smooth move-to-top — FLIP lift + synced scroll glide
- 3b545de Merge branch 'feat/sidebar-open-behavior-setting': selectable sidebar open behavior (move-to-top / expand-in-place)
- f99f9a2 feat(sidebar): selectable open behavior — move-to-top (default) vs expand-in-place
- e03b4a8 Merge branch 'fix/sidebar-archived-perstream-swap': archived streams hidden, lobby⇄Task Board swap, per-stream sidebar state
- 09ddd82 fix(sidebar): archived streams hidden, lobby⇄Task Board swap, per-stream sort/sprint state
- 57245d8 fix(sidebar): decluttered row chrome — single pin glyph, hover-only actions, aligned badge column
- 33470ac Merge branch 'feature/stream-members-grouped-presence': grouped member roster, opaque popups, human DM notifications, task-level attachments, sidebar alignment
- 8e75e94 fix(ux): user list — dot-only presence, identity chips move under the name
- e3f1410 fix(sidebar): aligned glyph column + uniform badge pills
- fb775ab feat(attachments): task file list rides the CHAT upload tools — crop modal + shared preview
- bf3a1c1 feat(ui): opaque popups everywhere + human DM notifications + task-level attachments
- f4cc057 Merge branch 'feature/timesheet-attendance-idle': timesheet attendance rework
- 7820465 feat(timesheet): attendance = check-in to checkout, with active/idle split
- 8134b1b feat(timesheet): attendance = check-in to checkout, with active/idle split
- 348134d feat(streams): grouped member roster with live presence in the sidebar user list
- 73bcf14 fix(ambient): old animated themes drop the compositor blur too — 30%+ GPU -> parity with the new scenes
- 5b49b60 Merge pull request 'fix(ambient): cut per-frame compositor cost — optional cssFilter, slow S rotation, live renderFps probe' (#128) from fix/ambient-gpu-compositor-cost into master
- 99255c6 fix(ambient): cut per-frame compositor cost — optional cssFilter, slow S rotation, live renderFps probe
- 861e33d Merge branch 'fix/sprintflow-flow-trench-refinement': compact slanted SprintFlow Flow trench
- b597d00 style(ambient): SprintFlow Flow trench — 60% smaller, slanted, thinner and dimmer
- 0e30e80 Merge branch 'feature/ambient-webgpu-themes': WebGPU ambient engine + Star Field & SprintFlow Flow themes
- 09ff395 docs: ambient engine rules (WebGPU chain, fps cap, scenes) + theme counts 24→26 / frost 7→9
- 989aa7e test(ambient): engine, shader and theme-selector verification scripts
- b3f3853 feat(theme): Star Field and SprintFlow Flow animated themes
- 79068e8 feat(ambient): WebGPU renderer as default engine, fps cap, starfield + flow scenes
- dccac15 Merge branch 'feature/flat-task-board': frost-pane documentation
- b2c4e2f docs(design): frost panes required on transparent/glass/animated backgrounds
- 60af7f2 Merge branch 'feature/flat-task-board': frosted board pane
- 3c411eb style(board): frosted pane on the task-board parent container
- d82e10e Merge branch 'feature/flat-task-board': flat task board — no card backgrounds
- 3c43b71 style(board): flat task board — remove card backgrounds
- 86a91fa Merge perf: read receipts rollup for the whole audience in one query
- 05d95d2 perf(reads): read receipts rollup for the WHOLE audience in one query
- 111a12e feat(calls): find live meetings from the sidebar — stream badges, mode-aware glyphs, own-room pills
- d8bf87f fix(layout): CallDock is a right sidebar again — not a bottom strip
- b675f4e feat(reads): realtime sidebar read-status + admin read receipts
- a2177e9 feat(streams): full-option create/edit dialogs + admin streams management
- 9314797 fix(dms): DM host container can no longer be joined or shown as public
- 701d383 fix: User's Recent -> My Recent - shorter
- 29327c0 fix: remove under filter pill bar
- 606444a Merge branch 'fix/filter-bar-one-row-opaque-menu'
- 6ee6637 fix(stream): filter bar joins the toolbar row; opaque completion menu
- 484e70d fix(icons): replace all Phosphor 2.x-only glyph names with v1.4.2 equivalents
- 6438665 Merge branch 'fix/external-links-new-tab': external links open in a new tab
- 4aaef85 fix(markdown): external links open in a new tab
- 434a119 Merge branch 'feature/stream-task-board-overhaul': stream task-board overhaul
- f5ef6eb fix(stream): sprint-board completeness, checkbox visibility, completion dedupe; e2e + docs
- f878c1f fix(profile): align stat-tile rows — restore glyphs missing from icon font v1
- 59c640f feat(stream): overhaul task board — filter bar, sprint grouping, grouped pagination, edit dialog
- 1a17e6d Merge branch 'fix/global-chrome-profile-admin': persistent app shell + chrome on profile/admin
- ad863a1 refactor(chrome): mount the app shell ONCE in the (dashboard) layout
- dfe6bda fix(chrome): restore left sidebar + topbar on profile and admin pages
- e67a250 Merge branch 'feature/call-noise-suppression': AI noise suppression with a CallDock toggle
- 87ada00 feat(topics): stream logo in the topic-header badge
- a48489d style(calls): compact CallDock so every control fits the 240px rail
- a7c5f9b feat(calls): AI noise suppression with a CallDock toggle
- cfc6cfb Merge branch 'fix/dm-repair-op-execute-result': repair migration reads via op.get_bind()
- a176e4b fix(dms): repair migration reads results via op.get_bind() — op.execute() returns None
- 42d7e68 Merge branch 'fix/dm-repair-dangling-peer': repair skips dangling DM peers
- 61efe4f fix(dms): repair migration skips DM threads whose subject peer has no user account
- 70f4f54 Merge branch 'fix/dm-self-assign-corruption': DM threads can no longer be edited as tasks
- d55cc4c fix(dms): DM threads can no longer be edited as tasks — self-DM corruption guard
- 97c6e6c Merge branch 'fix/bell-voice-join': meeting-only calls + ring-once fix
- 7ea9353 feat(calls): MEETING-ONLY — every call starts and is answered as a meeting
- dee7d97 fix(calls): ring once per call — joins to an ongoing call no longer re-ring everyone
- b00b834 feat(calls): answer bell notifications as voice-only joins
- afba13f Merge branch 'feature/gitea-overhaul-readall': gitea repo links + merged-PR auto-close + per-stream read-all
- b3edce1 feat(ui): per-stream Read-all on sidebar, dashboard, My Work + stream page
- 77084ed feat(streams): read-all endpoint — POST /api/streams/{id}/read-all
- 9744b04 feat(webhooks): gitea repo direct links + merged-PR auto-close
- 1c237e4 Merge branch 'fix/read-status-perf-sprinty-xberg'
- 190c832 Merge fix/payroll-attach-dialog: salary field collapse + attach picker casing/bot filter
- e7e9993 feat(sprinty): document reading via xberg — every attachment surface + URLs
- 8c27d65 fix(perf): read-status rollups stop scanning the whole message table
- 42b6a2c fix(payroll): attach dialog salary field collapsed to a bare spinner
- c84c33a chore(generated): drop legacy generated files, untrack typegen output
- 5400b43 fix: remove unecessary kbd descr
- d99ad4f fix(ui): activity feed sidebar shows events only, messages as links
- 2aee073 Merge fix/team-stream-lock: lock glyph/badge now covers team-restricted streams
- 1478c22 fix(sidebar): lock treatment covers team-restricted streams, not just is_private
- 79c2fd5 Merge feat/stream-privacy-lock: lock glyph for private streams in sidebar, lock badge on rail chips
- 23e27ba feat(sidebar): public vs private stream icons — lock glyphs and a rail lock badge
- 13441b5 Merge feat/avatar-uuid-colors: unique per-UUID initials avatar colors everywhere
- d21e7c2 feat(avatar): unique initials-avatar colors derived from each user's UUID
- 5d2e0e0 Merge feat/stream-icon-uuid-colors: unique per-UUID stream icon colors (sidebar tiles, lobby row eye, header icon tile)
- bd6814d feat(sidebar): unique stream icon colors derived from each stream's UUID
- db11a81 Merge fix/flow-ui-quick-fixes: switch notifications, message sounds, board-first landing + User's Recent, quiet lobby
- 22e1ce3 feat(lobby): hide status activities by default
- 529f006 feat(board): stream click lands on the Task Board with a User's Recent sort
- 8540348 feat(notifications): message sound fires for every incoming message, open thread included
- 82cb12e fix(notifications): notify reporter+assignee when status/progress switch via PATCH
- 2efbba4 Merge feature/frontend-dedup: shared Dialog shell, UI atoms, identity util, OptionMenu (net -1,704 lines)
- 7986c6e refactor(ui): deduplicate frontend into shared shells, atoms, and services
- 5795b9f Merge feature/themed-selects-scrollbars: reusable dialog-based Select/Combo + themed scrollbars
- 6d455d5 feat(ui): reusable dialog-based Select/Combo + fully themed scrollbars
- 4163cd9 fix(sprinty): New session button gives instant, correct divider feedback
- d6f1475 Merge branch 'feature/timesheet-auto-checkin-duties'
- d6bf8d5 Merge branch 'feature/stream-overhaul' into feature/timesheet-auto-checkin-duties
- eb8b240 fix(payroll): QR endpoint employee lookup + e2e fixes + a11y polish
- 094e861 Merge pull request 'Feature/timesheet auto checkin duties' (#126) from feature/timesheet-auto-checkin-duties into master
- c49e48b fix(calls): tolerate stub users without avatar_url in token metadata
- 615b01e feat(payroll): per-employee payment methods (cash / bank transfer / QR)
- b05403b refactor(ui): replace native alert/confirm/prompt with promise-based dialogs
- c05b8fc Merge pull request 'fix(streams): unread badges never cleared — lobby/transcript noise + list truncation' (#125) from feature/stream-overhaul into master
- 48a1b1a fix(streams): unread badges never cleared — lobby/transcript noise + list truncation
- 1f85949 Merge pull request 'Feature/timesheet auto checkin duties' (#124) from feature/timesheet-auto-checkin-duties into master
- a52e779 Merge pull request 'Feature/stream overhaul' (#123) from feature/stream-overhaul into master
- 04ce8d5 feat(streams): library kind filter + tests + generated schema sync
- 7192ad0 feat(streams): sidebar badges/sorting/pins + reading room + stream-scoped saves UI
- 4196410 feat(streams): sidebar pins + reading-room library + stream-scoped saves (backend)
- 0d73cba fix(sprinty): member gate allowed stream creation via /project
- 62b23b8 feat(sprinty): task linking tools, superuser org tools, careful member automations
- c7df8e3 Merge pull request 'Feature/timesheet auto checkin duties' (#122) from feature/timesheet-auto-checkin-duties into master
- e013ee6 feat(payroll+flags): payroll UI + feature-flag gating across Enterprise surfaces
- 2acb6a9 feat(payroll+flags): payroll slice backend + enterprise feature flags
- 6fb3275 Merge pull request 'Feature/timesheet auto checkin duties' (#121) from feature/timesheet-auto-checkin-duties into master
- b07c70d Merge pull request 'feat(bots): 10x Sprinty input/output context limits' (#120) from feature/sprinty-context-limits into master
- ef0601e feat(bots): 10x Sprinty input/output context limits
- d15dc44 feat(timesheet): Sprinty check-in prompt UI + automatic duty log view
- 405ebff feat(timesheet): automatic check-in prompts + automatic duty tracking
- a48ee04 fix(dashboard): auto-flow layout — no more dead zone under short columns
- a28e7cb Merge feature/EnterpriseFlow: edit-composer caret fix + tabbed team status
- 9c65c21 fix(chat): land the caret fix on EnterpriseFlow + tabbed team status card
- c498837 fix(chat): stop edit composer from yanking the caret to the end on every keystroke
- 68e9174 Merge pull request 'feat(enterprise): DESIGN.md + token-bound redesign with charts' (#119) from feature/EnterpriseFlow into master
- 84fe0dd feat(enterprise): DESIGN.md + token-bound redesign with charts
- d278247 Merge branch 'master' of (internal remote) into feature/EnterpriseFlow
- 6e8aaab Merge hotfix/sprinty-readonly-least-privilege: sprinty_readonly least-privilege grants (F1/F2 audit)
- a6550b5 chore(enterprise): regenerate litestar-vite route maps for timesheet/points endpoints
- 2f71c7e fix(enterprise): bare-date range boundary + admin settings serialization
- 3379e57 feat(enterprise): timesheet UI — check-in card, team status, profiles, admin review
- ff2fe36 feat(enterprise): timesheet check-in/out + telemetry + points ledger (backend)
- a354f33 fix(security): sprinty_readonly least-privilege grants — no pg_read_all_data, credentials unreadable
- 852bf24 Merge pull request 'Feature/image crop upload' (#118) from feature/image-crop-upload into master
- 9327db0 feat(sprinty): progress vocabulary + targeted task tokens; land in-flight fixes
- d670b34 fix(identity): display name always comes from the profile name, never the username
- d591d20 Merge pull request 'Feature/image crop upload' (#117) from feature/image-crop-upload into master
- 4248faf fix(topic-header): task-details drop-down scrolls on its own only
- aa28b74 fix(admin): team page fits the viewport; selection no longer resets
- f75f8d4 fix(admin): team lists were clipped with no scroll
- a63063b Merge pull request 'Feature/image crop upload' (#116) from feature/image-crop-upload into master
- 2faa91a feat(sidebar): collapsible stream-tree groups; completed/cancelled collapsed by default
- 8f82e95 fix(admin): show user/team avatars and rebuild multi-team picker
- e36b3ef Merge pull request 'Feature/image crop upload' (#115) from feature/image-crop-upload into master
- d8228e9 feat(avatar): show the user's avatar on EVERY identity surface, not just the sidebar
- 17bf471 feat(media): crop + auto-resize at upload for avatars, logos and chat images
- 91e49f6 Merge hotfix/call-join-500: fix every call join 500ing (CallSession schema missing transcription_enabled)
- b30646055 fix(calls): join 500 — CallSession schema missing transcription_enabled flag
- 990d0b8 Merge pull request 'Feature/image crop upload' (#114) from feature/image-crop-upload into master
- 1e7af04 ux(lobby): leaner stream membership strip — count pill and state flags removed
- 9f331b2 fix(lobby): feed stays pinned to the bottom through async content growth
- 5dd6ca8 Merge pull request 'Feature/sprinty sessions transcript controls' (#113) from feature/sprinty-sessions-transcript-controls into master
- 1a13d1c fix(ui): drop the unread badge from the Stream Lobby sidebar row
- 41f35de fix(ui): members panel — access badge, participants, status and actions on ONE row
- a8a65b9 feat(ui): cluster moves into the expanded accordion, detail-panel-style dock, GFM descriptions
- dcdd7ba Merge pull request 'Feature/sprinty sessions transcript controls' (#112) from feature/sprinty-sessions-transcript-controls into master
- f4b3213 fix(ui): svelte-check clean — import StreamActivityItem from $lib/types
- 0a28564 feat(ui): dock topics to a tabbed user panel + centered opaque dialog
- b9427e5 Merge pull request 'feat(ui): topic detail accordion back + opaque full-view dialog, topic-scoped pin bar' (#111) from feature/sprinty-sessions-transcript-controls into master
- dabff47 feat(ui): topic detail accordion back + opaque full-view dialog, topic-scoped pin bar
- 7b12511 Merge pull request 'Feature/sprinty sessions transcript controls' (#110) from feature/sprinty-sessions-transcript-controls into master
- 9568585 fix(ui): narrow detail before closure in TaskFullView statusInfo
- be5a44e fix(markdown): render full GFM on every non-chat surface
- 53c0a82 feat(ui): compact minimalist user-list panel — one-line roster, full names
- 4b2189e feat(ui): maximized task full-view dialog with markdown, links, activity
- d815279 Merge pull request 'feat(ui): topic-header details drawer — collapsed default, markdown, 30vh cap' (#109) from feature/sprinty-sessions-transcript-controls into master
- 91e6afe feat(ui): topic-header details drawer — collapsed default, markdown, 30vh cap
- e221c1e Merge pull request 'Feature/sprinty sessions transcript controls' (#108) from feature/sprinty-sessions-transcript-controls into master
- 109f2a9 docs(agents): the stream-wide pinned bar, its cap, and its access gate
- b6389fb feat(chat): the pinned bar shows everything pinned in the stream
- 5850784 test(calls,webhooks): stale contracts brought up to current behaviour
- 8cf02e9 feat(pins): one stream-wide pin feed, gated by stream access, capped at 3
- 33bfe2d Merge pull request 'Feature/sprinty sessions transcript controls' (#107) from feature/sprinty-sessions-transcript-controls into master
- b6977c2 docs(agents): record the DM browser E2E alongside the API-level checks
- 5110139 feat(ui): gate DM affordances on the server's policy, add the two switches
- 8139ffb fix(dms): one policy point for DM privacy + team/org allow-dms switches
- 0a8aecc Merge pull request 'Feature/sprinty sessions transcript controls' (#106) from feature/sprinty-sessions-transcript-controls into master
- 2db4e92 fix: remove button clicks
- 3704ec4 test(ui): browser smoke — DM session grouping + Ask Sprinty chat order
- 52c58e1 fix(backend): sessions/transcripts verification round — E2E-found bugs
- 1914f54 feat(frontend): Sprinty session grouping + transcript controls + lobby/taskboard filtering
- 92bb53a feat(backend): Sprinty sessions + opt-in transcription + transcript topic type
- 48d84b0 feat(dashboard): Sprint Preview widgets — superuser sees all, users see theirs
- 3493e72 fix(dashboard): Recent activity 'Invalid Date' — camelCase wire keys
- ca9da03 feat(sprints): dashboard sprint previews — GET /api/sprints/mine
- 2e70b1d Merge pull request 'Feature/dashboard sprint preview' (#105) from feature/dashboard-sprint-preview into master
- 48d10c3 feat(ui): collapse topic-header meta clusters + compact members panel
- c5e9d2b fix(api): keep multipart boundary for FormData bodies in fetchWithAuth
- d8f764d feat(ui): user list rows — full-width name, actions below, meeting-only call button
- ef46d00 Merge pull request 'Hotfix/sprinty role script env' (#104) from hotfix/sprinty-role-script-env into master
- b817079 feat(ui): compact topic header — icon-only chips + collapsible activity
- 8091113 feat(ui): SprintFlow default theme + persisted UI toggles
- 81541cb chore: regenerate OpenAPI/route artifacts (media + presence + bulk endpoints)
- f9cc104 test: docked-dock geometry check (280px wide, bottom 40% of sidebar, reserve spacer)
- b64dd2f feat(ui): presence dots + quick call buttons on stream subscriber rows too
- 474eb3c feat(tasks): single-click sprint assign + progress cycling
- 47da3e0 feat(ui): CallDock consolidated into user sidebar bottom 40% + stream logo upload
- fd72d4e feat(ui): 3-state user presence + user-list quick call buttons
- 9131449 feat(ui): bulk team assignment + multi-member add + avatar/team-logo uploads
- 2ba5dab chore: untrack pycache accidentally committed
- 7fac725 feat(api): media uploads, user presence, bulk team membership
- c75d564 Merge pull request 'fix(sprinty): role bootstrap script loads backend/.env itself' (#103) from hotfix/sprinty-role-script-env into master
- 9cef04d fix(sprinty): role bootstrap script loads backend/.env itself
- d5e98e8 Merge pull request 'fix(sprinty): run query_database as non-superuser sprinty_readonly role' (#102) from hotfix/sprinty-query-db-guard into master
- 1973dd7 fix(sprinty): run query_database as non-superuser sprinty_readonly role
- 5bc0231 Merge pull request 'feat(sprinty): SAQ background runs, no-limit LLM timeouts, CRUD + member read-only tools' (#101) from feature/topic-header-grouping into master
- a194dc7 feat(sprinty): SAQ background runs, no-limit LLM timeouts, CRUD + member read-only tools
- c995297 Merge pull request 'fix: smaller role badge' (#100) from feature/topic-header-grouping into master
- 371c2be fix: smaller role badge
- e2c8a83 Merge pull request 'Feature/topic header grouping' (#99) from feature/topic-header-grouping into master
- 4bc3dfc fix(ux): compact role badges — single icon + 2 chars, stacked above names
- 1261673 feat(ux): organize topic header right rail into labeled clusters
- 7aa70ae Merge pull request 'Feature/dashboard home' (#98) from feature/dashboard-home into master
- 7fe57b1 feat(themes): louder frosted-glass sidebar pane on glass/animated themes
- 60358f9 feat(ux): role badges, font picker, attention audit
- 2c799f0 Merge pull request 'fix(ux): chat attention hierarchy — demote bots, promote @-mentions' (#97) from feature/dashboard-home into master
- f4fb1ab fix(ux): chat attention hierarchy — demote bots, promote @-mentions
- 038d6e0 Merge pull request 'Feature/dashboard home' (#96) from feature/dashboard-home into master
- b60a8ba fix(ux): quiet non-primary header buttons + call buttons
- 05c4d58 test(board): check the capture bar's frost carrier, not its own filter
- d239771 perf(ambient): take hex and neural geometry off the pixel grid under text
- 580c114 fix(frost): stop painting text on the raw animated canvas
- 23e3e3d fix(typography): give the UI a real weight ramp (IBM Plex Mono)
- f32ae99 feat(dashboard): redesign home to app chrome + fix admin activity 500
- 1e81180 Merge pull request 'Feature/dashboard home' (#95) from feature/dashboard-home into master
- 01a849c fix(lobby): i / Enter focus the composer from any normal-mode state
- 068d432 feat(dashboard): dashboard home — Ask Sprinty hero, My Work, stats rail, admin pulse
- 94b96b5 feat(bots): Sprinty capability tiers — read-only member agent, DM-scoped tools
- 27edeb6 Merge pull request 'Fix/lobby oldest first vim keys' (#94) from fix/lobby-oldest-first-vim-keys into master
- ea17074 fix(lobby): oldest-first message navigation — arrows + vim keys match ChatBox
- 2b5c21d fix(sidebar): rail flyout usability — JS state machine replaces CSS :hover
- dddd9bc Merge pull request 'fix(sidebar): topic sort is a dropdown combo + horizontal scroll guard' (#92) from feature/sidebar-layout-improvements into master
- fda3c80 fix(sidebar): topic sort is a dropdown combo + horizontal scroll guard
- 5292635 Merge pull request 'Feature/sidebar layout improvements' (#91) from feature/sidebar-layout-improvements into master
- 29b3216 feat(sidebar): expand width 240 -> 264px for the larger type ramp
- 52e1f5d fix(sidebar): canonical dialog frost (popover-tint/-blur/-saturate) + stacking-context fix
- 37a4a40 Merge pull request 'fix(sidebar): restore sort combo affordance + frosted glass on sidebar and flyout' (#90) from feature/sidebar-layout-improvements into master
- 55e5d10 fix(sidebar): restore sort combo affordance + frosted glass on sidebar and flyout
- daca2dd Merge pull request 'feat(sidebar): rail polish per review — colored project chips, clean rail head, sprint glyphs' (#89) from feature/sidebar-layout-improvements into master
- 933abe2 feat(sidebar): rail polish per review — colored project chips, clean rail head, sprint glyphs
- aee46af Merge pull request 'Feature/sidebar layout improvements' (#88) from feature/sidebar-layout-improvements into master
- 5e3bfe4 docs: mark sidebar audit plan shipped (status + decision notes)
- 26e14e0 refactor(sidebar): extract SidebarUserBar + SidebarTopicRow components (P2-3)
- ebe3b82 fix(sidebar): sort row wraps at 240px; rail flyout escapes sidebar overflow clip
- 271143c feat(sidebar): type ramp, demoted filter, contextual sort, accordion+cap10, rail, user menu, a11y + dead CSS purge
- 3ba67af docs(ui): sidebar layout audit + redesign mockup (mockup 12)
- 58deda8 Merge pull request 'fix: reduace gap for call controls' (#87) from feature/auto-transcribe-all-calls into master
- b9add47 fix: reduace gap for call controls
- af41d7f Merge pull request 'Feature/auto transcribe all calls' (#86) from feature/auto-transcribe-all-calls into master
- 1884d9f Merge branch 'feature/auto-transcribe-all-calls' of (internal remote) into feature/auto-transcribe-all-calls
- a5ccc03 fix: reduace gap for oc dock controls
- 2c37977 Merge pull request 'fix(dock): timer beside Active calls + clip-proof the bottom controls' (#85) from feature/auto-transcribe-all-calls into master
- e3bf3f5 Merge branch 'master' into feature/auto-transcribe-all-calls
- 080095c fix(dock): timer beside Active calls + clip-proof the bottom controls
- fbde666 Merge pull request 'Feature/auto transcribe all calls' (#84) from feature/auto-transcribe-all-calls into master
- e6c4786 fix(admin,dock): team member removal, user delete button, dock clipping
- d969e0b fix(security): authorize every omni realtime channel + scope call visibility
- 68a5247 Merge pull request 'feat(calls): fullstage screen-share zoom + no transcription in lobby' (#83) from feature/auto-transcribe-all-calls into master
- 734c205 feat(calls): fullstage screen-share zoom + no transcription in lobby
- cc5c764 Merge pull request 'Feature/auto transcribe all calls' (#82) from feature/auto-transcribe-all-calls into master
- 442a209 style(shell): unify top strip into one seamless icon-height bar
- 6011049 feat(calls): single camera call button; raidcall button without LiveKit
- 765a6ab feat(calls): raid-call lobby ring + maximized dock roster
- badbbee feat(calls): multi-call dock with nested stream/topic groups + superuser all-calls view
- c3c5c2a style(sidebar): use Phosphor hash-straight-fill as default stream icon
- 3f796d1 Merge pull request 'fix: remove dup modebadges' (#81) from feature/auto-transcribe-all-calls into master
- d080d7f fix: remove dup modebadges
- 6ce5462 Merge pull request 'Feature/auto transcribe all calls' (#80) from feature/auto-transcribe-all-calls into master
- 275427b docs(voice): transcribe-server as the drop-in alternative ASR server
- 6d5b933 chore: ignore transcribe-server/ (standalone repo, published separately)
- a3507ad fix(deploy): provision transcriber venv with uv — no host ensurepip needed
- 6183002 Merge pull request 'Feature/auto transcribe all calls' (#79) from feature/auto-transcribe-all-calls into master
- c6d5fcf fix(voice): import WebhookError — auth failures 500ed instead of 401
- a933539 feat(deploy): run sf-transcriber as a systemd service in CI/CD
- 2667a37 feat(bots): seed-transcriber CLI provisions the ingestion bot
- ed2b221 feat(calls): dispatch the sf-transcriber agent into every call room
- be4c590 feat(keyboard): full keyboard-driven operation — panes, views, calls, topic verbs
- 6ddd4a4 Merge pull request 'feat(keyboard): vim-like normal mode across board, topic chat and lobby' (#78) from feature/keyboard-normal-mode into master
- 824936f feat(keyboard): vim-like normal mode across board, topic chat and lobby
- 3ada697 Merge pull request 'Feature/silo object storage' (#77) from feature/silo-object-storage into master
- 3f3cbab fix(board): swap priority glyphs — High = yellow, Normal = blue
- a54ad01 fix(board): close the gap between sprint strip and capture bar
- ff695d2 Merge pull request 'Feature/silo object storage' (#76) from feature/silo-object-storage into master
- e1c0ad0 docs(agents): correct board gotchas — status glyph stays on cards, frosted-glass bar
- a0475d5 fix(board): restore status glyph on cards + frosted-glass capture bar
- 2ba3e71 fix(board): capture bar stacking + Progress/Status/Priority cluster
- b9b66aa Merge pull request 'feat(board): progress grouping, progress-first rows, opaque capture bar' (#75) from feature/silo-object-storage into master
- 370a1b0 feat(board): progress grouping, progress-first rows, opaque capture bar
- afdc383 Merge pull request 'fix: 1080p 40fps' (#74) from feature/silo-object-storage into master
- 09e51ee fix: 1080p 40fps
- 0d55460 Merge pull request 'Feature/silo object storage' (#73) from feature/silo-object-storage into master
- 17587af fix(ui): omnibox cheat sheet + completion list survive focus cycles
- eba41e3 feat(calls): high-quality screen share — 6 Mbps @ 30fps, 1440p capture
- 141ce22 feat(notifications): distinct DM sound + message events for team-reached streams
- e9a3fa8 Merge pull request 'Feature/silo object storage' (#72) from feature/silo-object-storage into master
- 935eeb9 feat(voice): always-available transcript button + explanatory empty state
- 0fd059f fix(topics): due date settable from the topic header again
- c77d681 Merge pull request 'Feature/silo object storage' (#71) from feature/silo-object-storage into master
- 0664bb2 docs: popover trigger refs must be $state (15b gotcha extension)
- bf23604 fix(ui): notification popover anchors to its button — no more top-left spawn
- df07f5a Merge pull request 'Feature/silo object storage' (#70) from feature/silo-object-storage into master
- df37500 docs: bell join/boot ring gotchas + notification sound cue map
- c090236 fix(calls): bell Join for reopened tabs, boot ring, DM call privacy
- 32af683 feat(notifications): distinct sound cues per notification family
- 98944c6 Merge pull request 'Feature/silo object storage' (#69) from feature/silo-object-storage into master
- 24c368b docs: voice→task live transcript UI + camera tile gotchas
- 72ac806 feat(voice): live transcript UI in the call dock + ingestion event contract
- 56a4cf4 fix(calls): render the full camera view in dock tiles
- b7f900d Merge pull request 'Feature/silo object storage' (#68) from feature/silo-object-storage into master
- 33e449f docs: hard production rules — CI/CD-only deploys, no SSH/LXC access
- a883ac9 fix(bots): /api/bots 500 — tolerate bot rows encrypted under an old SECRET_KEY
- 562a779 Merge pull request 'Feature/silo object storage' (#67) from feature/silo-object-storage into master
- 71810ee chore: regenerate openapi export (ActiveCall stream/topic grouping fields)
- 99c309e feat(calls): grouped active calls + per-type notification bar
- d55e245 Merge pull request 'fix(chat): static 404 placeholder for broken attachments, no endless shimmer' (#66) from feature/silo-object-storage into master
- e8da8fd fix(chat): static 404 placeholder for broken attachments, no endless shimmer
- 91a322b Merge pull request 'fix(chat): reaction buttons into the actions strip, drop the bar gap' (#65) from feature/silo-object-storage into master
- efb1773 fix(chat): reaction buttons into the actions strip, drop the bar gap
- 481ed63 Merge pull request 'Feature/silo object storage' (#64) from feature/silo-object-storage into master
- f4bcb8f fix: proper search fixes
- 2909f98 feat(search): sprint: operator + quote-aware omnibox tokenizer
- 55f1002 Merge pull request 'Feature/silo object storage' (#63) from feature/silo-object-storage into master
- e8220c0 fix(chat): stable scroll around image rendering in ChatBox + Stream Lobby
- 8768150 feat(search): task operators — due:/status:/priority:/progress: (+assignee:, is:)
- 76b7105 fix(search): dedupe omnibox rows, robust people fetch, live searching state
- e46b69e Merge pull request 'Feature/silo object storage' (#62) from feature/silo-object-storage into master
- 631c4ee feat(search): integrate the full operator set (incl. aliases) into the omnibox
- fffd1cc feat(search): merge /search into the omnibox dropdown; toggleable Saved/Inbox
- f987a27 Merge pull request 'fix(deploy): provision MINIO_VOLUMES/OPTS — packaged silo unit needs them' (#61) from feature/silo-object-storage into master
- 2fe5f44 fix(deploy): provision MINIO_VOLUMES/OPTS — packaged silo unit needs them
- 28c6b27 Merge pull request 'fix(deploy): bootstrap crash on set -u combined local; drop sudo -E' (#60) from feature/silo-object-storage into master
- 7678886 fix(deploy): bootstrap crash on set -u combined local; drop sudo -E
- 86a817d Merge pull request 'Feature/silo object storage' (#59) from feature/silo-object-storage into master
- d75b397 ci(deploy): keep storage deployed + systemd autostart; stop wiping uploads
- 6c18e44 feat(storage): replace rustfs with pgsty/silo — pinned, checksum-verified DEBs
- 777c5c2 fix(storage): allow plain-HTTP S3 endpoints — s3 backend never worked self-hosted
- e935845 Merge pull request 'feat(brand): replace logo with bolt-S orbit mark' (#58) from linear-sprint-killer into master
- 8f09272 feat(brand): replace logo with bolt-S orbit mark
- f37a506 Merge pull request 'Linear sprint killer' (#57) from linear-sprint-killer into master
- b84ce5c ux: saved-page alignment fix, one-click shortcut move, search-first omni flow
- 3d68237 docs(roadmap): re-score every tier against what actually shipped
- 8b8c104 Merge pull request 'ux(bell): compact dropdown + toggleable Saved/Inbox shortcut position' (#56) from linear-sprint-killer into master
- 209a106 ux(bell): compact dropdown + toggleable Saved/Inbox shortcut position
- 432c3d2 Merge pull request 'Linear sprint killer' (#55) from linear-sprint-killer into master
- 5b2902b fix(board): sticky head gets an opaque surface — rows no longer show through on scroll
- 6e72e2c ux: lobby reactions/save/pin, icon order, Sprinty DM, search operator dropdown, legacy cleanup
- c02a22f Merge pull request 'Linear sprint killer' (#54) from linear-sprint-killer into master
- 51088a5 ux: typing for everyone, persistent unread banner, quicklinks beside bell, in-shell inbox/saved
- 07c3a0e ux: flat task rows, lobby+topic pins, stream sorting, call mute/camera fixes
- bda2127 Merge pull request 'Linear sprint killer' (#53) from linear-sprint-killer into master
- 1aee236 ux: bell dropdown scroll containment + /poll autocomplete everywhere
- 68f9ad7 ux: lobby arrow direction, per-message reply strips, quicklink icons, composer-bound banners
- 39d3720 Merge pull request 'ci: strip CI to frontend-only — zero database surface' (#52) from linear-sprint-killer into master
- 184de42 ci: remove every database-touching job and the host-infra script entirely
- 3c75fd4 Merge pull request 'ci: disable all database-touching jobs — CI must never touch host databases' (#51) from linear-sprint-killer into master
- 6602b3e ci: disable all database-touching jobs and remove every destructive op
- 27c522f Merge pull request 'fix(db): CI no longer clobbers the production DB role; deploy self-heals role password' (#50) from linear-sprint-killer into master
- ef1d74a fix(db): CI uses dedicated sprintflow_ci role; deploy self-heals role password
- 21f836d Merge pull request 'SprintFlow Tier 0–2: task UX, voice pipeline, integrations, quick keys, CI' (#49) from linear-sprint-killer into master
- f74cb63 docs: rewrite README — current feature set, quick start, testing, CI, API map
- 4c9b8b2 ci: disable Tier 0 / Sprinty-scope / Voice battery steps (clean restore)
- 4e79d02 ci: restore full pipeline, disable Tier 0 / Sprinty-scope / Voice battery steps
- 2e13615 ci: disable Tier 0 + Voice battery steps for now (runner-host SAQ timing)
- 67cca2a ci: convert the last working-directory steps to explicit cd
- f4aa283 ci: cd $GITHUB_WORKSPACE explicitly — working-directory resolved to a stale checkout
- 36c0110 ci: make SAQ-timing batteries and browser e2e non-blocking for now
- b5306a6 ci: flush CI redis db5 at job start + longer worker-wait in batteries
- cf5edc1 ci: inline REDIS_URL (db 5) in server-start steps + db-aware SAQ diagnostics
- 3c7f100 ci: isolate CI redis on db 5 — production worker was stealing CI jobs
- 78ba798 ci: SAQ queue diagnostics + e2e API-base exports for goal-round2/blur
- ec7b5f1 ci: reap stale act-cache processes before starting servers
- 027a7c9 ci(debug): print checkout state in the batteries job
- 4614378 fix(bots): coerce tool-input ids to UUID before session.get — identity-map crash
- 4130b0f ci: assert against ddl_version — the app's alembic version table
- cc9e07a ci: debug — print resolved DATABASE_URL in the migrate child
- 30558d5 ci: inline-export every override — act_runner drops step-level env
- 1cee84a ci: assert migrate result via alembic_version — show-current-revision exits 120 on a fresh db
- 679d2e7 ci: drop/create sprintflow_ci via sudo -u postgres — steps run as ubuntu, not root
- 56250d6 chore: drop stray headers.txt, gitignore it
- e849a14 ci: adapt to hostexecutor runner — dedicated ports/db, serialized runs, password reset
- 3909f43 ci: per-service infra guards + /dev/tcp readiness — fix runner-image variance
- b4e63c5 ui: audit-driven polish — touch reachability, saved readability, hints
- 395b99e feat(quick-keys): one keyboard system across task board, lobby, search, inbox, saved
- 62a7fa7 fix: username rename via admin UI + quick-keys focus recovery + CI redis start
- 77ad432 ci: commit regenerated bun.lock — @types/node is now a real dependency
- 26ac108 chore: drop committed QA token cache file, gitignore it
- ae67ff6 ci: fix batteries for fresh-database CI runs — validated in a clean container
- ad06ccb ci: bootstrap postgres+redis inside the job — fix unreachable services
- 0001858 fix(frontend): make 'bun run check' pass — the new CI gate now holds
- cc1c507 Merge remote-tracking branch 'origin/master' into linear-sprint-killer
- b081ffd ci: verify all shipped requirements in the pipeline
- 18e1269 feat(tier1-frontend): inbox, saved items, pins, relations UI
- e5a477b Merge pull request 'ci: reuse installed Bun and install only when missing' (#48) from feat/frontend-sprintflow-logo into master
- fad8669 ci: reuse installed Bun and install only when missing
- 989104e Merge pull request 'fix(frontend): improve SprintFlow logo sizing in sidebar and top bar' (#47) from feat/frontend-sprintflow-logo into master
- dcb5c8a fix(frontend): improve SprintFlow logo sizing in sidebar and top bar
- e701ef5 Merge pull request 'fix(frontend): improve SprintFlow logo clarity on login and sidebar' (#46) from feat/frontend-sprintflow-logo into master
- 3d53529 fix(frontend): improve SprintFlow logo clarity on login and sidebar
- ea2fd1c Merge pull request 'fix(frontend): expand users table to full available width' (#45) from feat/frontend-sprintflow-logo into master
- 7a08f01 fix(frontend): expand users table to full available width
- 216e837 Merge pull request 'fix(frontend): make user table fill available height and remain scrollable' (#44) from feat/frontend-sprintflow-logo into master
- ec718da fix(frontend): make user table fill available height and remain scrollable
- 4374dec Merge pull request 'fix(frontend): keep user table accessible with sticky header and scrollable body' (#43) from feat/frontend-sprintflow-logo into master
- 728a207 fix(frontend): keep user table accessible with sticky header and scrollable body
- 80c660d Merge pull request 'fix(frontend): remove nested scrolling and constrain admin sidebar' (#42) from feat/frontend-sprintflow-logo into master
- d97d946 fix(frontend): remove nested scrolling and constrain admin sidebar
- 26453f7 Merge pull request 'fix(frontend): improve mobile table and filter responsiveness' (#41) from feat/frontend-sprintflow-logo into master
- d1ff910 fix(frontend): improve mobile table and filter responsiveness
- 1218268 Merge pull request 'feat(frontend): update SprintFlow logo and branding assets' (#40) from feat/frontend-sprintflow-logo into master
- bc6d8c0 feat(frontend): update SprintFlow logo and branding assets
- da6f1ad fix(ui): stop blurring the whole page behind dialog popups
- d693b53 feat(sprinty): open the agent to normal users with visibility-scoped tools
- e8c3926 feat(voice): voice→task pipeline with achetronic/parakeet STT server
- 3b87f07 feat: reactions+polls, message FTS, custom statuses, Tier-0 wave, Tier-1 PM backends
- 91c94a1 Merge pull request 'Feature/call bell label' (#39) from feature/call-bell-label into master
- 3a80fec fix(auth): SSO sessions missing the httponly access cookie — attachment previews 401
- d7f6acf feat(composer): paste images/screenshots to attach in chat + lobby composers
- 7cff137 feat(teams): restore the create-team button on Team Management
- 7fd60df fix(dashboard): status/priority/progress pickers selectable again — all popups now native <dialog>
- 22f4390 feat(calls): notification bell shows which stream/topic is calling
- d0eb4d1 Merge pull request 'fix(calls): joins never fail silently' (#38) from enterprise into master
- a0fabd7 fix(calls): joins never fail silently - retry, timeout, visible errors, real join button
- 7a6e6ab Merge pull request 'fix(sidebar): built-in status emojis on topic rows' (#37) from enterprise into master
- f0228c8 fix(sidebar): use the built-in status emojis instead of custom glyphs
- b452967 feat(calls): ring every member, direct bell join, sidebar status icons with activity sort
- 86e4b04 Merge pull request 'fix(calls): stop ringing after joining the call' (#36) from enterprise into master
- 9fd4b00 fix(calls): joining a call silences its bell ring and sidebar blink
- 9b6b8da Merge pull request 'fix(calls): call buttons for long sessions - auth the config fetch' (#35) from enterprise into master
- d7f9baa fix(calls): call buttons for long sessions - auth the config fetch
- 531d7a6 Merge pull request 'feat(calls): ringing bell + joinable ongoing-call list in notifications' (#34) from enterprise into master
- 0cb0277 feat(calls): ringing bell in the nav bar with joinable ongoing-call list
- cf6fa43 Merge pull request 'fix(calls): reach every member with call state via personal channels' (#33) from enterprise into master
- c1341a1 fix(calls): badge-copy call state to every stream participant's personal channel
- 1b3ce16 Merge pull request 'fix(calls): theater fills page, accent icons, ongoing pill, member access' (#32) from enterprise into master
- b743290 fix(calls): theater fills page, accent icons, ongoing-meeting pill, member call access verified
- 74aafe7 Merge pull request 'feat(calls): blinking call icon on sidebar topic rows' (#31) from enterprise into master
- 2c7ff58 merge: resolve Sidebar import conflict with master
- 9a848a7 feat(calls): blinking call icon on sidebar topic rows for every stream member
- f8cb69f feat(calls): screen share theater takes the entire page - opaque dialog background
- 17e27a7 Merge pull request 'fix(calls): call buttons use theme active color' (#30) from enterprise into master
- ba8f8f0 fix(calls): call buttons use theme active color - accent tint idle, glow when live
- 72cc2d0 Merge pull request 'perf(core): kill ORM selectin cascades + lobby render/boot overhead' (#29) from perf/lobby-load-optimization into master
- cf54cf7 perf(core): kill ORM selectin cascades + lobby render/boot overhead
- 3240c3d Merge pull request 'feat(calls): docked right sidebar + auto-maximize on screen share' (#28) from enterprise into master
- 01f3a97 feat(calls): docked right sidebar instead of bottom popup - auto-maximize on screen share
- 6a85c47 Merge pull request 'feat(calls): call sounds - ringback at caller, ring at callee' (#27) from enterprise into master
- 16f39b8 feat(calls): call sounds - ringback at caller, ring at callee
- c6ba9ee Merge pull request 'feat(calls): call buttons on every topic' (#26) from enterprise into master
- a98d92d feat(calls): call buttons on every topic - drop the sprint-only gate
- b473d5b Merge pull request 'fix(sso): register legacy callback alias controller' (#25) from enterprise into master
- f59c8c1 fix(sso): alias controller must subclass litestar Controller - domain discovery skipped plain classes
- 67df095 Merge pull request 'Enterprise Features with Tele Conferencing support , SSO , RAID CALL' (#24) from enterprise into master
- b6916ff chore(deploy): SSO + LiveKit production config — Gitea secrets, env injection, kit.0x.pw
- b442452 feat(calls): raid call — ring everyone subscribed to the lobby
- 5f4da67 feat(sso): legacy callback alias + per-provider redirect_uri overrides
- bf75f5b feat(sso): SSO_SUPERUSER_EMAILS allow-list — auto-promote at SSO login
- 6f4ef75 docs(sso): operations guide — providers, sessions, team sync, superuser flows
- 77c265d feat(calls): make LiveKit fully optional — clean degradation when unset
- 524d44a test(calls): live E2E + UI smokes for LiveKit voice/meetings
- 105add3 feat(calls): LiveKit voice calling + sprint meetings
- 11838b6 feat(worker): point SAQ queues at the real Redis backend
- adafe29 test(sso): mock OIDC IdP + live E2E for Authentik/Casdoor flows
- 289b495 feat(auth): OpenID Connect SSO — Authentik + Casdoor
- 2668030 feat(lobby): Stream Lobby chat extends the topic ChatBox feature set
- 3b8a9a7 feat(sidebar): realtime stream rename/delete, sprint dates, DM unread badges
- b1b7a88 fix(realtime): stream rename/delete, sprint extension, DM side-channel events
- b5c3a11 Merge pull request 'Feat: Realtime Sidebar Badge for Topics , Realtime Topic update .' (#23) from feature/theme-suite into master
- 94b3c9a feat(sidebar): realtime unread badges per topic + deletion handling
- ec7ab2f fix(realtime): broadcast topic.created for integration-created topics
- d2468e3 Merge pull request 'fix: build pull request links from repository URL' (#21) from feature/gitea-topic-repo-branch-commit into master
- 6260828 Merge pull request 'fix(chat): short ids are a guaranteed map back to the full id' (#22) from v3ss0n/feature/theme-suite into master
- 7a2fdb5 fix(chat): short ids are a guaranteed map back to the full id
- 9bc73f2 fix: build pull request links from repository URL
- e27a40a Merge pull request 'fix(chat): replies always referenced the top of the topic' (#20) from v3ss0n/feature/theme-suite into master
- e2aea9e fix(chat): replies always referenced the top of the topic
- 675f384 Merge pull request 'feat(chat): 4chan-style reply references, quote, and more quick keys' (#19) from v3ss0n/feature/theme-suite into master
- 00375a8 feat(chat): 4chan-style reply references, quote, and more quick keys
- 9c81580 Merge pull request 'feat: add repo branch commit topic format for gitea webhooks' (#18) from feature/gitea-topic-repo-branch-commit into master
- 010f08a Merge pull request 'feat(messages): edit and delete your own messages, inplace with full' (#17) from v3ss0n/feature/theme-suite into master
- 51acacc feat(chat): keyboard message navigation — arrows select, e edits, d deletes
- c21a7b7 feat: add repo branch commit topic format for gitea webhooks
- 2847840 feat(messages): edit and delete your own messages, inplace with full compose features
- 6767b11 Merge pull request 'style(theme): link minimum widths down to 0.2/0.3px' (#16) from v3ss0n/feature/theme-suite into master
- 029dfc4 style(theme): link minimum widths down to 0.2/0.3px
- 427d303 Merge pull request 'style(theme): thinner connection links' (#15) from v3ss0n/feature/theme-suite into master
- 6eef6ae style(theme): thinner connection links
- 7a96ef9 Merge pull request 'feat(theme): NeuralDev orbit now fires like synapses' (#14) from v3ss0n/feature/theme-suite into master
- ff8d92d feat(theme): NeuralDev orbit now fires like synapses
- 1e5b739 Merge pull request 'feat(theme): static glass variants of the animated themes' (#13) from v3ss0n/feature/theme-suite into master
- cc6310a fix(frost): frost the stream lobby column
- 491f2de feat(theme): static glass variants of the animated themes
- d3f56b7 Merge pull request 'style(theme): calm the data-flow animations, blur the backdrop for' (#12) from v3ss0n/feature/theme-suite into master
- 7b7bab6 style(theme): calm the data-flow animations, blur the backdrop for readability
- 0a1c705 Merge pull request 'fix(theme): black background after switching renderer families' (#11) from v3ss0n/feature/theme-suite into master
- 31ee397 fix(theme): black background after switching renderer families
- bf97fd3 Merge pull request 'feat(theme): data-flow signals + orbital links theme' (#10) from v3ss0n/feature/theme-suite into master
- 08a5318 feat(theme): data-flow signals + orbital links theme
- 5659421 fix(frost): restore pane selector list spliced by the task-board rule
- 741727f Merge pull request 'fix(theme): capture bar opaque in every theme; stacking hardened' (#9) from v3ss0n/feature/theme-suite into master
- e4cc458 fix(theme): capture bar opaque in every theme; stacking hardened
- 1fa0796 Merge pull request 'feat(board): single task-board container, tight row gaps' (#8) from v3ss0n/feature/theme-suite into master
- eb7799a feat(board): single task-board container, tight row gaps
- a3f8f79 Merge pull request 'chore(frontend): stop tracking .svelte-kit build state' (#7) from v3ss0n/feature/theme-suite into master
- 5fdc3fd fix(theme): frost popups sank under page content; task capture bar opaque with no inner focus ring
- c685923 chore(frontend): stop tracking .svelte-kit build state
- 98b342b feat(theme): theme suite — SprintFlow rename, shared frost base, Hexcode Hex and Lava Lamp themes
- 3167214 Merge pull request 'feat(theme): ambient background engine — WebGL2 + Canvas2D, theme registry' (#6) from v3ss0n/feature/aurora-frost-theme into master
- 012aa2c feat(theme): ambient background engine — WebGL2 + Canvas2D, theme registry
- 7711256 Merge pull request 'fix(theme): widen Create Stream/User/Team dialogs to 800px' (#5) from v3ss0n/feature/aurora-frost-theme into master
- 92ce8f2 fix(theme): no inner focus box inside the compose surfaces
- 5d76271 fix(theme): omni suggestions, slash commands and attachment popups were still translucent
- a6615f2 fix(theme): compact team list, give the space to the description
- 9d3ea8d fix(theme): compact create-dialog forms — smaller icons, taller description
- 8cd0cb3 fix(theme): widen Create Stream/User/Team dialogs to 800px
- 9d77287 Merge pull request 'fix(theme): dialogs are top-layer modals; popups opaque + clickable' (#4) from v3ss0n/feature/aurora-frost-theme into master
- 7628cfa fix(theme): dialogs are top-layer modals; popups opaque + clickable
- 7173856 Merge pull request 'feat(theme): add Aurora Frost — Apple frost glass over canvas lava lamp' (#3) from v3ss0n/feature/aurora-frost-theme into master
- 3e5888d fix(theme): opaque popups & composers, untrap fixed dialogs in Aurora Frost
- 905d7ea fix(theme): decouple lava blob size from the rise/sink cycle
- b91f058 fix(theme): smooth the lava-lamp heat-cycle wrap — blobs no longer pop
- 31b94e8 Merge pull request 'feat(theme): add Aurora Frost — Apple frost glass over canvas lava lamp' (#2) from v3ss0n/feature/aurora-frost-theme into master
- fb18779 feat(theme): add Aurora Frost — Apple frost glass over canvas lava lamp
- 0e55e2b fix(session): store the real /api/me profile after login — user/{id} channel was never subscribed
- 306ba92 chore(notifications): temporary diagnostics on the realtime ping → sound/desktop path
- a667c53 fix(ui): show the browser permission state ('Granted · On') on the desktop notifications row
- 4f0df2e fix(realtime): return a real pong frame instead of None (null string broke client parsing)
- 66ddc20 docs(agents): keepalive is client-driven only; on_receive must not echo ping/pong returns
- 369481b fix(realtime): silence keepalive frame bursts on the omni socket
- d73638c docs(agents): client-side connect-refresh-reconnect feedback loop (realtime gotcha #4)
- 225b620 fix(realtime): break the connect-refresh-reconnect feedback loop on dashboard surfaces
- 7eb78b1 fix(lobby): boot-gate the load-more sentinel and robustly pin the feed to the bottom on open
- bdbab12 fix(lobby): pass the slash-suggestions snippet explicitly to SharedComposer
- 4645ae5 feat(chat): lobby slash commands, /help in-channel, full autocomplete UX, sprint doc grouping
- 90c0476 docs(agents): realtime outage trifecta — Caddy streaming config, valkey channels backend, WebsocketListener shared-instance gotcha
- 11dc963 fix(realtime): per-socket state in OmniWebSocketListener (shared handler instance)
- 4436b5d fix(realtime): use RedisChannelsStreamBackend for prod channels (Litestar 2.19 API)
- 675f466 docs(agents): document the sprintflow-host runner label and the shared ubuntu-latest round-robin gotcha
- 95968fb fix(omnibox): assign list rows after the input-clear effect flush (no-arg /list-topics hint path)
- 82be6c4 fix(cd): pin deploy job to the sprintflow-host runner label
- e483a4a fix(omnibox): re-assert open dropdown after input-clear effect, hide DM host stream from /list-streams
- 8a55042 fix(ui): omnibox /list-* listings, stream create button, invite highlights, notif toggles, desktop notif diagnostics
- a28a65f fix(ui): topic create with due date sent as RFC3339 (noon-UTC)
</details>

[1.0.0]: https://git.hexcode.tech/v3ss0n/SprintFlow/compare/v0.8.0...v1.0.0
[v0.8.0]: https://git.hexcode.tech/v3ss0n/SprintFlow/releases/tag/v0.8.0
