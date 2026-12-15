/**
 * voice-note.ts — pure helpers for WhatsApp-style voice messages (2026-11).
 *
 * A voice note is a regular attachment row (no new table): an `audio/*`
 * upload recorded in-browser via MediaRecorder, staged like any other file
 * and claimed by the message on send. The row's `duration_ms` comes from
 * the recorder's own clock (`POST /api/attachments?duration_ms=`) because
 * server-side probing can't read Opus/MP4 audio and MediaRecorder's WebM
 * metadata is unreliable (Chrome reports `Infinity`).
 */

import type { Attachment } from "$lib/types";

/** Voice-recording cap — "short voice messages", WhatsApp-style. */
export const VOICE_MAX_MS = 10 * 60 * 1000;
/** Taps shorter than this are accidental — discarded like WhatsApp does. */
export const VOICE_MIN_MS = 600;
/** How many live bars the recording bar keeps on screen. */
export const VOICE_LEVEL_BARS = 28;

/** Container mimes in preference order — Safari has no WebM/Opus encoder
 *  (audio/mp4 AAC instead); Firefox lacks MediaRecorder mp4. */
const VOICE_MIMES = [
	"audio/webm;codecs=opus",
	"audio/webm",
	"audio/ogg;codecs=opus",
	"audio/mp4",
	"audio/aac",
] as const;

/** First container this browser can record, or null when it can't record. */
export function pickVoiceMime(): string | null {
	if (typeof MediaRecorder === "undefined") return null;
	for (const mime of VOICE_MIMES) {
		try {
			if (MediaRecorder.isTypeSupported(mime)) return mime;
		} catch {
			// isTypeSupported is not supposed to throw; guard anyway
		}
	}
	return null;
}

/** File extension for a recorded mime (drives the stored filename). */
export function voiceExtFor(mime: string): string {
	const bare = (mime || "").split(";", 1)[0].trim().toLowerCase();
	if (bare === "audio/webm") return "webm";
	if (bare === "audio/ogg") return "ogg";
	if (bare === "audio/mp4" || bare === "audio/aac") return "m4a";
	return "bin";
}

/** `voice-message-YYYYMMDD-HHMMSS.<ext>` — sortable, human-visible, and the
 *  receiver-side fallback marker for rows recorded before duration landed. */
export function voiceFilename(mime: string, at = new Date()): string {
	const pad = (n: number) => String(n).padStart(2, "0");
	const stamp = `${at.getFullYear()}${pad(at.getMonth() + 1)}${pad(at.getDate())}-${pad(at.getHours())}${pad(at.getMinutes())}${pad(at.getSeconds())}`;
	return `voice-message-${stamp}.${voiceExtFor(mime)}`;
}

/** A File built from the recorder's chunks, ready for the staging pipeline. */
export function voiceFileFrom(chunks: Blob[], mime: string): File {
	const blob = new Blob(chunks, { type: mime.split(";", 1)[0].trim() });
	return new File([blob], voiceFilename(mime), { type: mime.split(";", 1)[0].trim() });
}

/** Prefer the recorder's stored clock over potentially bogus WebView metadata. */
export function recordedVoiceDuration(ms: number | null | undefined): number {
	return typeof ms === "number" && Number.isFinite(ms) && ms > 0 ? ms : 0;
}

/** Playback and seeking must use the same duration as the displayed label. */
export function voicePlaybackDuration(recordedMs: number | null | undefined, metadataSeconds: number, fallbackMs: number): number {
	const recorded = recordedVoiceDuration(recordedMs);
	if (recorded) return recorded / 1000;
	return Number.isFinite(metadataSeconds) && metadataSeconds > 0 ? metadataSeconds : fallbackMs / 1000;
}

/** `65` → `1:05`, `0` → `0:00`. Never negative; sub-second shows `0:00`. */
export function formatVoiceDuration(ms: number | null | undefined): string {
	const total = Math.max(0, Math.floor((ms ?? 0) / 1000));
	const minutes = Math.floor(total / 60);
	const seconds = total % 60;
	return `${minutes}:${String(seconds).padStart(2, "0")}`;
}

/**
 * Whether an audio attachment renders as a voice-note pill: our own
 * recordings carry duration_ms and/or the voice-message-* name. Ordinary
 * audio files (an uploaded .mp3) keep the classic player row.
 */
export function isVoiceNote(att: Attachment | null | undefined): boolean {
	if (!att || att.preview_kind !== "audio") return false;
	if ((att.duration_ms ?? 0) > 0) return true;
	return /^voice-message/i.test(att.filename || "");
}

/** Small non-crypto hash (FNV-1a) — seeds the waveform so a given message
 *  draws the SAME bars for everyone, on every render. */
function fnv1a(text: string): number {
	let hash = 0x811c9dc5;
	for (let i = 0; i < text.length; i += 1) {
		hash ^= text.charCodeAt(i);
		hash = Math.imul(hash, 0x01000193);
	}
	return hash >>> 0;
}

/**
 * Deterministic pseudo-waveform for the player bars (heights 0.18–1). Real
 * decoded peaks would cost a full download per message; a stable seeded
 * shape reads identically and costs nothing. Longer notes get slightly
 * busier midrange, like real speech.
 */
export function seededWaveform(seed: string, bars: number): number[] {
	let state = fnv1a(seed) || 1;
	const next = () => {
		// xorshift32 — enough quality for decoration, cheap and branchless
		state ^= state << 13;
		state ^= state >>> 17;
		state ^= state << 5;
		state >>>= 0;
		return state / 0xffffffff;
	};
	const out: number[] = [];
	for (let i = 0; i < bars; i += 1) {
		const envelope = 0.55 + 0.45 * Math.sin((i / Math.max(bars - 1, 1)) * Math.PI);
		const value = envelope * (0.35 + 0.65 * next());
		out.push(Math.min(1, Math.max(0.18, value)));
	}
	return out;
}

/** Normalize an analyser sample into a 0–1 bar with a floor, so silence
 *  still draws a visible minimum line (WhatsApp does the same). */
export function normalizeVoiceLevel(raw: number): number {
	// raw is typically RMS 0..1; speech sits ~0.02..0.3 — scale generously
	const scaled = Math.sqrt(Math.max(0, raw)) * 2.4;
	return Math.min(1, Math.max(0.08, scaled));
}
