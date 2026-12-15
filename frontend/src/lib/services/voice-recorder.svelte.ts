/**
 * voice-recorder.svelte.ts — in-browser voice-message capture (2026-11).
 *
 * One recorder per session: `start()` asks for the mic, meters live levels
 * for the recording bar's waveform, and `finish()` resolves with a File
 * ready for `AttachmentManager.stageVoiceNote(file, durationMs)` + the
 * normal attachments-only send. Nothing uploads until send — cancel is a
 * local discard, so there is no orphan row to purge.
 *
 * Mime strategy: Opus/WebM everywhere it exists, `audio/mp4` on Safari
 * (no WebM encoder), `audio/ogg` on Firefox. The extension follows the
 * mime so the stored filename stays truthful. Duration comes from the
 * recorder's own clock — MediaRecorder WebM metadata is unreliable
 * (Chrome writes Infinity), and there is no server-side audio probe.
 */

import { requireMediaPermission } from "$lib/services/native/permissions";
import {
	VOICE_LEVEL_BARS,
	VOICE_MAX_MS,
	VOICE_MIN_MS,
	normalizeVoiceLevel,
	pickVoiceMime,
	voiceFileFrom,
} from "$lib/utils/voice-note";

export type VoiceRecorderStatus = "idle" | "requesting" | "recording" | "stopped";

export interface VoiceRecording {
	file: File;
	durationMs: number;
}

const LEVEL_SAMPLE_MS = 70;

class VoiceRecorder {
	/** Drives the composer's recording bar + mic-button swap. */
	status = $state<VoiceRecorderStatus>("idle");
	/** Milliseconds on the clock (drives the m:ss label). */
	elapsedMs = $state(0);
	/** Live input levels (0–1, oldest first) — the bar's animated waveform. */
	levels = $state<number[]>([]);
	/** Last failure (permission denied, no support, too-short tap). */
	error = $state<string | null>(null);

	/** True while the mic is hot (requesting or capturing). */
	get capturing(): boolean {
		return this.status === "requesting" || this.status === "recording";
	}

	private requestId = 0;
	private mime: string | null = null;
	private recorder: MediaRecorder | null = null;
	private stream: MediaStream | null = null;
	private audioCtx: AudioContext | null = null;
	private analyser: AnalyserNode | null = null;
	private chunks: Blob[] = [];
	private startedAt = 0;
	private stoppedAt = 0;
	private meterRaf = 0;
	private meterLast = 0;
	private tickRaf = 0;
	/** Concrete ArrayBuffer backing — getFloatTimeDomainData demands it. */
	private buffers: Float32Array<ArrayBuffer> | null = null;

	/** Ask for the mic and begin capturing. Resolves once RECORDING (or
	 *  rejects via `error` state — check `status`/`error` after awaiting). */
	async start(): Promise<void> {
		if (this.capturing) return;
		this.error = null;
		this.chunks = [];
		this.levels = [];
		this.elapsedMs = 0;
		this.mime = pickVoiceMime();
		if (!this.mime || !navigator.mediaDevices?.getUserMedia) {
			this.error = "Voice messages are not supported in this browser";
			return;
		}
		this.status = "requesting";
		const requestId = ++this.requestId;
		try {
			await requireMediaPermission("microphone");
			if (requestId !== this.requestId) return;
			const stream = await navigator.mediaDevices.getUserMedia({
				audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
			});
			if (requestId !== this.requestId) {
				stream.getTracks().forEach((track) => track.stop());
				return;
			}
			this.stream = stream;
		} catch (error) {
			if (requestId !== this.requestId) return;
			this.status = "idle";
			this.error = error instanceof Error && error.message.includes("Settings") ? error.message : "Microphone access was denied";
			return;
		}
		try {
			this.recorder = new MediaRecorder(this.stream, { mimeType: this.mime });
		} catch {
			// A codec string some engines accept for isTypeSupported but not
			// construction — fall back to the browser default.
			try {
				this.mime = "";
				this.recorder = new MediaRecorder(this.stream);
			} catch {
				this.teardown();
				this.status = "idle";
				this.error = "Could not start recording";
				return;
			}
		}
		this.recorder.ondataavailable = (event) => {
			if (event.data && event.data.size > 0) this.chunks.push(event.data);
		};
		try {
			this.recorder.start(); // single chunk at stop — short notes only
		} catch {
			this.teardown();
			this.status = "idle";
			this.error = "Could not start recording";
			return;
		}
		this.startedAt = performance.now();
		this.stoppedAt = 0;
		this.status = "recording";
		this.startMeter();
		this.startTicker();
	}

