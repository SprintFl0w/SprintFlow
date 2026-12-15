<script lang="ts">
	/**
	 * STREAM ACTIVITY FEED (Activities tab) — compact event lines ONLY.
	 * No message content previews: message rows are links that open the
	 * exact message in its thread (the thread holds the detail). Mounted
	 * only while the tab is active, so it refetches on open and on every
	 * stream change — same observable behavior as the old tab-dependent
	 * effect.
	 */
	import { streamsApi } from "$lib/services/api";
	import type { StreamActivityItem } from "$lib/types";
	import { feedIcon, feedLink, feedTime, feedVal } from "./userlist-helpers";

	interface Props {
		streamId?: string | null;
	}

	let { streamId = null }: Props = $props();

	let feed = $state<StreamActivityItem[]>([]);
	let feedLoading = $state(false);

	// Load the stream activity feed when the tab mounts (or stream changes)
	$effect(() => {
		if (!streamId) return;
		const sid = streamId;
		feedLoading = true;
		streamsApi
			.getActivity(sid, { pageSize: 30 })
			.then((res) => (feed = res.items ?? []))
			.catch(() => (feed = []))
			.finally(() => (feedLoading = false));
	});
</script>

{#if !streamId}
	<div class="empty">Open a stream to see its activity.</div>
{:else if feedLoading}
	<div class="empty">Loading activity…</div>
{:else if feed.length === 0}
	<div class="empty">No activity yet.</div>
{:else}
	<div class="feed">
		{#each feed as item (item.id)}
			<a class="feed-row" href={feedLink(item, streamId)} title="Open {item.topic_subject}">
				<i class="ph {feedIcon(item)}"></i>
				<span class="feed-text">
					{item.actor?.name || "Someone"}
					{#if /message/.test(item.type)}
						in <b>{item.topic_subject}</b>
					{:else if item.field_changed}
						· {item.field_changed}: {feedVal(item.old_value)} → {feedVal(item.new_value)} · <b>{item.topic_subject}</b>
					{:else}
						· <b>{item.topic_subject}</b>
					{/if}
				</span>
				<span class="feed-time">{feedTime(item.created_at)}</span>
			</a>
		{/each}
	</div>
{/if}

<style>
	.empty {
		text-align: center;
		color: var(--text-tertiary);
		padding: 24px 16px;
		font-style: italic;
		font-size: 11.5px;
	}

	.feed {
		display: flex;
		flex-direction: column;
	}
	.feed-row {
		display: flex;
		align-items: flex-start;
		gap: 7px;
		padding: 5px 4px;
		margin: 0 -4px;
		border-radius: 5px;
		border-bottom: 1px solid var(--border-subtle);
		font-size: 11.5px;
		color: var(--text-secondary);
		text-decoration: none;
		cursor: pointer;
		transition: background-color 0.12s ease;
	}
	.feed-row:hover { background: var(--bg-hover); }
	.feed-row:hover .feed-text b { text-decoration: underline; }
	.feed-row:last-child { border-bottom: none; }
	.feed-row .ph {
		font-size: 12px;
		color: var(--text-tertiary);
		flex-shrink: 0;
		padding-top: 1px;
	}
	.feed-row:hover .ph { color: var(--text-secondary); }
	.feed-text { flex: 1; min-width: 0; }
	@media (max-width: 767px) {
		.feed-text { overflow-wrap: anywhere; }
	}
	.feed-text b { color: var(--text-primary); font-weight: 600; }
	.feed-time {
		flex-shrink: 0;
		font-size: 10px;
		color: var(--text-tertiary);
	}
</style>
