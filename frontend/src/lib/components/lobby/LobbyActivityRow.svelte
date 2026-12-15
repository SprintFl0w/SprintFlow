<script lang="ts">
	/**
	 * LobbyActivityRow — one system-activity row (.fi.sys) of the lobby
	 * feed, extracted from LobbyFeed.svelte (phase-4 modularization).
	 *
	 * Renders non-message activity (status flips, sprint changes, field
	 * updates): actor, affected-topic chip, before→after pills, timestamp,
	 * and the hover "Open" affordance. Message rows stay in LobbyFeed —
	 * these .fi rows carry no data-kb-row and never receive the keyboard
	 * selection.
	 */
	import type { StreamActivityItem } from "$lib/types";
	import { fieldLabel, fmtTime, shortValue, statusMeta } from "./lobby-helpers";
	import { isoChipTitle } from "$lib/utils/date-chip";

	interface Props {
		item: StreamActivityItem;
		/** Open the row's topic (user ruling 2026-10: clicking a topic chip
		 *  in the lobby navigates to the topic route — never narrows). */
		onOpenTopic: (topicId: string) => void;
	}

	let { item, onOpenTopic }: Props = $props();

	const meta = $derived(statusMeta(item.new_value));
	const oldMeta = $derived(statusMeta(item.old_value));
</script>

<div class="fi sys">
	<!-- avatar -->
	{#if item.type === "topic.status_changed"}
		<span class="sys-ic">🔄</span>
	{:else if item.type === "topic.sprint_changed"}
		<span class="sys-ic">⚡</span>
	{:else}
		<span class="sys-ic">✏️</span>
	{/if}

	<div class="fi-body">
		<div class="fi-head">
			{#if item.type === "topic.status_changed"}
				<span class="fi-actor">{item.actor?.name ?? "Someone"}</span>
				<span>moved</span>
			{:else}
				<span class="fi-actor">{item.actor?.name ?? "Someone"}</span>
				<span>updated</span>
			{/if}
			<button
				class="tchip"
				class:lobby-chip={item.topic_type === "lobby"}
				onclick={() => onOpenTopic(item.topic_id)}
				title={item.topic_type === "lobby" ? "Open the stream-global chat" : "Open this topic"}
			>
				<span class="tid">{item.topic_subject.slice(0, 255)}{item.topic_subject.length > 255 ? "…" : ""}</span>
			</button>
			{#if item.type === "topic.status_changed"}
				<span class="flip-pills">
					<span class="pill" style="color:{oldMeta?.color ?? 'var(--text-secondary)'}">
						{oldMeta?.emoji ?? "•"} {oldMeta?.label ?? item.old_value}
					</span>
					<span class="arrow">→</span>
					<span class="pill" style="color:{meta?.color ?? 'var(--text-secondary)'}">
						{meta?.emoji ?? "•"} {meta?.label ?? item.new_value}
					</span>
				</span>
			{:else if item.type === "topic.sprint_changed"}
				<span class="flip-pills">
					<span class="pill">⚡ {item.old_value ? `was ${fieldLabel(item.field_changed)}` : "added to sprint"}</span>
				</span>
			{:else if item.type === "topic.updated"}
				{#if item.field_changed === "description"}
					<span class="flip-pills">
						<span class="pill">updated the description</span>
					</span>
				{:else}
					<span class="flip-pills">
						<span class="pill">{fieldLabel(item.field_changed)}: {shortValue(item.old_value)} → {shortValue(item.new_value)}</span>
					</span>
				{/if}
			{/if}
			<span class="fi-time" title={isoChipTitle(item.created_at)}>{fmtTime(item.created_at)}</span>
		</div>
	</div>

	<button class="fi-open" onclick={() => onOpenTopic(item.topic_id)} title="Open this topic">
		Open <i class="ph ph-arrow-up-right"></i>
	</button>
</div>

<style>
	/* NOTE: the .tchip styles are duplicated here AND in LobbyFeed.svelte —
	   Svelte scopes styles per component, so a parent's selectors never
	   reach child markup (the message rows' topic chip lives there). */
	.fi {
		display: flex;
		gap: 11px;
		padding: 9px 10px;
		border-radius: 8px;
		position: relative;
	}
	.fi:hover {
		background: var(--bg-surface);
	}
	.fi .sys-ic {
		width: 30px;
		height: 30px;
		border-radius: 7px;
		display: flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
	}
	.fi .sys-ic {
		background: var(--bg-elevated);
		font-size: 13px;
	}
	.fi-body {
		flex: 1;
		min-width: 0;
	}
	.fi-head {
		display: flex;
		align-items: baseline;
		gap: 8px;
		flex-wrap: wrap;
	}
	.fi-actor {
		font-weight: 700;
		color: var(--text-primary);
		font-size: 12px;
	}
	.fi-head > span:not(.fi-actor):not(.flip-pills):not(.fi-time):not(.created-flag) {
		font-size: 11px;
		color: var(--text-secondary);
	}
	.fi-time {
		margin-left: auto;
		font-size: 9.5px;
		color: var(--text-tertiary);
		flex-shrink: 0;
	}
	.tchip {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 9.5px;
		cursor: pointer;
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
		border-radius: 6px;
		padding: 2px 7px;
		white-space: nowrap;
		max-width: 240px;
		overflow: hidden;
		text-overflow: ellipsis;
		transition: border-color 0.15s, color 0.15s;
	}
	.tchip:hover {
		border-color: var(--border-focus);
		color: var(--tag-text-accent);
	}
	.tchip.lobby-chip {
		border-color: color-mix(in srgb, var(--accent) 45%, transparent);
		color: var(--tag-text-accent);
	}
	.tchip.lobby-chip .tid::before {
		content: "\25C9 ";
	}
	.flip-pills {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		min-width: 0;
		max-width: 100%;
	}
	.pill {
		font-size: 9.5px;
		border-radius: 6px;
		padding: 2px 7px;
		border: 1px solid var(--border-default);
		white-space: nowrap;
		max-width: 320px;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.arrow {
		color: var(--text-tertiary);
		font-size: 9px;
	}
	.fi-open {
		position: absolute;
		right: 10px;
		top: 50%;
		transform: translateY(-50%);
		display: none;
		align-items: center;
		gap: 4px;
		font-size: 9.5px;
		color: var(--text-secondary);
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		padding: 4px 9px;
		cursor: pointer;
		z-index: 5;
	}
	.fi:hover .fi-open {
		display: inline-flex;
	}
	.fi-open:hover {
		color: var(--text-primary);
		border-color: var(--border-focus);
	}

	/* ── Mobile (≤767px): let pill values wrap instead of clipping ────── */
	@media (max-width: 767px) {
		.fi {
			padding: 8px 10px;
			gap: 9px;
		}

		.fi-head {
			row-gap: 3px;
		}

		.fi-actor {
			min-width: 0;
			max-width: 100%;
			overflow-wrap: anywhere;
		}

		.fi-time {
			margin-left: 0;
		}

		.pill {
			white-space: normal;
			overflow-wrap: anywhere;
			max-width: 100%;
		}

		.tchip {
			max-width: 62vw;
		}
	}
</style>
