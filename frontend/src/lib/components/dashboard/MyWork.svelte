<!--
	My Work — every task assigned to me across all streams, bucketed.

	Buckets: Overdue → Due today → Due this week → Blocked → In progress →
	Open. Rows deep-link into the topic view. Done/cancelled topics are
	excluded entirely — this is a work surface, not an archive. Colors come
	from the shared STATUS_META / PRIORITY_META palette.

	2026-10: rows are grouped per STREAM inside each bucket, and every group
	with unread messages carries a per-stream "Mark read" button (Read-all)
	driving POST /api/streams/{id}/read-all through the parent's handler.
-->
<script lang="ts">
	import { goto } from "$app/navigation";
	import type { Topic } from "$lib/types";
	import { PRIORITY_META, STATUS_META } from "$lib/utils/emoji-utils";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import TopicStatusBadge from "$lib/components/sidebar/TopicStatusBadge.svelte";
	import { sidebarBadgeShape } from "$lib/components/sidebar/topic-badge-shape.svelte";
	import TaskFullView from "$lib/components/TaskFullView.svelte";

	interface Props {
		topics: Topic[];
		loading?: boolean;
		error?: string;
		/** Read-all for one stream (shared with the Unread streams card so
		 *  both surfaces clear their chips together). */
		onStreamRead?: (streamId: string) => void;
	}

	let { topics, loading = false, error = "", onStreamRead }: Props = $props();

	// Full task view (maximized dialog) — the ⤢ button on a row opens the
	// task with description, links and activity log without leaving the
	// dashboard. Row click still navigates to the chat.
	let fullViewId = $state<string | null>(null);

	const DONE_STATUSES = new Set(["completed", "cancelled", "deployed"]);
	const PRIORITY_ORDER = ["urgent", "high", "normal", "low", "trivial"];

	function startOfDay(d: Date): number {
		return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
	}

	function dueTime(t: Topic): number | null {
		if (!t.due_date) return null;
		const ms = new Date(t.due_date).getTime();
		return Number.isNaN(ms) ? null : ms;
	}

	type BucketId = "overdue" | "today" | "week" | "blocked" | "active" | "open";

	interface Bucket {
		id: BucketId;
		label: string;
		icon: string;
		color: string;
		items: Topic[];
	}

	const BUCKETS: Record<BucketId, { label: string; icon: string; color: string }> = {
		overdue: { label: "Overdue", icon: "ph-alarm", color: "#F87171" },
		today: { label: "Due today", icon: "ph-calendar-check", color: "#FB923C" },
		week: { label: "Due this week", icon: "ph-calendar-blank", color: "#FBBF24" },
		blocked: { label: "Blocked", icon: "ph-prohibit", color: "#F87171" },
		active: { label: "In progress", icon: "ph-play-circle", color: "#FB923C" },
		open: { label: "Open", icon: "ph-circle-dashed", color: "#9CA3AF" },
	};

	const buckets = $derived.by<Bucket[]>(() => {
		const today = startOfDay(new Date());
		const tomorrow = today + 86_400_000;
		const weekEnd = today + 7 * 86_400_000;

		const groups: Record<BucketId, Topic[]> = {
			overdue: [],
			today: [],
			week: [],
			blocked: [],
			active: [],
			open: [],
		};

		for (const t of topics) {
			if (DONE_STATUSES.has(t.status)) continue;
			const due = dueTime(t);
			if (t.status === "blocked") {
				groups.blocked.push(t);
			} else if (due !== null && due < today) {
				groups.overdue.push(t);
			} else if (due !== null && due < tomorrow) {
				groups.today.push(t);
			} else if (due !== null && due < weekEnd) {
				groups.week.push(t);
			} else if (t.status === "in_progress" || t.status === "review") {
				groups.active.push(t);
			} else {
				groups.open.push(t);
			}
		}

		const sortTopics = (a: Topic, b: Topic) => {
			const pa = PRIORITY_ORDER.indexOf(a.priority);
			const pb = PRIORITY_ORDER.indexOf(b.priority);
			return (
				(pa < 0 ? 2 : pa) - (pb < 0 ? 2 : pb) ||
				(dueTime(a) ?? Infinity) - (dueTime(b) ?? Infinity) ||
				a.subject.localeCompare(b.subject)
			);
		};

		return (
			Object.entries(groups) as [BucketId, Topic[]][]
		).map(([id, items]) => ({
			id,
			...BUCKETS[id],
			items: items.sort(sortTopics),
		}));
	});

	const VISIBLE_PER_BUCKET = 8;

	// ── per-stream grouping (2026-10 Read-all) ──────────────────────────
	// Each bucket's (already sorted) items are grouped by their stream in
	// first-appearance order, so the bucket sort still dictates everything;
	// the group header carries the stream's unread total + the Read-all
	// button when that group has unread rows.
	interface StreamGroup {
		id: string;
		name: string;
		items: Topic[];
		unread: number;
	}

	function groupByStream(items: Topic[]): StreamGroup[] {
		const order: string[] = [];
		const map = new Map<string, StreamGroup>();
		for (const t of items) {
			const id = t.stream_id ?? "";
			let group = map.get(id);
			if (!group) {
				group = { id, name: t.stream?.name ?? "Unassigned", items: [], unread: 0 };
				map.set(id, group);
				order.push(id);
			}
			group.items.push(t);
			group.unread += t.unread_count ?? 0;
		}
		return order.map((id) => map.get(id)!);
	}

	let readBusy = $state<Record<string, boolean>>({});

	async function markStreamRead(group: StreamGroup) {
		if (!group.id || readBusy[group.id]) return;
		readBusy = { ...readBusy, [group.id]: true };
		try {
			if (onStreamRead) {
				await onStreamRead(group.id);
			} else {
				const { streamsApi } = await import("$lib/services/api");
				await streamsApi.markAllRead(group.id);
			}
		} finally {
			readBusy = { ...readBusy, [group.id]: false };
		}
	}

	function openTopic(t: Topic) {
		void goto(`/streams/${t.stream_id}/topics/${t.id}`);
	}

	function dueChip(t: Topic): { text: string; tone: "red" | "amber" | "quiet" } | null {
		const due = dueTime(t);
		if (due === null) return null;
		const today = startOfDay(new Date());
		const day = startOfDay(new Date(due));
		const days = Math.round((day - today) / 86_400_000);
		if (days < 0) return { text: `${-days}d overdue`, tone: "red" };
		if (days === 0) return { text: "Today", tone: "amber" };
		if (days === 1) return { text: "Tomorrow", tone: "quiet" };
		return { text: `In ${days}d`, tone: "quiet" };
	}

	function statusGlyph(t: Topic): string {
		return STATUS_META[t.status as keyof typeof STATUS_META]?.emoji ?? "☀️";
	}

	function statusLabel(t: Topic): string {
		return STATUS_META[t.status as keyof typeof STATUS_META]?.label ?? (t.status || "New");
	}
