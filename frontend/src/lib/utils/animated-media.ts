/**
 * Animated media toolkit (2026-10) — everything behind the "Motion & media"
 * preferences:
 *
 *  - ANIMATION METADATA: `fetchAnimationInfo(url)` fetches an avatar/image's
 *    bytes once (HTTP-cache-shared with the <img>) and parses the GIF/WebP
 *    structure for `animated` + total loop `durationMs` — the exact timing
 *    the loop-pause cycle needs. Session-cached per URL.
 *  - FIRST-FRAME FREEZE: `decodeFirstFrame(blob)` → ImageBitmap of frame 0
 *    (`createImageBitmap` decodes frame 0 of an animated GIF/WebP by spec),
 *    drawn into a <canvas> — the only reliable way to still a GIF in the
 *    browser.
 *  - BROWSER GIF→WEBP CONVERSION: `convertGifToWebp()` decodes the GIF
 *    frames (gifuct-js), composites them honoring disposal methods, encodes
 *    each full frame via canvas.toBlob('image/webp') and re-assembles the
 *    single-frame WebPs into one animated WebP container (RIFF: VP8X +
 *    ANIM + ANMF×N). No server round-trip, no wasm blob.
 *
 * WebP container constants below follow the RIFF container spec
 * (developers.google.com/speed/webp/docs/riff); the assembled files are
 * verified in animated-webp-e2e.tmp.mjs against Chrome's own ImageDecoder.
 */
import { parseGIF, decompressFrames } from "gifuct-js";

export interface AnimationInfo {
	/** Multi-frame image (or any video). */
	animated: boolean;
	/** Total loop length in ms (summed frame delays); null when unknown. */
	durationMs: number | null;
}

/** Cap before we refuse to fetch+parse an image just to probe it (chat
 *  attachments carry authoritative server metadata; this only guards the
 *  avatar/markdown fallback path). */
const PROBE_MAX_BYTES = 30 * 1024 * 1024;

/** gifuct frame cap for conversion — beyond ~500 frames (≈ 40s at 80ms)
 *  the per-frame encode dominates; fail with a clear message instead. */
export const CONVERT_MAX_FRAMES = 500;

// ── byte-level structure parsing ─────────────────────────────────────

/** Parse a GIF buffer's frame delays (ms) from the Graphic Control
 *  Extensions — metadata-only, no LZW decoding. */
function parseGifDuration(buf: ArrayBuffer): AnimationInfo {
	const bytes = new Uint8Array(buf);
	if (bytes.length < 13 || (bytes[0] !== 0x47 || bytes[1] !== 0x49)) return { animated: false, durationMs: null };
	let frames = 0;
	let totalMs = 0;
	let pendingDelay: number | null = null; // GCE may precede the image descriptor
	// the global color table (if any) sits between the 13-byte logical
	// screen descriptor and the first block
	let p = 13;
	const lsdPacked = bytes[10];
	if (lsdPacked & 0x80) p += 3 * (1 << ((lsdPacked & 0x07) + 1));
	const skipSubBlocks = (start: number): number => {
		let q = start;
		while (q < bytes.length) {
			const size = bytes[q++];
			if (size === 0) break;
			q += size;
		}
		return q;
	};
	while (p < bytes.length) {
		const b = bytes[p++];
		if (b === 0x3b) break; // trailer
		if (b === 0x21) {
			// extension: label + sub-blocks
			const label = bytes[p++];
			if (label === 0xf9 && p + 4 <= bytes.length) {
				// Graphic Control Extension: size byte, packed, delay u16 LE in 1/100s
				const delayCs = bytes[p + 2] | (bytes[p + 3] << 8);
				pendingDelay = delayCs * 10;
				p += 1 + bytes[p]; // the size byte itself + its data bytes
				p++; // block terminator
			} else {
				p = skipSubBlocks(p);
			}
		} else if (b === 0x2c) {
			// image descriptor: 9 fixed bytes + optional local color table,
			// then the LZW min-code-size byte, then data sub-blocks
			const packed = bytes[p + 8];
			p += 9;
			if (packed & 0x80) p += 3 * (1 << ((packed & 0x07) + 1));
			p++; // LZW minimum code size
			p = skipSubBlocks(p);
			frames += 1;
			totalMs += Math.max(pendingDelay ?? 0, 0);
			pendingDelay = null;
		} else {
			break; // unknown block — stop scanning
		}
	}
	if (frames <= 1) return { animated: false, durationMs: null };
	return { animated: true, durationMs: Math.max(totalMs, frames * 10) };
}

