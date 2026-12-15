/**
 * video-convert.ts — IN-BROWSER video → WebM via WASM ffmpeg (2026-10).
 *
 * The staged-chip "→ WebM" action runs ffmpeg.wasm entirely client-side:
 * the staged attachment's bytes are fetched back, re-encoded (VP8 + Vorbis,
 * ≤720p ceiling, CRF 32 — the same "shrink for chat" preset the old server
 * endpoint used) and uploaded as a new attachment. No server transcoding.
 *
 * The runtime is LAZY: `scripts/copy-ffmpeg-assets.mjs` (predev/prebuild)
 * stages the UMD build into static/ffmpeg/ (~31 MB), and this module only
 * fetches it the first time a user actually converts — wrapped in blob URLs
 * per the ffmpeg.wasm docs so the blob worker can load them everywhere.
 *
 * GIF→WebP conversion does NOT use ffmpeg — it has its own encoder
 * (utils/animated-media.ts, gifuct + canvas), which is faster and verified.
 */
import { browser } from "$app/environment";

interface FFmpegLogEvent {
	type: string;
	message: string;
}
interface FFmpegProgressEvent {
	progress: number;
	time: number;
}
interface FFmpegLike {
	on(event: "log", cb: (e: FFmpegLogEvent) => void): void;
	on(event: "progress", cb: (e: FFmpegProgressEvent) => void): void;
	off(event: "log", cb: (e: FFmpegLogEvent) => void): void;
	off(event: "progress", cb: (e: FFmpegProgressEvent) => void): void;
	load(config: { coreURL: string; wasmURL: string; classWorkerURL?: string }): Promise<boolean>;
	writeFile(path: string, data: Uint8Array): Promise<boolean>;
	readFile(path: string): Promise<Uint8Array | string>;
	deleteFile(path: string): Promise<boolean>;
	exec(args: string[]): Promise<number>;
	terminate(): void;
}

declare global {
	interface Window {
		FFmpegWASM?: { FFmpeg: new () => FFmpegLike };
	}
}

const FFMPEG_BASE = "/ffmpeg";
/** Same "shrink for chat" preset the server endpoint used: VP8 + Vorbis
 *  (playable everywhere), 720p ceiling, CRF 32. */
const WEBM_ARGS = (input: string, output: string) => [
	"-i",
	input,
	"-c:v",
	"libvpx",
	"-crf",
	"32",
	"-b:v",
	"1M",
	"-vf",
	"scale=-2:'min(720,ih)'",
	"-pix_fmt",
	"yuv420p",
	"-c:a",
	"libvorbis",
	"-q:a",
	"4",
	"-y",
	output,
];

async function toBlobURL(url: string, mime: string): Promise<string> {
	const buf = await fetch(url).then((r) => {
		if (!r.ok) throw new Error(`ffmpeg.wasm asset missing: ${url} (${r.status})`);
		return r.arrayBuffer();
	});
	return URL.createObjectURL(new Blob([buf], { type: mime }));
}

function loadScript(src: string): Promise<void> {
	return new Promise((resolve, reject) => {
		const el = document.createElement("script");
		el.src = src;
		el.onload = () => resolve();
		el.onerror = () => reject(new Error(`Failed to load ${src}`));
		document.head.appendChild(el);
	});
}

let instancePromise: Promise<FFmpegLike> | null = null;

/** The shared ffmpeg.wasm instance — created on first use, reset on failure
 *  (an OOM'd worker is dead; the next conversion gets a fresh one). */
function getFFmpeg(): Promise<FFmpegLike> {
	if (!instancePromise) {
		instancePromise = (async () => {
			if (!window.FFmpegWASM) await loadScript(`${FFMPEG_BASE}/ffmpeg.js`);
			const Ctor = window.FFmpegWASM?.FFmpeg;
			if (!Ctor) throw new Error("ffmpeg.wasm runtime did not load");
			const ffmpeg = new Ctor();
			// The UMD build resolves its WORKER chunk relative to the loaded
			// script (/ffmpeg/814.ffmpeg.js) — do NOT pass classWorkerURL: a
			// blob worker cannot import the blob core ("Cannot find module
			// blob:…"). Core + wasm still load through blobs per the docs.
			const [coreURL, wasmURL] = await Promise.all([
				toBlobURL(`${FFMPEG_BASE}/ffmpeg-core.js`, "text/javascript"),
				toBlobURL(`${FFMPEG_BASE}/ffmpeg-core.wasm`, "application/wasm"),
			]);
			await ffmpeg.load({ coreURL, wasmURL });
			return ffmpeg;
		})();
		instancePromise.catch(() => {
			instancePromise = null; // a failed boot must not poison future loads
		});
	}
	return instancePromise;
}

function resetFFmpeg() {
	instancePromise
		?.then((f) => {
			try {
				f.terminate();
			} catch {
				/* already dead */
			}
		})
		.catch(() => {});
	instancePromise = null;
}

export interface VideoToWebmResult {
	file: File;
	originalBytes: number;
	convertedBytes: number;
}

/** Convert a video File to WebM in the browser (WASM ffmpeg).
 *  Throws with a human-readable message (last ffmpeg log line) on failure. */
export async function convertVideoToWebm(
	file: File,
	opts: { onProgress?: (pct: number) => void } = {},
): Promise<VideoToWebmResult> {
	if (!browser) throw new Error("Video conversion runs in the browser only");
	const ffmpeg = await getFFmpeg();
	const ext = file.name.includes(".") ? `.${file.name.split(".").pop()}` : ".bin";
	const inName = `input${ext}`;
	const outName = "output.webm";
	const logs: string[] = [];
	const onLog = (e: FFmpegLogEvent) => {
		if (e.message) {
			logs.push(e.message);
			if (logs.length > 40) logs.shift();
		}
	};
	const onProgress = (e: FFmpegProgressEvent) => {
		const pct = Math.round(Math.max(0, Math.min(1, e.progress || 0)) * 100);
		opts.onProgress?.(pct);
	};
	await ffmpeg.writeFile(inName, new Uint8Array(await file.arrayBuffer()));
	ffmpeg.on("log", onLog);
	ffmpeg.on("progress", onProgress);
	try {
		const code = await ffmpeg.exec(WEBM_ARGS(inName, outName));
		if (code !== 0) {
			const tail = logs.filter(Boolean).slice(-1)[0] || `ffmpeg exited with code ${code}`;
			throw new Error(tail.slice(0, 200));
		}
		const data = await ffmpeg.readFile(outName);
		const bytes = typeof data === "string" ? new TextEncoder().encode(data) : data;
		if (!bytes || bytes.length === 0) throw new Error("Conversion produced an empty file");
		const blob = new Blob([bytes as BlobPart], { type: "video/webm" });
		const base = (file.name || "video").replace(/\.[^.]+$/, "");
		return {
			file: new File([blob], `${base}.webm`, { type: "video/webm" }),
			originalBytes: file.size,
			convertedBytes: blob.size,
		};
	} catch (e) {
		// the worker may be dead after an OOM/abort — next attempt starts fresh
		resetFFmpeg();
		throw e instanceof Error ? e : new Error(String(e));
	} finally {
		ffmpeg.off("log", onLog);
		ffmpeg.off("progress", onProgress);
		try {
			await ffmpeg.deleteFile(inName);
			await ffmpeg.deleteFile(outName);
		} catch {
			/* best-effort MEMFS cleanup */
		}
	}
}
