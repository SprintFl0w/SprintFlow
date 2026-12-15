<!--
	Sprint Preview — dashboard widget: the viewer's sprints with their
	assigned tasks inlined.

	Scope (GET /api/sprints/mine — one request, tasks inlined):
	  • Superusers see EVERY sprint on the server (👑 All ⇄ Mine toggle).
	  • Regular users see only the sprints that hold ≥1 task assigned to
	    them — the server clamps the view either way.

	Each sprint card shows the window (dates + days left), the scope
	progress bar and the viewer's own tasks (priority → status glyph →
	subject → due chip), deep-linking into the topic thread. Card header
	opens the sprint's scope doc. Realtime: sprint.started / sprint.closed /
	topic.sprint_changed refetch (debounced) so previews stay honest while
	the dashboard is open.
-->
<script lang="ts">
	import { onMount } from "svelte";
	import { goto } from "$app/navigation";
	import { dashboardApi, topicsApi, type DashboardSprint, type DashboardSprintTask } from "$lib/services/api";
	import { confirmDialog } from "$lib/services/dialogs.svelte";
	import { getSessionUser } from "$lib/services/session";
	import { PRIORITY_META, STATUS_META } from "$lib/utils/emoji-utils";
	import { isoChipTitle, isoRangeTitle } from "$lib/utils/date-chip";

	type View = "all" | "mine";

	/** Done-semantic guard for the per-task Check-in button — a completed
	 *  task never needs checking in (the closing pass auto-dones those). */
	const DONE_STATUSES = new Set(["completed", "cancelled", "deployed"]);

	let sprints = $state<DashboardSprint[]>([]);
	let loading = $state(true);
	let refreshing = $state(false);
	let error = $state("");
	let isSuperuser = $state(false);
	let view = $state<View>("all");
	/** Per-topic / per-sprint check-in in-flight flags (2026-11 batch). */
	let taskBusy = $state<Record<string, boolean>>({});
	let sprintBusy = $state<Record<string, boolean>>({});

	async function load(nextView: View = view) {
		refreshing = true;
		try {
			sprints = await dashboardApi.mySprints(isSuperuser ? nextView : "mine");
			view = nextView;
			error = "";
		} catch (e: any) {
			console.error("Sprint preview load failed:", e);
			error = e?.message ?? "Failed to load sprints";
		} finally {
			loading = false;
			refreshing = false;
		}
	}

	function setView(next: View) {
		if (next === view) return;
		void load(next);
	}

	onMount(() => {
		isSuperuser = !!getSessionUser()?.isSuperuser;
		view = isSuperuser ? "all" : "mine";
		void load(view);
	});

	// Realtime: sprint lifecycle + membership changes refetch the previews.
	// REST is the source of truth; events only nudge a refresh (debounced —
	// bulk moves fire one topic.sprint_changed per topic).
	$effect(() => {
		let cleanup = () => {};
		let timer: ReturnType<typeof setTimeout> | null = null;
		(async () => {
			const { wsService } = await import("$lib/services/websocket");
			const refetch = () => {
				if (timer) clearTimeout(timer);
				timer = setTimeout(() => void load(), 600);
			};
			wsService.on("sprint.started", refetch);
			wsService.on("sprint.closed", refetch);
			wsService.on("topic.sprint_changed", refetch);
			cleanup = () => {
				wsService.off("sprint.started", refetch);
				wsService.off("sprint.closed", refetch);
				wsService.off("topic.sprint_changed", refetch);
				if (timer) clearTimeout(timer);
			};
		})();
		return () => cleanup();
	});

	// ── formatting (every date parse is guarded — no "Invalid Date") ──
	function asDate(iso: string | null | undefined): Date | null {
		if (!iso) return null;
		const d = new Date(iso);
		return Number.isNaN(d.getTime()) ? null : d;
	}

	function fmtDate(iso: string | null | undefined): string {
		const d = asDate(iso);
		return d ? d.toLocaleDateString(undefined, { month: "short", day: "numeric" }) : "—";
	}

	function daysLeft(iso: string | null | undefined): number | null {
		const d = asDate(iso);
		if (!d) return null;
		return Math.max(0, Math.ceil((d.getTime() - Date.now()) / 86_400_000));
	}

	function dueChip(task: DashboardSprintTask): { text: string; tone: "red" | "amber" | "quiet" } | null {
		const d = asDate(task.due_date);
		if (!d) return null;
		const today = new Date();
		const dayStart = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime();
		const dueDay = new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
		const days = Math.round((dueDay - dayStart) / 86_400_000);
		if (days < 0) return { text: `${-days}d overdue`, tone: "red" };
		if (days === 0) return { text: "Today", tone: "amber" };
		if (days === 1) return { text: "Tomorrow", tone: "quiet" };
		return { text: `In ${days}d`, tone: "quiet" };
	}

	function statusGlyph(status: string): string {
		return STATUS_META[status]?.emoji ?? "☀️";
	}

	function statusLabel(status: string): string {
		return STATUS_META[status]?.label ?? (status || "New");
	}

	function prioColor(priority: string): string {
		return PRIORITY_META[priority]?.color ?? "#9CA3AF";
	}

	const STATUS_BADGES: Record<string, { label: string; color: string }> = {
		active: { label: "ACTIVE", color: "#34d399" },
		planned: { label: "PLANNED", color: "#fbbf24" },
		closed: { label: "CLOSED", color: "#9ca3af" },
	};

	function badgeFor(status: string) {
		return STATUS_BADGES[status] ?? { label: (status || "sprint").toUpperCase(), color: "#9ca3af" };
	}

	const VISIBLE_TASKS = 5;

	function openSprint(s: DashboardSprint) {
		// the scope doc is the sprint's hub — fall back to the stream page
		if (s.doc_topic_id) void goto(`/streams/${s.stream_id}/topics/${s.doc_topic_id}`);
		else void goto(`/streams/${s.stream_id}`);
	}

	function openTask(s: DashboardSprint, t: DashboardSprintTask) {
		void goto(`/streams/${s.stream_id}/topics/${t.topic_id}`);
	}

	// ── Sprint check-in (2026-11) ───────────────────────────────────────
	// Per task: move the task onto the stream's checked-in semantic via the
	// standard status write, then refresh through the component's OWN load
	// path (dashboardApi.mySprints is in-flight-deduped — no flood).
	async function checkInTask(s: DashboardSprint, t: DashboardSprintTask): Promise<void> {
		if (taskBusy[t.topic_id]) return;
		taskBusy = { ...taskBusy, [t.topic_id]: true };
		try {
			await topicsApi.updateStatus(t.topic_id, "checked-in");
			await load();
		} catch (e) {
			console.error("Check-in failed:", e);
		} finally {
			const next = { ...taskBusy };
			delete next[t.topic_id];
			taskBusy = next;
		}
	}

	/** Bulk: every unchecked task of mine in the sprint, ONE request —
	 *  confirm-gated, then the same load-path refresh. */
	async function checkInAll(s: DashboardSprint): Promise<void> {
		const n = s.my_unchecked_count ?? 0;
		if (n <= 0 || sprintBusy[s.sprint_id]) return;
		if (
			!(await confirmDialog({
				title: "Check in all",
				message: `Check in ${n} task${n === 1 ? "" : "s"} as done-with-my-part?`,
				confirmText: "Check in all",
			}))
		)
			return;
		sprintBusy = { ...sprintBusy, [s.sprint_id]: true };
		try {
			await topicsApi.checkinAll(s.sprint_id);
			await load();
		} catch (e) {
			console.error("Check-in-all failed:", e);
		} finally {
			const next = { ...sprintBusy };
			delete next[s.sprint_id];
			sprintBusy = next;
		}
	}

	function taskNeedsCheckin(t: DashboardSprintTask): boolean {
		return !t.checked_in && !DONE_STATUSES.has(t.status);
	}
