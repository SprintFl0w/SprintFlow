<!--
	DoodleLabelDialog — the label input for text-bearing shape tools
	(arrow-text / rect-text). A NATIVE <dialog> shown with showModal()
	(house rule 15b: never window.prompt/alert, never position:fixed
	overlays). Mount inside DoodleCanvas; drive via `open` + callbacks.
-->
<script lang="ts">
	interface Props {
		/** Which shape is being labeled — tunes the copy ("text" = free
		 * text placed by click; canceling removes the empty stroke). */
		kind: "arrow-text" | "rect-text" | "text";
		/** Called with the trimmed label on Apply / Enter. */
		onSubmit: (text: string) => void;
		/** Called on Cancel / Esc / backdrop click. */
		onCancel: () => void;
	}

	let { kind, onSubmit, onCancel }: Props = $props();

	let dialog = $state<HTMLDialogElement | null>(null);
	let input = $state<HTMLInputElement | null>(null);
	let value = $state("");
	let settled = $state(false);

	$effect(() => {
		if (dialog && !dialog.open) {
			settled = false;
			value = "";
			dialog.showModal();
			// focus AFTER the dialog is on the top layer
			queueMicrotask(() => input?.focus());
		}
	});

	function settle(): void {
		settled = true;
	}

	function submit(): void {
		const text = value.trim().slice(0, 240);
		settle();
		dialog?.close();
		if (text) onSubmit(text);
		else onCancel();
	}

	function cancel(): void {
		settle();
		dialog?.close();
		onCancel();
	}
</script>

<!-- svelte-ignore a11y_click_events_have_key_events -->
<dialog
	bind:this={dialog}
	class="label-dialog"
	onclick={(e) => {
		if (e.target === dialog) cancel();
	}}
	onclose={() => {
		if (!settled) onCancel();
	}}
>
	<form
		method="dialog"
		onsubmit={(e) => {
			e.preventDefault();
			submit();
		}}
	>
		<label for="sf-doodle-label-input">
			{kind === "rect-text"
				? "Label for this rectangle"
				: kind === "arrow-text"
					? "Label for this arrow"
					: "Add text"}
		</label>
		<input
			bind:this={input}
			bind:value
			id="sf-doodle-label-input"
			type="text"
			placeholder={kind === "text" ? "Type, Enter to place…" : "Type a label…"}
			maxlength={240}
		/>
		<div class="row">
			<button type="button" class="cancel" onclick={cancel}>Cancel</button>
			<button type="submit" class="ok">Apply</button>
		</div>
	</form>
</dialog>

<style>
	.label-dialog {
		/* OPAQUE popup mandate — --popover-tint carries an alpha-1 base */
		background: var(--popover-tint, var(--bg-surface));
		color: var(--text-primary);
		border: 1px solid var(--border-default);
		border-radius: 12px;
		padding: 14px 16px;
		box-sizing: border-box;
		min-width: min(300px, 90vw);
		max-width: min(420px, 90vw);
		box-shadow: 0 18px 48px rgba(0, 0, 0, 0.4);
		margin: auto;
	}

	label {
		display: block;
		font-size: 12px;
		font-weight: 700;
		color: var(--text-primary);
		margin-bottom: 8px;
	}

	input {
		width: 100%;
		box-sizing: border-box;
		padding: 8px 10px;
		border-radius: 8px;
		border: 1px solid var(--border-default);
		background: var(--bg-highlight);
		color: var(--text-primary);
		font-size: 13px;
		outline: none;
	}

	input:focus {
		border-color: var(--accent);
	}

	.row {
		display: flex;
		justify-content: flex-end;
		gap: 8px;
		margin-top: 12px;
	}

	button {
		padding: 6px 14px;
		border-radius: 8px;
		font-size: 12px;
		font-weight: 600;
		cursor: pointer;
		border: 1px solid var(--border-subtle);
		background: var(--bg-highlight);
		color: var(--text-secondary);
	}

	button.ok {
		background: var(--accent);
		border-color: var(--accent);
		color: var(--bg-surface);
	}

	button.cancel:hover {
		color: var(--text-primary);
		border-color: var(--border-default);
	}
</style>
