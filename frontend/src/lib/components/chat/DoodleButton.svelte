<!--
	DoodleButton — the composer toolbar entry for the doodle editor.

	Renders the paint-brush toolbar button (same affordance language as the
	attach/schedule buttons) and hosts DoodleModal on click; the finished
	PNG rides `onfile` into the surface's AttachmentManager pipeline
	(composer.stageFilesDirect / lobby.files.stageFilesDirect) — the doodle
	ships as a normal attachment with zero new backend.
-->
<script lang="ts">
	import DoodleModal from "./DoodleModal.svelte";

	interface Props {
		/** Receives the exported PNG (already named doodle-YYYYMMDD-HHMMSS.png). */
		onfile: (file: File) => void;
		disabled?: boolean;
		title?: string;
	}

	let { onfile, disabled = false, title = "Doodle" }: Props = $props();

	let open = $state(false);
</script>

<button
	class="doodle-button"
	{disabled}
	aria-label="{title} — open the drawing editor"
	aria-expanded={open}
	onclick={() => (open = true)}
>
	<i class="ph ph-paint-brush"></i>
</button>

{#if open}
	<DoodleModal
		title="Doodle"
		onsave={(file) => {
			open = false;
			onfile(file);
		}}
		oncancel={() => (open = false)}
	/>
{/if}

<style>
	/* Same affordance contract as ChatComposer's .attach-button: bare icon
	   chip, hover accent, disabled dim. (Scoped here — the button lives in
	   this component, not in the composer's markup.) */
	.doodle-button {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		padding: 5px;
		border-radius: 50%;
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 15px;
		line-height: 1;
		transition: color 0.15s, background 0.15s;
		flex-shrink: 0;
	}
	.doodle-button:hover:not(:disabled) {
		color: var(--accent);
		background: var(--bg-highlight);
	}
	.doodle-button:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}
	/* Thumb-sized hit area on touch-first devices (ATT-009 parity). */
	@media (hover: none) and (pointer: coarse) {
		.doodle-button {
			min-width: 40px;
			min-height: 40px;
			-webkit-tap-highlight-color: transparent;
		}
	}
</style>
