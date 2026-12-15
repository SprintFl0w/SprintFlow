<!--
	VoiceMessagePlayer — WhatsApp-style one-row voice-note player (2026-11).

	Fits ONE row inside the message bubble: play/pause, a seeded waveform
	that fills with playback progress (click/drag to seek), a duration label
	that counts down while playing, and a 1×/1.5×/2× speed toggle.

	The waveform shape is deterministic per attachment id (seeded), so the
	same message draws identical bars for every viewer on every render
	without downloading/decoding the blob. Progress is one clip-path style
	update per frame — cheap even with many players mounted.

	Only for voice notes (see isVoiceNote); ordinary audio keeps the classic
	player row in ChatMessageBody.
-->
<script module lang="ts">
	// The ONE audio the document may play at a time — starting a note pauses
	// any other voice player (WhatsApp behavior). Module scope = shared by
	// every mounted instance.
	let activeAudio: HTMLAudioElement | null = null;
</script>

<script lang="ts">
	import type { Attachment } from "$lib/types";
	import { IS_MOBILE, getApiUrl } from "$lib/api/config";
	import { fetchWithAuth } from "$lib/services/api/_client";
	import { formatVoiceDuration, seededWaveform, recordedVoiceDuration, voicePlaybackDuration } from "$lib/utils/voice-note";

	interface Props {
		att: Attachment;
	}

	let { att }: Props = $props();

	const RATES = [1, 1.5, 2] as const;

	/** Bars mirror the recording bar's density; one row, chat-bubble sized. */
	const BARS = 24;
	let bars = $derived(seededWaveform(att.id, BARS));

	let audio = $state<HTMLAudioElement | null>(null);
	let waveformEl = $state<HTMLDivElement | null>(null);
	let playing = $state(false);
	let position = $state(0); // 0..1
	let rateIndex = $state(0);
	/** Server-stored duration first; audio metadata fills legacy rows in. */
	let durationMs = $state(0);
	$effect(() => {
		// Seed from the row (recorder clock) and refresh if it changes.
		durationMs = att.duration_ms ?? 0;
	});
	let rawUrl = $derived(IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url);
	let mobileAudioUrl = $state<string | null>(null);
	let audioLoading = false;
	let audioGeneration = 0;
	$effect(() => {
		const url = rawUrl;
		return () => {
			void url;
			audioGeneration++;
			if (mobileAudioUrl) URL.revokeObjectURL(mobileAudioUrl);
			mobileAudioUrl = null;
		};
	});

	/** MediaRecorder WebM reports Infinity — never trust it; the row's
	 *  duration_ms (recorder clock) is the authority. */
	function finiteDuration(): number {
		const meta = audio && Number.isFinite(audio.duration) ? audio.duration : 0;
		return voicePlaybackDuration(att.duration_ms, meta, durationMs);
	}

	/** WhatsApp-style label: counts down while playing, total when idle. */
	let displayLabel = $derived.by(() => {
		const total = durationMs;
		if (total <= 0) return formatVoiceDuration(0);
		if (playing || position > 0) {
			return formatVoiceDuration(Math.max(0, total * (1 - position)));
		}
		return formatVoiceDuration(total);
	});

	function claimActive(): void {
		if (activeAudio && activeAudio !== audio && !activeAudio.paused) activeAudio.pause();
		activeAudio = audio;
	}

	// Smooth progress: timeupdate alone fires ~4×/s — visible stepping on a
	// 24-bar fill. One rAF while playing writes a single style property.
	let progressRaf = 0;
	function trackProgress() {
		cancelAnimationFrame(progressRaf);
		const step = () => {
			if (!audio || calibrating) return;
			if (audio.paused || audio.ended) return;
			const total = finiteDuration();
			if (total > 0) position = Math.min(1, audio.currentTime / total);
			progressRaf = requestAnimationFrame(step);
		};
		progressRaf = requestAnimationFrame(step);
	}

	async function toggle() {
		if (!audio || audioLoading) return;
		if (IS_MOBILE && !mobileAudioUrl) {
			audioLoading = true;
			const generation = audioGeneration;
			try {
				const response = await fetchWithAuth(rawUrl);
				if (!response.ok) return;
				const blob = await response.blob();
				if (!audio || generation !== audioGeneration) return;
				mobileAudioUrl = URL.createObjectURL(blob);
				audio.src = mobileAudioUrl;
			} catch {
				return;
			} finally {
				audioLoading = false;
			}
		}
		// A calibration seek parked at the far clamp must be finished BEFORE
		// play, or the note would start (and instantly end) at the end.
		if (calibrating) {
			calibrateDone?.();
			audio.currentTime = 0;
		}
		claimActive();
		if (playing) {
			audio.pause();
			return;
		}
		audio.playbackRate = RATES[rateIndex];
		void audio.play().catch(() => {});
	}

	function onPlay() {
		playing = true;
		trackProgress();
	}
	function onPause() {
		playing = false;
		cancelAnimationFrame(progressRaf);
	}
	function onEnded() {
		playing = false;
		// Only legacy notes without a stored duration can use playback time
		// to estimate their length after a complete playthrough.
		if (!recordedVoiceDuration(att.duration_ms) && audio && audio.currentTime > 0 && Math.abs(audio.currentTime * 1000 - durationMs) > 120) {
			durationMs = Math.round(audio.currentTime * 1000);
		}
		position = 0;
		if (audio) audio.currentTime = 0; // reset the cursor for a replay
	}
	function onTimeUpdate() {
		if (!audio || calibrating) return;
		const total = finiteDuration();
		if (total > 0) position = Math.min(1, audio.currentTime / total);
	}
	function onLoadedMetadata() {
		if (!audio || recordedVoiceDuration(att.duration_ms)) return;
		if (Number.isFinite(audio.duration) && audio.duration > 0) {
			// Legacy notes without a stored duration can use finite metadata.
			durationMs = Math.round(audio.duration * 1000);
			return;
		}
		// Streamed WebM (MediaRecorder) carries no Duration element: the
		// engine reports Infinity and the only denominator we have is the
		// recorder's wall clock — encoder startup makes it run LONGER than
		// the real audio, so the fill stalls short of the end. Compute the
		// true duration instead of guessing.
		if (!playing) calibrateRealDuration();
	}

	// ── duration calibration (streamed WebM) ────────────────────────────
	/** True while the calibration seek is in flight — position updates are
	 *  suppressed so the parked seek never fills the bar. */
	let calibrating = false;
	let calibrateDone: (() => void) | null = null;

	function calibrateRealDuration() {
		if (!audio || calibrating) return;
		calibrating = true;
		const finish = (reset: boolean) => {
			audio?.removeEventListener("durationchange", onDurationChange);
			calibrateDone = null;
			calibrating = false;
			if (!audio) return;
			if (!recordedVoiceDuration(att.duration_ms) && Number.isFinite(audio.duration) && audio.duration > 0) {
				durationMs = Math.round(audio.duration * 1000);
			}
			// Park the cursor back at the start (only when nothing is in
			// motion — a user seek or play takes precedence).
			if (reset && !playing && audio.paused) audio.currentTime = 0;
		};
		const onDurationChange = () => finish(true);
		calibrateDone = () => finish(false);
		audio.addEventListener("durationchange", onDurationChange, { once: true });
		// An engine that refuses the far-seek never fires durationchange —
		// the guard timeout unblocks position updates; onEnded still
		// calibrates from the first full playthrough.
		window.setTimeout(() => {
			if (calibrating) finish(false);
		}, 2000);
		try {
			// Seeking far past the media makes the engine walk the clusters
			// and compute the real duration (the canonical MediaRecorder
			// fix). Voice notes are tiny — this lands in milliseconds.
			audio.currentTime = 1e6;
		} catch {
			finish(false);
		}
	}

	/** Click/drag anywhere on the waveform seeks (WhatsApp parity). */
	function seekTo(clientX: number) {
		if (!audio || !waveformEl) return;
		const total = finiteDuration();
		if (total <= 0) return;
		const rect = waveformEl.getBoundingClientRect();
		const fraction = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
		audio.currentTime = fraction * total;
		position = fraction;
	}
	function onWavePointerDown(event: PointerEvent) {
		seekTo(event.clientX);
		const move = (e: PointerEvent) => seekTo(e.clientX);
		const up = () => {
			window.removeEventListener("pointermove", move);
			window.removeEventListener("pointerup", up);
		};
		window.addEventListener("pointermove", move);
		window.addEventListener("pointerup", up);
	}

	/** Keyboard seek (slider role): ←/↓ back, →/↑ forward, ±5s. */
	function onWaveKeydown(event: KeyboardEvent) {
		if (!audio) return;
		const total = finiteDuration();
		if (total <= 0) return;
		const stepSec = 5;
		let next = audio.currentTime;
		if (event.key === "ArrowRight" || event.key === "ArrowUp") next += stepSec;
		else if (event.key === "ArrowLeft" || event.key === "ArrowDown") next -= stepSec;
		else if (event.key === "Home") next = 0;
		else if (event.key === "End") next = total;
		else return;
		event.preventDefault();
		audio.currentTime = Math.min(total, Math.max(0, next));
	}

	function cycleRate() {
		rateIndex = (rateIndex + 1) % RATES.length;
		if (audio) audio.playbackRate = RATES[rateIndex];
	}

	$effect(() => {
		// Unmount while playing: release the rAF and stop the audio.
		return () => {
			cancelAnimationFrame(progressRaf);
			if (activeAudio === audio) activeAudio = null;
			audio?.pause();
		};
	});
