/**
 * Doodles wire protocol — PURE module (no Svelte, no livekit-client, no
 * DOM imports) so it type-checks standalone and runs under
 * `node --experimental-strip-types` (see frontend/doodles-protocol-check.tmp.mjs).
 *
 * Two surfaces, one engine: the ephemeral whiteboard (DoodleBoard) and
 * screen-share annotation (DoodleOverlay) both speak this protocol over
 * LiveKit data tracks (topic `sf-doodle`, reliable channel). Every
 * payload is `{ v: 1, kind: ... }`:
 *
 *   - `doodle.stroke.begin`  { id, color, width, tool, x, y, fill? }
 *   - `doodle.stroke.points` { id, points: [[x, y], ...] }  (batched ~1/frame)
 *   - `doodle.stroke.end`    { id, anchorA?, anchorB? }  (connector snaps)
 *   - `doodle.stroke.update` { id, points }  — REPLACE points (select-move)
 *   - `doodle.undo`          { id }   — remove one stroke by id
 *   - `doodle.clear`         {}       — remove all strokes
 *   - `doodle.restyle`       { id, color } — recolor ONE stroke (select tool)
 *   - `doodle.image.begin`   { id, x, y, w, h, mime, total } — INSERTED IMAGE
 *     header (geometry is the normalized rect; `total` chunk count) followed
 *     by `doodle.image.chunk` { id, seq, data } parts that reassemble into a
 *     data URL — a data URL blows past the ~15k per-message cap, so it rides
 *     in DOODLE_SNAPSHOT_CHUNK-sized slices on the reliable channel.
 *   - `doodle.bg`            { color } — whiteboard paper color ("auto" =
 *     theme default; null-ish never crosses the wire).
 *
 * Coordinates are NORMALIZED 0..1 relative to the canvas box (x from the
 * left edge, y from the top) so every client scales strokes to its own
 * surface size. Stroke `author` is NOT on the wire — the LiveKit
 * `DataReceived` event carries the sending `RemoteParticipant`, and
 * local strokes are attributed via `room.localParticipant.identity`.
 */

export const DOODLE_PROTOCOL_VERSION = 1;

/** LiveKit data-channel topic every doodle payload is published under. */
export const DOODLE_DATA_TOPIC = "sf-doodle";

/** Unreliable sub-channel for pointer cursors — the same topic, loss is
 * fine (the next mousemove replaces it). */
export const DOODLE_CURSOR_TOPIC = "sf-doodle-cursor";

/** Max characters per snapshot chunk (LiveKit data messages cap ~15k). */
export const DOODLE_SNAPSHOT_CHUNK = 12_000;

/** Chunk size for an inserted image's data URL — the same per-message
 * cap the snapshots ride. */
export const DOODLE_IMAGE_CHUNK = DOODLE_SNAPSHOT_CHUNK;

/** Max encoded size of ONE inserted image (data URL characters). The
 * reassembly buffer refuses larger payloads — at 12k chunks this is a
 * ~1.15 MB ceiling, plenty for a screenshot downscaled to ≤1280px. */
export const DOODLE_IMAGE_MAX_CHARS = 96 * DOODLE_IMAGE_CHUNK;

/** Store cap — the oldest strokes evict first (doodles.svelte.ts). */
export const DOODLE_MAX_STROKES = 2000;

/** Defensive cap for one `stroke.points` batch (keep payloads slim). */
export const DOODLE_MAX_POINTS_PER_BATCH = 1024;

/** How long after a peer's last stroke packet they count as "drawing". */
export const DOODLE_DRAWING_HINT_TTL_MS = 2_500;

