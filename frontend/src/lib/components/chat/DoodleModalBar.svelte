<!--
	DoodleModalBar.svelte — the composer whiteboard's TOOLBAR row, split out
	of DoodleModal (2026-10-31 modularization: the modal exceeded the
	1000-line house cap). Owns the tool toggles, the insert-image picker,
	the palette (which RECOLORS THE SELECTION while the select tool holds
	a stroke), the width slider, fill modes, paper template + paper color
	and the canvas-size preset select. All stroke state lives on the
	shared DoodleEditor instance passed by the parent — mutating class
	$state fields here is reactive there and vice versa.
-->
<script lang="ts">
	import { FILLABLE_TOOLS } from "$lib/services/calls/doodle-render";
	import { prepareDoodleImage, type PreparedDoodleImage } from "$lib/services/calls/doodle-image";
	import type { DoodleFill } from "$lib/services/calls/doodle-protocol";
	import {
		BG_PRESETS,
		CANVAS_SIZES,
		COLORS,
		MAX_WIDTH,
		MIN_WIDTH,
		TEMPLATES,
		TOOLS,
		type BgColor,
		type TemplateId,
	} from "./doodle-modal-config";
	import type { DoodleEditor } from "./doodle-editor.svelte";

	interface Props {
		editor: DoodleEditor;
		/** ANNOTATE MODE: template / paper / size pickers hide (the image
		 * rules the paper). */
		annotating?: boolean;
		template?: TemplateId;
		ontemplate?: (t: TemplateId) => void;
		bgColor?: BgColor;
		onbgcolor?: (c: BgColor) => void;
		/** Picked image, already downscaled + encoded by the bar. */
		onimage?: (prepared: PreparedDoodleImage) => void;
		onimageerror?: (message: string) => void;
		canvasSize?: string;
	}

	let {
		editor,
		annotating = false,
		template = "blank",
		ontemplate,
		bgColor = "auto",
		onbgcolor,
		onimage,
		onimageerror,
		canvasSize = $bindable("small"),
	}: Props = $props();

	// ── SELECT-tool recolor: the palette retargets to the selection ──────
	const recolorMode = $derived(editor.tool === "select" && editor.selectedId !== null);
	const selectedColor = $derived(
		editor.selectedId ? editor.strokes.find((s) => s.id === editor.selectedId)?.color : undefined,
	);
	const showFill = $derived(FILLABLE_TOOLS.has(editor.tool));

	// ── INSERTED IMAGES: pick → downscale → hand to the parent ──────────
	let imageInput = $state<HTMLInputElement | null>(null);
	async function onInsertPick(e: Event): Promise<void> {
		const input = e.currentTarget as HTMLInputElement | null;
		const file = input?.files?.[0];
		if (input) input.value = ""; // re-picking the same file must re-fire
		if (!file) return;
		try {
			onimage?.(await prepareDoodleImage(file));
		} catch (err) {
			onimageerror?.(err instanceof Error ? err.message : "Could not read that image");
		}
	}
</script>

