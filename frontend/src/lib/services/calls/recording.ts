/**
 * Client-side meeting recorder — the dock's record button.
 *
 * Composites the live call onto a canvas (screen-share stage + camera
 * tiles, the dock's own layout in miniature) and mixes EVERY participant's
 * audio (local mic + each remote track + screen-share audio) through one
 * AudioContext into a MediaRecorder. MP4 (H.264/AAC) is preferred when the
 * browser can mux it (Chromium 126+, all Safari); WebM (VP9/VP8 + Opus) is
 * the fallback — "whatever best" resolves per browser at record time.
 *
 * On stop (button, leave, disconnect, END MEETING) the blob uploads to
 * `POST /api/transcripts/recordings`, which stores it as a topic-bound
 * attachment and queues the SAQ transcribe job (ffmpeg → 16 kHz mono WAV →
 * audio.cpp whisper-large-v3 / BuzzASR burmese → transcript doc → summary
 * + action items). Recording a meeting also enables transcription —
 * filing the transcript is the point of recording it.
 *
 * One recorder per tab (same contract as the call store). Track churn is
 * reconciled on a 1s interval instead of event wiring — sources come and
 * go mid-meeting and a missed unsubscribe must not poison the mix.
 */
import { Track, type RemoteTrack } from "livekit-client";
import type { CallStore } from "./state.svelte";

export type RecordingFormat = "mp4" | "webm";

/** MP4 first (universal playback + smaller), then the WebM ladder. */
const VIDEO_MIMES = [
	'video/mp4;codecs="avc1.42E01E,mp4a.40.2"',
	"video/mp4",
	"video/webm;codecs=vp9,opus",
	"video/webm;codecs=vp8,opus",
	"video/webm",
];

/** Audio-only recordings (voice calls): AAC in MP4 where supported. */
const AUDIO_MIMES = ["audio/mp4", "audio/webm;codecs=opus", "audio/webm"];

const CANVAS_W = 1280;
const CANVAS_H = 720;
/** Canvas capture fps — meetings barely move; 15 keeps CPU (and size) sane. */
const CANVAS_FPS = 15;
/** ~1.2 Mbps video + 64 kbps audio ≈ 560 MB/h — under the 1.5 GiB cap
 *  for a 2h+ meeting while staying readable on shared screens. */
const VIDEO_BITS_PER_SECOND = 1_200_000;
const AUDIO_BITS_PER_SECOND = 64_000;

/** How often the source graph reconciles with the live room. */
const SOURCE_RESCAN_MS = 1000;

/** Whisper codes offered in the language dialog — the backend maps `my`
 *  to the BuzzASR/burmese fine-tune, everything else stays on
 *  whisper-large-v3. Order = dialog order. */
export const TRANSCRIPTION_LANGUAGES: Array<{ code: string; label: string }> = [
	{ code: "", label: "English (default)" },
	{ code: "my", label: "မြန်မာ · Burmese" },
	{ code: "ja", label: "日本語 · Japanese" },
	{ code: "ko", label: "한국어 · Korean" },
	{ code: "zh", label: "中文 · Chinese" },
	{ code: "th", label: "ไทย · Thai" },
	{ code: "vi", label: "Tiếng Việt · Vietnamese" },
	{ code: "fr", label: "Français · French" },
	{ code: "de", label: "Deutsch · German" },
	{ code: "es", label: "Español · Spanish" },
	{ code: "hi", label: "हिन्दी · Hindi" },
	{ code: "ar", label: "العربية · Arabic" },
];

export function languageLabel(code: string): string {
	return TRANSCRIPTION_LANGUAGES.find((l) => l.code === code)?.label ?? code;
}

function pickMime(candidates: string[]): string {
	for (const mime of candidates) {
		try {
			if (typeof MediaRecorder !== "undefined" && MediaRecorder.isTypeSupported(mime)) return mime;
		} catch {
			/* no MediaRecorder — handled by the caller */
		}
	}
	return "";
}

export function recordingFormatLabel(mime: string): RecordingFormat {
	return mime.includes("mp4") ? "mp4" : "webm";
}