</script>

<section class="sprint-preview" aria-label="Sprint previews">
	<div class="head">
		<h2><i class="ph ph-person-simple-run"></i> Sprints</h2>
		{#if !loading && sprints.length > 0}
			<span class="total">{sprints.length} sprint{sprints.length === 1 ? "" : "s"}</span>
		{/if}

		<span class="spacer"></span>

		{#if isSuperuser}
			<div class="view-toggle" role="tablist" aria-label="Sprint scope">
				<button
					class="vt-btn"
					class:on={view === "all"}
					onclick={() => setView("all")}
					title="Every sprint on the server"
				>👑 All</button>
				<button
					class="vt-btn"
					class:on={view === "mine"}
					onclick={() => setView("mine")}
					title="Sprints with tasks assigned to you"
				>Mine</button>
			</div>
		{/if}

		<button class="ghost-btn" onclick={() => void load()} disabled={refreshing} title="Refresh">
			<i class="ph ph-arrows-clockwise" class:spin={refreshing}></i>
		</button>
	</div>

	{#if loading}
		<p class="placeholder"><i class="ph ph-circle-notch spin"></i> Loading sprints…</p>
	{:else if error}
		<p class="placeholder oops">{error}</p>
	{:else if sprints.length === 0}
		<p class="placeholder">
			<i class="ph ph-confetti"></i>
			{view === "all"
				? "No sprints on the server yet — start one from a stream's ⚡ Start Sprint bar."
				: "No sprints with your tasks yet — add tasks to a sprint with /sprint in a task thread."}
		</p>
	{:else}
		<div class="cards">
			{#each sprints as s (s.sprint_id)}
				{@const badge = badgeFor(s.status)}
				{@const left = s.status === "active" ? daysLeft(s.ends_at) : null}
				<article class="card" class:closed={s.status === "closed"}>
					<header class="card-head">
						<button class="name" onclick={() => openSprint(s)} title="Open sprint scope doc">
							⚡ {s.name}
						</button>
						<span class="badge" style="background: {badge.color}">{badge.label}</span>
						{#if s.stream_name}
							<span class="stream" title="Stream">{s.stream_name}</span>
						{/if}
					</header>

					<div class="meta">
						<!-- Hover = full ISO window (date-chip contract) -->
						<span class="dates" title={isoRangeTitle(s.starts_at, s.ends_at)}>{fmtDate(s.starts_at)} → {fmtDate(s.ends_at)}</span>
						{#if left !== null}
							<span class="sep">·</span>
							<span class="left" class:hot={left <= 3}>{left}d left</span>
						{/if}
						<span class="sep">·</span>
						<span class="scope">{s.completed}/{s.total} done</span>
					</div>

					<div
						class="track"
						role="progressbar"
						aria-valuenow={s.percent}
						aria-valuemin="0"
						aria-valuemax="100"
						title="{s.percent}% of the sprint complete"
					>
						<div class="fill" style="width: {s.percent}%"></div>
					</div>

					<div class="mine-head">
						<span class="mine-label">My tasks</span>
						<span class="mine-count">{s.my_tasks_total}</span>
						{#if (s.my_unchecked_count ?? 0) > 0}
							<!-- Bulk check-in (2026-11): the Sprinty closing ask's
							     self-serve counterpart — one request, confirm-gated. -->
							<button
								class="checkin-all"
								onclick={() => void checkInAll(s)}
								disabled={sprintBusy[s.sprint_id]}
								title="Check in every unchecked task of yours in this sprint"
							>
								<i class={sprintBusy[s.sprint_id] ? "ph ph-circle-notch spin" : "ph ph-sign-in"}></i>
								Check in all ({s.my_unchecked_count})
							</button>
						{/if}
					</div>
					{#if s.my_tasks.length === 0}
						<p class="none">No tasks assigned to you in this sprint.</p>
					{:else}
						<ul>
							{#each s.my_tasks.slice(0, VISIBLE_TASKS) as t (t.topic_id)}
								{@const chip = dueChip(t)}
								<li>
									<button class="task" onclick={() => openTask(s, t)} title={t.subject}>
										<span
											class="prio"
											style="background: {prioColor(t.priority)}"
											title="{t.priority} priority"
										></span>
										<span class="glyph" title={statusLabel(t.status)}>{statusGlyph(t.status)}</span>
										<span class="subject">{t.subject}</span>
										{#if chip}
											<span class="due {chip.tone}" title={isoChipTitle(t.due_date)}>{chip.text}</span>
										{/if}
										{#if t.checked_in}
											<!-- Subtle already-acknowledged affordance (2026-11). -->
											<i class="ph ph-check-circle checked-in-ico" title="Checked in"></i>
										{/if}
										<i class="ph ph-arrow-right go"></i>
									</button>
									{#if taskNeedsCheckin(t)}
										<!-- Sibling of the row button (no button-in-button —
										     invalid HTML / hydration mismatch), exactly like
										     MyWork's expand affordance. -->
										<button
											class="checkin-btn"
											disabled={taskBusy[t.topic_id]}
											onclick={() => void checkInTask(s, t)}
											title="Check in — mark your part done"
											aria-label="Check in: {t.subject}"
										>
											<i class={taskBusy[t.topic_id] ? "ph ph-circle-notch spin" : "ph ph-sign-in"}></i>
											Check in
										</button>
									{/if}
								</li>
							{/each}
							{#if s.my_tasks_total > VISIBLE_TASKS}
								<li class="more">+{s.my_tasks_total - VISIBLE_TASKS} more of yours in this sprint</li>
							{/if}
						</ul>
					{/if}
				</article>
			{/each}
		</div>
	{/if}
</section>

<style>
	.sprint-preview {
		display: flex;
		flex-direction: column;
		gap: 10px;
		min-width: 0;
	}

	.head {
		display: flex;
		align-items: center;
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

	/* 👑 superuser scope toggle */
	.spacer {
		flex: 1;
	}

	.view-toggle {
		display: inline-flex;
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		overflow: hidden;
	}

	.vt-btn {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		font-size: 10.5px;
		font-weight: var(--font-medium, 500);
		padding: 4px 10px;
		cursor: pointer;
		transition: background 0.12s, color 0.12s;
		white-space: nowrap;
	}

	.vt-btn + .vt-btn {
		border-left: 1px solid var(--border-subtle);
	}

	.vt-btn:hover {
		color: var(--text-primary);
		background: var(--bg-highlight);
	}

	.vt-btn.on {
		background: var(--accent-dim, rgba(110, 86, 207, 0.15));
		color: var(--text-primary);
	}

	.cards {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(320px, 100%), 1fr));
		gap: 10px;
	}

	.card {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		padding: 12px 14px;
		display: flex;
		flex-direction: column;
		gap: 8px;
		min-width: 0;
	}

	.card.closed {
		opacity: 0.75;
	}

	.card-head {
		display: flex;
		align-items: center;
		gap: 8px;
		min-width: 0;
	}

	.name {
		background: none;
		border: none;
		padding: 0;
		font: inherit;
		font-size: 12.5px;
		font-weight: var(--font-semibold, 500);
		color: var(--text-primary);
		cursor: pointer;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		min-width: 0;
		flex-shrink: 1;
	}

	.name:hover {
		color: var(--accent);
	}

	.badge {
		font-size: 8px;
		font-weight: var(--font-bold);
		letter-spacing: 0.06em;
		color: #fff;
		border-radius: 4px;
		padding: 1px 6px;
		flex-shrink: 0;
	}

	.stream {
		margin-left: auto;
		font-size: 10px;
		color: var(--text-tertiary);
		background: var(--bg-highlight);
		border-radius: 999px;
		padding: 2px 9px;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		max-width: 130px;
		flex-shrink: 0;
	}

	.meta {
		display: flex;
		align-items: center;
		gap: 7px;
		font-size: 10.5px;
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
	}

	.meta .sep {
		opacity: 0.6;
	}

	.left.hot {
		color: #f87171;
		font-weight: var(--font-medium, 500);
	}

	.track {
		height: 4px;
		border-radius: 999px;
		background: var(--bg-highlight);
		overflow: hidden;
	}

	.fill {
		height: 100%;
		border-radius: 999px;
		background: var(--accent);
		transition: width 0.4s var(--ease-out-soft, ease-out);
	}

	.mine-head {
		display: flex;
		align-items: center;
		gap: 6px;
		margin-top: 2px;
	}

	.mine-label {
		font-size: 10px;
		font-weight: var(--font-semibold, 500);
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--text-tertiary);
	}

	.mine-count {
		background: var(--bg-highlight);
		border-radius: 999px;
		padding: 0 7px;
		font-size: 10px;
		color: var(--text-secondary);
		font-variant-numeric: tabular-nums;
	}

	/* ── Sprint check-in (2026-11) ──
	   Bulk button in the My-tasks head (right-aligned) + a compact per-row
	   button / subtle checked-in tick at the row end. Same muted language
	   as the rest of the widget — no popups, no translucency. */
	.checkin-all {
		margin-left: auto;
		display: inline-flex;
		align-items: center;
		gap: 4px;
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		background: transparent;
		color: var(--status-completed, #34d399);
		font-size: 10px;
		font-weight: var(--font-medium, 500);
		padding: 2px 8px;
		cursor: pointer;
		white-space: nowrap;
		flex-shrink: 0;
		font-variant-numeric: tabular-nums;
		transition: border-color 0.12s, background 0.12s;
	}

	.checkin-all:hover:not(:disabled) {
		background: var(--bg-highlight);
		border-color: var(--status-completed, #34d399);
	}

	.checkin-all:disabled {
		opacity: 0.55;
		cursor: default;
	}

	.checkin-btn {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 9.5px;
		font-weight: var(--font-medium, 500);
		padding: 1px 6px;
		cursor: pointer;
		white-space: nowrap;
		flex-shrink: 0;
		transition: color 0.12s, border-color 0.12s, background 0.12s;
	}

	.checkin-btn:hover:not(:disabled) {
		color: var(--status-completed, #34d399);
		border-color: var(--status-completed, #34d399);
		background: var(--bg-highlight);
	}

	.checkin-btn:disabled {
		opacity: 0.55;
		cursor: default;
	}

	.checked-in-ico {
		font-size: 12px;
		color: var(--status-completed, #34d399);
		flex-shrink: 0;
		cursor: help;
	}

	.checkin-all .spin,
	.checkin-btn .spin {
		animation: rotate 0.9s linear infinite;
	}

	.none {
		margin: 0;
		font-size: 11px;
		color: var(--text-tertiary);
		font-style: italic;
	}

	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
	}

	/* The per-task Check-in button rides NEXT to the row (MyWork's expand
	   pattern) — never inside it (button-in-button breaks SSR hydration). */
	li {
		display: flex;
		align-items: center;
	}

	.task {
		width: 100%;
		display: flex;
		align-items: center;
		gap: 8px;
		background: none;
		border: none;
		border-radius: 4px;
		padding: 5px 6px;
		cursor: pointer;
		text-align: left;
		font: inherit;
		color: var(--text-primary);
		transition: background 0.12s, box-shadow 0.12s;
	}

	.task:hover {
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
		font-size: 11px;
		flex-shrink: 0;
		filter: grayscale(0.2);
	}

	.subject {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-size: 12px;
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

	.task:hover .go {
		opacity: 1;
	}

	.more {
		padding: 4px 6px;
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

	.oops {
		color: #f87171;
	}

	@media (max-width: 767px) {
		.head, .card-head, .meta, .task { flex-wrap: wrap; }
		.name { flex: 1 1 100%; text-align: left; }
		.name, .stream, .subject { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.stream { flex: 1; min-width: 0; max-width: none; margin-left: 0; }
		.subject { flex: 1 1 calc(100% - 45px); }
	}

	@media (prefers-reduced-motion: reduce) {
		.placeholder .spin,
		.ghost-btn .spin,
		.checkin-all .spin,
		.checkin-btn .spin {
			animation: none;
		}
	}
</style>
