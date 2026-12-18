<!--
	TaskCardDescription.svelte — TaskCard's expandable description row
	(description = first message content, backend-managed).

	Owns its draft/editing/loading state; the row's visibility is a
	$bindable `expanded` mirrored into TaskCardState so the title-row 📄
	button can label itself. TaskCard forwards `toggle`/`startAdd` from
	the title row and `startEdit` from the board's keyboard surface
	(`E` — see TaskCard's exported startDescriptionEdit).

	2026-12 UX (user spec): a description EXISTS → markdown preview with a
	pencil revealed on hover (top-right) that enters the CodeMirror editor;
	EMPTY → the description field itself (no "＋ add" hop). While editing
	with a changed draft, a save icon rides the hover chrome. Attachments
	ride the markdown body (DescriptionComposer) — uploads bind to the
	topic at upload, nothing is claimed separately on save.
-->
<script lang="ts">
	import { renderMarkdown } from "$lib/utils/markdown";
	import { topicsApi } from "$lib/services/api";
	import { streamTopicLabel } from "$lib/utils/compose-context";
	import DescriptionComposer from "$lib/components/DescriptionComposer.svelte";
	import type { Topic } from "$lib/types";

	interface Props {
		topic: Topic;
		/** Stream display name — the placeholder's "Stream › Subject"
		 *  breadcrumb (empty = generic placeholder). */
		streamName?: string;
		onUpdated: (topicId: string, patch: Partial<Topic>) => void;
		expanded?: boolean;
	}

	let { topic, streamName = "", onUpdated, expanded = $bindable(false) }: Props = $props();

	let editing = $state(false);
	let draft = $state("");
	let text = $state<string | null>(null);
	let loading = $state(false);
	let saving = $state(false);

	/** The draft differs from the saved text — drives the hover save icon. */
	let dirty = $state(false);

	$effect(() => {
		dirty = draft !== (text ?? "");
	});

	async function ensureDescriptionLoaded(): Promise<string> {
		if (text !== null) return text;
		loading = true;
		let loaded = "";
		try {
			const loadedTopic = await topicsApi.getById(topic.id);
			loaded = loadedTopic.description || "";
			return loaded;
		} catch {
			return "";
		} finally {
			text = loaded;
			loading = false;
		}
	}

	/** Show/hide the description row (📄 button in the title row). */
	export async function toggle() {
		if (expanded) {
			expanded = false;
			editing = false;
			return;
		}
		expanded = true;
		await ensureDescriptionLoaded();
	}

	/** Edit the description via keyboard `E` (forwarded by TaskCard for
	    the board's keyboard surface). */
	export async function startEdit() {
		expanded = true;
		const content = await ensureDescriptionLoaded();
		draft = content;
		dirty = false;
		editing = true;
	}

	/** Add a description to a task that has none yet. */
	export async function startAdd() {
		await startEdit();
	}

	async function saveDescription() {
		const content = draft.trim();
		if (!content) {
			editing = false;
			return;
		}
		saving = true;
		try {
			const updated = await topicsApi.updateDescription(topic.id, content);
			text = content;
			editing = false;
			dirty = false;
			onUpdated(topic.id, {
				first_message_id: updated.first_message_id ?? null,
			});
		} catch (e) {
			console.error("Failed to save description:", e);
		} finally {
			saving = false;
		}
	}
	/** Placeholder names the destination: "Stream › Subject — describe…". */
	const descPlaceholder = $derived.by(() => {
		const label = streamTopicLabel(streamName, topic.subject);
		return label
			? `${label} — describe this task: what needs to happen, context, links… (markdown supported)`
			: "Describe this task — what needs to happen, context, links… (markdown supported)";
	});
</script>

{#if expanded}
	<div class="desc-row" onclick={(e) => e.stopPropagation()}>
		{#if editing}
			<DescriptionComposer
				bind:value={draft}
				topicId={topic.id}
				rows={4}
				disabled={saving}
				advanced
				ariaLabel="Task description"
				placeholder={descPlaceholder}
			/>
			<div class="desc-hoverbar" class:visible={dirty && !saving}>
				<button
					class="hover-icon"
					class:dirty={dirty && !saving}
					disabled={saving || !dirty}
					onclick={saveDescription}
					title={saving ? "Saving…" : "Save description"}
					aria-label="Save description"
				>
					<i class="ph {saving ? 'ph-spinner-gap' : 'ph-floppy-disk'}"></i>
				</button>
			</div>
			<div class="desc-actions">
				<button class="btn primary" disabled={saving || !dirty} onclick={saveDescription}>
					{saving ? "Saving…" : "Save description"}
				</button>
				<button
					class="btn"
					onclick={() => {
						editing = false;
						dirty = false;
					}}
				>
					Cancel
				</button>
				<span class="desc-hint">Markdown supported · shown in the topic details panel</span>
			</div>
		{:else if loading}
			<div class="desc-loading">Loading description…</div>
		{:else if text}
			<div class="desc-preview-wrap">
				<div class="desc-preview md-gfm">
					<!-- eslint-disable-next-line svelte/no-at-html-tags -- markdown is rendered with escaping -->
					{@html renderMarkdown(text)}
				</div>
				<div class="desc-hoverbar">
					<button class="hover-icon" onclick={startEdit} title="Edit description" aria-label="Edit description">
						<i class="ph ph-pencil-simple"></i>
					</button>
				</div>
			</div>
		{:else}
			<!-- EMPTY → the description field itself (2026-12 user spec) -->
			<DescriptionComposer
				bind:value={draft}
				topicId={topic.id}
				rows={3}
				disabled={saving}
				advanced
				ariaLabel="Task description"
				placeholder={descPlaceholder}
			/>
			<div class="desc-actions">
				<button class="btn primary" disabled={saving || !draft.trim()} onclick={saveDescription}>
					{saving ? "Saving…" : "Save description"}
				</button>
				<button class="btn" onclick={() => (editing = false)}>Cancel</button>
			</div>
		{/if}
	</div>
{/if}

<style>
	/* Description row */
	.desc-row {
		position: relative;
		padding: 6px 12px 10px 26px;
		border-top: 1px dashed var(--border-subtle);
	}
	.desc-preview-wrap {
		position: relative;
	}
	.desc-preview {
		font-size: 11.5px;
		color: var(--text-secondary);
		max-height: 220px;
		overflow-y: auto;
		padding-right: 26px;
	}
	/* Hover chrome — pencil (preview) / save (dirty draft), top-right. */
	.desc-hoverbar {
		position: absolute;
		top: 0;
		right: 0;
		display: flex;
		gap: 4px;
		opacity: 0;
		pointer-events: none;
		transition: opacity 0.12s ease;
		z-index: 2;
	}
	.desc-preview-wrap:hover .desc-hoverbar,
	.desc-row:hover .desc-hoverbar.visible {
		opacity: 1;
		pointer-events: auto;
	}
	.hover-icon {
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 5px;
		color: var(--text-secondary);
		font-size: 12px;
		line-height: 1;
		padding: 4px 6px;
		cursor: pointer;
		display: flex;
		align-items: center;
	}
	.hover-icon:hover {
		color: var(--text-primary);
		border-color: var(--accent);
	}
	.hover-icon.dirty {
		color: var(--accent);
		border-color: var(--accent);
	}
	.hover-icon:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}
	.desc-actions {
		display: flex;
		align-items: center;
		gap: 8px;
		margin-top: 6px;
	}
	.desc-hint {
		font-size: 9.5px;
		color: var(--text-tertiary);
	}
	.desc-loading {
		font-size: 11px;
		color: var(--text-tertiary);
	}
	.btn {
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 5px;
		color: var(--text-secondary);
		font-size: 10.5px;
		padding: 3px 10px;
		cursor: pointer;
	}
	.btn:hover {
		color: var(--text-primary);
		border-color: var(--accent);
	}
	.btn.primary {
		background: var(--accent);
		border-color: var(--accent);
		color: #fff;
		font-weight: 600;
	}

	@media (max-width: 767px) {
		/* Phone: the expanded description keeps the row's padding and reads
		   at body size; its actions become 40px touch targets. Hover is
		   unavailable on touch, so the chrome is always visible. */
		.desc-row { padding: 6px 10px 12px; }
		.desc-preview { font-size: 12.5px; }
		.desc-actions { flex-wrap: wrap; }
		.desc-hoverbar { opacity: 1; pointer-events: auto; }
		.btn {
			min-height: var(--tap-min, 40px);
			padding: 6px 12px;
			font-size: 12px;
			white-space: nowrap;
		}
		.hover-icon {
			min-width: var(--tap-min, 40px);
			min-height: var(--tap-min, 40px);
			justify-content: center;
		}
		.desc-hint { flex-basis: 100%; font-size: 10px; }
		.desc-loading { font-size: 12px; }
	}
</style>