/**
 * One meeting recording. Created lazily on the first record click and
 * reused for the tab's lifetime (same singleton pattern as callStore).
 */
class MeetingRecorder {
	private recorder: MediaRecorder | null = null;
	private chunks: Blob[] = [];
	private mime = "";
	private canvas: HTMLCanvasElement | null = null;
	private canvasStream: MediaStream | null = null;
	private drawRaf = 0;
	private rescanTimer: ReturnType<typeof setInterval> | null = null;
	private audioCtx: AudioContext | null = null;
	private dest: MediaStreamAudioDestinationNode | null = null;
	/** MediaStreamTrack id → its graph source (mic + remote + screen audio). */
	private sources = new Map<string, MediaStreamAudioSourceNode>();
	/** track sid → hidden <video> feeding the compositor. */
	private videos = new Map<string, HTMLVideoElement>();
	/** Snapshot taken at start — survives the store's teardown nulling. */
	private meta = { topicId: "", room: "", language: "" };
	private startedAt = 0;

	get active(): boolean {
		return this.recorder !== null && this.recorder.state === "recording";
	}

	get elapsedSeconds(): number {
		return this.startedAt ? Math.floor((Date.now() - this.startedAt) / 1000) : 0;
	}

	get format(): RecordingFormat {
		return recordingFormatLabel(this.mime);
	}

	/** Begin recording the CURRENT call (store.room must be joined). */
	async start(store: CallStore): Promise<void> {
		if (this.active) return;
		const room = store._room;
		if (!room) throw new Error("Not on a call");
		const withVideo = store.mode === "meeting";
		this.mime = pickMime(withVideo ? VIDEO_MIMES : AUDIO_MIMES);
		if (!this.mime) {
			throw new Error("This browser cannot record meetings (no MediaRecorder support)");
		}
		this.chunks = [];
		this.meta = {
			topicId: store.topicId ?? "",
			room: store.room,
			language: store.transcriptionLanguage || "",
		};
		this.startedAt = Date.now();

		const stream = new MediaStream();
		// ── audio: one shared context, every participant's track ──────────
		this.audioCtx = new AudioContext();
		this.dest = this.audioCtx.createMediaStreamDestination();
		this.reconcileSources(room);
		for (const track of this.dest.stream.getAudioTracks()) stream.addTrack(track);

		if (withVideo) {
			this.canvas = document.createElement("canvas");
			this.canvas.width = CANVAS_W;
			this.canvas.height = CANVAS_H;
			this.canvasStream = this.canvas.captureStream(CANVAS_FPS);
			for (const track of this.canvasStream.getVideoTracks()) stream.addTrack(track);
			this.drawLoop(store);
		}

		this.recorder = new MediaRecorder(stream, {
			mimeType: this.mime,
			videoBitsPerSecond: VIDEO_BITS_PER_SECOND,
			audioBitsPerSecond: AUDIO_BITS_PER_SECOND,
		});
		this.recorder.ondataavailable = (ev) => {
			if (ev.data && ev.data.size > 0) this.chunks.push(ev.data);
		};
		this.recorder.start(5_000); // periodic chunks — a dropped tab keeps what it captured
	}

	/**
	 * Stop capturing. Sync — safe inside the store's teardown path (the
	 * room's tracks are still alive at that point). The assembled blob
	 * uploads in the background via `finalize`.
	 */
	stopCapture(): void {
		if (!this.recorder) return;
		if (this.rescanTimer) {
			clearInterval(this.rescanTimer);
			this.rescanTimer = null;
		}
		if (this.drawRaf) {
			cancelAnimationFrame(this.drawRaf);
			this.drawRaf = 0;
		}
		const recorder = this.recorder;
		this.recorder = null;
		try {
			if (recorder.state !== "inactive") recorder.stop();
		} catch {
			/* already stopped */
		}
		for (const [, source] of this.sources) {
			try {
				source.disconnect();
			} catch {
				/* track already gone */
			}
		}
		this.sources.clear();
		for (const [, el] of this.videos) {
			el.srcObject = null;
			el.remove();
		}
		this.videos.clear();
		if (this.canvasStream) {
			for (const track of this.canvasStream.getTracks()) track.stop();
			this.canvasStream = null;
		}
		this.canvas = null;
		void this.audioCtx?.close().catch(() => {});
		this.audioCtx = null;
		this.dest = null;
	}

