# Whiteboard & Doodles — one engine, every surface

SprintFlow's drawing system (2026-09→10-31) is ONE engine behind FOUR surfaces: the
call whiteboard, the screen-share annotation overlay, the composer doodle editor,
and the staged-image annotation editor. Every stroke uses the same `DoodleStroke`
type and is painted by the same renderer, so a feature added to the engine lands on
every surface at once — "both remote and local share the same doodling system",
by construction.

This document is the feature map: what each surface does, the full tool set, the
four features of the 2026-10-31 round (inserted images, selection recolor, paper
color, staged-image annotation), the wire protocol and the verification commands.
Saga detail lives in `docs/agent-history.md`; agent-facing rules in `AGENTS.md`.

## 1. Surfaces

| Surface | Host component | Engine | Input | Wire |
| --- | --- | --- | --- | --- |
| Meeting whiteboard (stage takeover) | `calls/doodles/DoodleBoard.svelte` | `services/calls/doodles.svelte.ts` (`doodleStore`) | every call participant | LiveKit `sf-doodle` data channel |
| Screen-share annotation overlay | `calls/doodles/DoodleOverlay.svelte` (in `.call-stage` / `.share-fullstage`) | same store | whoever toggles ✏️ Annotate | same |
| Composer whiteboard | `chat/DoodleModal.svelte` + `chat/DoodleModalBar.svelte` | `chat/doodle-editor.svelte.ts` (local `DoodleEditor`) | the author only | none — exports a PNG |
| Staged-image annotation | the same `DoodleModal` in **annotate mode** (`annotateFile` prop) | same local editor | the author only | exports `<name>-annotated.png` |

Shared primitives: `services/calls/doodle-protocol.ts` (types + wire + validation),
`services/calls/doodle-render.ts` (the painter: strokes, shapes, text, connectors,
images, hit-test math), `services/calls/doodle-image.ts` (image preparation).

## 2. The stroke model

- Strokes are stored **normalized** (0..1 relative to the canvas box), so every
  client scales them to its own surface — and the composer canvas can change
  resolution (canvas size presets) without rescaling the content.
- Painter's order = array order; **erasers** use `destination-out` on the stroke
  layer only, so they can never punch holes in the paper/image layer.
- **Tools** (`DoodleTool`): `select`, `pen`, `smooth` (quadratic midpoints),
  `highlighter`, `eraser`, `text` (free text), `rect`, `rrect`, `ellipse`,
  `arrow`, `arrow-text`, `rect-text` (labelled shapes via the shared
  `DoodleLabelDialog`), `connector`, `connector-elbow` (endpoints snap to shapes
  and trim to their edges, `anchorA`/`anchorB`), and `image` (inserted image —
  see §4).
- Fill modes `none / translucent / solid` apply to closed shapes; labels on solid
  fills flip to a readable color; all text is painted with a contrast halo.
- Select tool: hit-test (bbox for boxes/text/images, px-distance for paths),
  drag to move, Delete/Backspace removes, Escape deselects, dashed box + (for
  images) a solid corner resize handle.

## 3. Composer whiteboard (DoodleModal)

- **Canvas size presets**: Small 700×450 · Medium 1050×675 · Large 1400×900 ·
  Wide 16:9 1280×720 · 4:3 1000×750 · Square 900×900. Switching re-scales the
  buffer (working AND export resolution) and stretches the normalized content
  proportionally — like resizing a frame in a vector editor. The display keeps
  the preset's aspect and never pushes the footer below the fold
  (`max-height: min(60vh, 620px)`).
- **Templates**: Blank · Grid · Lines · Axes — painted on an offscreen paper
  layer under the stroke layer (grid ink flips white-alpha on dark paper).
- **Paper color**: presets + color wheel, see §6.
- **Export**: `canvas.toBlob("image/png")` → `doodle-YYYYMMDD-HHMMSS.png`,
  handed to the composer's AttachmentManager pipeline (staged like any upload).
  The export REDRAWS paper+strokes WITHOUT the selection UI first — the dashed
  box / resize handle never bake into the PNG.
- Undo/redo are snapshot stacks (60 cap) surviving every tool; `Ctrl/Cmd+Z`,
  `Ctrl/Cmd+Shift+Z` / `Ctrl+Y`.

## 4. Inserted images (2026-10-31)

**UX** — the 🖼 toolbar button (both toolbars) opens a file picker; the prepared
image lands **centered, aspect-true, 40% of the board width**. Select it and drag
to move, drag the solid corner handle to resize, Delete to remove. Works on the
meeting board, the annotation overlay and the composer whiteboard alike.

