# Universal Attachment Architecture

SprintFlow's file pipeline (F4): one table, one storage layer, one visibility
rule, one upload endpoint — and since Part 1 (ATT-001…ATT-004) one shared
client-side manager. This document is the map later parts build on: what
exists, what is reusable as-is, what is missing, and where each existing
module plugs in.

Part 1 changed **no endpoint, no schema and no upload workflow**. It extracted
the visibility rule into one module, added the shared manager, and moved one
existing surface (the task file list) onto it.

Part 2 (ATT-005…ATT-007) adds desktop file interaction — drag-and-drop from a
file manager and Ctrl+V / Cmd+V clipboard intake (screenshots included) — on the
three surfaces that already upload, and rides the chat + lobby composers onto
the shared manager so pick / paste / drop run ONE pipeline. Still no endpoint,
no schema and no workflow change.

Part 3 (ATT-008…ATT-009) adds the MOBILE half on the same three surfaces: camera
/ photo-library / document pickers behind a touch capability probe, a
virtual-keyboard-aware composer, thumb-sized controls and a crop editor that
survives a phone screen. Desktop markup, shortcuts and drop zones are unchanged;
still no endpoint, no schema and no workflow change.

Part 4 (ATT-010…ATT-015) makes the upload itself legible and reversible: a job
per file with real byte progress, Cancel and Retry on every composer and on the
task's file list; previews for every stored kind; secure downloads; caps answered
by the SERVER (`GET /api/attachments/capabilities`) instead of mirrored; duplicate
picks refused; and staged drafts purged instead of orphaned
(`POST /api/attachments/purge-drafts`). No schema change, and `POST
/api/attachments` keeps its contract — see §3c.

Part 5 (ATT-016…ATT-020) rides the same pipeline into the surfaces Part 2–4 left
behind — the create/edit-task dialog (staged on the stream, then claimed onto the
task on save via `POST /api/attachments/claim`), the reading-room shelf and the
payroll image picker — and makes files-only sends possible, closing §5.3 and
§5.11. No schema change.

Part 6 (ATT-021…ATT-024) hardens and re-verifies: every upload owner kind is
guarded on the write path (§1 Permission model), DM host-container privacy is
mirrored (never forked) into raw reads and Sprinty's listing, staged-draft
claiming is restricted to the uploader, and the whole feature is re-verified end
to end (§6). No schema change.

## 1. Backend — the single source of truth

| Concern | Module | Notes |
| --- | --- | --- |
| Rows | `app/db/models/_attachment.py` (`Attachment`) | owners `message_id` / `topic_id` / `stream_id`, plus `kind`, `preview_kind`, `width/height`, `thumb_key` |
| Bytes | `app/lib/storage.py` | backends `local` (default) / `memory` / `s3` (obstore: MinIO, R2, AWS) |
| Upload / list / delete | `app/domain/files/services/__init__.py` | `AttachmentService` — 50 MB cap, exactly-one-owner rule, claim flow |
| HTTP surface | `app/domain/files/controllers/__init__.py` | multipart upload, raw streaming, per-owner lists, delete |
| Who may read a file | `app/domain/files/visibility.py` ⭐ new | `attachment_readable()` — THE rule, fails closed |
| Reading-room shelf | `app/domain/streams/{services,controllers}/library.py` | wraps rows with `kind="library"` in `StreamLibraryItem` (review status, position) |
| Avatars / logos | `app/domain/media/**` | **NOT attachment rows** — magic-byte validation, auto-resize, URL columns, own CSP |
| Document reading | `app/domain/bots/agent/tools/_doc_tools.py` | Sprinty reads rows through xberg, requester-scoped |

### Owners and kinds

| `kind` | Owner column | Created by | Listed by |
| --- | --- | --- | --- |
| `message` | `message_id` | message bodies (chat, DMs, task/doc descriptions) | `GET /api/messages/{id}/attachments`, embedded in message lists |
| `topic` | `topic_id` | the task file list (`TopicAttachments`) | `GET /api/topics/{id}/attachments` |
| `stream` | `stream_id` | stream-description uploads **and composer staging** ⚠️ | `GET /api/streams/{id}/attachments` |
| `library` | `stream_id` | reading-room shelf (excluded from the description list) | `GET /api/streams/{id}/library` |

⚠️ `AttachmentService.create_upload` requires **exactly one** owner, so chat
staging uploads carry `stream_id` (the topic's stream, the DM host stream, or
the lobby stream), the create/edit-task dialog stages there too.
`attach_to_message` later adds `message_id` but keeps `stream_id` and
`kind="stream"` — a sent file therefore appears in both the message row and the
stream list — and only ever claims rows the SENDER uploaded that no message or
task owns yet (Part 6). A staged-then-discarded file no longer stays forever:
Part 4's `POST /api/attachments/purge-drafts` deletes the caller's own UNCLAIMED
rows (§3c) and Part 5's `POST /api/attachments/claim` re-owns the task dialog's
staged rows onto the saved task, so neither path leaves a draft behind (§5.3).
The model's "detached between upload and claim" state is still unreachable from
HTTP (§5.2).

### API surface (current state)

| Method + path | Purpose | Guard |
| --- | --- | --- |
| `POST /api/attachments` (`?message_id` / `?stream_id` / `?topic_id`, `?width`/`?height`) | multipart upload, part name `file` | owner guard per kind, all **404 for strangers**: `topic_id` needs topic visibility; `message_id` needs visibility of the message's topic (Part 6 — planting content on an arbitrary id, inside a DM, was otherwise possible); `stream_id` needs stream access, staging inside an accessible container included (a DM host passes via the `dm_participant` role) |
| `GET /api/attachments/{id}/raw` | inline bytes | `attachment_readable` |
| `DELETE /api/attachments/{id}` | delete row + bytes | uploader or superuser |
| `GET /api/messages/{id}/attachments` | rows of one message | message's topic visible |
| `GET /api/topics/{id}/attachments` | the task's own file list | topic visible |
| `GET /api/streams/{id}/attachments` | description rows (`kind != library`) | stream access; inside the hidden DM host container only the caller's OWN rows — names are content |
| `GET /api/attachments/capabilities` | the server's upload policy | authenticated (Part 4) |
| `POST /api/attachments/purge-drafts` | discard the caller's own unclaimed staged rows | uploader's own rows only (Part 4) |
| `POST /api/attachments/claim` | re-own the caller's own staged rows onto a task on save | topic visible; only rows with no message and no topic, never `kind="library"` (Part 5) |
| `POST /api/streams/{id}/library/files` | shelf upload (row + shelf item in one call) | stream access |

