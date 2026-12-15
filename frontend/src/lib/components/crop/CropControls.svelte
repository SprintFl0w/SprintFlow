<!--
	CropControls.svelte — the ImageCropModal toolbar: shape toggle, aspect
	picker, rotate + reset-zoom buttons. Presentational only; every action is
	delegated to the parent via callback props.
-->
<script lang="ts">
	import Select from "$lib/components/Select.svelte";

	interface Props {
		mode: "circle" | "rect";
		aspectChoice: "free" | "1" | "4/3" | "16/9";
		/** Show the Circle/Rect segmented control. */
		allowShapeToggle?: boolean;
		/** Hide the aspect selector (circle/1:1-only surfaces like avatars). */
		lockAspect?: boolean;
		busy?: boolean;
		setShape: (next: "circle" | "rect") => void;
		setAspectChoice: (next: "free" | "1" | "4/3" | "16/9") => void;
		rotateBy: (deg: number) => void;
		resetZoom: () => void;
	}

	let {
		mode,
		aspectChoice,
		allowShapeToggle = true,
		lockAspect = false,
		busy = false,
		setShape,
		setAspectChoice,
		rotateBy,
		resetZoom,
	}: Props = $props();

	const ASPECT_LABELS: Record<string, string> = { free: "Free", "1": "1:1", "4/3": "4:3", "16/9": "16:9" };
</script>

<div class="crop-tools">
	{#if allowShapeToggle}
		<div class="seg" role="group" aria-label="Crop shape">
			<button
				type="button"
				class="seg-btn"
				class:active={mode === "circle"}
				onclick={() => setShape("circle")}
				title="Circle crop (square box, round result)"
			>
				<span class="ph ph-circle" aria-hidden="true"></span> Circle
			</button>
			<button
				type="button"
				class="seg-btn"
				class:active={mode === "rect"}
				onclick={() => setShape("rect")}
				title="Rectangular crop"
			>
				<span class="ph ph-rectangle" aria-hidden="true"></span> Rect
			</button>
		</div>
	{/if}
	{#if !lockAspect && mode === "rect"}
		<label class="aspect-pick" title="Aspect ratio">
			<span class="ph ph-frame-corners" aria-hidden="true"></span>
			<Select
				value={aspectChoice}
				controlled
				size="sm"
				ariaLabel="Aspect ratio"
				options={Object.entries(ASPECT_LABELS).map(([v, label]) => ({ value: v, label }))}
				onchange={(v) => setAspectChoice(v as any)}
			/>
		</label>
	{/if}
	<span class="tool-spacer"></span>
	<button type="button" class="tool-btn" onclick={() => rotateBy(-90)} title="Rotate left" disabled={busy}>
		<span class="ph ph-arrow-counter-clockwise" aria-hidden="true"></span>
	</button>
	<button type="button" class="tool-btn" onclick={() => rotateBy(90)} title="Rotate right" disabled={busy}>
		<span class="ph ph-arrow-clockwise" aria-hidden="true"></span>
	</button>
	<button type="button" class="tool-btn" onclick={resetZoom} title="Reset zoom" disabled={busy}>
		<span class="ph ph-arrows-in" aria-hidden="true"></span>
	</button>
</div>

<style>
	.crop-tools {
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}

	.seg {
		display: inline-flex;
		border: 1px solid var(--border-default);
		border-radius: 8px;
		overflow: hidden;
	}

	.seg-btn {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		background: transparent;
		border: none;
		color: var(--text-secondary);
		font-size: 12px;
		padding: 6px 10px;
		cursor: pointer;
		transition: background 0.15s, color 0.15s;
	}

	.seg-btn .ph {
		font-size: 13px;
	}

	.seg-btn.active {
		background: var(--accent);
		color: white;
	}

	.seg-btn:not(.active):hover {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	.aspect-pick {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		color: var(--text-tertiary);
		font-size: 12px;
	}

	/* The reusable Select trigger, tinted like the crop toolbar. */
	.aspect-pick :global(.sf-select) {
		background: var(--bg-elevated);
	}

	.tool-spacer {
		flex: 1;
	}

	.tool-btn {
		background: transparent;
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
		border-radius: 8px;
		padding: 6px 8px;
		cursor: pointer;
		display: inline-flex;
		align-items: center;
		transition: background 0.15s, color 0.15s;
	}

	.tool-btn:hover:not(:disabled) {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	.tool-btn:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	/* Thumb-sized controls on touch-first devices (ATT-009). The crop editor is
	   in the attachment path on every platform (a single picked image opens it),
	   and a 28px shape button is a frustrating fingertip target. Inert on
	   desktop — the query cannot match a mouse-first device. */
	@media (hover: none) and (pointer: coarse) {
		.seg-btn,
		.tool-btn {
			min-height: 38px;
			-webkit-tap-highlight-color: transparent;
		}
	}
</style>
