/**
 * Media share — stream recorded video / audio / images / self-contained
 * HTML docs to EVERYONE in the current call, WITHOUT screen capture and
 * WITHOUT uploading anything. The presenter picks local files; their
 * playback is captured element-side and published as LiveKit tracks that
 * ride the existing call room (`pub.source === ScreenShare` →
 * `callStore.screenTrack` — zero changes needed elsewhere).
 *
 * Per kind: video/* hidden `<video playsinline>` (object URL) →
 * `captureStream()` → publish the video track (source ScreenShare) + its
 * audio track (source ScreenShareAudio); audio/* hidden `<audio>` → the
 * AUDIO track only; image/* 1920×1080 letterbox canvas (contain-fit) →
 * `canvas.captureStream(2)`; text/html rasterized via SVG
 * `<foreignObject>` onto the same canvas — LIMITATION: SVG-as-image
 * cannot fetch ANY external asset (only inline styles + data: URLs
 * render; <script> stripped) — self-contained docs only;
 * application/pdf via LAZY-LOADED pdf.js — each page renders onto the
 * same canvas (1920×1080 letterbox) and the published canvas track
 * follows page navigation (presenter prev/next + page counter).
 *
 * Controls are pure DOM manipulation on the hidden source element — the
 * published captureStream follows (seek, rate, pause). Presenter state
 * rides the LiveKit DATA channel (topic `sf-media`, lossy) on every
 * control change plus a 1s interval ONLY while playing (zero idle
 * timers); viewers surface it via MediaShareStatus. The wire format and
 * pure helpers live in ./media-share-protocol.ts (the doodles split).
 *
 * Spec facts (w3.org/TR/mediacapture-fromelement): muting/volume of the
 * element does NOT affect captured audio ("muting … does not cause the
 * capture to produce silence"), so the hidden elements start
 * `muted = true` — the media never leaves the presenter's speakers (no
 * mic bleed / room echo) while REMOTE viewers get the full captured
 * audio; the volume slider is presenter-side monitoring (re-mutes at 0).
 * Captured audio IS time-stretched with playbackRate (rate reaches
 * viewers). HTMLMediaElement.captureStream is Chromium/Firefox only —
 * Safari gets a clear error.
 *
 * LiveKit does NOT echo data/tracks to the sender: the presenter's own
 * stage comes from the existing `LocalTrackPublished → screenTrack`
 * wiring, and own-identity inbound packets are dropped defensively
 * (mirrors calls/doodles.svelte.ts). Ephemeral per call: everything
 * resets when `callStore.active` flips (same `$effect.root` pattern).
 */

import {
	RoomEvent,
	Track,
	type LocalTrackPublication,
	type RemoteParticipant,
	type Room,
} from "livekit-client";
import { browser } from "$app/environment";
import { callStore } from "$lib/services/calls.svelte";
import {
	CANVAS_HEIGHT,
	CANVAS_KINDS,
	CANVAS_WIDTH,
	CAPTURE_UNSUPPORTED_MSG,
	IMAGE_CAPTURE_FPS,
	MEDIA_DATA_TOPIC,
	MEDIA_TRACK_NAME,
	MEDIA_VIDEO_MAX_BITRATE,
	MEDIA_VIDEO_MAX_FRAMERATE,
	type MediaPlaylistItem,
	type MediaSharePayload,
	type MediaViewerState,
	clamp01,
	classifyMedia,
	decodeMediaPayload,
	encodeMediaPayload,
	letterboxRect,
	newMediaItemId,
	statePayload,
	stoppedPayload,
} from "./media-share-protocol";

// ── hidden DOM elements (module-level, LAZY so SSR/node imports stay
//    safe — never inside $state, never at import time) ─────────────────

let mediaVideo: HTMLVideoElement | null = null;
let mediaAudio: HTMLAudioElement | null = null;
let mediaCanvas: HTMLCanvasElement | null = null;
/** The element the CURRENT item plays through (null for canvas kinds). */
let activeEl: HTMLMediaElement | null = null;
/** MediaStream captured from the CURRENT item (tracks stopped on
 * switch/teardown to release the encoders). */
let activeStream: MediaStream | null = null;
/** Published LocalTrackPublications for the CURRENT item — the cleanup
 * list for switch/stop/teardown. Module-level, never $state. */
let publishedTracks: LocalTrackPublication[] = [];

// ── pdf.js (LAZY — the ~1MB bundle must never touch the main chunk) ────
type PdfDocProxy = {
	numPages: number;
	getPage(n: number): Promise<PdfPageProxy>;
	destroy(): Promise<void>;
};
type PdfPageProxy = {
	getViewport(o: { scale: number }): { width: number; height: number };
	render(o: {
		canvasContext: CanvasRenderingContext2D;
		viewport: unknown;
	}): { promise: Promise<void>; cancel(): void };
};
type PdfJsModule = {
	GlobalWorkerOptions: { workerSrc: string };
	getDocument(o: { url: string }): { promise: Promise<PdfDocProxy> };
};
let pdfMod: PdfJsModule | null = null;
let pdfDoc: PdfDocProxy | null = null;
let pdfRenderTask: { cancel(): void; promise: Promise<void> } | null = null;
let pdfSeq = 0;