`AttachmentService.to_public` shape: `id`, `message_id`, `stream_id`,
`topic_id`, `uploader_id`, `filename`, `mime_type`, `size_bytes`, `width`,
`height`, `preview_kind`, `raw_url`. Element loads (`<img src>`, `<object>`)
work through the same-origin access **cookie**; code that needs the bytes uses
`fetchAttachmentBlob` (`services/api/_streams.ts`) which adds the
`Authorization` header.

### Permission model

* **Read** — `attachment_readable(session, att, user)`: message rows inherit
  the message's topic visibility (`topic_visible_for_user`; DMs = participants
  only, 404 never 403); `topic_id` rows the topic; `stream_id` rows
  `user_can_access_stream` **and** — inside the hidden DM host container — the
  uploader, because every DM shares that ONE stream so a staged draft there is
  private content of a single pair and raw must never read looser than the
  stream list endpoint (mirror, don't fork). Unbound rows only their uploader.
  Any lookup error denies (fail closed).
* **Delete** — uploader or superuser (`AttachmentService.remove`), mirrored on
  the client by `canManageAttachment`.
* **Upload** — authenticated; the owner named in the query must exist AND be
  visible to the caller for its kind (see the API table above) — a write into a
  conversation is guarded exactly like posting into it (Part 6).
* **Claim / purge** — every claim surface (`attach_to_message`,
  `claim_to_topic`, `purge_drafts`) moves only rows the CALLER uploaded that
  nothing owns yet; malformed wire ids are dropped before the query (ATT-019)
  so a probe cannot turn into a 500.
* **Library rows** follow stream access; `attachment_readable` covers their
  bytes because they are `stream_id`-bound. A `kind="library"` row is never a
  draft: neither purge nor claim re-owns it.

## 2. Frontend — surfaces and APIs

| Surface | Files | Upload entry | API used | Claim / persist |
| --- | --- | --- | --- | --- |
| Topic chat composer | `components/chat/ChatComposer.svelte`, `chat/chat-state.svelte.ts` (`ChatComposerStore` → `files`, the manager) | 📎 + Ctrl+V / Cmd+V + drop; on touch 📎 opens camera / library / files | `topicsApi.uploadAttachment(f, streamId)` | `messagesApi.create(…, attachment_ids)` on send |
| Stream lobby composer | `StreamLobby.svelte`, `lobby/lobby-state.svelte.ts` (`LobbyState.files`, the manager), `lobby/LobbyComposer.svelte` (chips + send) | 📎 + Ctrl+V / Cmd+V + drop; same touch menu | same | `messagesApi.create` into the picked target topic |
| Task file list | `TopicAttachments.svelte` (used by DetailPanel, TopicDetailsPanel, TaskFullView) | **Add** button + drop + paste; same touch menu | `topicsApi.uploadAttachment(f, undefined, topicId)` | the row IS the list (`topic_id`) |
| Create/edit-task dialog | `CreateTopicModal.svelte` | **Add** + drop + paste; same touch menu | `topicsApi.uploadAttachment(f, streamId)` (staged on the stream) | `topicsApi.claimTopicAttachments` onto the saved task (`POST /api/attachments/claim`) |
| Reading-room shelf | `ReadingRoom.svelte` | **Add** + drop + paste; same touch menu, per-file job board | `libraryApi.uploadFileDetailed` through the manager | shelf row (`StreamLibraryItem`) wrapping the attachment row |
| Payroll QR picker | `routes/admin/payroll/+page.svelte` | drop + paste (one image) | its own endpoint (`validateUploadFile` + `QR_MAX_BYTES`) | **not** an attachment row — same drop primitive, different subsystem |
| Message previews | `ChatMessageBody.svelte` + `AttachmentPreviewModal.svelte` | click thumb / PDF chip | `raw_url` (cookie load) | read-only |
| Search / omnibox / pins | `routes/(dashboard)/search/+page.svelte`, `topbar/TopBarOmnibox.svelte`, pins bar | — | metadata from message rows | read-only |
| Avatars & logos | pickers + `ImageCropModal` | pick | `mediaApi.uploadAvatar / uploadTeamLogo / uploadStreamLogo` | URL columns (separate subsystem) |
| Sprinty documents | `bots/agent/tools/_doc_tools.py` | — | `storage.read_file` + xberg | read-only |

Shared pieces reused everywhere: `AttachmentManager` (the one pick/paste/drop
pipeline — chat, lobby, task file list, task dialog, shelf), `fileDropZone` +
`startFileDropGuard` (the one drop primitive), `ImageCropModal` (crop + 2048px
downscale), `AttachmentPreviewModal` (opaque dialog, all six preview kinds),
`attachmentIcon` / `formatSize` (`utils/chat-format.ts`), `reading-helpers.fmtBytes /
fileIcon` (shelf), `topicsApi.deleteAttachment`, `topicsApi.claimTopicAttachments`,
`fetchAttachmentBlob`.

## 3. The universal attachment manager (Part 1 foundation)

`frontend/src/lib/services/attachments.svelte.ts` — a Svelte 5 runes class that
owns the pick → validate → crop → upload → hold pipeline the surfaces above
each re-implemented. Components keep their own markup and wording; the manager
owns the state. Nothing in it is bound to a specific owner type: the uploader
is a function.

```ts
const files = new AttachmentManager({
  upload: (f) => topicsApi.uploadAttachment(f, undefined, topicId), // or streamId
  deletesOnRemove: true, // persistent list: remove also deletes the server row
});
```

| Member | Meaning |
| --- | --- |
| `items: Attachment[]` | rows this surface holds (staged or attached) |
| `uploading`, `pendingNames` | in-flight state (batch style; `pendingNames` drives per-row "uploading…" rows) |
| `pendingCrop` + `acceptCrop / useOriginal / cancelCrop` | `ImageCropModal` glue — a single picked image is cropped first (chat parity) |
| `error` (+ optional `onError` hook) | last refusal / failure message, per-surface reporting |
| `stageFiles`, `stageFilesDirect`, `stageFromInput` | pipeline entry points (`stageFromInput` resets the `<input>`) |
| `removeItem(id)`, `clearItems()`, `itemIds`, `hasItems` | hold-list management; `itemIds` feeds `attachment_ids` on send |
| options `upload`, `streamId`, `topicId`, `maxBytes`, `validate`, `crop`, `deletesOnRemove`, `onError` | per-surface policy; owner ids are read at CALL time |

Rules deliberately **mirror** the server (which stays the authority):
`MAX_ATTACHMENT_BYTES` = 50 MB mirrors `AttachmentService.MAX_FILE_SIZE`;
`canManageAttachment(att)` mirrors `AttachmentService.remove`. The built-in
validator only refuses locally what the server would refuse anyway — clearer
message, no wasted upload.

**Reference integration — task file list.** `TopicAttachments.svelte` now
delegates the whole pipeline to the manager: same endpoint, same crop modal
labels, same preview popup, same in-flight rows and error banner. Riding with
it: `canManageAttachment` reads camelCase `isSuperuser` (the session snapshot
key) while still accepting the legacy `is_superuser`; the local `canRemove` it
replaced only read the legacy key, so superusers never saw the Remove button
on task files even though the server allowed it.

### Adopting the manager on another surface

1. Build a manager per surface with an `upload` fn that closes over the CURRENT
   owner ids (never a captured stale id — topic/stream switches must not strand
   uploads). Chat passes `streamId` with every call (`ChatComposerStore.useStream`),
   the lobby syncs `LobbyState.streamId` from the route in a `$effect`.
2. Replace the surface's `stageFiles / stageFilesDirect / pendingCrop /
   uploading / error` locals with `manager.*`. Where child components take
   those as props, keep thin getters/setters on the old names rather than
   touching the children — both composers now do exactly that
   (`get stagedAttachments() { return this.files.items }` + setter, so
   `chat-send.ts` / `LobbyComposer` still assign `stagedAttachments = []`).
3. Keep per-surface wording through `onError`. Chat surfaces refusals on the
   composer's own error line (`uploadError` → `SharedComposer error=`) instead
   of the old invisible `commandError`; the lobby reports into
   `lobby.composerError`, which its composer already renders — upload failures
   used to vanish silently there.
4. Never copy the pipeline again. Extend the manager (options/hooks) instead.

### Desktop intake: one drop primitive (ATT-005…ATT-007)

`frontend/src/lib/utils/file-drop.ts` (plain DOM, no runes) holds the whole
desktop story:

* **`fileDropZone` action** — marks the element with `data-file-drop="true"`
  while a *file* drag hovers it (dragenter/dragleave counted, so crossing
  children never flickers) and hands the dropped `File[]` to the surface's
  callback, which is always the manager. CSS in the owning component renders the
  feedback card ("Drop files to attach"); the attribute is set by code, so those
  selectors carry `:global([data-file-drop="true"])` to stay out of the
  unused-selector warnings.
* **`startFileDropGuard()`** — installed once by the root layout
  (`routes/+layout.svelte`, ref-counted). It cancels `dragenter`/`dragover`/`drop`
  for file drags at window level, which is what stops Chrome/Safari/Firefox from
  **navigating to a dropped file** when the release lands outside any zone, and it
  retires stale highlights through a capture-phase `drop`/`dragend` reset.
* **`hasFiles` / `filesFromDataTransfer`** (`utils/clipboard.ts`) — the drag half
  of the same extraction rule as the paste half. Only drags whose `types`
  include `Files` are ever touched, so text drags (moving a selection inside a
  textarea) and link drags behave exactly as before; folder entries are dropped
  (`webkitGetAsEntry().isFile()`), because a folder arrives as an opaque,
  zero-content File and would upload as an empty attachment.

Zones today: `SharedComposer`'s pill (topic chat + DM + lobby — the composer
prop is now `onFiles`, fed by picker, paste AND drop) and the
`TopicAttachments` panel (drop anywhere on it, plus Cmd+V / Ctrl+V while the
panel holds focus). Locked surfaces (`disabled` / DM policy) turn the zone off —
the drop then falls through to the guard, which merely swallows it. A handled
drop is `preventDefault` + `stopPropagation`, so nested zones can never
double-handle one drop, and a single image (picked, pasted OR dropped) opens the
crop editor while a batch uploads directly — one rule for all three paths.

## 2b. Mobile intake (ATT-008…ATT-009)

Every mobile affordance below sits behind ONE probe (`utils/mobile.ts` →
`(hover: none) and (pointer: coarse)`), so a desktop — even a touchscreen laptop,
whose PRIMARY pointer is fine — keeps exactly the markup, shortcuts and drop
zones Part 2 shipped. `detectTouchLike(env)` is pure (env injected) so
`bun scripts/mobile-attachment-check.tmp.ts` proves the matrix (phone, desktop,
touch-screen laptop, engine without `matchMedia`) without a browser; the
components read the memoised `isTouchLike()`.

| Piece | File | Contract |
| --- | --- | --- |
| Capability probes | `utils/mobile.ts` | `detectTouchLike(env)` (pure) → memoised `isTouchLike()`, plus `supportsCameraCapture()` / `supportsMultipleSelection()` |
| Source registry | `utils/file-picker.ts` | ONE table says what `camera` / `gallery` / `files` mean (`accept`, `capture`, multi). `availableSources()` = `["files"]` on desktop, camera-first on touch; `sourceSpec(source, multipleAllowed)` + `applySourceSpec(input, source)` |
| Hidden-input builder | `utils/file-picker.ts` | `createFilePicker(source, onFiles, { doc })` builds the `<input>`, mounts it in `document.body`, returns `{ open, destroy }`. `open()` clears `value` first so re-picking the same file still fires `change`; the injectable `doc` is what makes the picker provable |
| Source menu | `components/attachment/AttachmentSourceMenu.svelte` | Mounted beside every existing attach control. `activate(trigger)`: desktop → calls `onOpenFiles` (what the button already did); touch-first → opens the menu (Take a photo · Photo library · Choose files, 44px rows, `Popover` modal → top layer, never buried by a stacking trap). Camera/library inputs are created only on touch and destroyed with the component. A row tap closes the menu **before** the chooser opens (`await tick()`): an open modal `<dialog>` makes everything outside it an inert subtree, and inert content ignores dispatched events "whether by the user or programmatically", so clicking an outside `<input>` with the menu still open is engine-dependent; transient activation outlives a microtask, so the tap still unlocks the OS sheet |
| Surfaces | `chat/ChatComposer.svelte`, `lobby/LobbyComposer.svelte`, `TopicAttachments.svelte` | Button onclick → `sourceMenu?.activate(e.currentTarget)`. The original `<input type="file" multiple>` stays in markup, so the `x` quick-key ref chain (`ChatBox`/`StreamLobby` → `fileInputRef`) is unchanged, and every source still lands in the SAME `AttachmentManager` (`stageFiles`) — no second pipeline |
| Keyboard inset | `utils/keyboard-inset.ts` | `keyboardAware` action + pure `visualBottomInset(host)`. Writes `--sf-keyboard-inset`; installs NOTHING on desktop or without `visualViewport`; viewport-event bursts coalesce into one frame |
| Composer lift | `SharedComposer.svelte` | `.composer-overlay { bottom: var(--sf-keyboard-inset, 0px) }` — the pill and the staged chips above it clear the on-screen keyboard, which on Android covers the LAYOUT viewport while `innerHeight` stays full |
| Crop editor | `ImageCropModal.svelte`, `crop/crop-math.ts`, `crop/CropControls.svelte` | Uniform scale on a phone (see §2b notes) + fingertip handle radius (`HANDLE_HIT_TOUCH`) + 38px toolbar buttons, all touch-gated |

### Mobile-only behaviours (inert on desktop)

* **Return inserts a newline** in the composer; sending goes through the send
  button. A virtual keyboard has no Shift+Enter, so the desktop rule made a
  multi-line mobile draft impossible. Slash-command dispatch in `chat-keyboard`
  is untouched.
* The **keyboard-hint row is dropped** on touch (`Enter to send`, `Shift+Enter`,
  the quick-key row): none of it is reachable, and the old width-based rule
  missed tablets. Advertising a Ctrl+V the device does not have is the "unsupported
  clipboard API" trap this part had to avoid.
* Attach control, send button, layout toggle, the task panel's **Add** / ✕ and
  the crop toolbar get thumb-sized hit areas.
* The crop editor scales its view space **uniformly** (`aspect-ratio` +
  `height: auto`) and grows the handle grab radius to 24 view px, because the
  canvas is scaled to ≈0.64 on a phone. The old fixed `height: 400px` stretched
  the bitmap horizontally on any panel narrower than 560px — a squashed preview
  whose crop box did not match what was exported. Desktop is unchanged: at ≥560px
  available width the canvas is still exactly 560×400.

### Platform matrix

| Engine | Files | Gallery | Camera | Multi | Notes |
| --- | --- | --- | --- | --- | --- |
| Android Chrome (and Chromium WebView) | ✅ document picker | ✅ | ✅ back camera via `capture` | ✅ Files sheet | `capture` launches the camera app directly; result is ONE file |
| Android Firefox | ✅ | ✅ | ✅ | ✅ | some builds omit camera in the sheet a plain input produces — which is exactly why the explicit rows exist |
| iOS Safari / WKWebView | ✅ Files app | ✅ Photo Library | ✅ camera sheet | Library yes, camera 1 | `capture` only takes effect under an image `accept`; camera access needs the host app's `NSCameraUsageDescription` |
| iPadOS (`pointer: coarse`) | ✅ | ✅ | ✅ | ✅ | treated touch-first, so it gets the phone controls |
| Windows / macOS / Linux browsers | ✅ unchanged desktop path | — (the OS sheet already offers it) | deliberately NOT offered | ✅ | `availableSources()` = `["files"]`; desktop Chrome honours `capture` by opening the webcam, which a paperclip must never do |
| Android WebView shell | only if the app implements `WebChromeClient.onShowFileChooser` | same | + camera permission | — | without that callback the picker is a silent no-op; no app-side workaround exists |

### Documented limitations (kept, not worked around)

* **No `navigator.clipboard.read()` paste fallback.** It needs a permission
  prompt, is unsupported for images in WebKit, and would double-prompt on every
  composer focus. Mobile paste stays best-effort where the engine supports it:
  Android Chrome/Gboard firing `paste` with an image reaches the existing
  `onpaste` handler; iOS cannot paste an image into a `<textarea>` at all and
  uses the camera / library controls instead.
* **No drag-and-drop from a finger.** The drop zones stay installed everywhere
  (they only react to `types` containing `Files`, so long-press text drags are
  untouched) and simply never fire unless the OS performs a real file drag —
  Android split-screen does.
* **The keyboard inset is viewport math, not chrome math.** `visualBottomInset`
  reports what covers the bottom of the LAYOUT viewport; iOS folds browser chrome
  into `innerHeight`, so it returns the keyboard height only. The app shell is
  `height: 100vh` (`app.css`), so on iOS with the toolbar showing,
  bottom-anchored UI can still sit under the chrome; fixing that means a
  `dvh`-sized shell, a layout change far wider than the attachment path —
  recorded in §5 instead of attempted.
* **No pinch-zoom in the crop editor** (gestures are single-pointer,
  `setPointerCapture`); use the zoom slider or "Attach original".
* **`capture` is never `multiple`** and yields exactly one frame wherever it runs.
  The camera row is a PHOTO camera (`accept="image/*"`); video capture would be a
  separate source and is not built — a clip picked from the library hits the same
  50 MB cap (`MAX_ATTACHMENT_BYTES` ≙ `AttachmentService.MAX_FILE_SIZE`) as every
  other surface.
* **iOS multi-select is a picker decision.** The app sets `multiple` where the
  engine reflects the attribute; the OS then decides — library yes, camera never.
* **No viewport / manifest / permission changes.** `app.html` keeps
  `width=device-width, initial-scale=1` (no `viewport-fit=cover`), no PWA manifest
  is added and no native plugin exists in this repo — the app is a
  `adapter-static` SPA, so "native" means the OS-native pickers the standard web
  inputs produce. In a WKWebView/WebView host, the file input is supported
  out-of-the-box only if the host implements the file-chooser callback and grants
  camera usage; nothing app-side can substitute for that.


## 3c. Upload lifecycle, capabilities and drafts (ATT-010…ATT-015)

Part 4 makes an upload **visible and reversible**: every file keeps its own
state and byte counter, can be cancelled mid-flight and retried after a failure;
the size cap comes from the server instead of a mirrored literal; nothing a
draft touches is left behind on the server. The endpoint contract is unchanged
(`POST /api/attachments`, owner in the query, part name `file`) — two additive
routes land (§1 surface) and the browser's own multipart boundary is preserved
(an explicit `Content-Type` would hide it).

| Concern | Module | Notes |
| --- | --- | --- |
| Job lifecycle (pure) | `utils/upload-jobs.ts` | `queued → uploading → done \| error \| cancelled`; progress is monotonic, only a `retryable` failure offers Retry |
| Transport (pure) | `utils/upload-transport.ts` | the ONE `XMLHttpRequest` upload — `fetch` cannot report upload progress; never throws, reports `reason` / `retryable` / `aborted` |
| Caps (pure) | `utils/upload-limits.ts` | cap read from `GET /api/attachments/capabilities`, the 50 MB literal only the fallback |
| Preview / download (pure) | `utils/attachment-file.ts` | inline vs `?download=1`, the `image\|pdf\|video\|audio\|text\|other` renderer map, text previews byte-capped |
| Board | `AttachmentManager.jobs` | reactive array + `retryJob` / `cancelJob` / `dismissJob` / `discardHeld`; `retryableJobs`, `heldKeys` |
| Row | `UploadJobRow.svelte` | the composer chip per file: bar + percent + Cancel / Retry / Dismiss (chat, lobby) |

**Endpoints added by Part 4** (both authenticated, no schema change):

| Method + path | Purpose | Guard |
| --- | --- | --- |
| `GET /api/attachments/capabilities` | the server's upload policy (`max_bytes`, `max_files_per_request`, `filename_max_length`) | authenticated; leaks nothing but operator policy |
| `POST /api/attachments/purge-drafts` | `{"ids": [...]}` → delete staged rows that never became a message | **uploader's own rows with `message_id IS NULL` only** — a file somebody sent is unreachable through here |

**The rules that matter while editing this path:**

* ⚠️ **A staged composer file is a real server row**, and a send claims rows by
  id. `markClaimed()` runs the moment a send carries ids, so a teardown purge can
  never delete a row the message about to exist references; a path that creates
  no message (slash command, failed POST) calls `releaseClaims()` again so the
  chips stay purgeable. A composer that filters `items` by hand instead of going
  through `removeItem` skips the purge — that was the lobby's orphan source.
* **Cancel races are resolved, not ignored.** `cancelJob` aborts the request;
  a cancel that lands after the server already answered returns the row anyway
  (`data` on the aborted result) so the manager can delete it rather than orphan it.
* **A policy refusal is never retryable.** `retryable` rides from the status
  (0 / 408 / 429 / 5xx) — size and empty-file refusals cannot be rescued by Retry,
  so they offer Dismiss only. The human reason is the LONGEST of `title` /
  `detail` / `message`: an `HTTPException` puts it in `detail` and leaves `title`
  the bare status phrase, a policy refusal does the opposite (AGENTS.md `title ||
  detail`); picking the longest field is one rule for both shapes.
* **Downloads are the server's decision.** `?download=1` sets the disposition so
  the original filename survives; content a browser would EXECUTE (`text/html`,
  XHTML, JS) loses its declared type, goes out `attachment` + `nosniff` +
  `Cache-Control: private`, so an uploaded `report.html` never runs in our origin.
  `raw_url` itself stays inline-by-default — every existing preview keeps working.
* ⚠️ **The upload transport must send cookies** (`withCredentials`). The
  fetch-based upload it replaced did, and `fetchWithAuth` still does.
* **The stream attachment list is access-guarded** (it used to have no guard at
  all): a stranger gets 404, and inside the hidden DM host container only the
  uploader's own rows enumerate — names are content.
* Oversized POSTs are refused **while streaming**: `read_upload_capped` reads the
  multipart part in 1 MB chunks and raises the moment it crosses the cap, so a
  2 GB body never buffers whole in the worker (same reader on the reading-room
  shelf). `AttachmentService.validate_upload` also refuses empty and nameless files.

**Verification (Part 4):** `bun scripts/upload-lifecycle-check.tmp.ts` (45 checks
— lifecycle transitions, dedupe, cap fetch + fallback, and the transport driven
through a fake `XMLHttpRequest` for success / refusal / HTML proxy page / dead
network / pre-abort / mid-flight cancel / cancel-that-raced-the-answer) +
`pytest tests/unit/test_attachments.py` (active content never inline, caps, chunked
read, purge-drafts ownership).

## 4. Integration points (what each module touches)

| Module | Touches today | Note |
| --- | --- | --- |
| Chat (topics + DMs) | staged upload with `stream_id`; rows render in `ChatMessageBody` | **on the manager** (`ChatComposerStore.files`) since Part 2; a DM stages on the hidden host stream; files-only sends since Part 5 (§5.11 closed) |
| Stream lobby | staged upload with `stream_id`, feed shows rows via `StreamActivityItem` | **on the manager** (`LobbyState.files`) since Part 2; refusals now reach `lobby.composerError` instead of vanishing; files-only sends since Part 5 |
| Task detail (`DetailPanel`, `TopicDetailsPanel`, `TaskFullView`) | render `TopicAttachments` | on the manager since Part 1; Part 2 made the panel a drop/paste zone |
| Create/edit-task dialog | stages on the stream, claims onto the task on save | on the manager since Part 5; `POST /api/attachments/claim` closes the §5.3 orphan |
| Docs / transcripts | doc bodies and meeting transcripts are MESSAGES, so their files are message attachments | no new owner kind needed |
| Reading room | shelf rows wrap `kind="library"` rows | on the manager since Part 5 (own `upload` fn over the shelf endpoint, drop/paste/job board included); a `library` row is never purge/claim-able |
| Sprinty | `list_attachments` / `read_attachment` / `read_document_url` | its visibility check is its own copy (agent-context semantics), mirroring the server rules incl. the Part 6 DM host containment; task-level rows are refused today (§5.7) |
| Search / omnibox / pins / Duty log | read attachment metadata only | no upload path |
| Media (avatars/logos) | separate subsystem | **do not** merge into attachments — different validation, CSP, storage columns |
| Voice / calls | transcripts land as doc messages (attachments ride messages) | **voice notes (2026-11)**: in-browser capture → staged attachment → attachments-only send; a voice note IS an `audio/*` message attachment — see §7 |
| Staged-image annotation | staged chips (chat, lobby, description composers) | **2026-10-31**: image chips gain ✎ Annotate — the whiteboard opens OVER the staged bytes and the export (`<name>-annotated.png`) swaps the row; full feature doc in `docs/WHITEBOARD.md` §7 |

## 6b. Staged-image annotation (2026-10-31)

Image chips in every staging tray offer ✎ Annotate: the DoodleModal opens in
annotate mode with the staged bytes as the canvas (image resolution, capped at
1600 on the long edge), the drawn-over result uploads as
`<original>-annotated.png` through the SAME pipeline and replaces the tray row
(the superseded draft is purged like a conversion). Both staging stores carry
the flow — `AttachmentManager.annotateStaged/acceptAnnotation/cancelAnnotation`
and `AttachmentStagingStore` of the same names. Tooling, paper color and the
export-without-selection-UI rule are documented in `docs/WHITEBOARD.md` (§7,
§3); the whiteboard's other features (inserted images, selection recolor,
paper color) live there too.

## 7. Voice notes (2026-11) — capture + one-row player

A voice message is a **regular attachment row** — no new table, no new
endpoints. The recorder is a browser-side `MediaRecorder`; the row rides the
existing upload/claim/serve path end to end (chat topics, DMs and lobby feeds
all render through `ChatMessageBody`).

**Capture (chat composer, `voice-recorder.svelte.ts` + `chat/VoiceRecordingBar.svelte`):**
the 🎙 button swaps the pill body for the recording bar (pulsing dot, `m:ss`
clock, live mic levels via `AnalyserNode`); the attach button becomes trash;
the send button (not Enter) finishes the capture. Nothing uploads until send —
cancel is a local discard, so there is no orphan row to purge. A sub-second
tap is discarded (`VOICE_MIN_MS`); the cap is 10 minutes (`VOICE_MAX_MS`) and
hitting it stops capture but keeps the data for send/cancel. Mime preference:
`audio/webm;codecs=opus` → `audio/ogg;codecs=opus` → `audio/mp4` (Safari) —
the extension follows the mime so stored filenames stay truthful. The composer
unmount cancels a hot mic (a topic switch can't strand a recording).

**Wire:** the recorder's own clock becomes `POST /api/attachments?duration_ms=`
— there is no server-side audio probe, and MediaRecorder WebM metadata is
unreliable (Chrome writes `Infinity`). The service clamps the value
(`MAX_DURATION_MS` = 1 h) and applies it to `audio/*` rows only; image probes
stay authoritative for images. `sniff_media_mime` now lets an `audio/*` claim
ride through the EBML/`ftyp` sniffs — a WebM/Opus or MP4/AAC voice note must
not be rewritten to `video/*` (it would route to the video player).

**Playback (`VoiceMessagePlayer.svelte`):** `isVoiceNote()` — `preview_kind
"audio"` with `duration_ms > 0` or a `voice-message-*` name — renders the
WhatsApp-style pill INSTEAD of the native `<audio controls>` row; ordinary
audio uploads keep the classic player. The pill is one row (≤46 px tall):
play/pause, a per-message deterministic waveform (seeded by attachment id —
identical for every viewer, no blob download), progress fill via a single
`clip-path` write per frame, click/drag/keyboard seek, countdown label, and a
1×/1.5×/2× speed toggle. Only one note plays at a time (module-scoped active
audio). **Duration calibration**: streamed MediaRecorder WebM carries no
Duration element (engines report `Infinity`), so the fill denominator would be
the recorder's wall clock — encoder startup makes it run long and the fill
visibly stalls short of the end. The player computes the true duration on
mount (seek far past the media → `durationchange`), and `ended` snaps any
residual error for the next play (rows recorded before the fix self-heal
after one playthrough). Realtime receivers get the same row —
`message.created` already broadcasts `attachments`.

**Verification:** `backend/tests/unit/test_attachment_media.py` (sniff keeps
audio labels; duration stored/clamped/audio-only) and
`frontend/voice-note-e2e.tmp.mjs` (fake-media capture → send → player →
reload; needs the fake-media chromium flags).

## 5. Gaps, closed items and open candidates

Items marked **Closed** were fixed in the Part named; the numbering is stable
because other files and commits cite gaps by number.

1. **No owner registry.** Adding a new attachable entity means editing
   `Attachment` (owner column + migration), `create_upload`'s exactly-one-owner
   tuple, `to_public`, the upload endpoint's signature, `attachment_readable`,
   the list endpoints and the client uploader. A generic
   `(owner_type, owner_id)` pair (or a per-kind resolver registry inside the
   service) would collapse that to one place. Needs a migration → schema change,
   deliberately NOT done in Part 1.
2. **No detached uploads through the API.** `create_upload` refuses
   zero-owner rows, so staging must name an owner; the model's documented
   "detached between upload and claim" state is unreachable from HTTP. Part 4
   closes the leak this caused (staged-but-discarded rows and un-staged chips
   left their server rows behind forever) with `POST /api/attachments/purge-drafts`
   + `deletesStagedOnRemove` / `discardHeld`; the zero-owner state itself is still
   not reachable from HTTP.
3. **No claim API beyond messages.** Closed in Part 5 by
   `POST /api/attachments/claim` (ATT-019): the create/edit-task dialog stages
   on the stream and hands its staged rows to the saved task, topic-visibility
   guarded, moving only the caller's own rows that no message or topic owns and
   never a `kind="library"` shelf row. Staging onto a STREAM later remains the
   open half of this gap.
4. **Thumbnails never generated.** `thumb_key`/`width`/`height` exist (the
   client probes dimensions) but no backend produces thumbs; previews stream
   full bytes, so a 50 MB image is decoded in full view.
5. **Single-file uploads only.** One request per file, sequential; no batch
   endpoint, no per-user or per-stream quota. Part 4 closed the progress half
   (XHR transport, per-file jobs, Cancel/Retry, dedupe — §3c); N files are still
   N requests, in order.
6. **Client caps were hand-mirrored.** Closed in Part 4:
   `GET /api/attachments/capabilities` answers with the server's policy and
   `utils/upload-limits.ts` is the only place the client reads a cap from; the old
   literal survives as the fallback for the first request (or a network that
   cannot answer yet).
7. **Sprinty cannot read task-level rows.** `_load_attachment_checked` handles
   message- and stream-bound rows only and reports `topic_id` rows as
   "not attached to anything", and it duplicates the visibility logic instead
   of calling `attachment_readable`.
8. **Lifecycle gaps.** Message delete is a soft delete, so attachment rows (and
   bytes) survive it by design; nothing garbage-collects rows whose owner has
   vanished, and `AttachmentService.remove` deletes bytes but leaves
   `StreamLibraryItem` cascades to FKs only.
9. **Object-store raw responses are whole-file.** `storage.read_file` returns
   full bytes for `memory`/`s3`, so range requests do not seek on those backends
   (`local` streams through `File`).
10. **Drop/paste coverage is five in-app surfaces.** Since Part 5 the create/
    edit-task dialog and the reading-room shelf ride the same
    `use:fileDropZone` + manager pipeline as the two composers and the task file
    list; the payroll QR pane reuses the drop primitive with its own validation
    (one image, `QR_MAX_BYTES`, own endpoint). Avatar/logo pickers deliberately
    stayed as they are — a different subsystem. Extending drop coverage further
    means adding `use:fileDropZone` plus a manager, never new drag-and-drop
    code.
11. **Files cannot be sent without text.** Closed in Part 5 (ATT-016/017):
    `SharedComposer` keeps the send button live while files are staged
    (`hasAttachments` prop, `text || hasAttachments`), chat sends attachments-
    only, and `LobbyComposer.sendFromComposer` no longer requires a non-empty
    draft — the target and the in-flight lock remain the only gates. The desktop
    Enter-to-send shortcut and the touch Enter-newline rule are unchanged.
12. **The app shell is `100vh`-sized** (`app.css` `.app`, plus
    `html, body { height: 100% }`), so on iOS the bottom of any
    bottom-anchored panel can sit under the browser toolbar. The keyboard action
    covers the keyboard (the attachment-relevant half); the chrome half needs a
    `dvh`/`svh` shell decision that touches every layout — out of Part 3's scope.
13. **Mobile upload cost was invisible.** Closed in Part 4: the XHR transport
    reports real bytes on every surface, a failed file offers Retry and a cancelled
    one is purged, so a 30 MB pick over cellular is no longer a blind wait and a
    dropped connection mid-batch leaves rescuable jobs instead of dead rows (§3c).


## 6. Verification (commands used in Parts 1–6)

```bash
# backend unit tests (need the Postgres test DB from docker-compose, port 25432)
cd backend && .venv/bin/python -m pytest tests/unit/test_attachments.py \
    tests/unit/test_topic_attachments.py -q --no-cov
# pure (no DB) subset + import smoke
.venv/bin/python -m pytest tests/unit/test_attachments.py -q --no-cov \
    -k 'test_sanitize_filename or test_preview_kind_mapping'
.venv/bin/ruff check --no-fix src/py/app/domain/files/
# route table smoke — nine attachment verbs live (Part 4 added capabilities +
# purge-drafts, Part 5 added POST /api/attachments/claim; plus OPTIONS siblings)
.venv/bin/python - <<'PY'
from app.server.asgi import create_app
app = create_app()
rows = sorted({(m, r.path) for r in app.routes
               for m in (getattr(r, "methods", None) or [])
               if "attachment" in r.path and m != "OPTIONS"})
print(len(rows), "attachment route(s)"); [print(" ", *row) for row in rows]
PY


# frontend checks (AGENTS.md: always run svelte-check before committing)
cd frontend && bun run check && bun run build
# desktop file plumbing (no browser needed — bun runs the TS directly)
bun scripts/desktop-files-check.tmp.ts
# mobile plumbing: probes, source specs, picker wiring, keyboard-inset math and
# crop handle/view scaling — again no browser
bun scripts/mobile-attachment-check.tmp.ts
# Part 4 upload lifecycle: jobs, dedupe, caps and the XHR transport driven
# through a fake XMLHttpRequest (success / refusal / proxy HTML / dead network /
# abort / cancel-raced-the-answer) — no browser
bun scripts/upload-lifecycle-check.tmp.ts
```

Live upload smoke (needs the dev stack running): 📎 a multi-file batch into a
task's **Add** button → rows appear and persist after reload; a single image
opens the crop editor; **Remove** deletes server-side; chat and lobby uploads
still send attachments; `GET /api/topics/{id}/attachments` returns the same
rows as before the refactor.

Desktop matrix to repeat in a real browser (macOS Finder + Windows Explorer + a
Linux file manager, in Chrome/Firefox/Safari): drag one screenshot onto the chat
pill → crop editor; drag 3 files onto the lobby pill → three staged chips, ONE
upload each; drag files onto the task's Attachments panel → rows persist;
Cmd+V / Ctrl+V of a screenshot in either composer → crop editor; a folder
dropped anywhere → nothing uploads; a file dropped on the sidebar or outside the
window → no navigation, no upload; select text in a textarea, drag it to another
spot in the same textarea → still moves; Ctrl/Cmd+V of text into a composer →
still pastes text.

Mobile matrix to repeat on real devices (the harness above proves the plumbing;
only a device proves the OS sheets). Emulating a touch device in DevTools covers
the CSS/probe half only — `visualViewport` and the native sheets are not
simulated:

* phone, portrait, keyboard open: type a long draft → the pill sits ABOVE the
  keyboard and the staged chips stay visible; Return makes a newline and the send
  arrow sends.
* tap 📎 → the three-row menu appears anchored on the button; each row opens the
  expected sheet; cancel each once and repeat the same pick twice (the second
  must still fire — that is the `value` reset).
* camera → one photo → the crop editor is uniform (not squashed), the crop box
  and the zoom slider are fingertip-workable, and the attached result matches the
  crop box; "Attach original" keeps the full frame.
* photo library → pick 3 images in one go → three chips, one upload each; on the
  task's **Add** panel they persist after reload.
* iOS with the browser toolbar visible: the composer is reachable (see §5.12 for
  the `100vh` gap this exposes).
* desktop regression: 📎 still opens the file dialog directly (no menu), Enter
  still sends, Shift+Enter still breaks a line, the hint row still shows, and no
  `capture` input exists in the DOM at all.

### Part 5/6 live harnesses

* `node backend/scripts/attachments_qa_e2e.tmp.mjs` — HTTP security + lifecycle
  E2E against a QA backend on `:8011` with fixture users (`qa-admin`
  superuser, `qa-alice`/`qa-bob`/`qa-carol`): auth walls, per-surface write
  guards (the Part 6 `message_id` / `stream_id` upload guards, DM strangers 404),
  DM host privacy (raw mirrors the list — a peer cannot read another pair's
  staged draft), active-content defusing over HTTP, cap refusals, concurrent
  uploads, purge-drafts ownership, claim-to-topic ownership/visibility,
  stream-list guarding.
* `node frontend/attachments-ui-e2e.tmp.mjs` — Playwright/Chromium browser QA of
  the composer pipeline against the dev UI (`:3007`) proxying the QA backend:
  multi-file 📎 pick, clipboard paste, desktop drop with the highlight,
  simultaneous multi-file uploads, mid-flight cancel, offline failure + retry,
  files-only send, staged-draft purge on unmount, capabilities fetched exactly
  once per tab, no duplicated upload POSTs, zero page errors.

### Verified results (re-run for this completion pass)

Backend, serial (`-n 1`) against an isolated scratch Postgres — the default
addopts run xdist `-n auto`, whose shared-DB fixtures race on
`ix_user_account_email`, so the serial run is the reproducible scope:

| Command scope | Result |
| --- | --- |
| `test_attachments.py` + `test_topic_attachments.py` + `test_attachment_visibility.py` | **25 passed** |
| + `test_sprinty_documents.py` + `test_access_cookie.py` | **40 passed** |
| route-table smoke (non-OPTIONS) | **9 attachment verbs** (incl. Part 4 capabilities/purge-drafts and Part 5 `/claim`) |
| `ruff check --no-fix` (files/ + `_doc_tools.py` + changed tests) | clean — findings are the pre-existing test-assertion rule classes only, and Part 6 reduced `test_attachments.py` 99 → 97 |
| `git diff --check` | clean |

Full backend suite and the two live E2E harnesses (48/48 attachments E2E, UI E2E)
were greened in the earlier Part 6 session; the 9 baseline failures there exist
on `master` too and are not introduced by this feature.

### Platform compatibility — tested vs. documented-only

Verified in this environment: Chromium (headless Playwright) on macOS, driving
the desktop pick/paste/drop paths and the touch source-menu contract through touch
emulation, plus the pure Node harnesses (`desktop-files-check`,
`mobile-attachment-check`, `upload-lifecycle-check`) that prove the probe/picker/
job logic without a browser.

**Not verified on real hardware** (this container has none, and headless Chromium
emulates neither `visualViewport` keyboard events nor the OS-native sheets): the
Android Chrome/Firefox and iOS Safari/WKWebView rows of the §2b platform matrix,
the iPadOS row, real Windows/Linux file-manager drags, real camera / photo-library
capture, and the iOS `100vh` toolbar row (§5.12). Those rows stay a manual matrix
for a device owner; nothing here claims they passed.