</script>

<section class="my-work" aria-label="My work">
	<div class="head">
		<h2><i class="ph ph-list-checks"></i> My Work</h2>
		{#if !loading}
			<span class="total">{topics.filter((t) => !DONE_STATUSES.has(t.status)).length} active</span>
		{/if}
	</div>

	{#if loading}
		<p class="placeholder"><i class="ph ph-circle-notch spin"></i> Loading your tasks…</p>
	{:else if error}
		<p class="placeholder oops">{error}</p>
	{:else if buckets.every((b) => b.items.length === 0)}
		<p class="placeholder">
			<i class="ph ph-confetti"></i> Nothing assigned to you — pick a stream from the sidebar and dive in.
		</p>
	{:else}
		{#each buckets as bucket (bucket.id)}
			{#if bucket.items.length > 0}
				<div class="bucket">
					<h3>
						<i class="ph {bucket.icon}" style="color: {bucket.color}"></i>
						{bucket.label}
						<span class="count">{bucket.items.length}</span>
					</h3>
					{#each groupByStream(bucket.items.slice(0, VISIBLE_PER_BUCKET)) as group (group.id || group.name)}
						<div class="stream-group">
							<div class="stream-group-head">
								<span class="group-stream" title="{group.name} — {group.items.length} task{group.items.length === 1 ? '' : 's'} here">
									<i class="ph ph-hash"></i>
									{group.name}
								</span>
								{#if group.unread > 0}
									<span class="group-unread" title="{group.unread} unread messages on my tasks in {group.name}">
										{group.unread > 99 ? "99+" : group.unread} unread
									</span>
									<button
										type="button"
										class="group-readall"
										disabled={readBusy[group.id]}
										onclick={() => markStreamRead(group)}
										title="Mark every message in {group.name} as read"
									>
										<i class="ph {readBusy[group.id] ? 'ph-circle-notch spin' : 'ph-checks'}"></i>
										Mark read
									</button>
								{/if}
							</div>
							<ul>
								{#each group.items as t (t.id)}
									{@const chip = dueChip(t)}
									<li>
										<button class="row" onclick={() => openTopic(t)} title={t.subject}>
											<span
												class="prio"
												style="background: {PRIORITY_META[t.priority as keyof typeof PRIORITY_META]?.color ?? '#9CA3AF'}"
												title="{t.priority} priority"
											></span>
											<span class="glyph" title={statusLabel(t)}>
												<TopicStatusBadge
													status={t.status}
													progress={t.progress}
													priority={t.priority}
													shape={sidebarBadgeShape.shape}
												/>
											</span>
											<span class="subject">{t.subject}</span>
											{#if t.unread_count}
												<!-- the server caps unread at 100 (perf 2026-10) — render
												    the overflow the same way sidebar badges do -->
												<span class="unread">{t.unread_count > 99 ? "99+" : t.unread_count}</span>
											{/if}
											{#if chip}
												<span class="due {chip.tone}" title={isoChipTitle(t.due_date)}>{chip.text}</span>
											{/if}
											<i class="ph ph-arrow-right go"></i>
										</button>
										<button
											class="expand"
											onclick={() => (fullViewId = t.id)}
											title="Open full task view"
											aria-label="Open full task view: {t.subject}"
										><i class="ph ph-arrows-out"></i></button>
									</li>
								{/each}
							</ul>
						</div>
					{/each}
					{#if bucket.items.length > VISIBLE_PER_BUCKET}
						<div class="more">+{bucket.items.length - VISIBLE_PER_BUCKET} more in this bucket</div>
					{/if}
				</div>
			{/if}
		{/each}
	{/if}
</section>

<TaskFullView
	open={fullViewId !== null}
	topicId={fullViewId ?? ""}
	onclose={() => (fullViewId = null)}
/>

<style>
	.my-work {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		padding: 14px 16px;
		display: flex;
		flex-direction: column;
		gap: 14px;
		min-width: 0;
	}

	.head {
		display: flex;
		align-items: baseline;
		gap: 10px;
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
		color: var(--text-tertiary);
		font-size: 14px;
	}

	.total {
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.bucket h3 {
		margin: 0 0 4px;
		font-size: 10px;
		font-weight: var(--font-semibold, 500);
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--text-tertiary);
		display: flex;
		align-items: center;
		gap: 6px;
	}

	.bucket h3 i {
		font-size: 12px;
	}

	.count {
		background: var(--bg-highlight);
		border-radius: 999px;
		padding: 0 7px;
		font-size: 10px;
		color: var(--text-secondary);
		font-variant-numeric: tabular-nums;
	}

	/* ── per-stream groups (2026-10 Read-all) ── */
	.stream-group {
		display: flex;
		flex-direction: column;
	}

	.stream-group + .stream-group {
		margin-top: 6px;
	}

	.stream-group-head {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 3px 4px 2px;
		min-width: 0;
	}

	.group-stream {
		flex: 1;
		min-width: 0;
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 10px;
		font-weight: var(--font-semibold, 500);
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-tertiary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.group-stream i {
		font-size: 10px;
		flex-shrink: 0;
	}

	.group-unread {
		flex-shrink: 0;
		font-size: 10px;
		color: var(--accent);
		font-variant-numeric: tabular-nums;
	}

	.group-readall {
		flex-shrink: 0;
		display: inline-flex;
		align-items: center;
		gap: 4px;
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-secondary);
		font: inherit;
		font-size: 10px;
		padding: 1px 8px;
		border-radius: 4px;
		cursor: pointer;
		white-space: nowrap;
		transition: color 0.15s, border-color 0.15s, background 0.15s;
	}

	.group-readall:hover:not(:disabled) {
		color: var(--accent);
		border-color: var(--accent);
		background: var(--bg-highlight);
	}

	.group-readall:disabled {
		opacity: 0.6;
		cursor: default;
	}

	.group-readall i {
		font-size: 11px;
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
	}

	.row {
		flex: 1;
		min-width: 0;
		display: flex;
		align-items: center;
		gap: 9px;
		background: none;
		border: none;
		border-radius: 4px;
		padding: 6px 8px;
		cursor: pointer;
		text-align: left;
		font: inherit;
		color: var(--text-primary);
		transition: background 0.12s, box-shadow 0.12s;
	}

	/* ⤢ opens the maximized TaskFullView dialog */
	.expand {
		flex-shrink: 0;
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 12px;
		padding: 4px 5px;
		border-radius: 4px;
		opacity: 0;
		transition: opacity 0.12s, color 0.12s, background 0.12s;
	}
	li:hover .expand { opacity: 1; }
	.expand:hover {
		color: var(--accent);
		background: var(--bg-highlight);
	}

	.row:hover {
		background: var(--bg-highlight);
		box-shadow: inset 2px 0 0 var(--accent);
	}

	.prio {
		width: 8px;
		height: 8px;
		border-radius: 50%;
		flex-shrink: 0;
	}

	.glyph {
		display: inline-flex;
		flex-shrink: 0;
	}

	.subject {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-size: 12px;
		color: var(--text-primary);
	}

	.unread {
		background: var(--accent);
		color: var(--text-inverse, #fff);
		border-radius: 999px;
		font-size: 10px;
		padding: 0 7px;
		line-height: 16px;
		flex-shrink: 0;
		font-variant-numeric: tabular-nums;
	}

	.due {
		font-size: 10px;
		white-space: nowrap;
		flex-shrink: 0;
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
	}

	.due.red {
		color: #f87171;
		font-weight: var(--font-medium, 500);
	}

	.due.amber {
		color: #fb923c;
	}

	.go {
		color: var(--text-tertiary);
		font-size: 11px;
		opacity: 0;
		flex-shrink: 0;
		transition: opacity 0.12s;
	}

	.row:hover .go {
		opacity: 1;
	}

	.more {
		padding: 5px 8px;
		font-size: 10px;
		color: var(--text-tertiary);
	}

	.placeholder {
		margin: 0;
		color: var(--text-tertiary);
		font-size: 12px;
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 6px 0;
	}

	.placeholder .spin {
		animation: rotate 0.9s linear infinite;
	}

	/* busy spinner on the per-stream Mark read buttons */
	.group-readall .spin {
		animation: rotate 0.9s linear infinite;
	}

	@keyframes rotate {
		to { transform: rotate(360deg); }
	}

	.oops {
		color: #f87171;
	}
	@media (max-width: 767px) {
		.stream-group-head, .row { flex-wrap: wrap; }
		.group-stream { flex: 1 1 100%; white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.subject { flex: 1 1 calc(100% - 50px); white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.expand { opacity: 1; min-width: 32px; min-height: 32px; }
	}

	@media (prefers-reduced-motion: reduce) {
		.placeholder .spin {
			animation: none;
		}
	}
</style>
