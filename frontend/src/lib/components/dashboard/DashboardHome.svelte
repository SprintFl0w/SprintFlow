<!--
	Dashboard home — the /dashboard landing surface.

	Visual language follows the app chrome (DM Mono, sharp 4px corners,
	inset accent bars, hairline borders) instead of generic rounded cards.

	Layout: greeting row → stat strip → Ask Sprinty hero → Sprint previews
	(superusers: every sprint; users: sprints holding their tasks) → My Work →
	admin pulse (superusers only). Data: topics assigned to me across all
	streams + the viewer-scoped live-call list; the admin row fetches its
	own endpoints. The Sprinty DM topic id bubbles up to the page so the
	omni socket can subscribe its channel.
-->
<script lang="ts">
	import { onMount } from "svelte";
	import { dashboardApi, streamsApi } from "$lib/services/api";
	import { wsService } from "$lib/services/websocket";
	import { getSessionUser } from "$lib/services/session";
	import type { Topic } from "$lib/types";
	import AskSprinty from "./AskSprinty.svelte";
	import MyWork from "./MyWork.svelte";
	import SprintPreview from "./SprintPreview.svelte";
	import StatsRail from "./StatsRail.svelte";
	import AdminPulse from "./AdminPulse.svelte";
	import UnreadStreams from "./UnreadStreams.svelte";

	interface Props {
		onSprintyTopic?: (topicId: string, streamId: string) => void;
	}

	let { onSprintyTopic }: Props = $props();

	let topics = $state<Topic[]>([]);
	let loading = $state(true);
	let refreshing = $state(false);
	let error = $state("");
	let liveCalls = $state(0);
	// perf(2026-10-25): init synchronously from the session — the old
	// `false → onMount flip` put the {#if isSuperuser} branch switch AFTER
	// mount, remounting SprintPreview (each re-firing its load).
	let isSuperuser = $state(
		typeof localStorage !== "undefined" ? !!getSessionUser()?.isSuperuser : false,
	);
	let myWorkEl: HTMLElement | null = $state(null);

	const DONE_STATUSES = new Set(["completed", "cancelled", "deployed"]);

	function startOfDay(d: Date): number {
		return new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
	}

	const active = $derived(topics.filter((t) => !DONE_STATUSES.has(t.status)));

	const counts = $derived.by(() => {
		const today = startOfDay(new Date());
		const weekEnd = today + 7 * 86_400_000;
		let overdue = 0;
		let dueSoon = 0;
		let blocked = 0;
		for (const t of active) {
			if (t.status === "blocked") {
				blocked++;
				continue;
			}
			if (!t.due_date) continue;
			const due = new Date(t.due_date).getTime();
			if (Number.isNaN(due)) continue;
			if (due < today) overdue++;
			else if (due < weekEnd) dueSoon++;
		}
		return { overdue, dueSoon, blocked, open: active.length };
	});

	async function refresh() {
		const user = getSessionUser();
		if (!user?.id) return;
		refreshing = true;
		try {
			const [mine, calls] = await Promise.all([
				dashboardApi.myTopics(user.id),
				dashboardApi
					.activeCalls()
					.catch(() => [] as Awaited<ReturnType<typeof dashboardApi.activeCalls>>),
			]);
			topics = mine;
			liveCalls = calls.length;
			error = "";
		} catch (e: any) {
			console.error("Dashboard load failed:", e);
			error = e?.message ?? "Failed to load your tasks";
		} finally {
			loading = false;
			refreshing = false;
		}
	}

	onMount(() => {
		isSuperuser = !!getSessionUser()?.isSuperuser;
		void refresh();
		// reload on focus — cheap way to keep the buckets honest
		const onFocus = () => void refresh();
		window.addEventListener("focus", onFocus);

		// Read-all fired on another surface of mine (sidebar button, another
		// tab) — clear the same stream's chips here without a refetch.
		const onReadAll = (data: any) => {
			if (data?.stream_id) clearStreamUnread(data.stream_id);
		};
		wsService.on("stream.read_all", onReadAll);

		return () => {
			window.removeEventListener("focus", onFocus);
			wsService.off("stream.read_all", onReadAll);
		};
	});

	// ── Read-all per stream (2026-10) ────────────────────────────────
	// Shared handler for every dashboard surface (My Work stream groups +
	// the Unread streams card): one server call, then clear the unread
	// chips on THIS stream's rows in place. The sidebar and other tabs
	// sync through the server's `stream.read_all` personal event above.
	async function handleStreamRead(streamId: string): Promise<void> {
		const result = await streamsApi.markAllRead(streamId);
		if (result) clearStreamUnread(streamId);
	}

	function clearStreamUnread(streamId: string): void {
		if (!topics.some((t) => t.stream_id === streamId && ((t.unread_count ?? 0) > 0 || t.has_mention))) {
			return;
		}
		topics = topics.map((t) =>
			t.stream_id === streamId && ((t.unread_count ?? 0) > 0 || t.has_mention)
				? { ...t, unread_count: 0, has_mention: false }
				: t,
		);
	}

	function focusBucket(_bucket: "overdue" | "today" | "week" | "blocked") {
		myWorkEl?.scrollIntoView({ behavior: "smooth", block: "start" });
	}

	const greeting = $derived.by(() => {
		const h = new Date().getHours();
		if (h < 5) return "Burning the midnight oil";
		if (h < 12) return "Good morning";
		if (h < 18) return "Good afternoon";
		return "Good evening";
	});

	const todayLine = $derived(
		new Date().toLocaleDateString(undefined, {
			weekday: "long",
			month: "long",
			day: "numeric",
		}),
	);

	const firstName = $derived.by(() => {
		const name = getSessionUser()?.name ?? "";
		return name.split(" ")[0] || name;
	});