	/** Upload what was captured (called from recorder.onstop). */
	private finalize(store: CallStore): void {
		const chunks = this.chunks;
		this.chunks = [];
		const mime = this.mime;
		const meta = this.meta;
		const durationS = this.startedAt ? Math.floor((Date.now() - this.startedAt) / 1000) : 0;
		this.startedAt = 0;
		if (!chunks.length || !meta.topicId) {
			store.recordingStatus = "idle";
			return;
		}
		const blob = new Blob(chunks, { type: mime });
		void uploadRecording(store, blob, meta, durationS);
	}

	/** Wire stop → finalize (called right after start()). */
	bind(store: CallStore): void {
		const recorder = this.recorder;
		if (!recorder) return;
		recorder.onstop = () => this.finalize(store);
	}

	// ── internals ─────────────────────────────────────────────────────────

	/**
	 * Reconcile the audio graph with the room: connect every mic/screen
	 * audio track not yet mixed, drop every track that left. Runs on a 1s
	 * interval — deliberately NOT event-driven, so a missed
	 * TrackUnsubscribed can never leave a dead source in the graph.
	 */
	private reconcileSources(room: NonNullable<CallStore["_room"]>): void {
		if (!this.audioCtx || !this.dest) return;
		const wanted = new Map<string, MediaStreamTrack>();
		const localMic = room.localParticipant.getTrackPublication(Track.Source.Microphone)?.track;
		if (localMic?.mediaStreamTrack) {
			wanted.set(localMic.mediaStreamTrack.id, localMic.mediaStreamTrack);
		}
		for (const participant of room.remoteParticipants.values()) {
			for (const publication of participant.trackPublications.values()) {
				const track = publication.track;
				if (!track?.mediaStreamTrack) continue;
				const source = (publication as unknown as { source?: Track.Source }).source;
				const isAudio =
					track.kind === "audio" &&
					(source === Track.Source.Microphone || source === Track.Source.ScreenShareAudio || source == null);
				if (isAudio) wanted.set(track.mediaStreamTrack.id, track.mediaStreamTrack);
			}
		}
		for (const [id, track] of wanted) {
			if (this.sources.has(id)) continue;
			try {
				const source = this.audioCtx.createMediaStreamSource(new MediaStream([track]));
				source.connect(this.dest);
				this.sources.set(id, source);
			} catch {
				/* track ended between scan and connect — next sweep retries */
			}
		}
		for (const [id, source] of this.sources) {
			if (wanted.has(id)) continue;
			try {
				source.disconnect();
			} catch {
				/* already detached */
			}
			this.sources.delete(id);
		}
	}

	/** Compositor: the screen share as the stage, camera tiles beneath —
	 *  the dock's layout in miniature, so the recording reads like the call. */
	private drawLoop(store: CallStore): void {
		const draw = () => {
			const canvas = this.canvas;
			if (!canvas) return;
			const ctx = canvas.getContext("2d");
			if (ctx) {
				ctx.fillStyle = "#0b0d12";
				ctx.fillRect(0, 0, CANVAS_W, CANVAS_H);
				const room = store._room;
				if (room) this.reconcileSources(room); // cheap — Map diffs
				const screens = this.videoFor(store.screenTrack);
				const cameras = Object.entries(store.cameraTracks).map(([identity, track]) => ({
					identity,
					el: this.videoFor(track),
				}));
				// stage: screen share full-bleed, else a camera grid
				const stageRect =
					screens !== null
						? { x: 0, y: 0, w: CANVAS_W, h: CANVAS_H - (cameras.length ? 180 : 0) }
						: null;
				if (stageRect && screens) this.drawCover(ctx, screens, stageRect);
				if (cameras.length) {
					const gridY = stageRect ? CANVAS_H - 180 : 0;
					const gridH = stageRect ? 180 : CANVAS_H;
					const cols = Math.min(cameras.length, 6);
					const tileW = CANVAS_W / cols;
					cameras.slice(0, 6).forEach((cam, i) => {
						const rect = { x: i * tileW, y: gridY, w: tileW, h: gridH };
						ctx.fillStyle = "#151922";
						ctx.fillRect(rect.x, rect.y, rect.w, rect.h);
						if (cam.el) this.drawContain(ctx, cam.el, rect);
						else this.drawPlaceholder(ctx, rect, cam.identity);
					});
				}
				if (!screens && !cameras.length) {
					this.drawPlaceholder(ctx, { x: 0, y: 0, w: CANVAS_W, h: CANVAS_H }, "voice-call");
				}
				// a small REC corner stamp — recordings must be self-evident
				ctx.fillStyle = "rgba(244, 63, 94, 0.9)";
				ctx.beginPath();
				ctx.arc(CANVAS_W - 28, 28, 8, 0, Math.PI * 2);
				ctx.fill();
			}
			this.drawRaf = requestAnimationFrame(draw);
		};
		this.drawRaf = requestAnimationFrame(draw);
	}