<div class="doodle-toolbar" role="toolbar" aria-label="Whiteboard tools">
	<div class="doodle-group" role="group" aria-label="Tools">
		{#each TOOLS as t (t.id)}
			<button
				class="tool-btn"
				class:active={editor.tool === t.id}
				aria-pressed={editor.tool === t.id}
				title={t.label}
				aria-label={t.label}
				onclick={() => {
					editor.tool = t.id;
					if (t.id !== "select") editor.selectedId = null;
				}}
			>
				<i class="ph {t.icon}"></i>{#if t.mini}<span class="tb-mini">{t.mini}</span>{/if}
			</button>
		{/each}
	</div>

	<div class="doodle-group" role="group" aria-label="Insert image">
		<button
			class="tool-btn"
			title="Insert an image — pick a file or paste (⌘/Ctrl+V); it lands centered; drag to move, corner to resize"
			aria-label="Insert an image"
			onclick={() => imageInput?.click()}
		>
			<i class="ph ph-image"></i>
		</button>
		<input
			bind:this={imageInput}
			class="hidden-input"
			type="file"
			accept="image/*"
			aria-hidden="true"
			tabindex="-1"
			onchange={(e) => void onInsertPick(e)}
		/>
	</div>

	<div class="doodle-group" role="group" aria-label="Color">
		{#each COLORS as c (c.value)}
			<button
				class="color-btn"
				class:active={recolorMode ? selectedColor === c.value : editor.color === c.value}
				style:background={c.value}
				title={recolorMode ? `Recolor the selection to ${c.label}` : c.label}
				aria-label={recolorMode ? `Recolor the selection to ${c.label}` : c.label}
				aria-pressed={recolorMode ? selectedColor === c.value : editor.color === c.value}
				onclick={() => {
					if (recolorMode && editor.selectedId) editor.restyleStroke(editor.selectedId, c.value);
					else editor.color = c.value;
				}}
			></button>
		{/each}
	</div>

	<div class="doodle-group" role="group" aria-label="Stroke width">
		<input
			class="width-slider"
			type="range"
			min={MIN_WIDTH}
			max={MAX_WIDTH}
			step="1"
			bind:value={editor.width}
			aria-label="Stroke width"
		/>
		<span class="width-value">{editor.width}px</span>
	</div>

	{#if showFill}
		<div class="doodle-group" role="group" aria-label="Shape fill">
			{#each ["none", "translucent", "solid"] as f (f)}
				<button
					class="fill-btn"
					class:active={editor.fill === f}
					aria-pressed={editor.fill === f}
					onclick={() => (editor.fill = f as DoodleFill)}
				>{f}</button>
			{/each}
		</div>
	{/if}

	{#if !annotating}
		<div class="doodle-group" role="group" aria-label="Paper template">
			{#each TEMPLATES as t (t.id)}
				<button
					class="fill-btn"
					class:active={template === t.id}
					aria-pressed={template === t.id}
					onclick={() => ontemplate?.(t.id)}
				>{t.label}</button>
			{/each}
		</div>

		<div class="doodle-group" role="group" aria-label="Paper color">
			<i class="ph ph-paint-roller size-icon" aria-hidden="true"></i>
			{#each BG_PRESETS as p (p.color)}
				<button
					class="color-btn"
					class:active={bgColor === p.color}
					style:background={p.color === "auto"
						? "linear-gradient(135deg, #ffffff 0%, #171a21 100%)"
						: p.color}
					title="Paper: {p.label}"
					aria-label="Paper: {p.label}"
					aria-pressed={bgColor === p.color}
					onclick={() => onbgcolor?.(p.color)}
				></button>
			{/each}
			<span class="bg-wheel" title="Custom paper color (color wheel)" aria-label="Custom paper color">
				<i class="ph ph-palette" aria-hidden="true"></i>
				<input
					type="color"
					tabindex="-1"
					value={bgColor === "auto" ? "#171a21" : bgColor}
					oninput={(e) => onbgcolor?.((e.currentTarget as HTMLInputElement).value)}
				/>
			</span>
		</div>

		<div class="doodle-group" role="group" aria-label="Canvas size">
			<i class="ph ph-frame-corners size-icon" aria-hidden="true"></i>
			<select
				class="size-select"
				bind:value={canvasSize}
				aria-label="Canvas size (working resolution and export size)"
			>
				{#each CANVAS_SIZES as s (s.id)}
					<option value={s.id}>{s.label}</option>
				{/each}
			</select>
		</div>
	{/if}

	<div class="doodle-group" role="group" aria-label="History">
		<button
			class="tool-btn"
			disabled={!editor.canUndo}
			title="Undo (Ctrl+Z)"
			aria-label="Undo"
			onclick={() => editor.undo()}
		>
			<i class="ph ph-arrow-counter-clockwise"></i>
		</button>
		<button
			class="tool-btn"
			disabled={!editor.canRedo}
			title="Redo (Ctrl+Shift+Z)"
			aria-label="Redo"
			onclick={() => editor.redo()}
		>
			<i class="ph ph-arrow-clockwise"></i>
		</button>
		<button
			class="tool-btn"
			disabled={editor.strokes.length === 0}
			title="Clear the board"
			aria-label="Clear"
			onclick={() => editor.clearAll()}
		>
			<i class="ph ph-trash-simple"></i>
		</button>
	</div>
</div>

<style>
	.doodle-toolbar {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 8px;
	}
	.doodle-group {
		display: flex;
		align-items: center;
		gap: 3px;
		padding: 3px;
		border-radius: 10px;
		background: var(--bg-inset, rgba(127, 127, 127, 0.08));
	}
	.tool-btn {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-width: 30px;
		height: 28px;
		padding: 0 4px;
		border: none;
		border-radius: 7px;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 15px;
		cursor: pointer;
		transition: background 0.12s, color 0.12s;
	}
	.tool-btn:hover:not(:disabled) {
		color: var(--text-primary);
		background: var(--bg-highlight);
	}
	.tool-btn.active {
		color: var(--accent);
		background: var(--bg-highlight);
		box-shadow: inset 0 0 0 1px var(--accent);
	}
	.tool-btn:disabled {
		opacity: 0.4;
		cursor: not-allowed;
	}
	.tb-mini {
		font-size: 8px;
		font-weight: 800;
		margin-left: -3px;
		margin-top: -8px;
	}
	.color-btn {
		width: 18px;
		height: 18px;
		border-radius: 50%;
		border: 2px solid var(--border-subtle);
		cursor: pointer;
		padding: 0;
		transition: transform 0.12s, box-shadow 0.12s;
	}
	.color-btn.active {
		transform: scale(1.15);
		box-shadow: 0 0 0 2px var(--accent);
	}
	.hidden-input {
		display: none;
	}
	.width-slider {
		width: 90px;
		accent-color: var(--accent);
	}
	.width-value {
		font-size: 10px;
		color: var(--text-tertiary);
		min-width: 26px;
	}
	.fill-btn {
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 10px;
		font-weight: 600;
		padding: 3px 7px;
		border-radius: 6px;
		cursor: pointer;
	}
	.fill-btn.active {
		color: var(--accent);
		background: var(--bg-highlight);
	}
	.size-icon {
		font-size: 13px;
		color: var(--text-tertiary);
		margin-left: 4px;
	}
	.size-select {
		border: none;
		background: transparent;
		color: var(--text-primary);
		font-size: 10px;
		font-weight: 600;
		padding: 3px 2px;
		border-radius: 6px;
		cursor: pointer;
	}
	.size-select option {
		background: var(--bg-surface);
		color: var(--text-primary);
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
	.bg-wheel:hover {
		color: var(--accent);
		border-color: var(--accent);
	}
	.bg-wheel input {
		position: absolute;
		inset: 0;
		opacity: 0;
		cursor: pointer;
	}
	@media (max-width: 640px) {
		.doodle-group { max-width: 100%; flex-wrap: wrap; }
	}
</style>
