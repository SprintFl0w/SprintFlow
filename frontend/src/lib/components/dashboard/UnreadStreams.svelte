<!--
	Unread streams (2026-10) — the dashboard's Read-all surface.

	Only streams that actually HAVE unread messages appear (the server rollup
	`unread_count` from GET /api/streams), each row with a per-stream
	"Mark read" button driving POST /api/streams/{id}/read-all. The card
	hides entirely once everything is caught up. Syncs with the rest of the
	app via the personal `stream.read_all` event (sidebar clicks, other tabs)
	and refetches on window focus.
-->
<script lang="ts">
	import { onMount } from "svelte";
	import { streamsApi } from "$lib/services/api";
	import { wsService } from "$lib/services/websocket";
	import { confirmDialog } from "$lib/services/dialogs.svelte";

	interface Row {
		id: string;
		name: string;
		count: number;
	}

	interface Props {
		/** Called after THIS card successfully read-marks a stream — lets the
		 *  parent (DashboardHome) clear the same stream's My Work chips. */
		onStreamRead?: (streamId: string) => void;
	}

	let { onStreamRead }: Props = $props();

	let rows = $state<Row[]>([]);
	let loading = $state(true);
	let busy = $state<Record<string, boolean>>({});
	let showAll = $state(false);
	let markingAll = $state(false);

	// T2 (2026-10): cap the default view — 126 rows is a scroll trap. The
	// rest stay one click away ("Show all"); the count always tells truth.
	const VISIBLE = 8;
	const visibleRows = $derived(showAll ? rows : rows.slice(0, VISIBLE));
	const hiddenCount = $derived(Math.max(0, rows.length - VISIBLE));

	async function refresh() {
		try {
			const streams = await streamsApi.getAll();
			rows = streams
				.filter((s) => (s.unread_count ?? 0) > 0)
				.map((s) => ({ id: s.id, name: s.name, count: s.unread_count ?? 0 }))
				.sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
		} catch (e) {
			console.error("Unread streams load failed:", e);
		} finally {
			loading = false;
		}
	}

	async function markRead(row: Row) {
		if (busy[row.id]) return;
		busy = { ...busy, [row.id]: true };
		try {
			const result = await streamsApi.markAllRead(row.id);
			if (result) {
				rows = rows.filter((r) => r.id !== row.id);
				onStreamRead?.(row.id);
			}
		} finally {
			busy = { ...busy, [row.id]: false };
		}
	}

	async function markAllRead() {
		if (markingAll || rows.length === 0) return;
		// Confirm first — this clears EVERY stream's unread rollup at once.
		const ok = await confirmDialog({
			title: "Mark all streams read?",
			message: `Every unread message in ${rows.length} stream${rows.length === 1 ? "" : "s"} will be marked as read. This cannot be undone.`,
			confirmText: "Mark all read",
			danger: true,
		});
		if (!ok) return;
		markingAll = true;
		try {
			// Sequential on purpose: one rollup event per stream keeps the
			// sidebar/My-Work patches exact; the card drains as each lands.
			const targets = [...rows];
			for (const row of targets) {
				const result = await streamsApi.markAllRead(row.id);
				if (result) {
					rows = rows.filter((r) => r.id !== row.id);
					onStreamRead?.(row.id);
				}
			}
		} finally {
			markingAll = false;
		}
	}

	onMount(() => {
		void refresh();
		// Another surface of MINE (sidebar button, My Work group, another tab)
		// read a stream — drop the row without waiting for a refetch.
		const onReadAll = (data: any) => {
			if (!data?.stream_id) return;
			rows = rows.filter((r) => r.id !== data.stream_id);
		};
		wsService.on("stream.read_all", onReadAll);
		// A single topic of mine was read (this tab, another tab, another
		// session — personal `topic.read` event). One topic may or may not
		// zero a stream's rollup: debounced refetch keeps the card honest.
		let readTimer: ReturnType<typeof setTimeout> | null = null;
		const onTopicRead = () => {
			if (readTimer) clearTimeout(readTimer);
			readTimer = setTimeout(() => {
				readTimer = null;
				void refresh();
			}, 800);
		};
		wsService.on("topic.read", onTopicRead);
		const onFocus = () => void refresh();
		window.addEventListener("focus", onFocus);
		return () => {
			wsService.off("stream.read_all", onReadAll);
			wsService.off("topic.read", onTopicRead);
			if (readTimer) clearTimeout(readTimer);
			window.removeEventListener("focus", onFocus);
		};
	});

	function formatCount(n: number): string {
		return n > 99 ? "99+" : String(n);
	}
</script>

