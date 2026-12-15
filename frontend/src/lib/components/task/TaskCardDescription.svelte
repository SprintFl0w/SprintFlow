<!--
	TaskCardDescription.svelte — TaskCard's expandable description row
	(description = first message content, backend-managed).

	Owns its draft/editing/loading state; the row's visibility is a
	$bindable `expanded` mirrored into TaskCardState so the title-row 📄
	button can label itself. TaskCard forwards `toggle`/`startAdd` from
	the title row and `startEdit` from the board's keyboard surface
	(`E` — see TaskCard's exported startDescriptionEdit).
-->
<script lang="ts">
	import { renderMarkdown } from "$lib/utils/markdown";
	import { getApiUrl } from "$lib/api/config";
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
	// Detached uploads staged by the description composer — claimed onto the
	// description's first message by the save call.
	let draftAttachmentIds = $state<string[]>([]);
	let text = $state<string | null>(null);
	let loading = $state(false);
	let saving = $state(false);

	async function ensureDescriptionLoaded(): Promise<string> {
		if (text !== null) return text;
		loading = true;
		let loaded = "";
		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = {};
			if (token) headers["Authorization"] = `Bearer ${token}`;
			const res = await fetch(getApiUrl(`/topics/${topic.id}`), { headers });
			const data = await res.json();
			loaded = data.description || "";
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
		draftAttachmentIds = [];
		editing = true;
	}

	/** Add a description to a task that has none yet. */
	export async function startAdd() {
		expanded = true;
		draft = "";
		draftAttachmentIds = [];
		editing = true;
	}

	async function saveDescription() {
		const content = draft.trim();
		if (!content) {
			editing = false;
			return;
		}
		saving = true;
		try {
			const updated = await topicsApi.updateDescription(
				topic.id,
				content,
				draftAttachmentIds.length > 0 ? draftAttachmentIds : undefined,
			);
			text = content;
			draftAttachmentIds = [];
			editing = false;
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
				bind:attachmentIds={draftAttachmentIds}
				rows={4}
				disabled={saving}
				ariaLabel="Task description"
				placeholder={descPlaceholder}
			/>
			<div class="desc-actions">
				<button
					class="btn primary"
					disabled={saving}
					onclick={saveDescription}
				>
					{saving ? "Saving…" : "Save description"}
				</button>
				<button class="btn" onclick={() => (editing = false)}>
					Cancel
				</button>
				<span class="desc-hint">Markdown supported · shown in the topic details panel</span>
			</div>
		{:else}
			{#if loading}
				<div class="desc-loading">Loading description…</div>
			{:else if text}
				<div class="desc-preview md-gfm">
					<!-- eslint-disable-next-line svelte/no-at-html-tags -- markdown is rendered with escaping -->
					{@html renderMarkdown(text)}
				</div>
				<div class="desc-actions">
					<button class="btn" onclick={startEdit}>
						Edit description
					</button>
				</div>
			{:else}
				<button class="btn add-desc" onclick={startAdd}>
					＋ Write a description
				</button>
			{/if}
		{/if}
	</div>
{/if}

<style>
	/* Description row */
	.desc-row {
		padding: 6px 12px 10px 26px;
		border-top: 1px dashed var(--border-subtle);
	}
	.desc-preview {
		font-size: 11.5px;
		color: var(--text-secondary);
		max-height: 220px;
		overflow-y: auto;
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
	.btn.add-desc {
		border-style: dashed;
	}

	@media (max-width: 767px) {
		/* Phone: the expanded description keeps the row's padding and reads
		   at body size; its actions become 40px touch targets. */
		.desc-row { padding: 6px 10px 12px; }
		.desc-preview { font-size: 12.5px; }
		.desc-actions { flex-wrap: wrap; }
		.btn {
			min-height: var(--tap-min, 40px);
			padding: 6px 12px;
			font-size: 12px;
			white-space: nowrap;
		}
		.desc-hint { flex-basis: 100%; font-size: 10px; }
		.desc-loading { font-size: 12px; }
	}
</style>
