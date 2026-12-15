<script lang="ts">
	/**
	 * DOCKED TOPIC (Topic tab) — sent here by the topic header accordion's
	 * Dock button. Minimalist glance: identity emojis, title, markdown
	 * description, links; Maximize opens the full-view dialog in the panel.
	 */
	import { dockedTopic } from "$lib/services/docked-topic.svelte";
	import MarkdownRenderer from "$lib/components/MarkdownRenderer.svelte";
	import TopicRelations from "$lib/components/TopicRelations.svelte";
	import {
		PRIORITY_META,
		PROGRESS_META,
		STATUS_META,
		normalizePriority,
		normalizeProgress,
		normalizeStatus,
	} from "$lib/utils/emoji-utils";
	import { dtProgressPercent } from "./userlist-helpers";
	import { isoChipTitle } from "$lib/utils/date-chip";

	interface Props {
		/** Open the full task view dialog for a docked topic id. */
		onOpen: (topicId: string) => void;
	}

	let { onOpen }: Props = $props();
</script>

{#if dockedTopic.topic}
	{@const t = dockedTopic.topic}
	<div class="docked-topic">
		<div class="dt-head">
			<span class="dt-emoji" title="Priority: {PRIORITY_META[normalizePriority(t.priority)]?.label ?? t.priority}">{PRIORITY_META[normalizePriority(t.priority)]?.emoji ?? ""}</span>
			<span class="dt-emoji" title="Progress: {PROGRESS_META[normalizeProgress(t.progress == null ? '' : String(t.progress))]?.label ?? t.progress}">{PROGRESS_META[normalizeProgress(t.progress == null ? '' : String(t.progress))]?.emoji ?? ""}</span>
			<span class="dt-emoji" title="Status: {STATUS_META[normalizeStatus(t.status)]?.label ?? t.status}">{STATUS_META[normalizeStatus(t.status)]?.emoji ?? ""}</span>
			<span class="dt-title" title={t.subject}>{t.subject}</span>
			<button class="dt-btn" onclick={() => onOpen(t.id)} title="Open full task view" aria-label="Open full task view">
				<span class="ph ph-arrows-out"></span>
			</button>
			<button class="dt-btn" onclick={() => dockedTopic.undock()} title="Undock from sidebar" aria-label="Undock topic">
				<span class="ph ph-x"></span>
			</button>
		</div>

		<!-- META — same look as the Task Details side panel -->
		<div class="dt-meta">
			<div class="dt-meta-row">
				<span class="dt-meta-label">Status</span>
				<span class="dt-meta-value">{STATUS_META[normalizeStatus(t.status)]?.emoji ?? ""} {STATUS_META[normalizeStatus(t.status)]?.label ?? t.status}</span>
			</div>
			<div class="dt-meta-row">
				<span class="dt-meta-label">Priority</span>
				<span class="dt-meta-value" style="color: {PRIORITY_META[normalizePriority(t.priority)]?.color}">{PRIORITY_META[normalizePriority(t.priority)]?.emoji ?? ""} {PRIORITY_META[normalizePriority(t.priority)]?.label ?? t.priority}</span>
			</div>
			<div class="dt-meta-row">
				<span class="dt-meta-label">Progress</span>
				<div class="dt-progress">
					<div class="dt-progress-fill" style="width: {dtProgressPercent(t)}%"></div>
				</div>
				<span class="dt-meta-value">{PROGRESS_META[normalizeProgress(t.progress == null ? '' : String(t.progress))]?.label ?? t.progress ?? 'Not set'}</span>
			</div>
			<div class="dt-meta-row">
				<span class="dt-meta-label">Assignee</span>
				<span class="dt-meta-value">{(typeof t.assignee === "object" && t.assignee?.name) || "Unassigned"}</span>
			</div>
			<div class="dt-meta-row">
				<span class="dt-meta-label">Due</span>
				<span class="dt-meta-value" title={t.due_date ? isoChipTitle(t.due_date) : ""}>{t.due_date ? new Date(t.due_date).toLocaleDateString() : "Not set"}</span>
			</div>
		</div>

		{#if t.description}
			<!-- ALWAYS markdown — MarkdownRenderer = the shared .md-gfm
			     GFM sheet; scrolls, never stretches the dock -->
			<div class="dt-desc">
				<MarkdownRenderer content={t.description} />
			</div>
		{:else}
			<div class="dt-desc empty">No description.</div>
		{/if}
		<div class="dt-links">
			<TopicRelations topicId={t.id} compact />
		</div>
	</div>
{:else}
	<div class="empty">No topic docked — expand a task's details and press Dock.</div>
{/if}

<style>
	.empty {
		text-align: center;
		color: var(--text-tertiary);
		padding: 24px 16px;
		font-style: italic;
		font-size: 11.5px;
	}

	.docked-topic {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.dt-head {
		display: flex;
		align-items: center;
		gap: 5px;
		min-width: 0;
	}
	.dt-emoji { font-size: 12px; line-height: 1; flex-shrink: 0; }
	.dt-title {
		flex: 1;
		min-width: 0;
		font-size: 12.5px;
		font-weight: 600;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.dt-btn {
		flex-shrink: 0;
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 5px;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 11px;
		padding: 2px 6px;
		display: inline-flex;
		align-items: center;
		transition: all 0.15s;
	}
	.dt-btn:hover {
		color: var(--accent);
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 10%, transparent);
	}
	/* META — same language as the Task Details side panel */
	.dt-meta {
		display: flex;
		flex-direction: column;
		gap: 3px;
		padding: 6px 8px;
		background: var(--bg-elevated);
		border-radius: 6px;
	}
	.dt-meta-row {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 11px;
		color: var(--text-secondary);
	}
	.dt-meta-label {
		flex-shrink: 0;
		width: 52px;
		font-size: 9.5px;
		font-weight: 700;
		text-transform: uppercase;
		letter-spacing: 0.4px;
		color: var(--text-tertiary);
	}
	.dt-meta-value {
		flex: 1;
		min-width: 0;
		color: var(--text-primary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.dt-progress {
		flex: 1;
		height: 6px;
		background: var(--bg-highlight);
		border-radius: 3px;
		overflow: hidden;
	}
	.dt-progress-fill {
		height: 100%;
		background: var(--accent);
		transition: width 0.3s;
	}

	@media (max-width: 767px) {
		.dt-head { flex-wrap: wrap; }
		.dt-title { order: 1; flex: 1 0 100%; }
		.dt-title, .dt-meta-value { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.dt-title + .dt-btn { margin-left: auto; }
		.dt-btn { min-width: 40px; min-height: 40px; justify-content: center; }
	}
	.dt-desc {
		font-size: 11.5px;
		max-height: 30vh;
		overflow-y: auto;
		overflow-wrap: anywhere;
	}
	.dt-desc.empty { font-style: italic; color: var(--text-tertiary); }
	.dt-links { min-width: 0; }
</style>