/** Dynamic import + worker wiring (once). The static ?url import keeps
 * the worker asset hashed alongside the bundle without loading it. */
async function ensurePdfJs(): Promise<PdfJsModule> {
	if (pdfMod) return pdfMod;
	const [lib, workerUrl] = await Promise.all([
		import("pdfjs-dist"),
		import("pdfjs-dist/build/pdf.worker.min.mjs?url"),
	]);
	lib.GlobalWorkerOptions.workerSrc = workerUrl.default;
	pdfMod = lib as unknown as PdfJsModule;
	return pdfMod;
}

/** Render `pageNo` of `doc` onto the hidden canvas (white letterbox). */
/** Cached page render + the page it belongs to — zoom/pan recomposite
 * from this WITHOUT touching pdf.js again (instant, no re-render). */
let pdfOff: HTMLCanvasElement | null = null;
let pdfOffPage = 0;

/** Paint the cached page render onto the capture canvas with the
 * presenter's ZOOM + PAN (2026-10-27 scroll/zoom/pan support). */
function compositePdf(zoom: number, panX: number, panY: number): void {
	if (!pdfOff) return;
	const canvas = ensureCanvasEl();
	const ctx = canvas.getContext("2d");
	if (!ctx) return;
	ctx.fillStyle = "#ffffff";
	ctx.fillRect(0, 0, canvas.width, canvas.height);
	const base = letterboxRect(pdfOff.width, pdfOff.height, canvas.width, canvas.height);
	const drawW = base.w * zoom;
	const drawH = base.h * zoom;
	const x = base.x - panX;
	const y = base.y - panY;
	ctx.drawImage(pdfOff, x, y, drawW, drawH);
}

async function renderPdfPage(
	doc: PdfDocProxy,
	pageNo: number,
	zoom = 1,
	panX = 0,
	panY = 0,
): Promise<void> {
	const page = await doc.getPage(Math.max(1, Math.min(pageNo, doc.numPages)));
	const base = page.getViewport({ scale: 1 });
	const scale = Math.min(CANVAS_WIDTH / base.width, CANVAS_HEIGHT / base.height);
	const viewport = page.getViewport({ scale });
	const off = document.createElement("canvas");
	off.width = Math.max(1, Math.floor(viewport.width));
	off.height = Math.max(1, Math.floor(viewport.height));
	const task = page.render({
		canvasContext: off.getContext("2d") as CanvasRenderingContext2D,
		viewport,
	});
	pdfRenderTask = task;
	await task.promise;
	pdfRenderTask = null;
	pdfOff = off;
	pdfOffPage = pageNo;
	compositePdf(zoom, panX, panY);
}

/** Best-effort DOM/media call — a gone room or stopped track must never
 * throw through a switch or teardown. */
/** Human label for the share announcement (static = pdf/image/file). */
function safe(fn: () => void): void {
	try {
		fn();
	} catch {
		/* already gone */
	}
}

function applyHiddenStyle(el: HTMLElement): void {
	// Off-screen, NOT display:none — WebKit refuses to play/capture
	// non-rendered media elements (same reason the dock's remote audio
	// elements avoid display:none).
	el.setAttribute("aria-hidden", "true");
	el.style.cssText =
		"position:fixed;left:-9999px;top:0;width:2px;height:2px;opacity:0;pointer-events:none;";
}

/** Create the hidden singleton element of `tag` (video/audio/canvas). */
function ensureHiddenElement(
	tag: "video" | "audio" | "canvas",
): HTMLVideoElement | HTMLAudioElement | HTMLCanvasElement {
	if (typeof document === "undefined") throw new Error("Media share needs a browser");
	const el = document.createElement(tag) as
		| HTMLVideoElement
		| HTMLAudioElement
		| HTMLCanvasElement;
	if (tag === "canvas") {
		const canvas = el as HTMLCanvasElement;
		canvas.width = CANVAS_WIDTH;
		canvas.height = CANVAS_HEIGHT;
	} else {
		const media = el as HTMLVideoElement | HTMLAudioElement;
		media.preload = "auto";
		if (tag === "video") (media as HTMLVideoElement).playsInline = true;
		media.muted = true;
		wireMediaElement(media);
	}
	applyHiddenStyle(el);
	document.body.appendChild(el);
	return el;
}

function ensureVideoEl(): HTMLVideoElement {
	mediaVideo ??= ensureHiddenElement("video") as HTMLVideoElement;
	return mediaVideo;
}

function ensureAudioEl(): HTMLAudioElement {
	mediaAudio ??= ensureHiddenElement("audio") as HTMLAudioElement;
	return mediaAudio;
}

function ensureCanvasEl(): HTMLCanvasElement {
	mediaCanvas ??= ensureHiddenElement("canvas") as HTMLCanvasElement;
	return mediaCanvas;
}

/** captureStream is not in lib.dom for HTMLMediaElement (and Firefox
 * only has the moz-prefixed twin) — feature-detect through this shape. */
type CaptureStreamCapableMedia = HTMLMediaElement & {
	captureStream?: () => MediaStream;
	mozCaptureStream?: () => MediaStream;
};

/** Chromium `captureStream`, Firefox `mozCaptureStream`; Safari has
 * NEITHER → null (the caller surfaces CAPTURE_UNSUPPORTED_MSG). */
