<!--
	MeetingStage — the MEETING view shared by every stage of the call
	layout (2026-10-29 user spec): the inline chatbox-space stage, the
	rail-maximized stage and the theater all render this. TWO views,
	toggled in-place:
	  grid    — see ALL users (responsive camera tiles; audio-only
	            participants render as avatar pills, CallCameraTile's own
	            language);
	  speaker — focus on the active speaker/presenter.
-->
<script lang="ts">
	import { callStore } from "$lib/services/calls.svelte";
	import { dock } from "./dock-state.svelte";
	import CallCameraTile from "$lib/components/CallCameraTile.svelte";
	import CallSpeakerStage from "./CallSpeakerStage.svelte";

	// ── GRID GEOMETRY (2026-10-29 user spec): 4 people = a 2×2 SQUARE;
	// every EVEN count fills its grid exactly, every ODD count pads with
	// one placeholder tile so the layout stays balanced.
	const n = $derived(callStore.participants.length);
	const gridCols = $derived(
		n <= 2 ? Math.max(1, n) : n <= 4 ? 2 : n <= 6 ? 3 : n <= 8 ? 4 : n <= 10 ? 5 : n <= 12 ? 6 : Math.ceil(Math.sqrt(n)),
	);
	const gridRows = $derived(Math.ceil(n / gridCols) || 1);
	/** Placeholders to append so the cell count is even. */
	const placeholders = $derived((gridRows * gridCols - n) % 2 === 1 ? 1 : gridRows * gridCols - n);

	/** Same resolution as CallMaximizedView: the room's active speaker,
	 * else the first flagged-speaking participant, else the first row. */
	const speaker = $derived.by(() => {
		const list = callStore.participants;
		if (list.length === 0) return null;
		const mid = callStore.activeSpeakerIdentity;
		if (mid) {
			const found = list.find((p) => p.identity === mid);
			if (found) return found;
		}
		return list.find((p) => p.isSpeaking) ?? list[0];
	});
</script>

<div class="meeting-stage" data-view={dock.meetingView}>
	<div class="stage-toggle" role="group" aria-label="Meeting view">
		<button
			class:active={dock.meetingView === "grid"}
			title="See all users"
			aria-label="See all users"
			onclick={() => (dock.meetingView = "grid")}
		>
			<span class="ph ph-squares-four"></span>
		</button>
		<button
			class:active={dock.meetingView === "speaker"}
			title="Focus on the speaker"
			aria-label="Focus on the speaker"
			onclick={() => (dock.meetingView = "speaker")}
		>
			<span class="ph ph-user-focus"></span>
		</button>
	</div>

	{#if dock.meetingView === "grid"}
		<div class="meeting-grid" style="--cols: {gridCols}">
			{#each callStore.participants as p (p.identity)}
				<div class="grid-cell">
					<CallCameraTile
						identity={p.identity}
						name={p.name}
						avatarUrl={p.avatarUrl}
						isLocal={p.isLocal}
						isSpeaking={p.isSpeaking}
						micMuted={p.micMuted}
						sharingScreen={p.sharingScreen}
						variant="stage"
					/>
				</div>
			{/each}
			{#each Array(Math.max(0, placeholders)) as _ ( `ph-${_}` )}
				<div class="grid-cell placeholder" aria-hidden="true">
					<span class="ph ph-plus"></span>
				</div>
			{/each}
		</div>
	{:else}
		<div class="meeting-speaker">
			<CallSpeakerStage {speaker} size={200} />
		</div>
	{/if}
</div>

<style>
	.meeting-stage {
		position: relative;
		display: flex;
		flex-direction: column;
		flex: 1;
		min-width: 0;
		min-height: 0;
		background: rgb(from var(--bg-surface) r g b / 1);
	}

	.stage-toggle {
		position: absolute;
		top: 10px;
		left: 12px;
		z-index: 8;
		display: flex;
		gap: 2px;
		padding: 3px;
		border-radius: 8px;
		background: var(--popover-tint, var(--bg-surface));
		border: 1px solid var(--border-subtle);
	}

	.stage-toggle button {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 26px;
		height: 24px;
		border: none;
		border-radius: 6px;
		background: none;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 14px;
	}

	.stage-toggle button.active {
		background: var(--accent);
		color: var(--bg-surface);
	}

	.meeting-grid {
		flex: 1;
		min-height: 0;
		overflow: auto;
		display: grid;
		/* the SQUARE per-count layout: --cols comes from the participant
		 * count (4 people = 2×2); placeholders pad odd counts */
		grid-template-columns: repeat(var(--cols, 2), minmax(0, 1fr));
		align-content: center;
		gap: 14px;
		padding: 18px 20px;
		width: 100%;
	}

	.grid-cell.placeholder {
		display: flex;
		align-items: center;
		justify-content: center;
		border: 1.5px dashed var(--border-default);
		background: transparent;
		color: var(--text-tertiary, var(--text-secondary));
		font-size: 20px;
	}

	.grid-cell {
		min-width: 0;
		aspect-ratio: 16 / 9;
		/* SOLO/FEW-PARTICIPANT CAP (2026-10-29 user report): with one
		 * person the single 1fr column stretched the tile past the screen
		 * (16:9 of a wide stage = taller than the viewport → scrollbars).
		 * A tile never exceeds HALF the screen. */
		width: 100%;
		max-width: min(50vw, 720px);
		justify-self: center;
	}

	.meeting-speaker {
		flex: 1;
		min-height: 0;
		display: flex;
		align-items: center;
		justify-content: center;
		overflow: hidden;
	}
</style>