**Preparation** (`doodle-image.ts`): decode (`createImageBitmap`, `<img>`
fallback) → downscale to ≤1280px on the long edge → encode PNG (alpha preserved)
or JPEG matted on white → shrink ×0.8 until the data URL fits
`DOODLE_IMAGE_MAX_CHARS` (96 × the 12k chunk ≈ **1.15 MB**); the last iteration
throws rather than shipping a payload receivers would silently drop.

**On the wire** a data URL exceeds LiveKit's ~15k per-message cap, so an image
rides `doodle.image.begin {id,x,y,w,h,total}` + `doodle.image.chunk {id,seq,data}`
parts (reliable channel keeps order). The store reassembles into a finished
`tool:"image"` stroke; half-assembled payloads are garbage-collected after 30 s.
Placement is computed by the SURFACE (store `pendingImage` consumed by a canvas
effect; the modal does the same math on its logical size) so the rect is always
aspect-true on that client's box.

**Rendering** — a FIFO-capped decode cache in `doodle-render.ts` paints the
bitmap into the two-point rect; until the bitmap lands a 15%-alpha placeholder
shows, and `onDoodleImageLoaded` listeners repaint every registered canvas.
Select-tool hit-testing treats images as a two-point box (`BOX_HIT_TOOLS`), and
the resize handle keeps `points[0]` anchored while `points[1]` follows the
pointer (≥0.01 so the rect never inverts) — riding the same `stroke.update`
shape as a move.

## 5. Selection recolor (2026-10-31)

While the select tool holds a stroke (`tool==="select" && selectedId`), the
palette swatches **retarget**: clicking one recolors the SELECTED stroke instead
of arming the pen, and the active ring follows the selection's current color.

- Local editor: `DoodleEditor.restyleStroke(id, color)` — its own undo step.
- Remote: `doodleStore.setColorOfSelected(color)` publishes
  `doodle.restyle {id, color}` and echoes locally; `structureEpoch` bumps so the
  full-redraw pass repaints everyone.

No new tool UI — the existing palette just answers "what's selected".

## 6. Paper color (2026-10-31)

- **Composer whiteboard**: presets **Theme (auto) · White · Cream · Butter ·
  Mint · Sky · Slate · Black** + a color wheel (`<input type="color">` behind a
  button). The paper composes under the strokes on the offscreen bg layer, and
  template ink flips contrast-aware (`luminanceOf` — dark papers draw
  white-alpha grids, light papers dark-alpha).
- **Meeting whiteboard**: `bgColor` lives on the store, broadcasts via
  `doodle.bg {color}` and rides the snapshot (see §9). Only `DoodleBoard` paints
  it — a `style:background` on the stage via the toolbar's `bgPicker` prop.
  The **annotation overlay never paints paper** (it must stay transparent over
  live video), so its toolbar hides the picker.
- Snapshots are **v2**: `{ strokes, bgColor }`. A bare ARRAY is the pre-bg peer
  form (deploy rollover) and is accepted — strokes only, paper stays "auto".

## 7. Staged-image annotation (2026-10-31)

Draw over an uploaded image BEFORE it is sent:

1. Stage an image in any composer (chat, lobby, description) — the tray chip
   gains a **✎ Annotate** action (`StagedAttachments.svelte`, `onannotate`).
2. The staging store downloads the staged bytes (`annotateStaged(id)` — the raw
   URL is cookie-authed) and opens `DoodleModal` in **annotate mode**.
3. Annotate mode: the canvas takes the image's own resolution (long edge capped
   at 1600 — the export is never upscaled), the paper IS the image (white matte
   under it keeps PNGs opaque), template/size/paper pickers hide, the button
   reads **"Save annotated copy"**.
4. `acceptAnnotation(file)` uploads `<original>-annotated.png` through the same
   pipeline and swaps the tray row (the original row is purged as a draft).

The annotate entry exists on BOTH staging abstractions —
`AttachmentManager` (`services/attachments.svelte.ts`) and
`AttachmentStagingStore` (`utils/attachment-staging.svelte.ts`) — plus the
lobby's own chip markup. Composers host the modal and pipe the file back.

## 8. Meeting whiteboard & annotation overlay

- The board is **data-only** (no video track): every client renders the stroke
  set locally; late joiners ask (`doodle.sync-request`) and the board OWNER
  answers with a chunked snapshot (anti-storm: owner-only, 2 s anti-spam).
- Opening the board is a **stage takeover** broadcast (`doodle.board open`) with
  a single-controller rule (`boardOwner`); it refuses while a screen share or
  media stream owns the stage (toasts, never silent swaps).
- The overlay arms itself for EVERYONE while a board is live (draw straight
  onto the stage; a manual disarm sticks until the board state changes).
