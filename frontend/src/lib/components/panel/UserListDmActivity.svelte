<script lang="ts">
	/**
	 * DM ACTIVITY FEED (Activities tab on a direct message, 2026-11 user
	 * ask: "add activity to Direct Messages") — the thread's own events:
	 * every message (compact rows linking to the exact message) plus the
	 * rare thread transitions, newest first. Reads the dedicated
	 * participant-only endpoint (`GET /api/dms/{id}/activity`) — the stream
	 * feed deliberately drops DM rows, so this can't reuse it.
	 */
	import { dmsApi } from "$lib/services/api";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import { feedTime } from "./userlist-helpers";

	interface Props {
		topicId?: string | null;
	}

	let { topicId = null }: Props = $props();

	interface DmActivityRow {
		id: string;
		type: string;
		topic_id: string;
		actor: { id: string; name: string | null; username: string | null; avatar_url: string | null; is_bot: boolean } | null;
		content: string | null;
		is_first_message: boolean;
		field_changed: string | null;
		old_value: string | null;
		new_value: string | null;
		created_at: string | null;
	}

	let feed = $state<DmActivityRow[]>([]);
	let loading = $state(false);
	let error = $state("");

	$effect(() => {
		if (!topicId) return;
		const tid = topicId;
		loading = true;
		error = "";
		dmsApi
			.activity(tid)
			.then((res) => (feed = res.items ?? []))
			.catch((e) => {
				feed = [];
				error = e?.message || "Failed to load activity";
			})
			.finally(() => (loading = false));
	});

	function rowText(item: DmActivityRow): string {
		if (/message/.test(item.type)) return item.content ?? "";
		const field = item.field_changed ?? "updated";
		return `${field}: ${item.old_value || "—"} → ${item.new_value || "—"}`;
	}

	function actorName(item: DmActivityRow): string {
		return item.actor?.name || item.actor?.username || "Someone";
	}
</script>

{#if !topicId}
	<div class="empty">Open a conversation to see its activity.</div>
{:else if loading}
	<div class="empty">Loading activity…</div>
{:else if error}
	<div class="empty">{error}</div>
{:else if feed.length === 0}
	<div class="empty">No activity yet.</div>
{:else}
	<div class="feed">
		{#each feed as item (item.id + item.created_at)}
			<a
				class="feed-row"
				href="?message={item.id}"
				title={/message/.test(item.type) ? "Open this message" : "Open the conversation"}
			>
				{#if item.actor?.avatar_url}
					<img class="feed-avatar" src={item.actor.avatar_url} alt="" />
				{:else}
					<i class="ph {/message/.test(item.type) ? 'ph-chat-circle' : 'ph-pencil-simple'}"></i>
				{/if}
				<span class="feed-text">
					<b>{actorName(item)}</b>
					{#if item.is_first_message}
						started the conversation
					{:else if /message/.test(item.type)}
						<span class="feed-preview">{rowText(item)}</span>
					{:else}
						· {rowText(item)}
					{/if}
				</span>
				<span class="feed-time">{item.created_at ? feedTime(item.created_at) : ""}</span>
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
	.feed-row:hover {
		background: var(--bg-hover);
	}
	.feed-row:last-child {
		border-bottom: none;
	}
	.feed-row .ph,
	.feed-avatar {
		width: 16px;
		height: 16px;
		border-radius: 50%;
		object-fit: cover;
		font-size: 12px;
		color: var(--text-tertiary);
		flex-shrink: 0;
		padding-top: 1px;
		text-align: center;
	}
	.feed-row:hover .ph {
		color: var(--text-secondary);
	}
	.feed-text {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 1px;
	}
	@media (max-width: 767px) {
		.feed-text { overflow-wrap: anywhere; }
	}
	.feed-text b {
		color: var(--text-primary);
		font-weight: 600;
	}
	/* Message previews clamp to two lines — the thread holds the detail. */
	.feed-preview {
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		overflow: hidden;
		color: var(--text-secondary);
		word-break: break-word;
	}
	.feed-time {
		flex-shrink: 0;
		font-size: 10px;
		color: var(--text-tertiary);
	}
</style>