function elementCaptureStream(el: HTMLMediaElement): MediaStream | null {
	const cap = el as CaptureStreamCapableMedia;
	const fn = cap.captureStream ?? cap.mozCaptureStream;
	return typeof fn === "function" ? fn.call(el) : null;
}

function canvasCaptureStream(canvas: HTMLCanvasElement): MediaStream | null {
	if (typeof canvas.captureStream !== "function") return null;
	return canvas.captureStream(IMAGE_CAPTURE_FPS);
}

/** Resolve once media metadata is usable, with a hard timeout. */
function waitForMedia(el: HTMLMediaElement, timeoutMs = 15_000): Promise<void> {
	return new Promise((resolve, reject) => {
		if (el.readyState >= 1) {
			resolve();
			return;
		}
		const onMeta = () => {
			clearTimeout(timer);
			resolve();
		};
		const onErr = () => {
			clearTimeout(timer);
			reject(new Error("Could not decode that file — unsupported or corrupt media"));
		};
		const timer = setTimeout(() => {
			el.removeEventListener("loadedmetadata", onMeta);
			el.removeEventListener("error", onErr);
			reject(new Error("Timed out loading that media"));
		}, timeoutMs);
		el.addEventListener("loadedmetadata", onMeta, { once: true });
		el.addEventListener("error", onErr, { once: true });
	});
}

/** Load + decode an image from a URL (object URL or data URL). */
function decodeImage(src: string): Promise<HTMLImageElement> {
	return new Promise((resolve, reject) => {
		const img = new Image();
		img.onload = () => resolve(img);
		img.onerror = () => reject(new Error("Could not decode that image"));
		img.src = src;
	});
}

/** Contain-fit a source onto the shared letterbox canvas. */
function drawLetterboxed(
	canvas: HTMLCanvasElement,
	source: CanvasImageSource,
	natW: number,
	natH: number,
	background: string,
): void {
	const ctx = canvas.getContext("2d");
	if (!ctx) throw new Error("Canvas 2D unavailable in this browser");
	ctx.fillStyle = background;
	ctx.fillRect(0, 0, canvas.width, canvas.height);
	const rect = letterboxRect(natW, natH, canvas.width, canvas.height);
	if (rect.w > 0 && rect.h > 0) ctx.drawImage(source, rect.x, rect.y, rect.w, rect.h);
}

