<!--
	TopicRelations.svelte — PM-style links between topics (Tier 1).

	Lists outgoing + incoming relations of a topic, lets the user link
	another task (blocks / blocked_by / relates_to / duplicates) via
	topic search, and removes outgoing links. Refreshes from realtime
	topic.relation_added / topic.relation_removed events.
-->
<script lang="ts">
	import { relationsApi, topicsApi, RELATION_LABELS, type TopicRelationEntry, type TopicRelations } from "$lib/services/api";
	import { wsService } from "$lib/services/websocket";
	import TopicStatusBadge from "$lib/components/sidebar/TopicStatusBadge.svelte";
	import type { Topic } from "$lib/types";

	interface Props {
		topicId: string;
		/** Inline mode (topic-header details row): no heading, no section
		    separator, tighter rows — the parent supplies the label. */
		compact?: boolean;
	}

	let { topicId, compact = false }: Props = $props();

	const RELATION_CHOICES = ["blocks", "blocked_by", "relates_to", "duplicates"] as const;

	let relations = $state<TopicRelations>({ outgoing: [], incoming: [] });
	let relBusy = $state(false);
	let relError = $state("");
	let addingRelation = $state(false);
	let relChoice = $state<(typeof RELATION_CHOICES)[number]>("blocks");
	let relQuery = $state("");
	let relResults = $state<Topic[]>([]);

	async function loadRelations() {
		try {
			relations = await relationsApi.list(topicId);
		} catch {
			relations = { outgoing: [], incoming: [] };
		}
	}

	$effect(() => {
		if (topicId) loadRelations();
	});

	// relation changes for this topic arrive from ANY viewer
	$effect(() => {
		const relHandler = (data: any) => {
			if (data.topic_id !== topicId) return;
			loadRelations();
		};
		wsService.on("topic.relation_added", relHandler);
		wsService.on("topic.relation_removed", relHandler);
		return () => {
			wsService.off("topic.relation_added", relHandler);
			wsService.off("topic.relation_removed", relHandler);
		};
	});

	async function removeRelation(entry: TopicRelationEntry) {
		relBusy = true;
		try {
			await relationsApi.remove(topicId, entry.id);
			await loadRelations();
		} catch (e: any) {
			relError = e?.message ?? "Failed to remove relation";
		} finally {
			relBusy = false;
		}
	}

	async function addRelation(targetId: string) {
		relBusy = true;
		relError = "";
		try {
			await relationsApi.add(topicId, targetId, relChoice);
			addingRelation = false;
			relQuery = "";
			relResults = [];
			await loadRelations();
		} catch (e: any) {
			relError = e?.message ?? "Failed to add relation";
		} finally {
			relBusy = false;
		}
	}

	let relDebounce: ReturnType<typeof setTimeout> | null = null;
	function onRelQuery() {
		if (relDebounce) clearTimeout(relDebounce);
		relDebounce = setTimeout(async () => {
			const q = relQuery.trim();
			if (!q) {
				relResults = [];
				return;
			}
			try {
				const res = await topicsApi.search(q, 8);
				relResults = (res as Topic[]).filter((t) => t.id !== topicId);
			} catch {
				relResults = [];
			}
		}, 200);
	}
</script>

