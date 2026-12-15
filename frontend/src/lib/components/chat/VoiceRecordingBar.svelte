<!--
	VoiceRecordingBar — the composer pill body while a voice note records
	(2026-11). Replaces the textarea (SharedComposer `replaceInput`): a
	pulsing live dot, the m:ss clock and the mic's live levels as bars.
	Cancel (trash) and send live in the toolbar row, WhatsApp-style.
-->
<script lang="ts">
	import { VOICE_LEVEL_BARS, formatVoiceDuration } from "$lib/utils/voice-note";

	interface Props {
		/** Milliseconds on the recorder clock. */
		elapsedMs: number;
		/** Live mic levels 0–1, oldest first (≤ VOICE_LEVEL_BARS entries). */
		levels: number[];
		/** Cap reached — capture stopped, data kept for send/cancel. */
		stopped?: boolean;
	}

	let { elapsedMs, levels, stopped = false }: Props = $props();

	/** Left-padded so bars stream in from the right like a tape. */
	let padded = $derived.by(() => {
		const gap = Math.max(0, VOICE_LEVEL_BARS - levels.length);
		return [...Array.from({ length: gap }, () => 0), ...levels];
	});
</script>

<div class="voice-rec-bar" class:stopped role="status" aria-label={stopped ? "Recording finished" : "Recording voice message"}>
	<span class="vr-dot" class:live={!stopped} aria-hidden="true"></span>
	<span class="vr-timer">{formatVoiceDuration(elapsedMs)}</span>
	<div class="vr-wave" aria-hidden="true">
		{#each padded as level, i (i)}
			<span class="vr-bar" style:height="{Math.round(4 + level * 18)}px"></span>
		{/each}
	</div>
	<span class="vr-hint">{stopped ? "Cap reached — send or discard" : "Recording…"}</span>
</div>

<style>
	.voice-rec-bar {
		display: flex;
		align-items: center;
		gap: 10px;
		width: 100%;
		min-width: 0;
		padding: 10px 4px;
	}

	.vr-dot {
		flex: none;
		width: 10px;
		height: 10px;
		border-radius: 50%;
		background: var(--text-tertiary);
	}

	.vr-dot.live {
		background: var(--danger, #e5484d);
		animation: voice-rec-pulse 1.2s ease-in-out infinite;
	}

	@keyframes voice-rec-pulse {
		0%,
		100% {
			opacity: 1;
			transform: scale(1);
		}
		50% {
			opacity: 0.45;
			transform: scale(0.82);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.vr-dot.live {
			animation: none;
		}
	}

	.vr-timer {
		flex: none;
		font-size: 12px;
		font-variant-numeric: tabular-nums;
		color: var(--text-primary);
		min-width: 30px;
	}

	.vr-wave {
		flex: 1 1 auto;
		min-width: 0;
		height: 24px;
		display: flex;
		align-items: center;
		gap: 2px;
		overflow: hidden;
	}

	.vr-bar {
		flex: 1 1 0;
		min-width: 2px;
		border-radius: 2px;
		background: var(--accent);
		opacity: 0.85;
		transition: height 90ms linear;
	}

	.vr-hint {
		flex: none;
		font-size: 11px;
		color: var(--text-tertiary);
		white-space: nowrap;
	}
	@media (max-width: 767px) {
		.voice-rec-bar.stopped { flex-wrap: wrap; gap: 4px 8px; }
		.stopped .vr-hint { flex: 1 1 100%; white-space: normal; overflow-wrap: anywhere; }
	}
</style>