</script>

<div class="dashboard-home">
	<header class="greeting">
		<div class="hello">
			<h1>{greeting}, {firstName}</h1>
			<p class="meta">
				{todayLine}
				{#if !loading && counts.overdue > 0}
					<span class="sep">·</span>
					<span class="hot">{counts.overdue} overdue</span>
				{/if}
				{#if !loading && liveCalls > 0}
					<span class="sep">·</span>
					<span class="live">{liveCalls} live call{liveCalls === 1 ? "" : "s"}</span>
				{/if}
			</p>
		</div>
		<button class="ghost-btn" onclick={() => void refresh()} disabled={refreshing} title="Refresh">
			<i class="ph ph-arrows-clockwise" class:spin={refreshing}></i>
		</button>
	</header>

	<StatsRail
		open={counts.open}
		overdue={counts.overdue}
		dueSoon={counts.dueSoon}
		blocked={counts.blocked}
		{liveCalls}
		onFocus={focusBucket}
	/>

	<AskSprinty onTopicResolved={onSprintyTopic} />

	<!-- Read-all (2026-10): streams that still have unread, one click each.
	     Self-hides when everything is caught up. -->
	<UnreadStreams onStreamRead={handleStreamRead} />

	{#if isSuperuser}
		<!-- Superuser layout: AUTO-FLOW columns (CSS multicol, column-fill:
		     balance). The browser packs the cards into two columns and keeps
		     them balanced whatever the live content heights are — no dead
		     zone under a short column, no stretched voids. Full-width heroes
		     (greeting, stats, check-in, Ask Sprinty) stay outside. -->
		<div class="dash-columns">
			<div class="work-col" bind:this={myWorkEl}>
				<MyWork {topics} {loading} {error} onStreamRead={handleStreamRead} />
			</div>
			<!-- Sprint previews: superusers see every sprint. The card is
			     height-capped with ONE internal scroll (house pattern) — an
			     unsplittable giant card would break the column balance. -->
			<div class="sprint-cap">
				<SprintPreview />
			</div>
			<AdminPulse />
		</div>
	{:else}
		<!-- Regular users: single full-width flow -->
		<div class="work-col" bind:this={myWorkEl}>
			<MyWork {topics} {loading} {error} onStreamRead={handleStreamRead} />
		</div>
		<!-- Sprint previews: sprints holding their assigned tasks -->
		<SprintPreview />
	{/if}
</div>

<style>
	.dashboard-home {
		height: 100%;
		overflow-y: auto;
		padding: 26px 32px 56px;
		display: flex;
		flex-direction: column;
		gap: 14px;
		max-width: 1160px;
		margin: 0 auto;
		width: 100%;
	}

	.greeting {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 12px;
		padding: 2px 2px 0;
	}

	.hello h1 {
		margin: 0;
		font-size: 17px;
		font-weight: var(--font-semibold, 500);
		letter-spacing: -0.01em;
		color: var(--text-primary);
	}

	.meta {
		margin: 5px 0 0;
		font-size: 11px;
		color: var(--text-tertiary);
		display: flex;
		align-items: center;
		gap: 7px;
	}

	.sep {
		color: var(--text-tertiary);
		opacity: 0.6;
	}

	.hot {
		color: #f87171;
	}

	.live {
		color: #34d399;
	}

	.ghost-btn {
		width: 28px;
		height: 28px;
		border-radius: 4px;
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-tertiary);
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 14px;
		flex-shrink: 0;
		transition: color 0.15s, border-color 0.15s;
	}

	.ghost-btn:hover:not(:disabled) {
		color: var(--text-primary);
		border-color: var(--border-default);
	}

	.ghost-btn:disabled {
		opacity: 0.5;
		cursor: default;
	}

	.ghost-btn .spin {
		animation: rotate 0.9s linear infinite;
	}

	@keyframes rotate {
		to { transform: rotate(360deg); }
	}

	.work-col {
		min-width: 0;
		scroll-margin-top: 60px;
	}

	/* AUTO-FLOW dashboard columns — the browser balances the cards into two
	   columns whatever their live heights are (column-fill: balance), and
	   cards never split across columns (break-inside: avoid). This replaces
	   the old fixed [main | rail] grid whose row height locked to the taller
	   side and left dead space under the shorter one. */
	.dash-columns {
		columns: 2;
		column-gap: 14px;
	}

	.dash-columns > :global(*) {
		break-inside: avoid;
		margin: 0 0 14px;
		width: 100%;
	}

	.dash-columns > :global(.work-col) {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}

	/* ONE scroll container for a potentially long card list — keeps the card
	   a sane, balancable size inside the auto-flow columns. */
	.sprint-cap {
		max-height: 460px;
		overflow-y: auto;
		scrollbar-width: thin;
	}

	@media (max-width: 1000px) {
		.dash-columns {
			columns: 1;
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.ghost-btn .spin {
			animation: none;
		}
	}

  @media (max-width: 767px) {
    .dashboard-home { padding: 16px 12px 24px; }
    .meta { flex-wrap: wrap; }
  }
</style>