function readU24le(bytes: Uint8Array, at: number): number {
	return bytes[at] | (bytes[at + 1] << 8) | (bytes[at + 2] << 16);
}

/** Parse an (animated) WebP: VP8X animation flag + ANMF frame durations. */
function parseWebpDuration(buf: ArrayBuffer): AnimationInfo {
	const bytes = new Uint8Array(buf);
	if (bytes.length < 20 || bytes[0] !== 0x52 /* R */) return { animated: false, durationMs: null };
	// walk RIFF chunks looking for VP8X / ANMF
	let p = 12; // 'RIFF' u32 'WEBP'
	let animated = false;
	let totalMs = 0;
	let frames = 0;
	while (p + 8 <= bytes.length) {
		const fourcc = String.fromCharCode(bytes[p], bytes[p + 1], bytes[p + 2], bytes[p + 3]);
		const size = bytes[p + 4] | (bytes[p + 5] << 8) | (bytes[p + 6] << 16) | (bytes[p + 7] << 24);
		const body = p + 8;
		if (fourcc === "VP8X") {
			animated = (bytes[body] & 0x02) !== 0; // ANIMATION_FLAG (spec bit 1)
		} else if (fourcc === "ANMF") {
			frames += 1;
			// duration u24 sits at payload offset 12 (after x, y, w-1, h-1)
			totalMs += readU24le(bytes, body + 12);
		}
		p = body + size + (size & 1); // chunks pad to even sizes
	}
	if (!animated || frames <= 1) return { animated: false, durationMs: null };
	return { animated: true, durationMs: Math.max(totalMs, frames * 10) };
}

export function parseAnimationBytes(buf: ArrayBuffer): AnimationInfo {
	const bytes = new Uint8Array(buf);
	if (bytes[0] === 0x47 && bytes[1] === 0x49) return parseGifDuration(buf); // 'GI'
	if (bytes[0] === 0x52 && bytes[8] === 0x57) return parseWebpDuration(buf); // 'RIFF…WEBP'
	return { animated: false, durationMs: null };
}

// ── fetch + cache ────────────────────────────────────────────────────

/** Whether a URL is a gif/webp source (extensions survive into storage
 *  keys: `/api/media/<key>` keeps the original filename's extension). */
