<!--
	Mount (lead): inside CallDock's `.theater-main` —
	{#if doodleStore.boardOpen && callStore.active}<DoodleBoard />{/if}
	it IS the stage while open (the capture canvas is published to the
	room, so every participant sees the whiteboard exactly where the
	video shows). The dock's ✏️ button → doodleStore.toggleBoard().
-->
<script lang="ts">
	/**
	 * DoodleBoard — the whiteboard AS STAGE CONTENT (2026-10-26 rework:
	 * it used to be a local-only fixed dialog nobody else could see).
	 *
	 * While open, a hidden 1920×1080 canvas is painted with the stroke
	 * set and PUBLISHED (ScreenShare source, name sf-board) — every
	 * participant sees the board on their stage, and anyone can draw via
	 * the data channel (all strokes land on the published canvas).
	 * Fills the theater-main area; the thread overlay rides above it.
	 */
	import { doodleStore } from "$lib/services/calls/doodles.svelte";
	import DoodleCanvas from "./DoodleCanvas.svelte";
	import DoodleToolbar from "./DoodleToolbar.svelte";

	interface Props {
		/** Name of the opener (viewers see it; the opener sees null). */
		ownerName?: string | null;
	}
	let { ownerName = null }: Props = $props();
</script>

<section
	class="board-stage"
	aria-label="Doodles — shared whiteboard"
	style:background={doodleStore.bgColor === "auto"
		? "rgb(from var(--bg-surface) r g b / 1)"
		: doodleStore.bgColor}
>
	<div class="board-body">
		<DoodleCanvas interactive={true} />
		<!-- NO top bar: the annotation toolbar IS the board chrome — the
		     close-whiteboard ✕ lives at its end, bottom-center like the
		     viewer's bar. -->
		<div class="board-toolbar">
			<DoodleToolbar
				compact
				annotateToggle={false}
				bgPicker
				canCloseBoard={doodleStore.canControlBoard}
				onCloseBoard={() => void doodleStore.toggleBoard()}
			/>
			{#if !doodleStore.canControlBoard && ownerName}
				<span class="board-hint board-owner-chip" title="Opened by {ownerName}">
					<span class="ph ph-cursor-click"></span> {ownerName}'s board — you can draw too
				</span>
			{/if}
			{#if doodleStore.drawingCount > 0}
				<span class="board-hint">✏️ {doodleStore.drawingCount}</span>
			{/if}
		</div>
	</div>
</section>

<style>
	.board-stage {
		position: absolute;
		inset: 0;
		z-index: 3; /* under the thread overlay, above the stage video */
		display: flex;
		flex-direction: column;
		/* OPAQUE per the maximized-surface mandate */
		background: rgb(from var(--bg-surface) r g b / 1);
	}

	.board-body {
		flex: 1 1 auto;
		min-height: 0;
		position: relative;
		display: flex;
	}

	/* The SAME bottom-center bar viewers see on their stage — identical
	   geometry to DoodleOverlay's .doodle-overlay-toolbar. */
	.board-toolbar {
		position: absolute;
		bottom: 14px;
		left: 50%;
		transform: translateX(-50%);
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		justify-content: center;
		gap: 6px;
		pointer-events: auto;
		max-width: calc(100% - 24px);
	}

	.board-owner-chip {
		color: var(--text-secondary);
		font-size: 11px;
	}

	.board-hint {
		font-size: 11px;
		color: var(--text-secondary);
		white-space: nowrap;
		padding: 4px 8px;
		border-radius: 999px;
		border: 1px solid var(--border-subtle);
		background: var(--popover-tint, var(--bg-surface));
	}
	@media (max-width: 767px) {
		.board-toolbar {
			width: calc(100% - 24px);
			max-height: calc(100% - 28px);
			overflow-y: auto;
			align-content: flex-start;
		}
	}
</style>