</script>

<div class="voice-player" class:playing>
	<button
		class="vp-toggle"
		onclick={toggle}
		aria-label={playing ? "Pause voice message" : "Play voice message"}
		title={playing ? "Pause" : "Play"}
	>
		<i class={playing ? "ph ph-pause" : "ph ph-play"}></i>
	</button>

	<div
		class="vp-wave"
		bind:this={waveformEl}
		onpointerdown={onWavePointerDown}
		onkeydown={onWaveKeydown}
		tabindex="0"
		role="slider"
		aria-label="Seek voice message"
		aria-valuemin={0}
		aria-valuemax={100}
		aria-valuenow={Math.round(position * 100)}
		aria-valuetext={displayLabel}
	>
		<div class="vp-bars vp-base" aria-hidden="true">
			{#each bars as level, i (i)}
				<span class="vp-bar" style:height="{Math.round(5 + level * 16)}px"></span>
			{/each}
		</div>
		<div class="vp-bars vp-fill" style:clip-path="inset(0 {100 - position * 100}% 0 0)" aria-hidden="true">
			{#each bars as level, i (i)}
				<span class="vp-bar" style:height="{Math.round(5 + level * 16)}px"></span>
			{/each}
		</div>
	</div>

	<span class="vp-duration">{displayLabel}</span>

	<button class="vp-rate" onclick={cycleRate} aria-label="Playback speed" title="Playback speed">
		{RATES[rateIndex]}×
	</button>
</div>

<audio
	bind:this={audio}
	src={IS_MOBILE ? (mobileAudioUrl ?? undefined) : rawUrl}
	preload={IS_MOBILE ? "none" : "metadata"}
	onplay={onPlay}
	onpause={onPause}
	onended={onEnded}
	ontimeupdate={onTimeUpdate}
	onloadedmetadata={onLoadedMetadata}
></audio>

<style>
	.voice-player {
		display: flex;
		align-items: center;
		gap: 8px;
		width: 100%;
		min-width: 0;
		max-width: 320px;
		height: 32px;
		/* the classic .att-audio row is already a pill — this fills it */
	}

	.vp-toggle {
		flex: none;
		width: 28px;
		height: 28px;
		border-radius: 50%;
		border: none;
		display: grid;
		place-items: center;
		cursor: pointer;
		background: var(--accent);
		color: #fff;
		font-size: 15px;
		padding: 0;
		transition: transform 120ms ease, box-shadow 200ms ease;
	}

	.vp-toggle:hover {
		filter: brightness(1.08);
	}

	.vp-toggle:active {
		transform: scale(0.92);
	}

	/* Voice animation: a soft expanding ring pulses on the play button for
	   as long as the note is playing (GPU-cheap: box-shadow only). */
	.voice-player.playing .vp-toggle {
		animation: voice-pulse 1.5s ease-out infinite;
	}

	@keyframes voice-pulse {
		0% {
			box-shadow: 0 0 0 0 color-mix(in srgb, var(--accent) 55%, transparent);
		}
		70% {
			box-shadow: 0 0 0 8px transparent;
		}
		100% {
			box-shadow: 0 0 0 0 transparent;
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.voice-player.playing .vp-toggle {
			animation: none;
		}
	}

	.vp-wave {
		position: relative;
		flex: 1 1 auto;
		min-width: 64px;
		height: 22px;
		cursor: pointer;
		touch-action: none;
	}

	.vp-wave:focus-visible {
		outline: 2px solid var(--accent);
		outline-offset: 2px;
		border-radius: 4px;
	}

	.vp-bars {
		position: absolute;
		inset: 0;
		display: flex;
		align-items: center;
		gap: 2px;
	}

	.vp-bar {
		flex: 1 1 0;
		min-width: 2px;
		border-radius: 2px;
		background: var(--text-tertiary);
		opacity: 0.55;
		transition: background 200ms ease, opacity 200ms ease;
	}

	/* The played region: accent bars over the muted base, revealed by one
	   clip-path style write per frame (see trackProgress). */
	.vp-fill .vp-bar {
		background: var(--accent);
		opacity: 1;
	}

	.vp-duration {
		flex: none;
		font-size: 11px;
		font-variant-numeric: tabular-nums;
		color: var(--text-secondary);
		min-width: 26px;
		text-align: right;
	}

	.vp-rate {
		flex: none;
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-secondary);
		border-radius: 8px;
		font-size: 10px;
		font-weight: 600;
		padding: 2px 5px;
		cursor: pointer;
		line-height: 1.4;
	}

	.vp-rate:hover {
		color: var(--text-primary);
		background: var(--bg-highlight);
	}
	@container voice-player (max-width: 190px) {
		.voice-player {
			display: grid;
			grid-template-columns: 28px minmax(0, 1fr) auto;
			gap: 2px 6px;
			height: auto;
		}
		.vp-wave { min-width: 0; }
		.vp-bars { gap: 1px; }
		.vp-bar { min-width: 0; }
		.vp-duration { grid-column: 2; grid-row: 2; text-align: left; }
		.vp-rate { grid-column: 3; grid-row: 1; }
	}
</style>