<div class="relations-section" class:compact data-testid="relations-section">
	{#if !compact}
	<h3>Relations</h3>
	{/if}
	{#if relations.outgoing.length === 0 && relations.incoming.length === 0}
		<p class="relations-empty">No links yet — connect this task to blocked/related work.</p>
	{/if}
	{#each relations.outgoing as entry (entry.id)}
		<!-- 2026-10 user ask: linked tasks are NAVIGABLE sidebar-style cards —
		     single composite progress/status/priority icon + subject, one
		     click opens the topic. The ✕ keeps its stopPropagation. -->
		<a
			class="relation-row"
			href="/streams/{entry.topic.stream_id ?? ''}/topics/{entry.topic.id}"
			data-testid="relation-row"
		>
			<span class="relation-badge out">{RELATION_LABELS[entry.relation] ?? entry.relation}</span>
			<TopicStatusBadge
				status={entry.topic.status}
				progress={entry.topic.progress}
				priority={entry.topic.priority}
			/>
			<span class="relation-subject" title="{entry.topic.subject} ({entry.topic.id})">{entry.topic.subject}</span>
			<button
				class="relation-remove"
				disabled={relBusy}
				onclick={(e) => {
					e.stopPropagation();
					e.preventDefault();
					removeRelation(entry);
				}}
				title="Remove this relation"
				aria-label="Remove relation"
			>✕</button>
		</a>
	{/each}
	{#each relations.incoming as entry (entry.id)}
		<a
			class="relation-row"
			href="/streams/{entry.topic.stream_id ?? ''}/topics/{entry.topic.id}"
			data-testid="relation-row-incoming"
		>
			<span class="relation-badge in" class:danger={entry.relation === "blocks"}>
				{entry.relation === "blocks" ? "blocked by" : (RELATION_LABELS[entry.relation] ?? entry.relation)}
			</span>
			<TopicStatusBadge
				status={entry.topic.status}
				progress={entry.topic.progress}
				priority={entry.topic.priority}
			/>
			<span class="relation-subject" title="{entry.topic.subject} ({entry.topic.id})">{entry.topic.subject}</span>
		</a>
	{/each}

	{#if addingRelation}
		<div class="relation-add-form">
			<div class="relation-choice">
				{#each RELATION_CHOICES as choice (choice)}
					<button
						class="choice-btn"
						class:active={relChoice === choice}
						onclick={() => (relChoice = choice)}
					>{RELATION_LABELS[choice]}</button>
				{/each}
			</div>
			<input
				class="relation-search"
				bind:value={relQuery}
				oninput={onRelQuery}
				placeholder="Search a task to link…"
			/>
			{#each relResults as t (t.id)}
				<button class="relation-result" onclick={() => addRelation(t.id)} disabled={relBusy}>
					<span class="relation-subject">{t.subject}</span>
					<span class="relation-status">{t.status ?? ""}</span>
				</button>
			{/each}
			<div class="relation-form-actions">
				<button class="relation-cancel" onclick={() => { addingRelation = false; relResults = []; relQuery = ""; }}>Cancel</button>
			</div>
		</div>
	{:else}
		<button class="relation-add-btn" onclick={() => (addingRelation = true)} data-testid="add-relation">
			+ Link a task
		</button>
	{/if}
	{#if relError}
		<p class="relation-error">{relError}</p>
	{/if}
</div>

<style>
	.relations-section {
		margin-top: 18px;
		padding-top: 12px;
		border-top: 1px solid var(--border-subtle);
	}
	.relations-section h3 {
		font-size: 12px;
		font-weight: 600;
		color: var(--text-secondary);
		margin: 0 0 8px;
	}
	.relations-empty {
		font-size: 11.5px;
		color: var(--text-tertiary);
		margin: 0 0 8px;
	}
	.relation-row {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 12px;
		padding: 5px 0;
		/* Navigable sidebar-style card (2026-10 user ask): the row is an
		   <a> now — reset the link chrome, add the hover affordance. */
		color: inherit;
		text-decoration: none;
		border-radius: 5px;
		transition: background 0.12s;
	}
	.relation-row:hover {
		background: var(--bg-hover);
	}
	.relation-row:hover .relation-subject {
		color: var(--text-primary);
	}
	/* The composite progress/status/priority badge rides the sidebar's
	   sizing (TopicStatusBadge renders its own .tbadge glyph). */
	.relation-row :global(.tbadge) {
		flex-shrink: 0;
	}
	.relation-badge {
		font-size: 10px;
		font-weight: 700;
		border-radius: 4px;
		padding: 1px 6px;
		flex-shrink: 0;
	}
	.relation-badge.out {
		background: var(--accent-dim, rgba(110, 86, 207, 0.15));
		color: var(--accent);
		border: 1px solid var(--accent);
	}
	.relation-badge.in {
		background: var(--bg-highlight);
		color: var(--text-secondary);
		border: 1px solid var(--border-default);
	}
	.relation-badge.in.danger {
		color: var(--status-blocked, #f43f5e);
		border-color: var(--status-blocked, #f43f5e);
		background: rgba(244, 63, 94, 0.08);
	}
	.relation-subject {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--text-primary);
		min-width: 0;
		flex: 1;
	}
	.relation-status {
		font-size: 10px;
		color: var(--text-tertiary);
		flex-shrink: 0;
	}
	.relation-remove {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 11px;
		padding: 2px 5px;
		border-radius: 4px;
		flex-shrink: 0;
	}
	.relation-remove:hover:not(:disabled) {
		color: var(--status-blocked, #f43f5e);
		background: rgba(244, 63, 94, 0.08);
	}
	.relation-add-btn {
		/* 2026-10 user ask: full-width dashed row — aligns with the relation
		   cards above it instead of floating as a small off-indent chip. */
		margin-top: 6px;
		width: 100%;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		background: transparent;
		border: 1px dashed var(--border-default);
		border-radius: 6px;
		color: var(--text-secondary);
		font-size: 11.5px;
		padding: 6px 10px;
		cursor: pointer;
	}
	.relation-add-btn:hover {
		border-color: var(--accent);
		color: var(--accent);
	}
	.relation-add-form {
		margin-top: 8px;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.relation-choice {
		display: flex;
		gap: 4px;
		flex-wrap: wrap;
	}
	.choice-btn {
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		color: var(--text-secondary);
		font-size: 10.5px;
		padding: 3px 9px;
		cursor: pointer;
	}
	.choice-btn.active {
		border-color: var(--accent);
		color: var(--accent);
		background: var(--accent-dim, rgba(110, 86, 207, 0.12));
	}
	.relation-search {
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-primary);
		font-size: 12px;
		padding: 6px 9px;
		outline: none;
	}
	.relation-search:focus {
		border-color: var(--accent);
	}
	.relation-result {
		display: flex;
		align-items: center;
		gap: 8px;
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		color: var(--text-primary);
		font-size: 12px;
		padding: 6px 9px;
		cursor: pointer;
		text-align: left;
	}
	.relation-result:hover:not(:disabled) {
		border-color: var(--accent);
	}
	.relation-result:disabled {
		opacity: 0.6;
		cursor: default;
	}
	.relation-form-actions {
		display: flex;
		justify-content: flex-end;
	}
	.relation-cancel {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		font-size: 11px;
		cursor: pointer;
	}
	.relation-cancel:hover {
		color: var(--text-primary);
	}
	.relation-error {
		font-size: 11px;
		color: var(--status-blocked, #f43f5e);
		margin: 6px 0 0;
	}

	/* Compact inline mode (topic-header details row) — strip the panel
	   framing; the header row provides layout + the label. */
	.relations-section.compact {
		margin-top: 0;
		padding-top: 0;
		border-top: none;
		flex: 1;
		min-width: 0;
	}
	.relations-section.compact .relations-empty {
		margin: 0 8px 0 0;
		display: inline;
	}
	.relations-section.compact .relation-row {
		padding: 2px 0;
		font-size: 11.5px;
	}
	.relations-section.compact .relation-add-btn {
		margin-top: 2px;
		margin-left: 0;
		width: 100%;
		padding: 3px 8px;
		font-size: 11px;
	}
	@media (max-width: 767px) {
		.relation-row {
			display: grid;
			grid-template-columns: auto minmax(0, 1fr) auto;
			gap: 4px 8px;
		}
		.relation-badge { grid-column: 1; grid-row: 1; }
		.relation-row :global(.tbadge) { grid-column: 2; grid-row: 1; }
		.relation-row .relation-subject { grid-column: 1 / -1; grid-row: 2; }
		.relation-remove { grid-column: 3; grid-row: 1; min-width: 32px; min-height: 32px; }
		.relation-subject { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.relation-result { align-items: flex-start; }
		.relation-search { min-width: 0; width: 100%; box-sizing: border-box; }
	}
</style>
