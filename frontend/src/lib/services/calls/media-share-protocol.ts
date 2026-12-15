/**
 * Media share wire protocol — PURE module (no Svelte, no livekit-client,
 * no DOM imports) so it type-checks standalone and runs under
 * `node --experimental-strip-types` (see frontend/mediashare-check.tmp.mjs).
 * Colocated sibling of ./media-share.svelte.ts (the engine/singleton),
 * same split as doodle-protocol.ts / doodles.svelte.ts.
 *
 * Payloads ride the LiveKit data channel of the CURRENT call (topic
 * `sf-media`, unreliable — a lost packet is re-sent next tick / by the
 * engine's 1s broadcaster). The envelope `kind` is the protocol kind, so
 * the MEDIA kind rides as `mediaKind`:
 *
 *   - `{ v: 1, kind: "sf-media-state", presenterIdentity, name,
 *      mediaKind, playing, t, duration }` — presenter state
 *   - `{ v: 1, kind: "sf-media-state", stopped: true }` — sharing ended
 */

export const MEDIA_SHARE_PROTOCOL_VERSION = 1;

/** LiveKit data-channel topic every media-share payload rides. */
export const MEDIA_DATA_TOPIC = "sf-media";

/** Name forced onto every published media track (dock/debug visibility). */
export const MEDIA_TRACK_NAME = "sf-media";

/** Letterbox canvas the static kinds (image/html) are rasterized onto. */
export const CANVAS_WIDTH = 1920;
export const CANVAS_HEIGHT = 1080;

/** Canvas capture fps for STATIC content (images/docs barely change). */
/** Static-content canvases (pdf/image/html): 60fps per the 2026-10-27
 * ask — a captureStream only emits frames when the canvas CHANGES, so a
 * still page costs nothing idle while page flips stay instant. */
export const IMAGE_CAPTURE_FPS = 60;

/** PDF viewport zoom (2026-10-27): rides the state broadcast so viewers'
 * status strips can show it; optional for old payloads. */
export interface PdfViewportHint {
	zoom?: number;
}

/** Screen-share quality per AGENTS.md (videoEncoding is ignored for
 * screen-sourced tracks — screenShareEncoding is the knob). */
export const MEDIA_VIDEO_MAX_BITRATE = 8_000_000;
/** MIN 60fps for video/file streaming (2026-10-27 user ask) — motion
 * stays butter-smooth; the bitrate headroom keeps sharpness at 60. */
export const MEDIA_VIDEO_MAX_FRAMERATE = 60;

/** Exact refusal for PDFs (pdfjs-dist is intentionally NOT a dependency). */
export const PDF_UNSUPPORTED_MSG = "PDF streaming needs page rendering — not wired yet";

/** Shown when the browser cannot capture media-element playback. */
export const CAPTURE_UNSUPPORTED_MSG =
	"This browser can't capture media playback (HTMLMediaElement.captureStream unsupported — use Chrome/Firefox)";

export type MediaKind = "video" | "audio" | "image" | "pdf" | "html";

export const MEDIA_KINDS: readonly MediaKind[] = ["video", "audio", "image", "pdf", "html"];

/** Kinds that stream through the hidden media ELEMENT (not the canvas). */
export const ELEMENT_KINDS: readonly MediaKind[] = ["video", "audio"];

/** Kinds that stream a canvas (pdf pages re-render on navigation). */
export const CANVAS_KINDS: readonly MediaKind[] = ["image", "html", "pdf"];

/** One playlist entry — the object URL stays alive while listed. */
export interface MediaPlaylistItem {
	id: string;
	name: string;
	kind: MediaKind;
	/** blob: object URL of the picked File (revoked on stop/teardown). */
	url: string;
}

