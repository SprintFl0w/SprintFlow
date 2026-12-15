<!--
	Mount (lead): rendered inside DoodleOverlay + DoodleBoard — not mounted
	directly. Dock control button "✏️ Doodles" →
	onclick={() => doodleStore.boardOpen = !doodleStore.boardOpen};
	annotate mode → doodleStore.overlayEnabled = !doodleStore.overlayEnabled.
-->
<script lang="ts">
	/**
	 * DoodleToolbar — color / width / fill / tool / undo / clear controls.
	 *
	 * Palette = the accent token + a fixed 6-color set. Tools are
	 * Phosphor-icon toggles: pen, SMOOTH freehand (quadratic-midpoint
	 * curves), highlighter, eraser, shapes, TEXT (click → type), straight
	 * + elbow CONNECTORS (ends snap to shapes), and SELECT (move/Delete).
	 * The fill segmented control applies to NEW closed shapes. Undo
	 * removes THIS user's last stroke; clear-all confirms via confirm().
	 * `annotateToggle` shows the overlay-annotation switch (hidden on the
	 * standalone board, where the canvas is always live); `boardButton`
	 * offers the pop-out whiteboard (overlay chrome).
	 */
	import { dock } from "../dock-state.svelte";
	import { doodleStore } from "$lib/services/calls/doodles.svelte";
	import { confirmDialog } from "$lib/services/dialogs.svelte";
	import { prepareDoodleImage } from "$lib/services/calls/doodle-image";
	import {
		DOODLE_COLORS,
		DOODLE_FILLS,
		DOODLE_MAX_WIDTH,
		DOODLE_MIN_WIDTH,
		type DoodleFill,
	} from "$lib/services/calls/doodle-protocol";

	interface Props {
		/** Show the "Annotate" overlay toggle (default on). */
		annotateToggle?: boolean;
		/** Show the "Open whiteboard" button (overlay chrome). */
		boardButton?: boolean;
		/** Compact floating-chip layout (overlay) vs full row (board). */
		compact?: boolean;
		/** Label the annotate toggle with the word itself — a bare lit
		 * crosshair read as "the tool that hides itself" (2026-10 fix). */
		annotateLabel?: boolean;
		/** Close-whiteboard ✕ (the board stage has no top bar anymore —
		 * the close lives at the END of the annotation toolbar). */
		onCloseBoard?: () => void;
		/** Whether THIS client may close the board (opener only —
		 * viewers see the "live by X" chip instead, 2026-10-27). */
		canCloseBoard?: boolean;
		/** Show the paper-color picker (the BOARD only — the annotation
		 * overlay must stay transparent over the video). */
		bgPicker?: boolean;
	}

	let {
		annotateToggle = true,
		boardButton = false,
		compact = false,
		annotateLabel = false,
		onCloseBoard,
		canCloseBoard = true,
		bgPicker = false,
	}: Props = $props();

	/** accent token first, then the fixed palette. */
	const palette: string[] = ["var(--accent)", ...DOODLE_COLORS];

	/** Paper presets (2026-10-31) — "auto" + four opaque papers; the
	 * color wheel input covers everything else. */
	const BG_PRESETS: { color: string; label: string }[] = [
		{ color: "auto", label: "Theme default" },
		{ color: "#ffffff", label: "White" },
		{ color: "#f8f4e8", label: "Cream" },
		{ color: "#171a21", label: "Slate" },
		{ color: "#0b0b10", label: "Black" },
	];

	/** The SELECT tool recolors its selection instead of arming the pen. */
	const recolorMode = $derived(doodleStore.tool === "select" && doodleStore.selectedId !== null);
	const selectedColor = $derived(
		doodleStore.selectedId ? doodleStore.strokes.find((s) => s.id === doodleStore.selectedId)?.color : undefined,
	);

	async function onPickImage(e: Event): Promise<void> {
		const input = e.currentTarget as HTMLInputElement | null;
		const file = input?.files?.[0];
		if (input) input.value = ""; // re-picking the same file must re-fire
		if (!file) return;
		try {
			const prepared = await prepareDoodleImage(file);
			doodleStore.pendingImage = { src: prepared.src, w: prepared.width, h: prepared.height };
		} catch (err) {
			dock.showCallToast(err instanceof Error ? err.message : "Could not read that image");
		}
	}

	const canUndo = $derived(
		doodleStore.strokes.some((s) => s.author === doodleStore.localIdentity),
	);
	const hasStrokes = $derived(doodleStore.strokes.length > 0);
	/** Hidden file input for the insert-image button. */
	let imageInput = $state<HTMLInputElement | null>(null);
	/** Hidden color input behind the paper-wheel button. */
	let bgWheelInput = $state<HTMLInputElement | null>(null);

	/**
	 * Toolbar clicks must never reach the stage's own handlers (the dock
	 * maximizes on .call-stage click) — every control stops propagation
	 * itself, the house pattern used by the stage-zoom button.
	 */
	function withStop(fn: () => void): (e: MouseEvent) => void {
		return (e) => {
			e.stopPropagation();
			fn();
		};
	}

	function onUndo(): void {
		doodleStore.undo();
	}

	async function onClearAll(): Promise<void> {
		if (!hasStrokes) return;
		// House rule (2026-12-07): NO native confirm — the confirmDialog
		// service (a real Dialog) does it without freezing the call UI.
		const ok = await confirmDialog({
			title: "Clear doodles",
			message: "Clear ALL doodles for everyone in this call?",
			confirmText: "Clear all",
		});
		if (ok) doodleStore.clearAll();
	}

	function onToggleAnnotate(): void {
		doodleStore.overlayEnabled = !doodleStore.overlayEnabled;
	}

	function onOpenBoard(): void {
		doodleStore.boardOpen = true;
	}

	const FILL_TITLES: Record<DoodleFill, string> = {
		none: "Outline only",
		translucent: "Translucent fill",
		solid: "Solid fill",
	};