	/** Attach (or reuse) a hidden <video> for a track — the compositor's
	 *  frame source. Elements are 1px, offscreen, muted. */
	private videoFor(track: RemoteTrack | null): HTMLVideoElement | null {
		if (!track) return null;
		const sid = track.sid ?? String(track);
		let el = this.videos.get(sid);
		if (el) return el;
		el = document.createElement("video");
		el.muted = true;
		el.playsInline = true;
		el.width = 1;
		el.height = 1;
		Object.assign(el.style, {
			position: "fixed",
			left: "-9999px",
			top: "0",
			width: "1px",
			height: "1px",
			opacity: "0",
			pointerEvents: "none",
		} as CSSStyleDeclaration);
		document.body.appendChild(el);
		try {
			track.attach(el);
		} catch {
			el.remove();
			return null;
		}
		void el.play().catch(() => {});
		this.videos.set(sid, el);
		return el;
	}

	private drawCover(ctx: CanvasRenderingContext2D, el: HTMLVideoElement, r: { x: number; y: number; w: number; h: number }): void {
		const vw = el.videoWidth || 16;
		const vh = el.videoHeight || 9;
		const scale = Math.max(r.w / vw, r.h / vh);
		const w = vw * scale;
		const h = vh * scale;
		ctx.drawImage(el, r.x + (r.w - w) / 2, r.y + (r.h - h) / 2, w, h);
	}

	private drawContain(ctx: CanvasRenderingContext2D, el: HTMLVideoElement, r: { x: number; y: number; w: number; h: number }): void {
		const vw = el.videoWidth || 16;
		const vh = el.videoHeight || 9;
		const scale = Math.min(r.w / vw, r.h / vh);
		const w = vw * scale;
		const h = vh * scale;
		ctx.drawImage(el, r.x + (r.w - w) / 2, r.y + (r.h - h) / 2, w, h);
	}

	/** Identity label on a tile with no frames (voice call, camera off). */
	private drawPlaceholder(ctx: CanvasRenderingContext2D, r: { x: number; y: number; w: number; h: number }, label: string): void {
		ctx.fillStyle = "#64748b";
		ctx.font = "500 18px system-ui, sans-serif";
		ctx.textAlign = "center";
		ctx.textBaseline = "middle";
		ctx.fillText(label === "voice-call" ? "Voice call (audio only)" : label.slice(0, 24), r.x + r.w / 2, r.y + r.h / 2);
	}
}

const recorder = new MeetingRecorder();