export type DoodleTool =
	| "pen"
	| "highlighter"
	| "eraser"
	// SHAPES (2026-10-27): two-point drags — points[0] + the LAST point
	// define the geometry; intermediate points are ignored by the renderer.
	| "rect"
	| "rrect"
	| "ellipse"
	| "arrow"
	// TEXT-BEARING shapes: a `doodle.text` message labels them after the
	// drag ends (native prompt on the author's side).
	| "arrow-text"
	| "rect-text"
	// SMOOTH FREEHAND (2026-10-30): like pen but rendered as quadratic
	// curves through the point midpoints (no polyline corners).
	| "smooth"
	// FREE TEXT (2026-10-30): click anywhere, type — points[0] anchors
	// the text and the string rides `doodle.text`.
	| "text"
	// CONNECTORS (2026-10-30): two-point drags that snap to shapes at
	// BOTH ends (anchorA/anchorB stroke ids) and trim to their edges.
	| "connector"
	| "connector-elbow"
	// INSERTED IMAGE (2026-10-31): points[0] + the LAST point are the
	// normalized rect; `src` carries the (already downscaled) data URL.
	// Placed via the toolbar's file picker, never dragged.
	| "image"
	// SELECT (local-only): hit-test, move and delete strokes.
	| "select";

/** Fill mode for closed shapes (rect / rrect / ellipse / rect-text). */
export type DoodleFill = "none" | "translucent" | "solid";

export const DOODLE_FILLS: readonly DoodleFill[] = ["none", "translucent", "solid"];

/** Normalized point — [x, y], each clamped to 0..1. */
export type DoodlePoint = [number, number];

/** A stroke as held by the store and painted by DoodleCanvas. */
export interface DoodleStroke {
	id: string;
	/** LiveKit participant identity of the author (not on the wire). */
	author: string;
	color: string;
	/** Stroke width in CSS px at the drawing surface (slider value). */
	width: number;
	tool: DoodleTool;
	points: DoodlePoint[];
	/** False between `stroke.begin` and `stroke.end`. */
	done: boolean;
	/** Label for the text-bearing shape tools (set via `doodle.text`). */
	text?: string;
	/** Fill mode for closed shapes (set at stroke.begin; default none). */
	fill?: DoodleFill;
	/** CONNECTORS: stroke ids the two ends attach to (optional — an
	 * unattached end just uses its raw endpoint). */
	anchorA?: string;
	anchorB?: string;
	/** INSERTED IMAGES: the (downscaled) data URL painted into the rect. */
	src?: string;
}

export type DoodleMessage =
	| {
			v: 1;
			kind: "doodle.stroke.begin";
			id: string;
			color: string;
			width: number;
			tool: DoodleTool;
			x: number;
			y: number;
			/** Fill mode for closed shapes (absent = none). */
			fill?: DoodleFill;
	  }
	| { v: 1; kind: "doodle.stroke.points"; id: string; points: DoodlePoint[] }
	| {
			v: 1;
			kind: "doodle.stroke.end";
			id: string;
			/** CONNECTORS: shapes the ends snapped to (resolved on release). */
			anchorA?: string;
			anchorB?: string;
	  }
	| { v: 1; kind: "doodle.stroke.update"; id: string; points: DoodlePoint[] }
	| { v: 1; kind: "doodle.undo"; id: string }
	| { v: 1; kind: "doodle.clear" }
	/** Label a text-bearing shape (arrow-text / rect-text) — sent by the
	 * author right after its stroke.end. */
	| { v: 1; kind: "doodle.text"; id: string; text: string }
	/** POINTER CURSOR (2026-10-27): high-frequency, LOSS-TOLERANT — ride
	 * the UNRELIABLE channel. x/y normalized to the shared surface. */
	| { v: 1; kind: "doodle.cursor"; x: number; y: number }
	/** BOARD SYNC (2026-10-27): the board is data-only now — late joiners
	 * ask, the OWNER answers with chunked snapshot parts. */
	| { v: 1; kind: "doodle.sync-request" }
	/** CONCURRENT SHARE PERMISSION (2026-10-29): a second user asking the
	 * live presenter to hand over the stage. */
	| { v: 1; kind: "doodle.stage-request"; name: string }
	| { v: 1; kind: "doodle.stage-grant"; to: string }
	| { v: 1; kind: "doodle.stage-deny"; to: string }
	| { v: 1; kind: "doodle.snapshot"; seq: number; total: number; data: string }
	// stage control (2026-10-27): the board OPENER broadcasts open/close
	// so only they see the close control and nobody double-starts.
	| { v: 1; kind: "doodle.board"; open: boolean }
	/** SELECTION RECOLOR (2026-10-31): apply a color to ONE stroke. */
	| { v: 1; kind: "doodle.restyle"; id: string; color: string }
	/** INSERTED IMAGE (2026-10-31): header + chunked data-URL parts. */
	| {
			v: 1;
			kind: "doodle.image.begin";
			id: string;
			/** NORMALIZED top-left corner. */
			x: number;
			y: number;
			/** NORMALIZED width/height of the rect. */
			w: number;
			h: number;
			/** Number of `doodle.image.chunk` parts that follow. */
			total: number;
	  }
	| { v: 1; kind: "doodle.image.chunk"; id: string; seq: number; data: string }
	/** WHITEBOARD PAPER (2026-10-31): "auto" = theme default. */
	| { v: 1; kind: "doodle.bg"; color: string };