/** What the presenter broadcasts; what a viewer's strip renders. */
export interface MediaViewerState {
	presenterIdentity: string;
	name: string;
	mediaKind: MediaKind;
	playing: boolean;
	t: number;
	duration: number;
	/** PDF page positions (present only for `mediaKind: "pdf"`). */
	page?: number;
	numPages?: number;
	/** PDF viewport zoom (2026-10-27) — viewer status only. */
	zoom?: number;
	/** Epoch ms the packet arrived (freshness gating is up to the UI). */
	at: number;
}

export type MediaSharePayload =
	| {
			v: 1;
			kind: "sf-media-state";
			presenterIdentity: string;
			name: string;
			mediaKind: MediaKind;
			playing: boolean;
			t: number;
			duration: number;
			/** PDF position — present only for `mediaKind: "pdf"`. */
			page?: number;
			numPages?: number;
			/** PDF viewport zoom (2026-10-27) — viewer status only. */
			zoom?: number;
	  }
	| { v: 1; kind: "sf-media-state"; stopped: true };

export const MEDIA_STATE_KIND = "sf-media-state";

// ── small helpers ────────────────────────────────────────────────────────

/** Two decimals — keeps JSON payloads slim, invisible on a timeline. */
export function round2(n: number): number {
	return Math.round(n * 100) / 100;
}

/** Clamp into 0..1 (NaN → 0). */
export function clamp01(n: number): number {
	if (Number.isNaN(n)) return 0;
	if (n <= 0) return 0;
	if (n >= 1) return 1;
	return n;
}

/** `mm:ss` (or `h:mm:ss`) clock label; anything unusable → "00:00". */
export function formatMediaTime(seconds: number): string {
	if (!Number.isFinite(seconds) || seconds <= 0) return "00:00";
	const s = Math.floor(seconds);
	const h = Math.floor(s / 3600);
	const m = Math.floor((s % 3600) / 60);
	const sec = s % 60;
	const mm = String(m).padStart(2, "0");
	const ss = String(sec).padStart(2, "0");
	return h > 0 ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
}