	/** Discard the recording and release the mic. Safe at any status. */
	cancel(): void {
		this.requestId++;
		this.stopCapture();
		this.chunks = [];
		this.status = "idle";
		this.elapsedMs = 0;
		this.levels = [];
	}

	/**
	 * Stop capturing and produce the file. Resolves `null` (with `error` set)
	 * for an accidental sub-second tap; the composer sends on a non-null
	 * result: stage → attachments-only send.
	 */
	async finish(): Promise<VoiceRecording | null> {
		if (!this.recorder || this.status === "idle" || this.status === "requesting") {
			return null;
		}
		const recorder = this.recorder;
		this.stoppedAt = performance.now();
		if (recorder.state !== "inactive") {
			await new Promise<void>((resolve) => {
				const done = () => resolve();
				recorder.addEventListener("stop", done, { once: true });
				try {
					recorder.stop();
				} catch {
					done();
				}
				// A wedged engine must not hang the send button forever.
				setTimeout(done, 1500);
			});
		}
		const durationMs = this.stoppedAt - this.startedAt;
		const chunks = this.chunks;
		const mime = this.mime || recorder.mimeType || "audio/webm";
		this.stopCapture();
		this.chunks = [];
		this.status = "idle";
		if (durationMs < VOICE_MIN_MS || chunks.length === 0) {
			this.error = "Recording too short";
			return null;
		}
		return { file: voiceFileFrom(chunks, mime), durationMs: Math.round(durationMs) };
	}

	/** Hit the cap: stop the mic but KEEP the data — the bar flips to its
	 *  stopped state and send/cancel still work on what was captured. */
	private autoStopAtCap(): void {
		if (!this.recorder || this.recorder.state === "inactive") return;
		this.stoppedAt = performance.now();
		try {
			this.recorder.stop();
		} catch {
			// state raced — ignore, finish() re-guards
		}
		this.status = "stopped";
	}

	// ── internals ───────────────────────────────────────────────────────

	private startMeter(): void {
		try {
			const Ctx = window.AudioContext ?? (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
			if (!Ctx) return;
			this.audioCtx = new Ctx();
			const source = this.audioCtx.createMediaStreamSource(this.stream!);
			this.analyser = this.audioCtx.createAnalyser();
			this.analyser.fftSize = 512;
			source.connect(this.analyser);
			this.buffers = new Float32Array(this.analyser.fftSize);
		} catch {
			return; // metering is decoration — recording continues without it
		}
		const sample = (now: number) => {
			this.meterRaf = requestAnimationFrame(sample);
			if (this.status !== "recording") return;
			if (now - this.meterLast < LEVEL_SAMPLE_MS) return;
			this.meterLast = now;
			if (!this.analyser || !this.buffers) return;
			this.analyser.getFloatTimeDomainData(this.buffers);
			let sum = 0;
			for (let i = 0; i < this.buffers.length; i += 1) sum += this.buffers[i] * this.buffers[i];
			const rms = Math.sqrt(sum / this.buffers.length);
			const next = [...this.levels, normalizeVoiceLevel(rms)];
			this.levels = next.length > VOICE_LEVEL_BARS ? next.slice(next.length - VOICE_LEVEL_BARS) : next;
		};
		this.meterRaf = requestAnimationFrame(sample);
	}

	private startTicker(): void {
		const tick = () => {
			this.tickRaf = requestAnimationFrame(tick);
			if (this.status !== "recording") return;
			const elapsed = performance.now() - this.startedAt;
			this.elapsedMs = elapsed;
			if (elapsed >= VOICE_MAX_MS) this.autoStopAtCap();
		};
		this.tickRaf = requestAnimationFrame(tick);
	}

	/** Release every media resource (mic indicator must go off) and the
	 *  animation frames. Idempotent. */
	private stopCapture(): void {
		cancelAnimationFrame(this.meterRaf);
		cancelAnimationFrame(this.tickRaf);
		this.meterRaf = 0;
		this.tickRaf = 0;
		if (this.recorder && this.recorder.state !== "inactive") {
			try {
				this.recorder.stop();
			} catch {
				// already stopped
			}
		}
		this.recorder = null;
		if (this.stream) {
			for (const track of this.stream.getTracks()) track.stop();
			this.stream = null;
		}
		if (this.audioCtx) {
			void this.audioCtx.close().catch(() => {});
			this.audioCtx = null;
		}
		this.analyser = null;
		this.buffers = null;
	}

	private teardown(): void {
		this.stopCapture();
		this.chunks = [];
		this.levels = [];
	}
}

export const voiceRecorder = new VoiceRecorder();