export const DOODLE_TOOLS: readonly DoodleTool[] = [
	"pen",
	"highlighter",
	"eraser",
	"rect",
	"rrect",
	"ellipse",
	"arrow",
	"arrow-text",
	"rect-text",
	"smooth",
	"text",
	"connector",
	"connector-elbow",
	"image",
	"select",
];

/** Tools that ask for a text label when the drag ends. */
export const DOODLE_TEXT_TOOLS: readonly DoodleTool[] = ["arrow-text", "rect-text"];

/** Fixed 6-color palette; the accent swatch is added by the toolbar. */
export const DOODLE_COLORS: readonly string[] = [
	"#ef4444",
	"#f59e0b",
	"#22c55e",
	"#38bdf8",
	"#a78bfa",
	"#ec4899",
];

/** Slider range (CSS px). */
export const DOODLE_MIN_WIDTH = 1;
export const DOODLE_MAX_WIDTH = 24;

// ── coordinates ─────────────────────────────────────────────────────────

/** Clamp a number into the 0..1 normalized range (NaN → 0). */
export function clamp01(n: number): number {
	if (Number.isNaN(n)) return 0;
	if (n <= 0) return 0; // also -Infinity
	if (n >= 1) return 1; // also +Infinity
	return n;
}

/** Round to 4 decimals — keeps JSON payloads slim, invisible on canvas. */
function round4(n: number): number {
	return Math.round(n * 10_000) / 10_000;
}

/** Client px (relative to a canvas box) → normalized 0..1, clamped. */
export function normalizeX(px: number, boxWidth: number): number {
	if (!(boxWidth > 0)) return 0;
	return round4(clamp01(px / boxWidth));
}

/** Client px (relative to a canvas box) → normalized 0..1, clamped. */
export function normalizeY(px: number, boxHeight: number): number {
	if (!(boxHeight > 0)) return 0;
	return round4(clamp01(px / boxHeight));
}

/** Normalized 0..1 → px inside a canvas box of the given size. */
export function denormalizeX(x: number, boxWidth: number): number {
	return clamp01(x) * boxWidth;
}

/** Normalized 0..1 → px inside a canvas box of the given size. */
export function denormalizeY(y: number, boxHeight: number): number {
	return clamp01(y) * boxHeight;
}

// ── ids ─────────────────────────────────────────────────────────────────