</script>

<div class="doodle-toolbar" class:compact role="toolbar" aria-label="Doodle tools">
	{#if annotateToggle}
		<button
			class="tb-btn tb-annotate"
			class:active={doodleStore.overlayEnabled}
			title={doodleStore.overlayEnabled ? "Stop annotating" : "Annotate the shared screen"}
			aria-pressed={doodleStore.overlayEnabled}
			onclick={withStop(onToggleAnnotate)}
		>
			<span class="ph ph-crosshair"></span>
			{#if annotateLabel}
				<span class="tb-annotate-word">{doodleStore.overlayEnabled ? "Stop" : "Annotate"}</span>
			{/if}
		</button>
		<span class="tb-sep"></span>
	{/if}

	{#each palette as c, i (c)}
		<button
			class="swatch"
			class:selected={recolorMode
				? selectedColor === c
				: doodleStore.color === c}
			style="--swatch: {c}"
			title={recolorMode
				? `Recolor the selection to ${i === 0 ? "accent" : `color ${i}`}`
				: i === 0
					? "Accent"
					: `Color ${i}`}
			aria-label={recolorMode
				? `Recolor the selection to ${i === 0 ? "accent" : `color ${i}`}`
				: i === 0
					? "Accent color"
					: `Color ${i}`}
			onclick={withStop(() => {
				if (recolorMode) doodleStore.setColorOfSelected(c);
				else doodleStore.color = c;
			})}
		></button>
	{/each}

	<span class="tb-sep"></span>

	<input
		class="tb-width"
		type="range"
		min={DOODLE_MIN_WIDTH}
		max={DOODLE_MAX_WIDTH}
		step="1"
		bind:value={doodleStore.width}
		aria-label="Stroke width"
		title="Stroke / text width ({doodleStore.width}px)"
		onclick={(e) => e.stopPropagation()}
	/>

	<span class="tb-sep"></span>

	<button
		class="tb-btn"
		class:active={doodleStore.tool === "select"}
		title="Select — click a shape to move it, Delete to remove"
		aria-pressed={doodleStore.tool === "select"}
		onclick={withStop(() => (doodleStore.tool = "select"))}
	>
		<span class="ph ph-cursor"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "pen"}
		title="Pen"
		aria-pressed={doodleStore.tool === "pen"}
		onclick={withStop(() => (doodleStore.tool = "pen"))}
	>
		<span class="ph ph-pen"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "smooth"}
		title="Smooth line — freehand drawn as a smooth curve"
		aria-pressed={doodleStore.tool === "smooth"}
		onclick={withStop(() => (doodleStore.tool = "smooth"))}
	>
		<span class="ph ph-path"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "highlighter"}
		title="Highlighter"
		aria-pressed={doodleStore.tool === "highlighter"}
		onclick={withStop(() => (doodleStore.tool = "highlighter"))}
	>
		<span class="ph ph-highlighter-circle"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "eraser"}
		title="Eraser"
		aria-pressed={doodleStore.tool === "eraser"}
		onclick={withStop(() => (doodleStore.tool = "eraser"))}
	>
		<span class="ph ph-eraser"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "text"}
		title="Text — click anywhere and type"
		aria-pressed={doodleStore.tool === "text"}
		onclick={withStop(() => (doodleStore.tool = "text"))}
	>
		<span class="ph ph-text-aa"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "rect"}
		title="Rectangle"
		aria-pressed={doodleStore.tool === "rect"}
		onclick={withStop(() => (doodleStore.tool = "rect"))}
	>
		<span class="ph ph-rectangle"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "rrect"}
		title="Rounded rectangle"
		aria-pressed={doodleStore.tool === "rrect"}
		onclick={withStop(() => (doodleStore.tool = "rrect"))}
	>
		<span class="ph ph-selection-background"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "ellipse"}
		title="Circle"
		aria-pressed={doodleStore.tool === "ellipse"}
		onclick={withStop(() => (doodleStore.tool = "ellipse"))}
	>
		<span class="ph ph-circle"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "arrow"}
		title="Arrow"
		aria-pressed={doodleStore.tool === "arrow"}
		onclick={withStop(() => (doodleStore.tool = "arrow"))}
	>
		<span class="ph ph-arrow-up-right"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "arrow-text"}
		title="Arrow + text label"
		aria-pressed={doodleStore.tool === "arrow-text"}
		onclick={withStop(() => (doodleStore.tool = "arrow-text"))}
	>
		<span class="ph ph-arrow-up-right"></span><span class="tb-mini">A</span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "rect-text"}
		title="Rectangle + text label"
		aria-pressed={doodleStore.tool === "rect-text"}
		onclick={withStop(() => (doodleStore.tool = "rect-text"))}
	>
		<span class="ph ph-rectangle"></span><span class="tb-mini">A</span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "connector"}
		title="Connector — drag shape to shape (ends snap + trim)"
		aria-pressed={doodleStore.tool === "connector"}
		onclick={withStop(() => (doodleStore.tool = "connector"))}
	>
		<span class="ph ph-flow-arrow"></span>
	</button>
	<button
		class="tb-btn"
		class:active={doodleStore.tool === "connector-elbow"}
		title="Elbow connector — right-angled shape-to-shape"
		aria-pressed={doodleStore.tool === "connector-elbow"}
		onclick={withStop(() => (doodleStore.tool = "connector-elbow"))}
	>
		<span class="ph ph-arrow-elbow-down-right"></span>
	</button>
	<button
		class="tb-btn"
		title="Insert an image — pick a file or paste (⌘/Ctrl+V); it lands centered (drag to move, corner to resize)"
		onclick={withStop(() => imageInput?.click())}
	>
		<span class="ph ph-image"></span>
	</button>
	<input
		bind:this={imageInput}
		class="tb-file"
		type="file"
		accept="image/*"
		onchange={(e) => void onPickImage(e)}
		aria-hidden="true"
		tabindex="-1"
	/>

	<span class="tb-sep"></span>

	<div class="fill-group" role="group" aria-label="Shape fill mode">
		{#each DOODLE_FILLS as f (f)}
			<button
				class="tb-btn fill-btn"
				class:active={doodleStore.fill === f}
				title={FILL_TITLES[f]}
				aria-pressed={doodleStore.fill === f}
				onclick={withStop(() => (doodleStore.fill = f))}
			>
				<span class="fill-icon fill-{f}"></span>
			</button>
		{/each}
	</div>

	{#if bgPicker}
		<span class="tb-sep"></span>
		<div class="fill-group bg-group" role="group" aria-label="Whiteboard paper color">
			<span class="ph ph-paint-roller bg-icon" title="Paper color" aria-hidden="true"></span>
			{#each BG_PRESETS as p (p.color)}
				<button
					class="swatch bg-swatch"
					class:selected={doodleStore.bgColor === p.color}
					style="--swatch: {p.color === 'auto' ? 'linear-gradient(135deg, #ffffff 0%, #171a21 100%)' : p.color}"
					title="Paper: {p.label}"
					aria-label="Paper color: {p.label}"
					onclick={withStop(() => doodleStore.setBgColor(p.color))}
				></button>
			{/each}
			<button
				type="button"
				class="bg-wheel"
				title="Custom paper color (color wheel)"
				aria-label="Custom paper color"
				onclick={withStop(() => bgWheelInput?.click())}
			>
				<i class="ph ph-palette"></i>
			</button>
			<input
				bind:this={bgWheelInput}
				class="tb-file"
				type="color"
				tabindex="-1"
				value={doodleStore.bgColor === "auto" ? "#171a21" : doodleStore.bgColor}
				onclick={(e) => e.stopPropagation()}
				oninput={(e) => {
					e.stopPropagation();
					doodleStore.setBgColor((e.currentTarget as HTMLInputElement).value);
				}}
			/>
		</div>
	{/if}

	<span class="tb-sep"></span>

	<button
		class="tb-btn"
		title="Undo my last stroke"
		disabled={!canUndo}
		onclick={withStop(onUndo)}
	>
		<span class="ph ph-arrow-counter-clockwise"></span>
	</button>
	<button
		class="tb-btn danger"
		title="Clear all doodles"
		disabled={!hasStrokes}
		onclick={withStop(onClearAll)}
	>
		<span class="ph ph-trash-simple"></span>
	</button>

	{#if boardButton}
		<span class="tb-sep"></span>
		<button class="tb-btn" title="Open the whiteboard" onclick={withStop(onOpenBoard)}>
			<span class="ph ph-scribble-loop"></span>
		</button>
	{/if}

	{#if onCloseBoard && canCloseBoard}
		<span class="tb-sep"></span>
		<button
			class="tb-btn tb-close-board"
			title="Close whiteboard (takes it off everyone's stage)"
			aria-label="Close whiteboard"
			onclick={withStop(onCloseBoard)}
		>
			<span class="ph ph-x"></span>
		</button>
	{/if}
</div>

<style>
	/* Frost pane: tint on the element + blur on a childless ::before
	   carrier (never on the element itself). One carrier for the surface.
	   The toolbar floats over live video, so this must stay frosty on
	   animated themes; on classic themes the tint is opaque anyway. */
	.doodle-toolbar {
		position: relative;
		display: flex;
		align-items: center;
		gap: 4px;
		padding: 6px 8px;
		border-radius: 12px;
		border: 1px solid var(--border-subtle);
		background: var(--popover-tint, var(--bg-surface));
		box-shadow: 0 10px 30px rgba(0, 0, 0, 0.28);
	}
	.doodle-toolbar::before {
		content: "";
		position: absolute;
		inset: 0;
		z-index: -1;
		border-radius: inherit;
		pointer-events: none;
		backdrop-filter: blur(min(20px, var(--frost-blur, 12px)))
			saturate(var(--chat-saturate, 0.8));
		-webkit-backdrop-filter: blur(min(20px, var(--frost-blur, 12px)))
			saturate(var(--chat-saturate, 0.8));
	}
	.doodle-toolbar.compact {
		gap: 2px;
		padding: 4px 6px;
	}

	.tb-btn {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 30px;
		height: 30px;
		padding: 0;
		border: none;
		border-radius: 8px;
		background: transparent;
		color: var(--text-secondary);
		font-size: 17px;
		cursor: pointer;
		transition: background 0.12s, color 0.12s;
	}
	.compact .tb-btn {
		width: 26px;
		height: 26px;
		font-size: 15px;
	}
	.tb-btn:hover:not(:disabled) {
		background: var(--bg-elevated, rgba(127, 127, 127, 0.14));
		color: var(--text-primary);
	}
	.tb-btn.active {
		background: color-mix(in srgb, var(--accent) 22%, transparent);
		color: var(--accent);
	}

	.tb-btn.tb-close-board {
		color: var(--danger, #e5484d);
	}

	.tb-btn.tb-close-board:hover {
		background: color-mix(in srgb, var(--danger, #e5484d) 16%, transparent);
	}

	/* The tiny "A" badge on text-bearing shape tools. */
	.tb-mini {
		font-size: 9px;
		font-weight: 800;
		line-height: 1;
		margin-left: -3px;
		margin-top: -7px;
	}

	/* FILL MODES (outline / translucent / solid) — currentColor so the
	 * active state reads in the accent; shapes drawn AFTER picking. */
	.fill-group {
		display: inline-flex;
		align-items: center;
		gap: 2px;
	}
	.fill-icon {
		display: block;
		width: 12px;
		height: 12px;
		border-radius: 3px;
	}
	.compact .fill-icon {
		width: 10px;
		height: 10px;
	}
	.fill-none {
		border: 1.5px solid currentColor;
	}
	.fill-translucent {
		border: 1.5px solid currentColor;
		background: color-mix(in srgb, currentColor 38%, transparent);
	}
	.fill-solid {
		background: currentColor;
		border: 1.5px solid currentColor;
	}

	/* The labeled annotate toggle — the word makes the state obvious.
	   width:auto + nowrap so the WORD never clips half-out of the box. */
	.tb-btn.tb-annotate {
		width: auto;
		min-width: 26px;
		padding-inline: 7px;
		gap: 4px;
		font-weight: 600;
		white-space: nowrap;
		flex-shrink: 0;
	}

	.tb-annotate-word {
		font-size: 11px;
		letter-spacing: 0.01em;
		line-height: 1;
	}
	.tb-btn:disabled {
		opacity: 0.35;
		cursor: default;
	}
	.tb-btn.danger:hover:not(:disabled) {
		color: #ef4444;
	}

	.swatch {
		width: 18px;
		height: 18px;
		padding: 0;
		border: none;
		border-radius: 50%;
		background: var(--swatch);
		cursor: pointer;
		transition: transform 0.12s, box-shadow 0.12s;
	}
	.compact .swatch {
		width: 15px;
		height: 15px;
	}
	.swatch:hover {
		transform: scale(1.15);
	}
	.swatch.selected {
		box-shadow: 0 0 0 2px var(--bg-surface), 0 0 0 4px var(--text-primary);
	}

	.tb-width {
		width: 88px;
		accent-color: var(--accent);
		cursor: pointer;
	}
	.compact .tb-width {
		width: 60px;
	}

	.tb-sep {
		width: 1px;
		height: 18px;
		margin: 0 3px;
		background: var(--border-subtle);
	}

	/* Hidden file input behind the insert-image button. */
	.tb-file {
		display: none;
	}

	/* Paper-color group (board only): preset swatches + a color wheel. */
	.bg-icon {
		font-size: 13px;
		color: var(--text-tertiary);
		margin-right: 1px;
	}
	.bg-wheel {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 18px;
		height: 18px;
		border-radius: 50%;
		border: 1px dashed var(--border-subtle);
		color: var(--text-tertiary);
		cursor: pointer;
		position: relative;
		overflow: hidden;
		font-size: 11px;
		transition: color 0.12s, border-color 0.12s;
	}
	.compact .bg-wheel {
		width: 15px;
		height: 15px;
		font-size: 10px;
	}
	.bg-wheel:hover {
		color: var(--accent);
		border-color: var(--accent);
	}
	@media (max-width: 767px) {
		.doodle-toolbar {
			flex-wrap: wrap;
			max-width: 100%;
			max-height: min(45dvh, 180px);
			overflow-y: auto;
		}
		.doodle-toolbar > * { flex-shrink: 0; }
	}
</style>
