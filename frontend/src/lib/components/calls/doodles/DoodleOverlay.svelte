<!--
	Mount (lead): inside .call-stage / .share-fullstage → <DoodleOverlay />;
	dock control button "✏️ Doodles" → onclick={() => doodleStore.boardOpen = !doodleStore.boardOpen};
	maximized main → {#if doodleStore.boardOpen}<DoodleBoard />{/if}
-->
<script lang="ts">
	/**
	 * DoodleOverlay — the absolutely-positioned annotation layer for the
	 * call stage (mounted INSIDE `.call-stage` and `.share-fullstage`).
	 *
	 * The layer always renders (remote annotations stay visible over the
	 * shared screen) and the TOOLBAR IS ALWAYS VISIBLE while a share is
	 * live — the ✚ Annotate control is a labeled TOGGLE (never a
	 * disappearing swap: the old chip→toolbar remount read as "the tool
	 * just hides itself"). The canvas captures pointer input only while
	 * `doodleStore.overlayEnabled` is on; strokes stay visible either
	 * way. Toolbar/zoom clicks stop propagation so the stage's own
	 * maximize toggle never fires underneath.
	 */
	import { doodleStore } from "$lib/services/calls/doodles.svelte";
	import DoodleCanvas from "./DoodleCanvas.svelte";
	import DoodleToolbar from "./DoodleToolbar.svelte";
</script>

<div class="doodle-overlay" class:enabled={doodleStore.overlayEnabled}>
	<DoodleCanvas interactive={doodleStore.overlayEnabled} />

	<div class="doodle-overlay-toolbar">
		<DoodleToolbar compact boardButton annotateLabel />
		{#if doodleStore.drawingCount > 0}
			<span class="doodle-hint">✏️ {doodleStore.drawingCount} drawing</span>
		{/if}
	</div>
</div>

<style>
	.doodle-overlay {
		position: absolute;
		inset: 0;
		z-index: 6; /* over the video + label, under top-layer dialogs */
		pointer-events: none; /* the canvas opts in when annotating */
	}
	.doodle-overlay.enabled {
		cursor: crosshair;
	}

	.doodle-overlay-toolbar {
		position: absolute;
		/* CENTERED near the bottom of the stage — the classic annotate
		   position, clear of the thread overlay (right) and the header */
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

	.doodle-hint {
		padding: 4px 9px;
		border-radius: 999px;
		border: 1px solid var(--border-subtle);
		background: var(--popover-tint, var(--bg-surface));
		color: var(--text-secondary);
		font-size: 11px;
		white-space: nowrap;
	}
	@media (max-width: 767px) {
		.doodle-overlay-toolbar {
			width: calc(100% - 24px);
			max-height: calc(100% - 28px);
			overflow-y: auto;
			align-content: flex-start;
		}
	}
</style>