export function isAnimatedMediaUrl(url: string | null | undefined): boolean {
	if (!url) return false;
	return /\.(gif|webp)(?:[?#]|$)/i.test(url);
}

const infoCache = new Map<string, Promise<AnimationInfo | null>>();

export function fetchAnimationInfo(url: string): Promise<AnimationInfo | null> {
	const cached = infoCache.get(url);
	if (cached) return cached;
	const promise = (async (): Promise<AnimationInfo | null> => {
		try {
			const res = await fetch(url, { credentials: "include" });
			if (!res.ok) return null;
			const len = Number(res.headers.get("content-length") || 0);
			const buf = await res.arrayBuffer();
			if (buf.byteLength > PROBE_MAX_BYTES) {
				// too heavy to have fetched just for metadata — caller falls back
				// to a mime heuristic
				return null;
			}
			return parseAnimationBytes(buf);
		} catch {
			return null;
		}
	})();
	infoCache.set(url, promise);
	return promise;
}

// ── first-frame decoding (the freeze) ────────────────────────────────

const frameCache = new Map<string, Promise<ImageBitmap | null>>();

/** Decode frame 0 of an animated image (also fine for static ones) at a
 *  bounded size — bitmaps are shared per URL across every mounted avatar. */
export function firstFrameBitmap(url: string, maxDim = 256): Promise<ImageBitmap | null> {
	const key = `${url}@${maxDim}`;
	const cached = frameCache.get(key);
	if (cached) return cached;
	const promise = (async (): Promise<ImageBitmap | null> => {
		try {
			const res = await fetch(url, { credentials: "include" });
			if (!res.ok) return null;
			const blob = await res.blob();
			try {
				// decode NATURAL dims first: setting resizeWidth AND resizeHeight
				// to the same value SQUASHES non-square images (avatars rendered
				// as stretched ellipses with the artwork's frame edges showing —
				// the "bordered background" regression of 2026-10). Scale
				// proportionally instead; the canvas element's object-fit:cover
				// does the cropping per surface.
				const natural = await createImageBitmap(blob);
				const { width: nw, height: nh } = natural;
				natural.close();
				if (nw <= maxDim && nh <= maxDim) return await createImageBitmap(blob);
				const scale = Math.min(maxDim / nw, maxDim / nh);
				const w = Math.max(1, Math.round(nw * scale));
				const h = Math.max(1, Math.round(nh * scale));
				return await createImageBitmap(blob, { resizeWidth: w, resizeHeight: h, resizeQuality: "medium" });
			} catch {
				return await createImageBitmap(blob); // older engines: natural size
			}
		} catch {
			return null;
		}
	})();
	frameCache.set(key, promise);
	return promise;
}

// ── browser-side GIF → animated WebP conversion ──────────────────────

function u24le(v: number): number[] {
	return [v & 0xff, (v >>> 8) & 0xff, (v >>> 16) & 0xff];
}

function u32le(v: number): number[] {
	return [v & 0xff, (v >>> 8) & 0xff, (v >>> 16) & 0xff, (v >>> 24) & 0xff];
}

function riffChunk(fourcc: string, payload: Uint8Array): Uint8Array {
	const out = new Uint8Array(8 + payload.length + (payload.length & 1));
	for (let i = 0; i < 4; i++) out[i] = fourcc.charCodeAt(i);
	new Uint8Array(u32le(payload.length)).forEach((b, i) => (out[4 + i] = b));
	out.set(payload, 8);
	return out;
}

function concat(chunks: Uint8Array[]): Uint8Array {
	const total = chunks.reduce((n, c) => n + c.length, 0);
	const out = new Uint8Array(total);
	let at = 0;
	for (const c of chunks) {
		out.set(c, at);
		at += c.length;
	}
	return out;
}

/** Extract the frame bitstream from a single-frame canvas-produced WebP:
 *  the ALPH?/VP8/VP8L chunks VERBATIM (fourcc + size + data — the ANMF
 *  frame data embeds a complete normal bitstream, headers included). */
function extractBitstream(webpBytes: Uint8Array): Uint8Array | null {
	const parts: Uint8Array[] = [];
	let p = 12;
	while (p + 8 <= webpBytes.length) {
		const fourcc = String.fromCharCode(webpBytes[p], webpBytes[p + 1], webpBytes[p + 2], webpBytes[p + 3]);
		const size =
			webpBytes[p + 4] | (webpBytes[p + 5] << 8) | (webpBytes[p + 6] << 16) | (webpBytes[p + 7] << 24);
		const body = p + 8;
		if (fourcc === "VP8 " || fourcc === "VP8L" || fourcc === "ALPH") {
			parts.push(webpBytes.subarray(p, body + size + (size & 1)));
		}
		p = body + size + (size & 1);
	}
	return parts.length ? concat(parts) : null;
}

async function canvasToWebpBitstream(canvas: HTMLCanvasElement, quality: number): Promise<{ blob: Blob; bitstream: Uint8Array } | null> {
	const blob: Blob | null = await new Promise((resolve) => canvas.toBlob(resolve, "image/webp", quality));
	if (!blob || blob.type !== "image/webp") return null; // browser can't encode webp (Safari)
	const bitstream = extractBitstream(new Uint8Array(await blob.arrayBuffer()));
	if (!bitstream) return null;
	return { blob, bitstream };
}

function frameCanvas(w: number, h: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
	const c = document.createElement("canvas");
	c.width = w;
	c.height = h;
	return [c, c.getContext("2d", { willReadFrequently: false })!];
}

export interface GifToWebpResult {
	file: File;
	frames: number;
	originalBytes: number;
	convertedBytes: number;
}

/**
 * Convert an animated GIF File to an animated WebP File — entirely in the
 * browser. Frames are composited to FULL-canvas snapshots (disposal
 * methods applied), so every ANMF frame carries the "do not blend" flag
 * and simply replaces the canvas. Static GIFs become plain single-frame
 * WebP. Throws with a human message when the browser can't encode WebP
 * (Safari) or the GIF is unreasonable.
 */
export async function convertGifToWebp(
	file: File,
	opts: { quality?: number; onProgress?: (done: number, total: number) => void } = {},
): Promise<GifToWebpResult> {
	const quality = opts.quality ?? 0.8;
	const buf = await file.arrayBuffer();
	const gif = parseGIF(buf);
	const lsd = (gif as { lsd?: { width: number; height: number } }).lsd ?? { width: 0, height: 0 };
	const width = lsd.width || 1;
	const height = lsd.height || 1;
	const frames = decompressFrames(gif, true);
	if (frames.length === 0) throw new Error("This GIF has no decodable frames");
	if (frames.length > CONVERT_MAX_FRAMES) {
		throw new Error(`Too many frames (${frames}) — try a shorter GIF`);
	}

	const [comp, compCtx] = frameCanvas(width, height);
	const [patch, patchCtx] = frameCanvas(1, 1);
	let previous: ImageBitmap | HTMLCanvasElement | null = null;
	let hasAlpha = false;

	const bitstreams: Uint8Array[] = [];
	const durations: number[] = [];
	let firstFrameBlob: Blob | null = null;
	for (let i = 0; i < frames.length; i++) {
		const f = frames[i];
		const dims = f.dims as { top: number; left: number; width: number; height: number };
		if (f.disposalType === 3) previous = await createImageBitmap(comp); // restore-to-previous snapshot
		// draw the frame patch at its offsets
		patch.width = Math.max(1, dims.width);
		patch.height = Math.max(1, dims.height);
		patchCtx.putImageData(new ImageData(new Uint8ClampedArray(f.patch), dims.width, dims.height), 0, 0);
		compCtx.drawImage(patch, dims.left, dims.top);
		// snapshot BEFORE disposal so the encoded frame shows this frame
		const [snap] = frameCanvas(width, height);
		snap.getContext("2d")!.drawImage(comp, 0, 0);
		if (!hasAlpha) {
			const data = snap.getContext("2d")!.getImageData(0, 0, width, height).data;
			for (let a = 3; a < data.length; a += 4) {
				if (data[a] < 250) {
					hasAlpha = true;
					break;
				}
			}
		}
		const encoded = await canvasToWebpBitstream(snap, quality);
		if (!encoded) throw new Error("Your browser can't encode WebP images — attach the original GIF instead.");
		bitstreams.push(encoded.bitstream);
		if (i === 0) firstFrameBlob = encoded.blob; // single-frame GIFs ship this as-is
		durations.push(Math.max(f.delay || 100, 20));
		// apply disposal for the NEXT frame
		if (f.disposalType === 2) compCtx.clearRect(dims.left, dims.top, dims.width, dims.height);
		else if (f.disposalType === 3 && previous) compCtx.drawImage(previous, 0, 0);
		opts.onProgress?.(i + 1, frames.length);
	}

	let out: Uint8Array;
	if (bitstreams.length === 1 && firstFrameBlob) {
		// single-frame gif → the canvas-produced WebP as-is
		out = new Uint8Array(await firstFrameBlob.arrayBuffer());
	} else {
		// animated container: VP8X (canvas dims + anim flag) + ANIM + ANMF×N
		const vp8x = new Uint8Array([
			hasAlpha ? 0x12 : 0x02, // flags: animation (+ alpha when seen)
			0, 0, 0, // reserved (3 bytes — VP8X payload is exactly 10)
			...u24le(width - 1),
			...u24le(height - 1),
		]);
		const anim = new Uint8Array([0, 0, 0, 0, 0, 0]); // black transparent bg + loop forever
		const anmfs = bitstreams.map((bs, i) => {
			const head = new Uint8Array([
				...u24le(0), // x
				...u24le(0), // y
				...u24le(width - 1),
				...u24le(height - 1),
				...u24le(durations[i]),
				// flags: bit0 B=1 "do not blend" + bit1 D=1 "dispose to background"
				// — full-canvas frames REPLACE the canvas (no ghosting). This is
				// byte-for-byte what libwebp itself writes for full frames; the
				// bit positions were verified against Chrome's demuxer
				// (flagscan: values with flag&0x03==0 ghost, 0x01/0x02/0x03 don't).
				0x03,
			]);
			return riffChunk("ANMF", concat([head, bs]));
		});
		const body = concat([new Uint8Array([0x57, 0x45, 0x42, 0x50]), riffChunk("VP8X", vp8x), riffChunk("ANIM", anim), ...anmfs]);
		out = riffChunk("RIFF", body);
	}

	const blob = new Blob([out as BlobPart], { type: "image/webp" });
	const base = (file.name || "image").replace(/\.[^.]+$/, "");
	return {
		file: new File([blob], `${base}.webp`, { type: "image/webp" }),
		frames: bitstreams.length,
		originalBytes: file.size,
		convertedBytes: blob.size,
	};
}