function xmlEscape(s: string): string {
	return s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

/** Serialize a SELF-CONTAINED HTML doc into an SVG `<foreignObject>`
 * document for canvas rasterization. LIMITATION (file header): no
 * external assets render; <script> is stripped. */
function htmlToForeignObjectSvg(html: string): string {
	const doc = new DOMParser().parseFromString(html, "text/html");
	doc.querySelectorAll("script").forEach((n) => n.remove());
	const styles = Array.from(doc.querySelectorAll("style"))
		.map((n) => n.textContent ?? "")
		.join("\n");
	const body = doc.body ?? doc.documentElement;
	const parts: string[] = [];
	for (const node of Array.from(body.childNodes)) {
		if (node.nodeType === 3) parts.push(xmlEscape(node.nodeValue ?? ""));
		else if (node.nodeType === 1) parts.push(new XMLSerializer().serializeToString(node));
	}
	const inner =
		`<div xmlns="http://www.w3.org/1999/xhtml" style="color:#111;font-family:sans-serif;">` +
		(styles ? `<style xmlns="http://www.w3.org/1999/xhtml">${xmlEscape(styles)}</style>` : "") +
		parts.join("") +
		`</div>`;
	return (
		`<svg xmlns="http://www.w3.org/2000/svg" width="${CANVAS_WIDTH}" height="${CANVAS_HEIGHT}">` +
		`<foreignObject width="100%" height="100%">${inner}</foreignObject></svg>`
	);
}

// ── the store ─────────────────────────────────────────────────────────

export class MediaShareStore {
	/** True while THIS client is the presenter (tracks published). */
	sharing = $state(false);
	/** Picked files, in pick order; object URLs alive while listed. */
	playlist = $state<MediaPlaylistItem[]>([]);
	/** Currently streaming item id (null while idle). */
	currentId = $state<string | null>(null);
	/** Mirrors the active element's play state (element events, no polling). */
	playing = $state(false);
	/** Playback clock — element `timeupdate`, or elapsed for canvas kinds. */
	t = $state(0);
	/** Media duration (0 for canvas kinds — no timeline). */
	duration = $state(0);
	/** Playback rate (0.5–2); captured audio is time-stretched for viewers. */
	rate = $state(1);
	/** PRESENTER-side monitor volume (viewers always get full audio). */
	volume = $state(1);
	/** Last failure — surfaced on the panel. */
	error = $state("");
	/** Latest presenter state seen on the data channel (viewers only). */
	viewerState = $state<MediaViewerState | null>(null);
	/** MediaSharePanel visibility (dock button toggles). */
	panelOpen = $state(false);
	/** PDF position (presenter + mirrored to viewers for the status line). */
	pdfPage = $state(1);
	pdfNumPages = $state(0);
	/** PDF viewport (2026-10-27): zoom 1 = fit, pan offsets in canvas px.
	 * The presenter drives them (wheel + drag + buttons); everyone sees
	 * the composed video. */
	pdfZoom = $state(1);
	pdfPanX = $state(0);
	pdfPanY = $state(0);

	/** The Room whose DataReceived listener is attached. */
	private wiredRoom: Room | null = null;
	/** 1s broadcaster — exists ONLY while sharing && playing. */
	private stateTimer: ReturnType<typeof setInterval> | null = null;
	/** Serializes item switches (publish is async; clicks are not). */
	private transitioning = false;

	get isPresenter(): boolean {
		return this.sharing;
	}

	get currentItem(): MediaPlaylistItem | null {
		if (this.currentId === null) return null;
		return this.playlist.find((i) => i.id === this.currentId) ?? null;
	}

	get currentIndex(): number {
		if (this.currentId === null) return -1;
		return this.playlist.findIndex((i) => i.id === this.currentId);
	}

	get canPrev(): boolean {
		return this.currentIndex > 0;
	}

	get canNext(): boolean {
		const idx = this.currentIndex;
		return idx !== -1 && idx < this.playlist.length - 1;
	}

	// ── presenter API ───────────────────────────────────────────────────

	/** Build the playlist from picked files and start the first streamable
	 * item; unsupported files and PDFs are refused via `error` (PDFs with
	 * unsupported types are skipped with a reason while the REST of the
	 * list streams. */
	async pickAndShare(files: FileList | File[]): Promise<void> {
		// SINGLE STAGE CONTROLLER (2026-10-27): a peer's media share owns
		// the stage — a second presenter would fight over screenTrack.
		{
			const myId = callStore.lkRoom?.localParticipant.identity;
			const peer = this.viewerState?.presenterIdentity;
			if (peer && myId && peer !== myId) {
				this.error = "Someone else is already sharing media — the stage is theirs";
				return;
			}
		}
		const list = Array.from(files ?? []);
		if (list.length === 0 || this.transitioning) return;
		if (!callStore.active || !callStore.lkRoom) {
			this.error = "Join a call first — media share rides the call room";
			return;
		}
		// canPublishSources is enforced server-side: voice = mic only.
		if (callStore.mode !== "meeting") {
			this.error = "Media share works in meetings — voice calls allow the microphone only";
			return;
		}
		// ONE PRESENTER (2026-10-29 user rule): media share WINS — a live
		// screen share stops and any board closes (no refusal traps).
		if (callStore.screenSharing) {
			await import("./media").then((m) => m.toggleScreenShare(callStore));
		}
		{
			const { doodleStore } = await import("./doodles.svelte");
			if (doodleStore.boardLive) {
				if (doodleStore.boardOpen) await doodleStore.closeBoard();
				else doodleStore.dropRemoteBoard();
			}
		}
		const items: MediaPlaylistItem[] = [];
		const refused: string[] = [];
		for (const file of list) {
			const kind = classifyMedia(file.type, file.name);
			if (kind === null) {
				refused.push(`${file.name} (unsupported type)`);
				continue;
			}
			items.push({
				id: newMediaItemId(),
				name: file.name,
				kind,
				url: URL.createObjectURL(file),
			});
		}
		if (items.length === 0) {
			this.error =
				refused.length > 0 ? `Nothing streamable: ${refused.join("; ")}` : "No files picked";
			return;
		}
		// A fresh pick REPLACES the previous playlist — its URLs die with it.
		this.revokePlaylist();
		this.error = refused.length > 0 ? `Skipped: ${refused.join("; ")}` : "";
		this.playlist = items;
		await this.startSelectedItem(items[0]);
	}

	/** Switch the live stream to another playlist item. */
	async switchTo(id: string): Promise<void> {
		if (id === this.currentId) return;
		const item = this.playlist.find((i) => i.id === id);
		if (!item) return;
		await this.startSelectedItem(item);
	}

	/** Next item; on the last item this is a no-op (loop is OFF). */
	async next(): Promise<void> {
		const idx = this.currentIndex;
		if (idx === -1 || idx >= this.playlist.length - 1) return;
		await this.startSelectedItem(this.playlist[idx + 1]);
	}

	/** Previous item; no-op on the first. */
	async prev(): Promise<void> {
		const idx = this.currentIndex;
		if (idx <= 0) return;
		await this.startSelectedItem(this.playlist[idx - 1]);
	}

	/** PDF page navigation — re-renders the hidden canvas; the published
	 * track follows (2 fps capture). No-op unless a PDF is streaming. */
	async setPdfPage(page: number): Promise<void> {
		const item = this.currentItem;
		if (!this.sharing || !item || item.kind !== "pdf" || !pdfDoc) return;
		const target = Math.max(1, Math.min(Math.floor(page) || 1, this.pdfNumPages || 1));
		if (target === this.pdfPage) return;
		pdfSeq += 1;
		const seq = pdfSeq;
		this.pdfPage = target;
		this.pdfPanX = 0;
		this.pdfPanY = 0;
		try {
			await renderPdfPage(pdfDoc, target, this.pdfZoom, this.pdfPanX, this.pdfPanY);
		} catch {
			return; // cancelled or corrupt page — keep the last rendered one
		}
		if (seq !== pdfSeq) return;
		this.broadcastState();
	}

	/** Clamp pan so the zoomed page can't fly off the canvas. */
	private clampPdfPan(): void {
		const canvas = pdfOff ? ensureCanvasEl() : null;
		if (!canvas || !pdfOff) {
			this.pdfPanX = 0;
			this.pdfPanY = 0;
			return;
		}
		const base = letterboxRect(pdfOff.width, pdfOff.height, canvas.width, canvas.height);
		const maxX = Math.max(0, base.w * this.pdfZoom - canvas.width);
		const maxY = Math.max(0, base.h * this.pdfZoom - canvas.height);
		this.pdfPanX = Math.max(0, Math.min(this.pdfPanX, maxX));
		this.pdfPanY = Math.max(0, Math.min(this.pdfPanY, maxY));
	}

	/** Recomposite the cached page at the current zoom/pan (no pdf.js). */
	private repaintPdf(): void {
		if (!this.sharing || !pdfOff || pdfOffPage !== this.pdfPage) return;
		this.clampPdfPan();
		compositePdf(this.pdfZoom, this.pdfPanX, this.pdfPanY);
	}

	/** PDF ZOOM (presenter): 1 = fit, up to 4x. Repaints from the cache. */
	async setPdfZoom(zoom: number): Promise<void> {
		const item = this.currentItem;
		if (!this.sharing || !item || item.kind !== "pdf" || !pdfDoc) return;
		this.pdfZoom = Math.max(1, Math.min(4, zoom));
		if (this.pdfZoom <= 1) {
			this.pdfPanX = 0;
			this.pdfPanY = 0;
		}
		this.repaintPdf();
		this.broadcastState();
	}

	/** PDF PAN (presenter drag / trackpad): deltas in canvas px. */
	panPdf(dx: number, dy: number): void {
		const item = this.currentItem;
		if (!this.sharing || !item || item.kind !== "pdf" || !pdfDoc || this.pdfZoom <= 1) return;
		this.pdfPanX += dx;
		this.pdfPanY += dy;
		this.repaintPdf();
	}

	/** Wheel accumulation for page flips at fit zoom. */
	#pdfWheelAccum = 0;

	/** PDF SCROLL (presenter wheel): zoomed -> pan; at an edge -> flip the
	 * page; at fit zoom -> accumulated wheel flips pages. */
	async scrollPdf(deltaY: number): Promise<void> {
		const item = this.currentItem;
		if (!this.sharing || !item || item.kind !== "pdf" || !pdfDoc) return;
		if (this.pdfZoom > 1) {
			const canvas = ensureCanvasEl();
			const base = pdfOff ? letterboxRect(pdfOff.width, pdfOff.height, canvas.width, canvas.height) : null;
			const maxY = base ? Math.max(0, base.h * this.pdfZoom - canvas.height) : 0;
			const atBottom = this.pdfPanY >= maxY - 1;
			const atTop = this.pdfPanY <= 0;
			if (deltaY > 0 && atBottom) {
				if (this.pdfPage < (this.pdfNumPages || 1)) {
					await this.setPdfPage(this.pdfPage + 1); // resets pan to top
				}
				return;
			}
			if (deltaY < 0 && atTop) {
				if (this.pdfPage > 1) {
					await this.setPdfPage(this.pdfPage - 1);
					// land at the BOTTOM of the previous page
					this.pdfPanY = Number.MAX_SAFE_INTEGER;
					this.repaintPdf();
				}
				return;
			}
			this.panPdf(0, deltaY);
			return;
		}
		// fit zoom: accumulate the wheel into page flips
		this.#pdfWheelAccum += deltaY;
		if (this.#pdfWheelAccum > 400) {
			this.#pdfWheelAccum = 0;
			await this.setPdfPage(this.pdfPage + 1);
		} else if (this.#pdfWheelAccum < -400) {
			this.#pdfWheelAccum = 0;
			await this.setPdfPage(this.pdfPage - 1);
		}
	}

	/** The current PDF page (1 when not a pdf — callers gate on kind). */
	get currentPage(): number {
		return this.pdfPage;
	}

	/** Total pages of the streaming PDF (0 when not a pdf). */
	get numPages(): number {
		return this.pdfNumPages;
	}

	/** `ended` auto-advance: next item, or full STOP after the last (no
	 * looping). Called from the element's `ended` listener. */
	async autoAdvance(): Promise<void> {
		if (!this.sharing) return;
		const idx = this.currentIndex;
		if (idx === -1 || idx >= this.playlist.length - 1) {
			await this.stop();
			return;
		}
		await this.startSelectedItem(this.playlist[idx + 1]);
	}

	/** Resume playback (element play() — the capture follows). */
	async play(): Promise<void> {
		if (!this.sharing) return;
		const el = activeEl;
		if (el) {
			try {
				await el.play();
			} catch {
				this.error = "Playback was blocked — press play again";
			}
			return;
		}
		// canvas kinds: no element clock — flip the broadcast state
		this.playing = true;
		this.syncBroadcastTimer();
		this.broadcastState();
	}

	/** Pause playback (element pause() — the capture freezes on viewers). */
	pause(): void {
		if (!this.sharing) return;
		const el = activeEl;
		if (el) {
			el.pause();
			return;
		}
		this.playing = false;
		this.syncBroadcastTimer();
		this.broadcastState();
	}

	/** Seek — pure element manipulation; the captureStream follows. */
	seek(t: number): void {
		if (!this.sharing) return;
		const el = activeEl;
		if (el) {
			const target = Math.max(0, this.duration > 0 ? Math.min(t, this.duration) : t);
			safe(() => {
				el.currentTime = target; // throws only before metadata exists
			});
			this.t = target; // optimistic; timeupdate confirms
		} else {
			this.t = Math.max(0, t); // canvas kinds: the elapsed counter
		}
		this.broadcastState();
	}

	/** Rate 0.5–2 — captured audio is time-stretched, so viewers get it. */
	setRate(rate: number): void {
		const clamped = Math.min(4, Math.max(0.25, Number.isFinite(rate) ? rate : 1));
		this.rate = clamped;
		if (activeEl) activeEl.playbackRate = clamped;
		this.broadcastState();
	}

	/** PRESENTER monitor volume (0 = muted). The element's volume/mute do
	 * NOT affect captured audio — viewers always hear the full level. */
	setVolume(volume: number): void {
		this.volume = clamp01(volume);
		if (activeEl) {
			activeEl.volume = this.volume;
			activeEl.muted = this.volume <= 0;
		}
	}

	/** Stop sharing: unpublish, stop capture tracks, revoke ALL object URLs. */
	async stop(): Promise<void> {
		this.clearBroadcastTimer();
		await this.unpublishCurrent();
		this.publishPayload(stoppedPayload());
		{
			const { refreshStageLine } = await import("./meeting-thread.svelte");
			void refreshStageLine();
		}
		this.revokePlaylist();
		this.playlist = [];
		this.currentId = null;
		this.sharing = false;
		this.playing = false;
		this.t = 0;
		this.duration = 0;
		// panelOpen + rate/volume survive — the presenter may re-pick.
	}

	// ── viewer/room wiring ──────────────────────────────────────────────

	/** Attach the DataReceived listener to the CURRENT call's room;
	 * idempotent per Room — the module-level $effect.root calls it on
	 * every join, so VIEWERS need zero component wiring. */
	ensureWired(): void {
		const room = callStore.lkRoom;
		if (!room || this.wiredRoom === room) return;
		this.unwire();
		room.on(RoomEvent.DataReceived, this.handleDataReceived);
		this.wiredRoom = room;
	}

	/** Detach listeners (call switch / teardown). */
	unwire(): void {
		const room = this.wiredRoom;
		if (room) room.off(RoomEvent.DataReceived, this.handleDataReceived);
		this.wiredRoom = null;
	}

	private handleDataReceived = (
		payload: Uint8Array,
		participant?: RemoteParticipant,
		_kind?: unknown,
		topic?: string,
	): void => {
		if (topic !== MEDIA_DATA_TOPIC) return;
		// LiveKit does not echo to the sender — drop own-identity packets
		// defensively anyway (mirrors doodles.svelte.ts).
		const me = callStore.lkRoom?.localParticipant.identity;
		if (participant && me && participant.identity === me) return;
		const msg = decodeMediaPayload(payload);
		if (!msg) return;
		if ("stopped" in msg) {
			this.viewerState = null;
			return;
		}
		this.viewerState = {
			presenterIdentity: msg.presenterIdentity,
			name: msg.name,
			mediaKind: msg.mediaKind,
			playing: msg.playing,
			t: msg.t,
			duration: msg.duration,
			at: Date.now(),
		};
	};

	// ── internals ───────────────────────────────────────────────────────

	private async startSelectedItem(item: MediaPlaylistItem): Promise<void> {
		if (this.transitioning) return;
		this.transitioning = true;
		try {
			await this.startItem(item);
		} catch (e) {
			await this.stop();
			this.error = e instanceof Error ? e.message : String(e);
		} finally {
			this.transitioning = false;
		}
	}

	/** Stop the current element, unpublish its tracks, release captures. */
	private async unpublishCurrent(): Promise<void> {
		mediaVideo?.pause();
		mediaAudio?.pause();
		const room = callStore.lkRoom;
		const pubs = publishedTracks;
		publishedTracks = [];
		if (room) {
			for (const pub of pubs) {
				const track = pub.track;
				if (track) await room.localParticipant.unpublishTrack(track).catch(() => {});
			}
		}
		if (activeStream) {
			for (const track of activeStream.getTracks()) safe(() => track.stop());
			activeStream = null;
		}
		// release the element's decoder
		for (const el of [mediaVideo, mediaAudio]) {
			if (!el) continue;
			el.removeAttribute("src");
			safe(() => el.load());
		}
		activeEl = null;
		// release the pdf.js document (worker + page trees)
		if (pdfRenderTask) {
			safe(() => pdfRenderTask?.cancel());
			pdfRenderTask = null;
		}
		if (pdfDoc) {
			const doc = pdfDoc;
			pdfDoc = null;
			safe(() => void doc.destroy());
		}
		this.pdfPage = 1;
		this.pdfNumPages = 0;
		this.pdfZoom = 1;
		this.pdfPanX = 0;
		this.pdfPanY = 0;
		pdfOff = null;
		pdfOffPage = 0;
	}

	/** Capture + publish ONE playlist item (the previous one is unwound). */
	private async startItem(item: MediaPlaylistItem): Promise<void> {
		const room = callStore.lkRoom;
		if (!room) throw new Error("No active call room");
		await this.unpublishCurrent();
		this.currentId = item.id;
		this.t = 0;
		this.duration = 0;
		this.playing = false;
		let stream: MediaStream | null = null;
		try {
			switch (item.kind) {
				case "pdf": {
					// pdf.js page rendering onto the hidden canvas — the published
					// canvas track keeps streaming across page changes (2 fps)
					const lib = await ensurePdfJs();
					if (pdfDoc) {
						safe(() => void pdfDoc?.destroy());
						pdfDoc = null;
					}
					const doc = await lib.getDocument({ url: item.url }).promise;
					pdfDoc = doc;
					this.pdfNumPages = doc.numPages;
					pdfSeq += 1;
					const seq = pdfSeq;
					this.pdfPage = 1;
					this.pdfZoom = 1;
					this.pdfPanX = 0;
					this.pdfPanY = 0;
					await renderPdfPage(doc, 1, 1, 0, 0);
					if (seq !== pdfSeq) return; // superseded mid-render
					stream = canvasCaptureStream(ensureCanvasEl());
					break;
				}
				case "video":
				case "audio": {
					const el = item.kind === "video" ? ensureVideoEl() : ensureAudioEl();
					activeEl = el;
					el.src = item.url;
					// ⚠️ mute does NOT silence the captured audio (DOM capture
					// spec) — it only keeps the media out of the presenter's
					// SPEAKERS (no mic bleed). Viewers get the full track.
					el.muted = true;
					el.volume = clamp01(this.volume);
					el.playbackRate = this.rate;
					await waitForMedia(el);
					await el.play(); // muted → autoplay-policy-safe
					stream = elementCaptureStream(el);
					if (!stream) throw new Error(CAPTURE_UNSUPPORTED_MSG);
					break;
				}
				case "image": {
					const img = await decodeImage(item.url);
					const canvas = ensureCanvasEl();
					drawLetterboxed(canvas, img, img.naturalWidth, img.naturalHeight, "#000000");
					stream = canvasCaptureStream(canvas);
					break;
				}
				case "html": {
					const res = await fetch(item.url);
					const svg = htmlToForeignObjectSvg(await res.text());
					const img = await decodeImage(
						`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`,
					);
					const canvas = ensureCanvasEl();
					drawLetterboxed(canvas, img, img.naturalWidth, img.naturalHeight, "#ffffff");
					stream = canvasCaptureStream(canvas);
					break;
				}
			}
			if (!stream || stream.getTracks().length === 0) {
				throw new Error("Capture produced no tracks — nothing to publish");
			}
			activeStream = stream;
			await this.publishCapture(
				stream,
				item.kind === "image" || item.kind === "html" || item.kind === "pdf",
			);
			wireLateAudio(stream);
			// ANNOUNCE (2026-10-27): the ONE rolling stage line updates.
			{
				const { refreshStageLine } = await import("./meeting-thread.svelte");
				void refreshStageLine();
			}
		} catch (e) {
			await this.unpublishCurrent();
			this.currentId = null;
			throw e;
		}
		this.sharing = true;
		this.error = "";
		this.ensureWired();
		this.broadcastState();
		this.syncBroadcastTimer();
	}

	/** Publish every live track of a captured stream. The VIDEO track is
	 * forced to `Track.Source.ScreenShare` so the EXISTING stage logic
	 * (`pub.source === ScreenShare → callStore.screenTrack`) shows it on
	 * every viewer with zero changes; the AUDIO track rides
	 * `ScreenShareAudio` — the stage handler deliberately does NOT map
	 * that source onto screenTrack (an audio track landing in the stage
	 * <video> would break it), and the generic remote-audio attach in
	 * calls/media.ts plays it for everyone. */
	private async publishCapture(stream: MediaStream, staticContent: boolean): Promise<void> {
		const room = callStore.lkRoom;
		if (!room) throw new Error("No active call room");
		for (const mediaTrack of stream.getTracks()) {
			if (mediaTrack.readyState !== "live") continue;
			if (staticContent && mediaTrack.kind === "video") {
				safe(() => {
					mediaTrack.contentHint = "detail"; // sharp text (AGENTS.md)
				});
			}
			const isVideo = mediaTrack.kind === "video";
			const pub = await room.localParticipant.publishTrack(mediaTrack, {
				name: MEDIA_TRACK_NAME,
				source: isVideo ? Track.Source.ScreenShare : Track.Source.ScreenShareAudio,
				// ⚠️ screen-sourced tracks read screenShareEncoding (NOT
				// videoEncoding) — see AGENTS.md "Screen share quality".
				screenShareEncoding: isVideo
					? { maxBitrate: MEDIA_VIDEO_MAX_BITRATE, maxFramerate: MEDIA_VIDEO_MAX_FRAMERATE }
					: undefined,
			});
			publishedTracks.push(pub);
		}
	}

	/** Chromium can hand the audio track to the captured stream slightly
	 * AFTER play() starts (lazy audio pipeline) — publish late arrivals
	 * too, so files with sound are never silent for viewers.
	 * (Public: the module-level `addtrack` hook calls it.) */
	async publishLateTrack(track: MediaStreamTrack): Promise<void> {
		if (!this.sharing || track.kind !== "audio" || track.readyState !== "live") return;
		const room = callStore.lkRoom;
		if (!room) return;
		const already = publishedTracks.some(
			(pub) =>
				(pub.track as unknown as { mediaStreamTrack?: MediaStreamTrack })?.mediaStreamTrack ===
				track,
		);
		if (already) return;
		const pub = await room.localParticipant.publishTrack(track, {
			name: MEDIA_TRACK_NAME,
			source: Track.Source.ScreenShareAudio,
		});
		publishedTracks.push(pub);
	}

	// (Public: the module-level element-event wiring calls these.)
	/** Push the current presenter state onto the data channel. */
	broadcastState(): void {
		const room = callStore.lkRoom;
		const item = this.currentItem;
		if (!room || !item) return;
		this.publishPayload(
			statePayload({
				presenterIdentity: room.localParticipant.identity,
				name: item.name,
				mediaKind: item.kind,
				playing: this.playing,
				t: this.t,
				duration: this.duration,
				...(item.kind === "pdf"
					? { page: this.pdfPage, numPages: this.pdfNumPages, zoom: this.pdfZoom }
					: {}),
			}),
		);
	}

	private publishPayload(payload: MediaSharePayload): void {
		const room = callStore.lkRoom;
		if (!room) return;
		try {
			void room.localParticipant
				.publishData(encodeMediaPayload(payload), { reliable: false, topic: MEDIA_DATA_TOPIC })
				.catch(() => {
					/* reconnecting — the next tick / control change re-sends */
				});
		} catch {
			/* never let a status packet break the call */
		}
	}

	/** The 1s broadcaster exists ONLY while sharing && playing. */
	syncBroadcastTimer(): void {
		const active = this.sharing && this.playing;
		if (active && this.stateTimer === null && browser) {
			this.stateTimer = setInterval(() => {
				if (!(this.sharing && this.playing)) {
					this.clearBroadcastTimer();
					return;
				}
				// canvas kinds have no element clock — tick their elapsed
				const item = this.currentItem;
				if (item && CANVAS_KINDS.includes(item.kind)) this.t += 1;
				this.broadcastState();
			}, 1_000);
		} else if (!active && this.stateTimer !== null) {
			this.clearBroadcastTimer();
		}
	}

	private clearBroadcastTimer(): void {
		if (this.stateTimer !== null) {
			clearInterval(this.stateTimer);
			this.stateTimer = null;
		}
	}

	/** Revoke every object URL in the playlist (stop / teardown / re-pick). */
	private revokePlaylist(): void {
		for (const item of this.playlist) safe(() => URL.revokeObjectURL(item.url));
	}

	/** Wipe EVERYTHING — call teardown / new call (the $effect.root
	 * below). Sync on purpose: the async unpublish is fire-and-forget
	 * (the room is going away anyway), captures stop inline. */
	reset(): void {
		this.clearBroadcastTimer();
		void this.unpublishCurrent().catch(() => {});
		this.publishPayload(stoppedPayload());
		this.revokePlaylist();
		this.playlist = [];
		this.currentId = null;
		this.sharing = false;
		this.playing = false;
		this.t = 0;
		this.duration = 0;
		this.error = "";
		this.viewerState = null;
		this.panelOpen = false;
		this.unwire();
	}
}

export const mediaShareStore = new MediaShareStore();

/** Late audio arrivals → publish (module-level addtrack hook). */
function wireLateAudio(stream: MediaStream): void {
	stream.addEventListener("addtrack", (e) => {
		const track = (e as MediaStreamTrackEvent).track;
		if (track) void mediaShareStore.publishLateTrack(track).catch(() => {});
	});
}

/** Element → store state mirroring (attached once, at element creation). */
function wireMediaElement(el: HTMLMediaElement): void {
	const mine = () => mediaShareStore.sharing && activeEl === el;
	const setPlaying = (playing: boolean) => {
		if (!mine()) return;
		mediaShareStore.playing = playing;
		mediaShareStore.syncBroadcastTimer();
		mediaShareStore.broadcastState();
	};
	el.addEventListener("timeupdate", () => {
		if (mine()) mediaShareStore.t = el.currentTime;
	});
	const mirrorDuration = () => {
		if (mine()) mediaShareStore.duration = Number.isFinite(el.duration) ? el.duration : 0;
	};
	el.addEventListener("durationchange", mirrorDuration);
	el.addEventListener("loadedmetadata", mirrorDuration);
	el.addEventListener("play", () => setPlaying(true));
	el.addEventListener("pause", () => setPlaying(false));
	el.addEventListener("ended", () => {
		if (!mine()) return;
		mediaShareStore.playing = false;
		mediaShareStore.syncBroadcastTimer();
		void mediaShareStore.autoAdvance();
	});
}

if (browser) {
	// Call lifecycle (doodles.svelte.ts pattern): every `active` flip
	// wipes the store — media never outlives the call — and re-wires
	// DataReceived for the CURRENT room so VIEWERS need zero wiring.
	$effect.root(() => {
		$effect(() => {
			void callStore.active; // tracked
			if (callStore.active) mediaShareStore.ensureWired();
			else mediaShareStore.reset();
		});
	});
}

// Register with the doodle store (its board-open race guard reads the
// media presenter without a static import cycle).
import("./doodles.svelte").then((m) => m.registerMediaShareStore({ mediaShareStore }));