/** Unique stroke id — collision-safe across participants. */
export function newStrokeId(): string {
	if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
		return crypto.randomUUID();
	}
	// Non-crypto fallback (very old runtimes): timestamp + random tail.
	return `s-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

// ── message constructors (x/y are NORMALIZED 0..1, clamped on the way OUT) ──

export function strokeBeginMessage(
	id: string,
	color: string,
	width: number,
	tool: DoodleTool,
	x: number,
	y: number,
	fill: DoodleFill = "none",
): DoodleMessage {
	return {
		v: 1,
		kind: "doodle.stroke.begin",
		id,
		color,
		width,
		tool,
		x: clamp01(x),
		y: clamp01(y),
		fill,
	};
}

export function strokePointsMessage(id: string, points: DoodlePoint[]): DoodleMessage {
	return {
		v: 1,
		kind: "doodle.stroke.points",
		id,
		points: points.slice(0, DOODLE_MAX_POINTS_PER_BATCH).map(([x, y]) => [
			round4(clamp01(x)),
			round4(clamp01(y)),
		]),
	};
}

export function strokeEndMessage(
	id: string,
	anchorA?: string,
	anchorB?: string,
): DoodleMessage {
	if (anchorA || anchorB) {
		return { v: 1, kind: "doodle.stroke.end", id, anchorA, anchorB };
	}
	return { v: 1, kind: "doodle.stroke.end", id };
}

/** REPLACE a stroke's points (select-tool moves). Idempotent per id —
 * receivers overwrite the whole array, so packets may arrive in any
 * order as long as the LAST one wins (reliable channel keeps order). */
export function strokeUpdateMessage(id: string, points: DoodlePoint[]): DoodleMessage {
	return {
		v: 1,
		kind: "doodle.stroke.update",
		id,
		points: points.slice(0, DOODLE_MAX_POINTS_PER_BATCH).map(([x, y]) => [
			round4(clamp01(x)),
			round4(clamp01(y)),
		]),
	};
}

export function undoMessage(id: string): DoodleMessage {
	return { v: 1, kind: "doodle.undo", id };
}

export function clearMessage(): DoodleMessage {
	return { v: 1, kind: "doodle.clear" };
}

// ── inserted images + selection restyle + paper (2026-10-31) ────────────

/** Build the wire messages for one inserted image: a begin header with
 * the normalized rect + chunked data-URL parts. The reliable channel
 * keeps order, so the header ALWAYS precedes its chunks. */
export function imageInsertMessages(
	id: string,
	src: string,
	x: number,
	y: number,
	w: number,
	h: number,
): DoodleMessage[] {
	const total = Math.max(1, Math.ceil(src.length / DOODLE_IMAGE_CHUNK));
	const msgs: DoodleMessage[] = [
		{
			v: 1,
			kind: "doodle.image.begin",
			id,
			x: clamp01(x),
			y: clamp01(y),
			w: Math.min(1, Math.max(0.01, w)),
			h: Math.min(1, Math.max(0.01, h)),
			total,
		},
	];
	for (let seq = 1; seq <= total; seq += 1) {
		msgs.push({
			v: 1,
			kind: "doodle.image.chunk",
			id,
			seq,
			data: src.slice((seq - 1) * DOODLE_IMAGE_CHUNK, seq * DOODLE_IMAGE_CHUNK),
		});
	}
	return msgs;
}

/** SELECT-tool recolor of one stroke. */
export function restyleMessage(id: string, color: string): DoodleMessage {
	return { v: 1, kind: "doodle.restyle", id, color };
}

/** Whiteboard paper color — "auto" = theme default. */
export function bgColorMessage(color: string): DoodleMessage {
	return { v: 1, kind: "doodle.bg", color };
}

// ── encode / decode ─────────────────────────────────────────────────────

/** Serialize a protocol message to a UTF-8 string for publishData(). */
export function encodeDoodleMessage(msg: DoodleMessage): string {
	return JSON.stringify(msg);
}

function isDoodleTool(v: unknown): v is DoodleTool {
	return typeof v === "string" && (DOODLE_TOOLS as readonly string[]).includes(v);
}

function cleanFill(v: unknown): DoodleFill | undefined {
	if (v === undefined || v === null) return undefined;
	return (DOODLE_FILLS as readonly string[]).includes(v as string) ? (v as DoodleFill) : undefined;
}

function isFiniteNumber(v: unknown): v is number {
	return typeof v === "number" && Number.isFinite(v);
}

function cleanId(v: unknown): string | null {
	if (typeof v !== "string") return null;
	const s = v.trim();
	if (s.length === 0 || s.length > 128) return null;
	return s;
}

function cleanColor(v: unknown): string | null {
	if (typeof v !== "string") return null;
	const s = v.trim();
	// Hex colors and CSS color keywords/var() refs — keep it conservative.
	if (s.length === 0 || s.length > 64) return null;
	return s;
}

function cleanWidth(v: unknown): number | null {
	if (!isFiniteNumber(v)) return null;
	return Math.min(128, Math.max(0.5, v));
}

function cleanPoint(raw: unknown): DoodlePoint | null {
	if (!Array.isArray(raw) || raw.length < 2) return null;
	const x = raw[0];
	const y = raw[1];
	if (!isFiniteNumber(x) || !isFiniteNumber(y)) return null;
	return [round4(clamp01(x)), round4(clamp01(y))];
}

/**
 * Decode + validate an inbound payload. Accepts the raw `Uint8Array`
 * from LiveKit's `DataReceived` event or a pre-decoded string. Returns
 * `null` for anything that is not a well-formed v1 doodle message
 * (wrong version, unknown kind, malformed fields) — callers drop nulls.
 */
export function decodeDoodleMessage(input: string | Uint8Array): DoodleMessage | null {
	let text: string;
	if (typeof input === "string") {
		text = input;
	} else if (input instanceof Uint8Array) {
		text = new TextDecoder().decode(input);
	} else {
		return null;
	}
	let raw: unknown;
	try {
		raw = JSON.parse(text);
	} catch {
		return null;
	}
	if (raw === null || typeof raw !== "object") return null;
	const obj = raw as Record<string, unknown>;
	if (obj.v !== DOODLE_PROTOCOL_VERSION) return null;
	switch (obj.kind) {
		case "doodle.stroke.begin": {
			const id = cleanId(obj.id);
			const color = cleanColor(obj.color);
			const width = cleanWidth(obj.width);
			if (!id || !color || width === null || !isDoodleTool(obj.tool)) return null;
			if (!isFiniteNumber(obj.x) || !isFiniteNumber(obj.y)) return null;
			const fill = cleanFill(obj.fill);
			return {
				v: 1,
				kind: "doodle.stroke.begin",
				id,
				color,
				width,
				tool: obj.tool,
				x: clamp01(obj.x),
				y: clamp01(obj.y),
				...(fill ? { fill } : {}),
			};
		}
		case "doodle.stroke.points": {
			const id = cleanId(obj.id);
			if (!id || !Array.isArray(obj.points)) return null;
			const points: DoodlePoint[] = [];
			for (const rawPoint of obj.points.slice(0, DOODLE_MAX_POINTS_PER_BATCH)) {
				const p = cleanPoint(rawPoint);
				if (!p) return null;
				points.push(p);
			}
			return { v: 1, kind: "doodle.stroke.points", id, points };
		}
		case "doodle.stroke.end": {
			const id = cleanId(obj.id);
			if (!id) return null;
			const anchorA = cleanId(obj.anchorA) ?? undefined;
			const anchorB = cleanId(obj.anchorB) ?? undefined;
			return {
				v: 1,
				kind: "doodle.stroke.end",
				id,
				...(anchorA || anchorB ? { anchorA, anchorB } : {}),
			};
		}
		case "doodle.stroke.update": {
			const id = cleanId(obj.id);
			if (!id || !Array.isArray(obj.points)) return null;
			const points: DoodlePoint[] = [];
			for (const rawPoint of obj.points.slice(0, DOODLE_MAX_POINTS_PER_BATCH)) {
				const p = cleanPoint(rawPoint);
				if (!p) return null;
				points.push(p);
			}
			return { v: 1, kind: "doodle.stroke.update", id, points };
		}
		case "doodle.undo": {
			const id = cleanId(obj.id);
			if (!id) return null;
			return { v: 1, kind: "doodle.undo", id };
		}
		case "doodle.clear": {
			return { v: 1, kind: "doodle.clear" };
		}
		case "doodle.text": {
			const id = cleanId(obj.id);
			if (!id || typeof obj.text !== "string") return null;
			const text = obj.text.trim().slice(0, 240);
			if (!text) return null;
			return { v: 1, kind: "doodle.text", id, text };
		}
		case "doodle.cursor": {
			if (!isFiniteNumber(obj.x) || !isFiniteNumber(obj.y)) return null;
			return { v: 1, kind: "doodle.cursor", x: clamp01(obj.x), y: clamp01(obj.y) };
		}
		case "doodle.sync-request": {
			return { v: 1, kind: "doodle.sync-request" };
		}
		case "doodle.stage-request": {
			if (typeof obj.name !== "string") return null;
			const name = obj.name.trim().slice(0, 80);
			if (!name) return null;
			return { v: 1, kind: "doodle.stage-request", name };
		}
		case "doodle.stage-grant": {
			if (typeof obj.to !== "string" || !obj.to) return null;
			return { v: 1, kind: "doodle.stage-grant", to: obj.to };
		}
		case "doodle.stage-deny": {
			if (typeof obj.to !== "string" || !obj.to) return null;
			return { v: 1, kind: "doodle.stage-deny", to: obj.to };
		}
		case "doodle.snapshot": {
			const seq = typeof obj.seq === "number" ? Math.floor(obj.seq) : -1;
			const total = typeof obj.total === "number" ? Math.floor(obj.total) : -1;
			if (seq < 1 || total < 1 || seq > total || typeof obj.data !== "string" || obj.data.length > 64_000) {
				return null;
			}
			return { v: 1, kind: "doodle.snapshot", seq, total, data: obj.data };
		}
		case "doodle.board": {
			// stage control (2026-10-27): the opener's open/close broadcast
			if (typeof obj.open !== "boolean") return null;
			return { v: 1, kind: "doodle.board", open: obj.open };
		}
		case "doodle.restyle": {
			const id = cleanId(obj.id);
			const color = cleanColor(obj.color);
			if (!id || !color) return null;
			return { v: 1, kind: "doodle.restyle", id, color };
		}
		case "doodle.image.begin": {
			const id = cleanId(obj.id);
			if (
				!id ||
				!isFiniteNumber(obj.x) ||
				!isFiniteNumber(obj.y) ||
				!isFiniteNumber(obj.w) ||
				!isFiniteNumber(obj.h)
			) {
				return null;
			}
			const total = typeof obj.total === "number" ? Math.floor(obj.total) : -1;
			if (total < 1 || total * DOODLE_IMAGE_CHUNK > DOODLE_IMAGE_MAX_CHARS) return null;
			return {
				v: 1,
				kind: "doodle.image.begin",
				id,
				x: clamp01(obj.x),
				y: clamp01(obj.y),
				w: Math.min(1, Math.max(0.01, obj.w)),
				h: Math.min(1, Math.max(0.01, obj.h)),
				total,
			};
		}
		case "doodle.image.chunk": {
			const id = cleanId(obj.id);
			const seq = typeof obj.seq === "number" ? Math.floor(obj.seq) : -1;
			if (!id || seq < 1) return null;
			if (typeof obj.data !== "string" || obj.data.length === 0 || obj.data.length > DOODLE_IMAGE_CHUNK) {
				return null;
			}
			return { v: 1, kind: "doodle.image.chunk", id, seq, data: obj.data };
		}
		case "doodle.bg": {
			const color = cleanColor(obj.color);
			if (!color) return null;
			return { v: 1, kind: "doodle.bg", color };
		}
		default:
			return null;
	}
}

/** Narrow an already-parsed payload (e.g. from JSON.parse) safely. */
export function isDoodleMessage(v: unknown): v is DoodleMessage {
	if (v === null || typeof v !== "object") return false;
	const obj = v as Record<string, unknown>;
	if (obj.v !== DOODLE_PROTOCOL_VERSION) return false;
	switch (obj.kind) {
		case "doodle.stroke.begin":
			return (
				cleanId(obj.id) !== null &&
				cleanColor(obj.color) !== null &&
				cleanWidth(obj.width) !== null &&
				isDoodleTool(obj.tool) &&
				isFiniteNumber(obj.x) &&
				isFiniteNumber(obj.y)
			);
		case "doodle.stroke.points":
			return cleanId(obj.id) !== null && Array.isArray(obj.points);
		case "doodle.stroke.update":
			return cleanId(obj.id) !== null && Array.isArray(obj.points);
		case "doodle.stroke.end":
		case "doodle.undo":
			return cleanId(obj.id) !== null;
		case "doodle.clear":
			return true;
		case "doodle.restyle":
			return cleanId(obj.id) !== null && cleanColor(obj.color) !== null;
		case "doodle.image.begin": {
			const total = typeof obj.total === "number" ? Math.floor(obj.total) : -1;
			return (
				cleanId(obj.id) !== null &&
				isFiniteNumber(obj.x) &&
				isFiniteNumber(obj.y) &&
				isFiniteNumber(obj.w) &&
				isFiniteNumber(obj.h) &&
				total >= 1
			);
		}
		case "doodle.image.chunk":
			return (
				cleanId(obj.id) !== null &&
				typeof obj.seq === "number" &&
				obj.seq >= 1 &&
				typeof obj.data === "string" &&
				obj.data.length > 0
			);
		case "doodle.bg":
			return cleanColor(obj.color) !== null;
		default:
			return false;
	}
}
