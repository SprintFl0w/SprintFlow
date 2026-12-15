<!--
	/saved — the current user's saved messages (Tier 1).

	Backed by GET /api/messages/saved (per-user bookmarks with topic/stream
	context). Rows deep-link into the owning topic; ✕ unsaves inline.
-->
<script lang="ts">
	import { onMount } from "svelte";
	import { goto } from "$app/navigation";
	import { savedApi, type SavedItem } from "$lib/services/api";
	import EmptyState from "$lib/components/EmptyState.svelte";
	import { createKeyboardList } from "$lib/utils/keyboard-list.svelte";
	import { registerKeyboardSurface } from "$lib/utils/keyboard-mode.svelte";
	import { isoChipTitle } from "$lib/utils/date-chip";

	let items = $state<SavedItem[]>([]);
	let total = $state(0);
	let loading = $state(true);
	let error = $state("");
	let busyId = $state<string | null>(null);

	function fmtDate(iso: string | null): string {
		if (!iso) return "";
		try {
			return new Date(iso).toLocaleString(undefined, {
				month: "short",
				day: "numeric",
				hour: "2-digit",
				minute: "2-digit",
			});
		} catch {
			return iso;
		}
	}

	function snippet(content: string): string {
		const one = content
			// strip the common markdown noise so the reading list reads clean
			.replace(/```[\s\S]*?```/g, " [code] ")
			.replace(/`([^`]+)`/g, "$1")
			.replace(/\*\*([^*]+)\*\*/g, "$1")
			.replace(/__([^_]+)__/g, "$1")
			.replace(/^#+\s+/gm, "")
			.replace(/^>\s?/gm, "")
			.replace(/\s+/g, " ")
			.trim();
		return one.length > 180 ? one.slice(0, 179) + "…" : one;
	}

	// ── Quick keys: ↑/↓ or j/k, Enter opens, x removes from saved ──
	const kbList = createKeyboardList<SavedItem>({
		items: () => items,
		onOpen: (item) => open(item),
		onAction: (key, item) => {
			if (key === "x") {
				void unsave(item);
				return true;
			}
			return false;
		},
		rowSelector: "[data-kb-row]",
	});
	const kbIndex = $derived(kbList.index);

	// Routed through the central keyboard router instead of a private
	// window listener.
	$effect(() => {
		return registerKeyboardSurface({
			id: "saved",
			consume: (e) => kbList.consume(e),
		});
	});

	async function load() {
		loading = true;
		error = "";
		try {
			const res = await savedApi.list(100);
			items = res.items ?? [];
			total = res.total ?? items.length;
		} catch (e: any) {
			error = e?.message ?? "Failed to load saved items";
		} finally {
			loading = false;
		}
	}

	async function unsave(item: SavedItem) {
		busyId = item.message_id;
		try {
			await savedApi.remove(item.message_id);
			items = items.filter((i) => i.id !== item.id);
			total = Math.max(0, total - 1);
		} catch (e: any) {
			error = e?.message ?? "Failed to unsave";
		} finally {
			busyId = null;
		}
	}

	function open(item: SavedItem) {
		goto(`/streams/${item.stream_id}/topics/${item.topic_id}`);
	}

	// Saves are STREAM-SCOPED by default now (each save is stamped with the
	// stream its message lives in), so the flat list groups under its stream
	// headers — and each stream's reading room shows the same saves inline.
	const groups = $derived.by(() => {
		const order: string[] = [];
		const byStream = new Map<string, { id: string; name: string; items: SavedItem[] }>();
		for (const item of items) {
			let g = byStream.get(item.stream_id);
			if (!g) {
				g = { id: item.stream_id, name: item.stream_name || "Stream", items: [] };
				byStream.set(item.stream_id, g);
				order.push(item.stream_id);
			}
			g.items.push(item);
		}
		return order.map((id) => byStream.get(id)!);
	});

	onMount(load);
</script>

<div class="saved-page">
	<!-- App chrome (Sidebar/TopBar) is owned by the (dashboard) root layout. -->
	<div class="saved-page-body">
	<header class="saved-head">
		<h1><i class="ph ph-bookmark-simple-fill"></i> Saved items</h1>
		<p class="saved-hint">
			Your personal reading list, grouped by stream — bookmark any message with the
			bookmark action under it, and find it again in that stream's Reading room.
			Only you can see these.
		</p>
	</header>

	{#if error}
		<div class="saved-error">{error}</div>
	{/if}

	{#if loading}
		<div class="saved-loading">Loading…</div>
	{:else if items.length === 0}
		<EmptyState icon="🔖" title="Nothing saved yet" subtitle="Hover a message and hit the bookmark to keep it here." />
	{:else}
		<p class="result-count" data-testid="saved-count">
			{total} saved message{total === 1 ? "" : "s"} across {groups.length} stream{groups.length === 1 ? "" : "s"}
		</p>
		{#each groups as group (group.id)}
			<section class="saved-stream-group">
				<header class="saved-stream-head">
					<i class="ph ph-hash-straight"></i>
					<span class="saved-stream-name">{group.name}</span>
					<a
						class="saved-rr-link"
						href="/streams/{group.id}?view=reading"
						title="Open this stream's reading room"
					>Reading room <i class="ph ph-arrow-up-right"></i></a>
				</header>
				<section class="saved-list">
					{#each group.items as item, i (item.id)}
						<article
							class="saved-row"
							class:kbsel={kbIndex === i}
							data-kb-row
							data-kb-index={i}
							data-testid="saved-row"
						>
							<button class="saved-main" onclick={() => open(item)} title="Open in conversation">
								<div class="saved-meta">
									<span class="saved-topic">{item.topic_subject}</span>
									<!-- Hover = full ISO datetime (date-chip contract) -->
									<span class="saved-time" title={isoChipTitle(item.saved_at)}>{fmtDate(item.saved_at)}</span>
								</div>
								<p class="saved-content">{snippet(item.content)}</p>
								<div class="saved-sender">by {item.sender_name} · {fmtDate(item.created_at)}</div>
							</button>
							<button
								class="saved-unsave"
								disabled={busyId === item.message_id}
								onclick={() => unsave(item)}
								title="Remove from saved items"
								aria-label="Unsave message"
							>
								<i class="ph ph-x"></i>
							</button>
						</article>
					{/each}
				</section>
			</section>
		{/each}
	{/if}
	</div>
</div>

<style>
	/* Page root — scrolls inside the hoisted shell's content area. */
	.saved-page {
		height: 100%;
		overflow-y: auto;
	}
	.saved-page-body {
		max-width: 860px;
		width: 100%;
		margin: 0 auto;
		padding: 28px 24px 60px;
	}
	.saved-head h1 {
		display: flex;
		align-items: center;
		gap: 10px;
		font-size: 20px;
		font-weight: 700;
		color: var(--text-primary);
		margin: 0 0 6px;
	}
	.saved-head h1 i {
		color: var(--accent);
	}
	.saved-hint {
		margin: 0 0 22px;
		font-size: 12px;
		color: var(--text-tertiary);
	}
	.saved-error {
		background: rgba(248, 113, 113, 0.1);
		border: 1px solid rgba(248, 113, 113, 0.3);
		border-radius: 8px;
		padding: 10px 14px;
		color: var(--status-blocked);
		font-size: 12px;
		margin-bottom: 14px;
	}
	.saved-loading {
		padding: 40px;
		text-align: center;
		color: var(--text-tertiary);
		font-size: 12px;
	}
	.result-count {
		font-size: 11.5px;
		color: var(--text-tertiary);
		margin: 0 0 12px;
	}
	.saved-stream-group {
		margin: 0 0 20px;
	}
	.saved-stream-head {
		display: flex;
		align-items: center;
		gap: 7px;
		padding: 6px 2px;
		border-bottom: 1px solid var(--border-subtle);
		margin-bottom: 8px;
		font-size: 12.5px;
		font-weight: 700;
		color: var(--text-primary);
	}
	.saved-stream-head i {
		color: var(--accent);
		font-size: 13px;
	}
	.saved-rr-link {
		margin-left: auto;
		font-size: 11px;
		font-weight: 500;
		color: var(--text-tertiary);
		text-decoration: none;
		display: inline-flex;
		align-items: center;
		gap: 3px;
	}
	.saved-rr-link:hover {
		color: var(--accent);
	}
	.saved-list {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.saved-row {
		display: flex;
		align-items: stretch;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		overflow: hidden;
		transition: border-color 120ms ease, transform 120ms ease;
	}
	.saved-row.kbsel {
		outline: 2px solid var(--accent);
		outline-offset: 1px;
	}

	.saved-row:hover {
		border-color: var(--accent-dim, var(--border-default));
		transform: translateY(-1px);
	}
	.saved-main {
		flex: 1;
		min-width: 0;
		background: transparent;
		border: none;
		text-align: left;
		padding: 12px 14px;
		cursor: pointer;
		color: inherit;
	}
	.saved-meta {
		display: flex;
		align-items: baseline;
		gap: 6px;
		font-size: 11px;
		margin-bottom: 5px;
	}
	.saved-topic {
		color: var(--text-secondary);
		font-weight: 600;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.saved-time {
		margin-left: auto;
		color: var(--text-tertiary);
		flex-shrink: 0;
	}
	.saved-content {
		margin: 0 0 6px;
		font-size: 12.5px;
		color: var(--text-primary);
		line-height: 1.5;
	}
	.saved-sender {
		font-size: 10.5px;
		color: var(--text-tertiary);
	}
	.saved-unsave {
		background: transparent;
		border: none;
		border-left: 1px solid var(--border-subtle);
		color: var(--text-tertiary);
		width: 38px;
		cursor: pointer;
		display: grid;
		place-items: center;
	}
	.saved-unsave:hover:not(:disabled) {
		color: var(--status-blocked);
		background: rgba(244, 63, 94, 0.08);
	}
	.saved-unsave:disabled {
		opacity: 0.5;
		cursor: default;
	}

  @media (max-width: 767px) {
    .saved-page-body { padding: 16px 12px; }
    .saved-stream-head, .saved-meta { flex-wrap: wrap; }
    .saved-stream-name, .saved-content, .saved-sender { overflow-wrap: anywhere; }
    .saved-topic { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
  }
</style>

