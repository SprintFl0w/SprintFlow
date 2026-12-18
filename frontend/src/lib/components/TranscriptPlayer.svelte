<!--
	TranscriptPlayer.svelte — the transcript-jump replay player (Phase 5).

	A `<video controls>` beside a scrollable transcript list; clicking a
	timestamped line seeks the video with ONE `video.currentTime` write.
	Lines come from the transcript DOC's chat pages via
	`GET /api/classroom/topics/{id}/replay` — the pipeline files segments
	as `**Speaker:** text` pages with a WALL-CLOCK `HH:MM` stamp, so only
	lines carrying an explicit `[mm:ss]` / `[h:mm:ss]` stamp are seekable
	(the server parses those into `start_s`); everything else renders as
	plain text. No timestamps at all → the video still plays, with a note.

	Svelte 5: `video` element ref is `$state` (bind:this), no effects
	needed beyond the click handler — a pure presentational component.
-->
<script lang="ts">
	interface ReplayLineLike {
		start_s: number | null;
		text: string;
	}

	interface Props {
		/** Inline media URL — the attachment's `raw_url` (cookie-auth'd). */
		recordingUrl: string;
		/** Transcript lines; only `start_s !== null` rows are clickable. */
		lines?: ReplayLineLike[];
		filename?: string;
	}

	let { recordingUrl, lines = [], filename }: Props = $props();

	let video = $state<HTMLVideoElement | null>(null);
	let active = $state<number | null>(null);

	function seek(line: ReplayLineLike, index: number): void {
		if (line.start_s === null || !video) return;
		video.currentTime = line.start_s; // the ONE seek write
		active = index;
	}

	function stamp(startS: number): string {
		const m = Math.floor(startS / 60);
		const s = Math.floor(startS % 60);
		return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
	}
</script>

<section class="replay" data-testid="transcript-player" aria-label="Recording replay">
	<div class="player-col">
		<!-- svelte-ignore a11y_media_has_caption -->
		<video
			data-replay-video
			bind:this={video}
			controls
			preload="metadata"
			src={recordingUrl}
			title={filename ?? "Recording"}
		></video>
	</div>
	<div class="lines-col" data-replay-lines>
		<div class="lines-head"><i class="ph ph-subtitles"></i> Transcript</div>
		{#if lines.length === 0}
			<p class="no-lines" data-replay-empty>
				No transcript timestamps for this recording yet.
			</p>
		{:else}
			<div class="lines">
				{#each lines as line, i (i)}
					{#if line.start_s !== null}
						<button
							class="line"
							class:active={active === i}
							data-line
							data-start={line.start_s}
							onclick={() => seek(line, i)}
						>
							<span class="stamp">{stamp(line.start_s)}</span>
							<span class="text">{line.text}</span>
						</button>
					{:else}
						<div class="line plain" data-line data-start="">
							<span class="text">{line.text}</span>
						</div>
					{/if}
				{/each}
			</div>
		{/if}
	</div>
</section>

<style>
	.replay {
		display: grid;
		grid-template-columns: minmax(0, 1.4fr) minmax(0, 1fr);
		gap: 10px;
		align-items: stretch;
		width: 100%;
	}

	.player-col video {
		width: 100%;
		max-height: 260px;
		border-radius: 6px;
		background: #000;
		display: block;
	}

	.lines-col {
		display: flex;
		flex-direction: column;
		min-width: 0;
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		background: var(--bg-surface);
		overflow: hidden;
	}

	.lines-head {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 6px 10px;
		font-size: 10px;
		font-weight: var(--font-semibold, 500);
		text-transform: uppercase;
		letter-spacing: 0.04em;
		color: var(--text-tertiary);
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.lines {
		overflow-y: auto;
		max-height: 240px;
		padding: 4px 0;
	}

	.line {
		display: flex;
		gap: 8px;
		align-items: baseline;
		width: 100%;
		padding: 4px 10px;
		border: 0;
		background: transparent;
		color: var(--text-secondary);
		font: inherit;
		font-size: 11px;
		line-height: 1.45;
		text-align: left;
		cursor: pointer;
	}

	.line.plain {
		cursor: default;
		color: var(--text-tertiary);
	}

	button.line:hover {
		background: color-mix(in srgb, var(--accent) 8%, transparent);
	}

	.line.active {
		background: color-mix(in srgb, var(--accent) 14%, transparent);
	}

	.stamp {
		flex-shrink: 0;
		font-family: var(--font-mono, monospace);
		font-size: 10px;
		color: var(--accent);
	}

	.text {
		min-width: 0;
		overflow-wrap: anywhere;
	}

	.no-lines {
		padding: 12px 10px;
		font-size: 11px;
		color: var(--text-tertiary);
		margin: 0;
	}

	@media (max-width: 767px) {
		.replay {
			grid-template-columns: 1fr;
		}

		.lines {
			max-height: 180px;
		}
	}
</style>
