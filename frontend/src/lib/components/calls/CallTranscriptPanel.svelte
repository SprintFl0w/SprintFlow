<script lang="ts">
	/**
	 * Live transcript panel for CallDock (voice→task pipeline, ROADMAP §4.4).
	 *
	 * Rendered only when the dock gates it open — the SHELL keeps the
	 * contract (`!callStore.isLobbyCall && transcriptionEnabled &&
	 * transcriptPanelOpen`): lobby calls are NOT transcribed (product
	 * decision 2026-09-29), so lobbies never show this panel, the REC pill
	 * or the CC control. The lines themselves come from the
	 * `transcript.appended` handler in the call store, which filters
	 * `data.room === callStore.room` so other concurrent calls in the same
	 * stream channel cannot bleed in.
	 */
	import { callStore } from "$lib/services/calls.svelte";

	let transcriptList: HTMLDivElement | null = $state(null);

	// keep the transcript panel scrolled to the newest line
	$effect(() => {
		void callStore.transcriptLines.length;
		if (transcriptList) transcriptList.scrollTop = transcriptList.scrollHeight;
	});
</script>

<div class="call-transcript">
	<div class="transcript-head">
		<span class="transcript-title">🎙 Live transcript</span>
		{#if callStore.transcriptTopicId && callStore.streamId}
			<a
				class="transcript-link"
				href={`/streams/${callStore.streamId}/topics/${callStore.transcriptTopicId}`}
				onclick={() => callStore.closeTranscriptPanel()}>Open doc</a
			>
		{/if}
		<button class="transcript-close" title="Hide transcript" onclick={() => callStore.closeTranscriptPanel()}>✕</button>
	</div>
	{#if callStore.transcriptLines.length > 0}
		<div class="transcript-lines" bind:this={transcriptList}>
			{#each callStore.transcriptLines as line (line.key)}
				<div class="transcript-line">
					{#if line.at}<span class="tl-at">{line.at}</span>{/if}
					<span class="tl-speaker">{line.speaker}</span>
					<span class="tl-text">{line.text}</span>
				</div>
			{/each}
			{#if callStore.transcriptFinal}
				<div class="transcript-final">
					✅ Meeting ended — the summary and action items are being added to the transcript doc.
				</div>
			{/if}
		</div>
	{:else}
		<div class="transcript-empty">
			<p class="te-lead">
				Transcription is <strong>on</strong> for this meeting. Speech is transcribed here
				<strong>live</strong> while you talk; the full transcript is saved as a “Meeting
				transcript” doc in the stream, and a <strong>summary + action-item tasks</strong> are
				generated when the meeting ends.
			</p>
			{#if !callStore.transcriptFinal}
				<p class="te-hint">
					No transcriber attached yet — start the sf-transcriber worker
					(<code>deploy/voice/worker.py</code>); it joins this call on its own and the
					lines stream in here.
				</p>
			{/if}
		</div>
	{/if}
</div>

<style>
	.call-transcript {
		flex-shrink: 1; /* shrink instead of pushing the controls off-dock */
		min-height: 0;
		display: flex;
		flex-direction: column;
		max-height: 170px;
		margin-bottom: 8px;
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		background: var(--bg-highlight);
		overflow: hidden;
	}

	.transcript-head {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 5px 9px;
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.transcript-title {
		font-size: 11px;
		font-weight: 600;
		color: var(--text-secondary);
		margin-right: auto;
	}

	.transcript-link {
		font-size: 10px;
		color: var(--accent);
		text-decoration: none;
	}

	.transcript-link:hover {
		text-decoration: underline;
	}

	.transcript-close {
		background: none;
		border: none;
		color: var(--text-tertiary);
		font-size: 11px;
		cursor: pointer;
		padding: 2px 4px;
		border-radius: 5px;
	}

	.transcript-close:hover {
		background: var(--bg-deep);
		color: var(--text-primary);
	}

	.transcript-lines {
		overflow-y: auto;
		min-height: 0;
		padding: 6px 9px;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	.transcript-line {
		font-size: 11px;
		line-height: 1.45;
		color: var(--text-secondary);
		word-break: break-word;
	}

	.tl-at {
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
		margin-right: 5px;
		font-size: 10px;
	}

	.tl-speaker {
		font-weight: 600;
		color: var(--text-primary);
		margin-right: 4px;
	}

	.transcript-final {
		font-size: 11px;
		color: #22c55e;
		background: rgba(34, 197, 94, 0.08);
		border-radius: 7px;
		padding: 4px 8px;
	}

	/* empty state — explains the feature when no worker is posting */
	.transcript-empty {
		padding: 8px 10px;
		overflow-y: auto;
	}

	.te-lead {
		margin: 0 0 6px;
		font-size: 11px;
		line-height: 1.5;
		color: var(--text-secondary);
	}

	.te-hint {
		margin: 0;
		font-size: 10.5px;
		line-height: 1.5;
		color: var(--text-tertiary);
		background: var(--bg-deep);
		border-radius: 7px;
		padding: 5px 8px;
	}

	.te-hint code {
		font-size: 9.5px;
		color: var(--accent);
	}
</style>