- Remote pointer cursors ride the UNRELIABLE channel (~20 Hz, 2.5 s TTL) with
  name tags; "✏️ n drawing" hints ride the reliable one.
- Concurrent share: peers ask the presenter to hand over the stage
  (`doodle.stage-request/grant/deny`, 25 s timeout = denied).
- Doodles are ephemeral: the store resets when the call flips (`callStore.active`).

## 9. Wire protocol reference (`doodle-protocol.ts`, v1)

| Message | Payload | Notes |
| --- | --- | --- |
| `doodle.stroke.begin` | `{id,color,width,tool,x,y,fill?}` | normalized coords |
| `doodle.stroke.points` | `{id, points[]}` | batched ~1/frame, ≤1024 points |
| `doodle.stroke.end` | `{id, anchorA?, anchorB?}` | connector snaps |
| `doodle.stroke.update` | `{id, points}` | REPLACE points — select-move AND image resize |
| `doodle.undo` | `{id}` | remove one stroke (also select-Delete) |
| `doodle.clear` | `{}` | wipe |
| `doodle.text` | `{id, text}` | label a text-bearing shape (≤240 chars) |
| `doodle.cursor` | `{x, y}` | unreliable channel, loss-tolerant |
| `doodle.sync-request` | `{}` | late joiner asks |
| `doodle.snapshot` | `{seq,total,data}` | 12k-char chunks; v2 payload `{strokes,bgColor}` (bare array = pre-bg peer) |
| `doodle.stage-request/grant/deny` | `{name}` / `{to}` | concurrent-share handover |
| `doodle.board` | `{open}` | stage takeover broadcast |
| `doodle.restyle` | `{id, color}` | select-tool recolor (2026-10-31) |
| `doodle.image.begin` | `{id,x,y,w,h,total}` | inserted-image header; `total` chunks follow |
| `doodle.image.chunk` | `{id, seq, data}` | data-URL slices, ≤12k chars each |
| `doodle.bg` | `{color}` | paper color; `"auto"` = theme default |

Caps: `DOODLE_MAX_STROKES` 2000 (oldest evict), `DOODLE_IMAGE_MAX_CHARS`
≈1.15 MB per image, snapshot chunk 12k. Decode validates everything and returns
`null` for malformed payloads (callers drop nulls).

## 10. Keyboard & pointer

| Context | Input | Action |
| --- | --- | --- |
| Canvas | drag | draw / shape / connector (tool-dependent) |
| Canvas | click (text tool) | place free text → label dialog |
| Select tool | drag stroke | move (rAF-batched `stroke.update`) |
| Select tool, image selected | drag corner handle | resize |
| Select tool | `Delete` / `Backspace` | remove the selection |
| Anywhere (modal) | `Escape` | deselect (or close via Modal) |
| Composer modal | `Ctrl/Cmd+Z`, `+Shift` / `Ctrl+Y` | undo / redo |

## 11. Verification

```bash
# wire purity + round-trips (pure module, node strip-types)
cd frontend && node doodles-protocol-check.tmp.mjs          # 24 assertion groups

# the 2026-10-31 feature round — pixels, wire, annotation round-trip (15 checks;
# needs the dev servers: backend :8000 + UI :3006, smoke-test user)
node --experimental-strip-types doodle-features-e2e.tmp.mjs

# regression: shapes/labels/connectors/size presets through the REAL modal
node doodle-whiteboard-e2e.tmp.mjs

# type gate + production build
bunx svelte-check && bun run build
```

Screenshots: `frontend/screenshots/doodle-features-*.png` (paper, inserted
image, resize, annotate mode, annotated chip, toolbar crop) and
`frontend/screenshots/doodle-whiteboard-*.png` (2026-10-30 round).

## 12. Known limits & notes (kept, not worked around)

- **Icons**: this repo pins `phosphor-icons` v1 — `ph-image-plus` /
  `ph-color-wheel` do not exist (silently render nothing); use
  `ph-image` / `ph-palette`.
- Doodles are **ephemeral per call** (wiped on teardown) and the composer board
  is per-modal-session (undo snapshots are in-memory).
- The image wire cap refuses >≈1.15 MB images with a visible toast instead of
  a silent drop; `prepareDoodleImage` shrinks hard before that matters.
- Snapshot v1→v2 rollover: a pre-bg peer's array snapshot still loads (strokes
  only, paper stays "auto"); a v2 snapshot is ignored by old clients until the
  next snapshot.
- Annotation is **pre-send only** (staged chips) — annotating an already-sent
  message's image is a candidate, not shipped.
- The meeting whiteboard paints paper only on `DoodleBoard`; `DoodleOverlay`
  must stay transparent over video by design.