/** Start recording the current call (DockControls record button). */
export async function startRecording(store: CallStore): Promise<void> {
	if (recorder.active || store.recordingStatus === "uploading") return;
	// SERVER-SIDE EGRESS (2026-12 Education Edition): when the deployment has
	// an egress worker, the record button rides the Egress API — the file is
	// written in the SFU (iPad-safe) and lands on the meeting place through
	// the egress_ended webhook. The in-browser compositor stays as the
	// fallback for deployments without it.
	if (store.recordingSupported && (store.topicId || store.streamId)) {
		const scope = store.topicId ? "topic" : "stream";
		const id = store.topicId ?? store.streamId;
		store.recordingError = "";
		try {
			const { fetchWithAuth } = await import("$lib/services/api");
			const res = await fetchWithAuth(`/api/calls/${scope}/${id}/recording/start`, { method: "POST" });
			if (!res.ok) {
				const body = await res.json().catch(() => ({}));
				store.recordingError = body?.detail || `Recording failed to start (${res.status})`;
				store.recordingStatus = "failed";
				return;
			}
		} catch (e: any) {
			store.recordingStatus = "failed";
			store.recordingError = e?.message || "Recording failed to start";
			return;
		}
		store.serverRecording = true;
		store.recordingStatus = "recording";
		store.recordingStartedAt = Date.now();
		return;
	}
	if (!store.topicId) {
		store.recordingError = "This call has no meeting place bound to it (the transcript needs a home).";
		return;
	}
	store.recordingError = "";
	try {
		await recorder.start(store);
	} catch (e: any) {
		store.recordingStatus = "idle";
		store.recordingError = e?.message || "Could not start recording";
		return;
	}
	recorder.bind(store);
	store.recordingStatus = "recording";
	store.recordingFormat = recorder.format;
	store.recordingStartedAt = Date.now();
	// Recording a meeting implies transcribing it — the ingestion gate must
	// never drop the segments, and the language applies either way. Best-
	// effort: a failed toggle only disables the transcript, not the upload.
	if (!store.transcriptionEnabled) {
		store.transcriptionEnabled = true; // optimistic — the CC button contract
		void import("$lib/services/api").then(async ({ transcriptsApi }) => {
			try {
				await transcriptsApi.toggle(store.topicId!, true);
			} catch {
				store.transcriptionEnabled = false;
			}
		});
	}
}

/**
 * Stop recording. Sync — the MediaRecorder stops NOW (safe inside the
 * store's teardown, where tracks are about to die) and the blob uploads
 * in the background via the recorder's onstop → finalize chain. `silent`
 * marks AUTOMATIC stops (leave/disconnect/END MEETING): no UI state
 * churn — the upload still runs and the dock pill reports the outcome.
 */
export function stopRecording(store: CallStore, silent = false): void {
	// SERVER-SIDE EGRESS: stopping tells the egress worker to finalize — the
	// backend ingests the file on the egress_ended webhook (no client upload).
	if (store.serverRecording) {
		store.serverRecording = false;
		const scope = store.topicId ? "topic" : "stream";
		const id = store.topicId ?? store.streamId;
		if (!silent && id) {
			store.recordingStatus = "queued";
			void import("$lib/services/api").then(async ({ fetchWithAuth }) => {
				try {
					await fetchWithAuth(`/api/calls/${scope}/${id}/recording/stop`, { method: "POST" });
				} catch {
					/* egress_ended still lands when the room dies — never surface */
				}
			});
		}
		// silent stop (END MEETING / leave): the egress finalizes itself —
		// nothing to upload, nothing to surface
		return;
	}
	if (!recorder.active) {
		if (!silent) store.recordingStatus = "idle";
		return;
	}
	store.recordingStatus = "uploading";
	recorder.stopCapture();
	if (silent) store.recordingStatus = "idle";
}

export function recordingElapsed(store: CallStore): string {
	if (!recorder.active) return "";
	const s = Math.floor((Date.now() - store.recordingStartedAt) / 1000);
	const m = Math.floor(s / 60);
	return `${String(m).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

async function uploadRecording(
	store: CallStore,
	blob: Blob,
	meta: { topicId: string; room: string; language: string },
	durationS: number,
): Promise<void> {
	store.recordingStatus = "uploading";
	try {
		const { recordingsApi } = await import("$lib/services/api");
		const ext = blob.type.includes("mp4") ? "mp4" : "webm";
		const file = new File([blob], `meeting-recording.${ext}`, { type: blob.type });
		await recordingsApi.upload(file, {
			topicId: meta.topicId,
			room: meta.room,
			durationS,
			language: meta.language,
		});
		store.recordingStatus = "queued";
	} catch (e: any) {
		store.recordingStatus = "failed";
		store.recordingError = e?.message || "Recording upload failed";
	}
}
