<!--
	StreamWorkflowEditor — the custom status workflow editor shared by the
	stream create + edit dialogs (the single editor, never forked copies:
	the row grid, semantic mapping and clear-on-uncheck semantics live HERE).
-->
<script module lang="ts">
	export interface WorkflowRow {
		emoji: string;
		value: string;
		label: string;
		color: string;
		semantic: string;
	}

	export function workflowPayload(
		isEnabled: boolean,
		currentRows: WorkflowRow[],
	): { value: string; label: string; color: string | null; emoji: string | null; semantic: string | null }[] | null {
		if (!isEnabled) return null;
		const clean = currentRows
			.map((r) => ({
				value: r.value.trim().toLowerCase().replace(/\s+/g, "_"),
				label: r.label.trim(),
				color: r.color || null,
				emoji: r.emoji.trim() || null,
				semantic: r.semantic || null,
			}))
			.filter((r) => r.value && r.label);
		return clean.length > 0 ? clean : null;
	}
</script>

<script lang="ts">
	import Select from "./Select.svelte";

	interface Props {
		/** Whether the stream overrides the global status vocabulary. */
		enabled?: boolean;
		/** The workflow rows (editable). */
		rows?: WorkflowRow[];
		/** The stream had a workflow when the dialog opened — lets "off"
		    read as "restore to global" instead of a no-op. */
		hadCustom?: boolean;
	}

	let { enabled = $bindable(false), rows = $bindable([]), hadCustom = false }: Props = $props();

	const SEMANTIC_OPTIONS = [
		{ value: "", label: "—" },
		{ value: "not_started", label: "not started" },
		{ value: "started", label: "started", hint: "/working" },
		{ value: "checked-in", label: "checked-in", hint: "/checkin" },
		{ value: "done", label: "done", hint: "/done" },
		{ value: "blocked", label: "blocked", hint: "/block" },
		{ value: "cancelled", label: "cancelled", hint: "/cancel" },
	];

	function addRow() {
		rows = [...rows, { emoji: "🏷️", value: "", label: "", color: "#6E56CF", semantic: "" }];
	}

	function removeRow(i: number) {
		rows = rows.filter((_, idx) => idx !== i);
	}
</script>

<div class="wf-editor">
	<label class="wf-toggle">
		<input type="checkbox" bind:checked={enabled} />
		Custom status workflow
		{#if hadCustom}<span class="optional">(currently active)</span>{:else}<span class="optional">(optional)</span>{/if}
	</label>
	{#if enabled}
		<p class="wf-hint">
			This project's own statuses (e.g. Backlog → In Review → Shipped).
			<code>semantic</code> maps /done-style shortcuts onto your values.
			{#if hadCustom}Unchecking restores the global vocabulary.{/if}
		</p>
		<div class="wf-rows">
			{#each rows as row, i (i)}
				<div class="wf-row">
					<input class="wf-emoji" bind:value={row.emoji} maxlength="4" title="Emoji" />
					<input class="wf-value" bind:value={row.value} maxlength="30" placeholder="value" title="Value (lowercase, no spaces)" />
					<input class="wf-label" bind:value={row.label} maxlength="40" placeholder="Label" title="Label" />
					<input class="wf-color" type="color" bind:value={row.color} title="Color" />
					<Select
						bind:value={row.semantic}
						title="Semantic (shortcut mapping)"
						size="sm"
						class="wf-sem"
						ariaLabel="Semantic (shortcut mapping)"
						options={SEMANTIC_OPTIONS}
					/>
					<button
						type="button"
						class="wf-remove"
						onclick={() => removeRow(i)}
						title="Remove status"
					>✕</button>
				</div>
			{/each}
			<button type="button" class="wf-add" onclick={addRow}>+ Add status</button>
		</div>
	{/if}
</div>

<style>
	.wf-editor {
		display: flex;
		flex-direction: column;
	}

	.wf-toggle {
		display: flex;
		align-items: center;
		gap: 8px;
		cursor: pointer;
		font-size: 12.5px;
		color: var(--text-primary);
	}

	.wf-toggle input[type="checkbox"] {
		/* app.css strips native input appearance globally — draw the box +
		   checkmark explicitly or the toggles render invisible */
		appearance: none;
		-webkit-appearance: none;
		width: 16px;
		height: 16px;
		flex-shrink: 0;
		border: 1px solid var(--border-default);
		border-radius: 4px;
		background: var(--bg-deep);
		display: grid;
		place-content: center;
		cursor: pointer;
		transition: background 0.15s, border-color 0.15s;
		padding: 0;
		margin: 0;
	}

	.wf-toggle input[type="checkbox"]:checked {
		background: var(--accent, #6e56cf);
		border-color: var(--accent, #6e56cf);
	}

	.wf-toggle input[type="checkbox"]:checked::after {
		content: "✓";
		color: var(--text-inverse, #fff);
		font-size: 11px;
		font-weight: 700;
		line-height: 1;
	}

	.optional {
		font-weight: 400;
		color: var(--text-tertiary);
		text-transform: none;
		letter-spacing: normal;
	}

	.wf-hint {
		margin: 6px 0 8px;
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.wf-hint code {
		background: var(--bg-highlight, rgba(255, 255, 255, 0.06));
		border-radius: 4px;
		padding: 1px 4px;
	}

	.wf-rows {
		display: flex;
		flex-direction: column;
		gap: 6px;
		margin-top: 4px;
	}

	.wf-row {
		display: flex;
		align-items: center;
		gap: 6px;
	}

	.wf-row .wf-emoji {
		width: 44px;
		text-align: center;
	}

	.wf-row .wf-value {
		width: 110px;
	}

	.wf-row .wf-label {
		flex: 1;
		min-width: 90px;
	}

	.wf-row .wf-color {
		width: 34px;
		height: 28px;
		padding: 0;
		border: 1px solid var(--border-subtle, rgba(255, 255, 255, 0.1));
		border-radius: 6px;
		background: transparent;
		cursor: pointer;
	}

	.wf-row :global(.sf-select.wf-sem) {
		width: 130px;
		height: 28px;
	}

	.wf-row input {
		height: 28px;
		border: 1px solid var(--border-subtle, rgba(255, 255, 255, 0.1));
		border-radius: 6px;
		background: var(--bg-elevated, rgba(255, 255, 255, 0.03));
		color: var(--text-primary, #f0f0f3);
		font-size: 12px;
		padding: 0 8px;
	}

	.wf-remove {
		border: none;
		background: transparent;
		color: var(--text-tertiary, #5c5f73);
		cursor: pointer;
		font-size: 12px;
		padding: 4px 6px;
	}

	.wf-remove:hover {
		color: var(--status-blocked, #f87171);
	}

	.wf-add {
		align-self: flex-start;
		border: 1px dashed var(--border-subtle, rgba(255, 255, 255, 0.14));
		background: transparent;
		color: var(--text-secondary, #8b8fa3);
		border-radius: 6px;
		padding: 5px 10px;
		font-size: 12px;
		cursor: pointer;
	}

	.wf-add:hover {
		border-color: var(--accent, #6e56cf);
		color: var(--text-primary, #f0f0f3);
	}
</style>