/** Unique playlist id — collision-safe across picks. */
export function newMediaItemId(): string {
	if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
		return crypto.randomUUID();
	}
	return `m-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

// ── classification + geometry ────────────────────────────────────────────

/** Classify a picked file: `mime` wins, extension is the mime-less
 * fallback; null = not streamable (refuse with a message). */
export function classifyMedia(mime: string, name: string): MediaKind | null {
	const m = (mime || "").toLowerCase();
	const ext = (name.match(/\.([a-z0-9]+)$/i)?.[1] ?? "").toLowerCase();
	if (m.startsWith("video/")) return "video";
	if (m.startsWith("audio/")) return "audio";
	if (m === "application/pdf" || ext === "pdf") return "pdf";
	if (m === "text/html" || ext === "html" || ext === "htm") return "html";
	if (m.startsWith("image/")) return "image";
	if (m) return null; // a mime we don't stream (octet-stream, text/plain …)
	if (["mp4", "webm", "mov", "m4v", "mkv", "avi"].includes(ext)) return "video";
	if (["mp3", "wav", "ogg", "oga", "m4a", "flac", "aac", "opus"].includes(ext)) return "audio";
	if (["png", "jpg", "jpeg", "gif", "webp", "avif", "bmp", "svg", "ico"].includes(ext)) {
		return "image";
	}
	return null;
}

/** Contain-fit rect for `natW × natH` inside a `boxW × boxH` canvas,
 * centered; degenerate inputs fill the box. */
export function letterboxRect(
	natW: number,
	natH: number,
	boxW: number,
	boxH: number,
): { x: number; y: number; w: number; h: number } {
	if (!(natW > 0) || !(natH > 0) || !(boxW > 0) || !(boxH > 0)) {
		return { x: 0, y: 0, w: Math.max(0, Math.floor(boxW)), h: Math.max(0, Math.floor(boxH)) };
	}
	const scale = Math.min(boxW / natW, boxH / natH);
	const w = Math.min(boxW, Math.round(natW * scale));
	const h = Math.min(boxH, Math.round(natH * scale));
	return { x: Math.round((boxW - w) / 2), y: Math.round((boxH - h) / 2), w, h };
}

// ── payload encode / decode ──────────────────────────────────────────────

function cleanId(v: unknown): string | null {
	if (typeof v !== "string") return null;
	const s = v.trim();
	return s.length > 0 && s.length <= 128 ? s : null;
}

function cleanName(v: unknown): string | null {
	if (typeof v !== "string") return null;
	const s = v.trim();
	return s.length > 0 && s.length <= 200 ? s : null;
}

function cleanClock(v: unknown): number | null {
	if (typeof v !== "number" || !Number.isFinite(v) || v < 0) return null;
	return round2(v);
}

function isMediaKind(v: unknown): v is MediaKind {
	return typeof v === "string" && (MEDIA_KINDS as readonly string[]).includes(v);
}

/** Serialize a payload for publishData() — the ArrayBuffer-backed slice
 * LiveKit's `NonSharedUint8Array` parameter expects. */
export function encodeMediaPayload(payload: MediaSharePayload): Uint8Array<ArrayBuffer> {
	return new TextEncoder().encode(JSON.stringify(payload));
}

/** Decode + validate an inbound payload (DataReceived bytes or string);
 * null for anything malformed — callers drop nulls. */
export function decodeMediaPayload(input: string | Uint8Array): MediaSharePayload | null {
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
	if (obj.v !== MEDIA_SHARE_PROTOCOL_VERSION || obj.kind !== MEDIA_STATE_KIND) return null;
	if (obj.stopped === true) return { v: 1, kind: MEDIA_STATE_KIND, stopped: true };
	const presenterIdentity = cleanId(obj.presenterIdentity);
	const name = cleanName(obj.name);
	if (!presenterIdentity || !name || !isMediaKind(obj.mediaKind)) return null;
	if (typeof obj.playing !== "boolean") return null;
	const t = cleanClock(obj.t);
	const duration = cleanClock(obj.duration);
	if (t === null || duration === null) return null;
	return {
		v: 1,
		kind: MEDIA_STATE_KIND,
		presenterIdentity,
		name,
		mediaKind: obj.mediaKind,
		playing: obj.playing,
		t,
		duration,
		// optional PDF position — present only when the sender is on a pdf
		...(typeof obj.page === "number" && typeof obj.numPages === "number"
			? { page: Math.max(1, Math.floor(obj.page)), numPages: Math.max(1, Math.floor(obj.numPages)) }
			: {}),
		...(typeof obj.zoom === "number" && Number.isFinite(obj.zoom) ? { zoom: round2(obj.zoom) } : {}),
	};
}

/** Build a presenter-state payload (numbers clamped/rounded for wire). */
export function statePayload(input: {
	presenterIdentity: string;
	name: string;
	mediaKind: MediaKind;
	playing: boolean;
	t: number;
	duration: number;
	page?: number;
	numPages?: number;
	zoom?: number;
}): MediaSharePayload {
	const base: MediaSharePayload = {
		v: 1,
		kind: MEDIA_STATE_KIND,
		presenterIdentity: input.presenterIdentity,
		name: input.name.slice(0, 200),
		mediaKind: input.mediaKind,
		playing: input.playing,
		t: round2(Math.max(0, input.t)),
		duration: round2(Math.max(0, input.duration)),
	};
	if (input.mediaKind === "pdf" && input.page != null && input.numPages != null) {
		return {
			...base,
			page: Math.max(1, Math.floor(input.page)),
			numPages: Math.max(1, Math.floor(input.numPages)),
			...(input.zoom != null ? { zoom: round2(input.zoom) } : {}),
		};
	}
	return base;
}

/** Build the "sharing ended" payload. */
export function stoppedPayload(): MediaSharePayload {
	return { v: 1, kind: MEDIA_STATE_KIND, stopped: true };
}