{#if !loading && rows.length > 0}
	<section class="unread-streams" aria-label="Streams with unread messages">
		<div class="head">
			<h2><i class="ph ph-envelope-simple-open"></i> Unread streams</h2>
			<span class="total">{rows.length} stream{rows.length === 1 ? "" : "s"}</span>
			<button
				type="button"
				class="mark-all"
				disabled={markingAll}
				onclick={markAllRead}
				title="Mark every message in every listed stream as read"
			>
				<i class="ph {markingAll ? 'ph-circle-notch spin' : 'ph-checks'}"></i>
				Mark all read
			</button>
		</div>
		<ul>
			{#each visibleRows as row (row.id)}
				<li>
					<a class="row" href="/streams/{row.id}" title="Open {row.name}">
						<span class="name">{row.name}</span>
						<span class="badge" title="{row.count} unread messages">{formatCount(row.count)}</span>
					</a>
					<button
						type="button"
						class="mark-read"
						disabled={busy[row.id]}
						onclick={() => markRead(row)}
						title="Mark every message in {row.name} as read"
					>
						<i class="ph {busy[row.id] ? 'ph-circle-notch spin' : 'ph-checks'}"></i>
						Mark read
					</button>
				</li>
			{/each}
		</ul>
		{#if hiddenCount > 0}
			<button type="button" class="show-all" onclick={() => (showAll = true)}>
				Show {hiddenCount} more stream{hiddenCount === 1 ? "" : "s"}
			</button>
		{/if}
	</section>
{/if}

<style>
	.unread-streams {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		padding: 12px 16px 14px;
	}

	.head {
		display: flex;
		align-items: baseline;
		gap: 10px;
		margin-bottom: 8px;
	}

	.head h2 {
		margin: 0;
		font-size: 13px;
		font-weight: var(--font-semibold, 500);
		color: var(--text-primary);
		display: flex;
		align-items: center;
		gap: 7px;
		letter-spacing: -0.01em;
	}

	.head h2 i {
		color: var(--accent);
		font-size: 14px;
	}

	.total {
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.mark-all {
		margin-left: auto;
		display: inline-flex;
		align-items: center;
		gap: 5px;
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-secondary);
		font: inherit;
		font-size: 11px;
		padding: 3px 10px;
		border-radius: 4px;
		cursor: pointer;
		white-space: nowrap;
		transition: color 0.15s, border-color 0.15s, background 0.15s;
	}

	.mark-all:hover:not(:disabled) {
		color: var(--accent);
		border-color: var(--accent);
		background: var(--bg-highlight);
	}

	.mark-all:disabled {
		opacity: 0.6;
		cursor: default;
	}

	.mark-all i {
		font-size: 12px;
	}

	.show-all {
		display: block;
		width: 100%;
		margin-top: 8px;
		padding: 6px 4px;
		border: none;
		border-top: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-secondary);
		font: inherit;
		font-size: 11px;
		cursor: pointer;
		text-align: center;
		transition: color 0.15s;
	}

	.show-all:hover {
		color: var(--accent);
	}

	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
	}

	li {
		display: flex;
		align-items: center;
		gap: 8px;
	}

	li + li {
		border-top: 1px solid var(--border-subtle);
	}

	.row {
		flex: 1;
		min-width: 0;
		display: flex;
		align-items: center;
		gap: 9px;
		padding: 7px 4px;
		text-decoration: none;
		color: var(--text-primary);
		border-radius: 4px;
		transition: background 0.12s;
	}

	.row:hover {
		background: var(--bg-highlight);
	}

	.name {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-size: 12px;
	}

	.badge {
		background: var(--accent);
		color: var(--text-inverse, #fff);
		border-radius: 999px;
		font-size: 10px;
		padding: 0 7px;
		line-height: 16px;
		flex-shrink: 0;
		font-variant-numeric: tabular-nums;
	}

	.mark-read {
		flex-shrink: 0;
		display: inline-flex;
		align-items: center;
		gap: 5px;
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-secondary);
		font: inherit;
		font-size: 11px;
		padding: 3px 10px;
		border-radius: 4px;
		cursor: pointer;
		white-space: nowrap;
		transition: color 0.15s, border-color 0.15s, background 0.15s;
	}

	.mark-read:hover:not(:disabled) {
		color: var(--accent);
		border-color: var(--accent);
		background: var(--bg-highlight);
	}

	.mark-read:disabled {
		opacity: 0.6;
		cursor: default;
	}

	.mark-read i {
		font-size: 12px;
	}

	.spin {
		animation: rotate 0.9s linear infinite;
	}

	@keyframes rotate {
		to { transform: rotate(360deg); }
	}
	@media (max-width: 767px) {
		.head, li { flex-wrap: wrap; }
		.row { flex: 1 1 100%; }
		.name { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.mark-read { margin: 0 0 4px auto; min-height: 32px; }
	}

	@media (prefers-reduced-motion: reduce) {
		.spin {
			animation: none;
		}
	}
</style>
