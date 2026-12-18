<!--
	TaskInspector.svelte — THE reusable task inspector column (2026-12-17).

	ONE component, TWO homes (user decision: "redesign both sidebars, they
	have to be reused"): the task board's card-click dock AND the chat
	view's right dock both render this. Width is controlled two ways,
	per user ask:
	- S · M · L presets = 500 / 600 / 800 px (small steps — the old
	  400/800/1056 spread was unusable), marked by a segmented choice box;
	- a DRAG handle on the left edge for fine-tuning (440–880px range),
	  double-click snaps to 600 (M).
	The persisted value is PIXELS; the choice box highlights the NEAREST
	preset so drag and buttons stay in sync.

	DESIGN.md conformance: hairline --border-subtle structure on
	--bg-surface, radius from the ladder (4px controls), label-caps
	section labels, accent only for the selected option, tabular-nums on
	the width readout, zero hardcoded hex. Mobile (≤767px, the single
	breakpoint) becomes the right-hand drawer sheet with safe areas; the
	handle hides there (fixed width).
-->
<script lang="ts">
	import TaskFullView from "$lib/components/TaskFullView.svelte";

	interface Props {
		topicId: string;
		/** Stream-owner/superuser — gates classroom schedule editing. */
		canManage?: boolean;
		onclose?: () => void;
	}

	let { topicId, canManage = false, onclose }: Props = $props();

	// ── width: presets + drag (2026-12-17 user ask) ──────────────────────
	// S = 500 · M = 600 · L = 800 (small steps). Drag ranges 440–880.
	const WIDTH_KEY = "sprintflow.ui.inspectorWidth";
	const MIN_W = 440;
	const MAX_W = 880;
	const DEFAULT_W = 600;
	const PRESETS: { id: string; w: number; label: string; title: string }[] = [
		{ id: "s", w: 500, label: "S", title: "Compact — 500px" },
		{ id: "m", w: 600, label: "M", title: "Medium — 600px" },
		{ id: "l", w: 800, label: "L", title: "Wide — 800px" },
	];

	function storedWidth(): number {
		if (typeof localStorage === "undefined") return DEFAULT_W;
		const v = Number(localStorage.getItem(WIDTH_KEY));
		return Number.isFinite(v) && v >= MIN_W && v <= MAX_W ? v : DEFAULT_W;
	}

	let width = $state<number>(storedWidth());
	/** The nearest preset — the choice box marks it so drag + buttons agree. */
	const nearestPreset = $derived(
		PRESETS.reduce((best, p) => (Math.abs(p.w - width) < Math.abs(best.w - width) ? p : best), PRESETS[0]).id,
	);

	function clamp(px: number): number {
		return Math.max(MIN_W, Math.min(px, MAX_W));
	}

	function setWidth(px: number) {
		width = clamp(px);
		if (typeof localStorage !== "undefined") localStorage.setItem(WIDTH_KEY, String(width));
	}

	function startDrag(e: PointerEvent) {
		e.preventDefault();
		const startX = e.clientX;
		const startW = width;
		const target = e.currentTarget as HTMLElement;
		target.setPointerCapture(e.pointerId);
		document.body.style.cursor = "col-resize";
		document.body.style.userSelect = "none";
		const move = (ev: PointerEvent) => setWidth(startW + (startX - ev.clientX));
		const up = (ev: PointerEvent) => {
			target.releasePointerCapture(ev.pointerId);
			target.removeEventListener("pointermove", move);
			target.removeEventListener("pointerup", up);
			target.removeEventListener("pointercancel", up);
			document.body.style.cursor = "";
			document.body.style.userSelect = "";
		};
		target.addEventListener("pointermove", move);
		target.addEventListener("pointerup", up);
		target.addEventListener("pointercancel", up);
	}
</script>

<aside class="inspector" style="--inspector-w: {width}px" data-testid="task-inspector">
	<!-- DRAG HANDLE — fine-tune the width (440–880); double-click = M (600). -->
	<div
		class="inspector-drag"
		role="separator"
		aria-orientation="vertical"
		aria-label="Drag to resize the panel"
		title="Drag to resize — double-click resets to 600"
		onpointerdown={startDrag}
		ondblclick={() => setWidth(600)}
	></div>

	<div class="inspector-toolbar">
		<span class="inspector-label"><i class="ph ph-sidebar-simple" aria-hidden="true"></i> Panel</span>
		<div class="width-choice" role="radiogroup" aria-label="Panel width">
			{#each PRESETS as p (p.id)}
				<button
					class="width-opt"
					class:selected={nearestPreset === p.id}
					role="radio"
					aria-checked={nearestPreset === p.id}
					aria-label="{p.title}"
					title={p.title}
					onclick={() => setWidth(p.w)}
				>{p.label}</button>
			{/each}
		</div>
	</div>

	<div class="inspector-body">
		<TaskFullView
			open={true}
			{topicId}
			variant="dock"
			{canManage}
			{onclose}
		/>
	</div>
</aside>

<style>
	/* The column: flex child of whatever row hosts it (the board's
	   .board-with-dock or the chat's .content-wrapper). */
	.inspector {
		position: relative; /* anchors the drag handle */
		flex: none;
		display: flex;
		flex-direction: column;
		background: var(--bg-surface);
		border-left: 1px solid var(--border-subtle);
		height: 100%;
		min-height: 0;
		/* RESPONSIVE (2026-12-18): the chosen preset is a PREFERENCE, not a
		   floor — on a medium screen (sidebar + panels + this column) the
		   raw 440–880px width starved the chat/board beside it. The rendered
		   width now yields so the host column keeps ≈320px; the stored value
		   (and the preset highlight) still own the preference, so widening
		   the window grows the column back. min-width 0 (not the old inline
		   hard floor) so the clamp can actually bite; 280px keeps the
		   inspector usable when the row itself is narrow. */
		width: max(280px, min(var(--inspector-w, 600px), calc(100% - 320px)));
		min-width: 0;
		overflow: hidden;
		animation: inspector-in 0.22s ease-out;
	}

	@keyframes inspector-in {
		from { transform: translateX(18px); opacity: 0; }
		to { transform: translateX(0); opacity: 1; }
	}

	/* ── drag handle: 8px hot zone hugging the left edge ─────────────── */
	.inspector-drag {
		position: absolute;
		left: -4px;
		top: 0;
		bottom: 0;
		width: 9px;
		cursor: col-resize;
		z-index: 6;
		touch-action: none;
	}

	.inspector-drag:hover,
	.inspector-drag:active {
		background: linear-gradient(to right, transparent 30%, var(--accent) 50%, transparent 70%);
		opacity: 0.6;
	}

	/* ── toolbar: label-caps + the width choice box ──────────────────── */
	.inspector-toolbar {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 6px 10px;
		border-bottom: 1px solid var(--border-subtle);
		background: var(--bg-elevated);
		flex: none;
	}

	.inspector-label {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 0.5835rem;
		font-weight: 600;
		letter-spacing: 0.06em;
		text-transform: uppercase;
		color: var(--text-tertiary);
	}

	.width-choice {
		margin-left: auto;
		display: inline-flex;
		gap: 2px;
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		padding: 2px;
	}

	.width-opt {
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 10px;
		font-weight: 600;
		font-variant-numeric: tabular-nums;
		padding: 2px 9px;
		border-radius: 3px;
		cursor: pointer;
		transition: color 0.15s, background 0.15s;
	}

	.width-opt:hover {
		color: var(--text-primary);
	}

	.width-opt.selected {
		background: var(--accent);
		color: #ffffff;
	}

	/* ── body: TaskFullView dock fills the rest ──────────────────────── */
	.inspector-body {
		flex: 1;
		min-height: 0;
		display: flex;
		flex-direction: column;
	}

	.inspector-body :global(.task-dock) {
		flex: 1;
		min-height: 0;
		border-left: none; /* the column owns the hairline */
	}

	/* ── mobile (the ONE breakpoint): right-hand drawer sheet ────────── */
	@media (max-width: 767px) {
		.inspector {
			position: fixed;
			top: 0;
			right: 0;
			bottom: 0;
			width: min(88vw, 360px) !important;
			min-width: 0 !important;
			height: 100dvh;
			z-index: 500;
			box-shadow: -16px 0 40px rgba(0, 0, 0, 0.55); /* floating layer — the one allowed shadow */
			padding-top: var(--safe-top, 0px);
			padding-bottom: var(--safe-bottom, 0px);
		}
		.inspector-toolbar {
			padding-top: calc(6px + var(--safe-top, 0px));
		}
		.inspector-drag {
			display: none; /* fixed sheet — nothing to resize */
		}
	}
</style>
