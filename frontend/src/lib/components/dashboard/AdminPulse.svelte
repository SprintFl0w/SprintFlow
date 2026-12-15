<!--
	Admin pulse — superuser-only dashboard row.

	Three cards: system statistics (GET /api/admin/dashboard/stats), the
	audit activity feed (/activity), and EVERY live call on the server
	(GET /api/calls/active?view=all — DM rooms arrive anonymized). All
	endpoints already exist; this component is pure assembly.

	Wire notes: DashboardStats AND ActivityLogEntry are CamelizedBaseStructs
	→ camelCase keys on the wire (totalUsers …, createdAt …); both casings
	are read defensively everywhere. Each card fails independently — an
	activity hiccup never blanks the row.
-->
<script lang="ts">
	import { onMount } from "svelte";
	import {
		dashboardApi,
		type AdminActivityEntry,
		type AdminDashboardStats,
		type DashboardActiveCall,
	} from "$lib/services/api";
	import { joinLiveCall } from "$lib/services/call-join";
	import { isoChipTitle } from "$lib/utils/date-chip";

	let stats = $state<AdminDashboardStats | null>(null);
	let activity = $state<AdminActivityEntry[]>([]);
	let calls = $state<DashboardActiveCall[]>([]);
	let loading = $state(true);
	let statsError = $state("");
	let activityError = $state("");

	/* DashboardStats is camelized on the wire — read both casings. */
	function pick(s: AdminDashboardStats, snake: keyof AdminDashboardStats, camel: string): number {
		const camelVal = (s as unknown as Record<string, unknown>)[camel];
		if (typeof camelVal === "number") return camelVal;
		const v = s[snake];
		return typeof v === "number" ? v : 0;
	}

	function pickTopicId(row: DashboardActiveCall): string | undefined {
		return row.topicId ?? row.topic_id ?? undefined;
	}
	function pickStreamId(row: DashboardActiveCall): string | undefined {
		return row.streamId ?? row.stream_id ?? undefined;
	}
	function pickLabel(row: DashboardActiveCall): string {
		return row.label || row.room;
	}
	function pickCount(row: DashboardActiveCall): number {
		return row.participantCount ?? row.participant_count ?? 0;
	}

	async function refresh() {
		const [s, a, c] = await Promise.allSettled([
			dashboardApi.adminStats(),
			dashboardApi.adminActivity(8),
			dashboardApi.activeCalls("all"),
		]);
		if (s.status === "fulfilled") {
			stats = s.value;
			statsError = "";
		} else {
			statsError = "Stats unavailable";
		}
		if (a.status === "fulfilled") {
			activity = a.value;
			activityError = "";
		} else {
			activity = [];
			activityError = "Activity feed unavailable";
		}
		if (c.status === "fulfilled") {
			calls = c.value.filter((row) => pickCount(row) > 0);
		} else {
			calls = [];
		}
		loading = false;
	}

	onMount(() => {
		void refresh();
		const timer = setInterval(() => void refresh(), 60_000);
		return () => clearInterval(timer);
	});

	function fmtAction(action: string): string {
		return action.replaceAll("_", " ").replace(/\b\w/g, (c) => c.toUpperCase());
	}

	/* ActivityLogEntry is a CamelizedBaseStruct → camelCase on the wire.
	 * Reading snake_case keys here silently produced `new Date(undefined)`
	 * → an "Invalid Date" in every Recent-activity row. Read BOTH casings. */
	function entryTime(entry: AdminActivityEntry): string {
		return fmtTime(entry.createdAt ?? entry.created_at);
	}

	function entryActor(entry: AdminActivityEntry): string {
		return entry.actorEmail ?? entry.actor_email ?? "system";
	}

	function entryTarget(entry: AdminActivityEntry): string {
		return entry.targetLabel ?? entry.target_label ?? "";
	}

	function fmtTime(iso: string | undefined): string {
		if (!iso) return "—";
		const d = new Date(iso);
		if (Number.isNaN(d.getTime())) return "—";
		return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
	}
</script>

<section class="admin-pulse" aria-label="Admin overview">
	<div class="card">
		<h3><i class="ph ph-gauge"></i> System pulse</h3>
		{#if loading && !stats}
			<p class="placeholder">Loading…</p>
		{:else if statsError && !stats}
			<p class="placeholder oops">{statsError}</p>
		{:else if stats}
			<div class="grid">
				<div class="stat">
					<span class="v">{pick(stats, "active_users", "activeUsers")}</span>
					<span class="l">active of {pick(stats, "total_users", "totalUsers")} users</span>
				</div>
				<div class="stat">
					<span class="v">{pick(stats, "total_teams", "totalTeams")}</span>
					<span class="l">teams</span>
				</div>
				<div class="stat">
					<span class="v">{pick(stats, "new_users_week", "newUsersWeek")}</span>
					<span class="l">new this week</span>
				</div>
				<div class="stat">
					<span class="v">{pick(stats, "events_today", "eventsToday")}</span>
					<span class="l">audit events 24h</span>
				</div>
			</div>
			<a class="manage" href="/admin/users">Manage users <i class="ph ph-arrow-right"></i></a>
		{/if}
	</div>

	<div class="card">
		<h3><i class="ph ph-scroll"></i> Recent activity</h3>
		{#if activityError}
			<p class="placeholder oops">{activityError}</p>
		{:else if activity.length === 0}
			<p class="placeholder">No audit entries in the last 24h.</p>
		{:else}
			<ul>
				{#each activity as entry (entry.id)}
					<li>
						<span class="dot"></span>
						<span class="action">{fmtAction(entry.action)}</span>
						<span class="meta" title={entryTarget(entry)}>{entryActor(entry)}</span>
						<!-- Hover = full ISO datetime of the event (date-chip contract) -->
						<span class="time" title={isoChipTitle(entry.createdAt ?? entry.created_at)}>{entryTime(entry)}</span>
					</li>
				{/each}
			</ul>
		{/if}
	</div>

	<div class="card">
		<h3><i class="ph ph-phone-call"></i> Live calls <span class="pill">{calls.length}</span></h3>
		{#if calls.length === 0}
			<p class="placeholder">Nothing live on the server right now.</p>
		{:else}
			<ul>
				{#each calls as row (row.room)}
					<li>
						<span class="call-label" title={row.label ?? row.room}>{pickLabel(row)}</span>
						<span class="meta">{pickCount(row)} on</span>
						<button
							class="join"
							onclick={() => joinLiveCall({ mode: "meeting", topicId: pickTopicId(row), streamId: pickStreamId(row) })}
						>
							Join
						</button>
					</li>
				{/each}
			</ul>
		{/if}
	</div>
</section>

<style>
	.admin-pulse {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}

	.card {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		padding: 14px 16px;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 10px;
	}

	h3 {
		margin: 0;
		font-size: 10px;
		font-weight: var(--font-semibold, 500);
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--text-tertiary);
		display: flex;
		align-items: center;
		gap: 6px;
	}

	h3 i {
		font-size: 12px;
	}

	.pill {
		background: var(--bg-highlight);
		border-radius: 999px;
		padding: 0 7px;
		font-size: 10px;
		color: var(--text-secondary);
		font-variant-numeric: tabular-nums;
	}

	.grid {
		display: grid;
		grid-template-columns: 1fr 1fr;
		gap: 10px 14px;
	}

	.stat .v {
		display: block;
		font-size: 17px;
		font-weight: var(--font-semibold, 500);
		font-variant-numeric: tabular-nums;
		color: var(--text-primary);
		line-height: 1.2;
	}

	.stat .l {
		font-size: 10px;
		color: var(--text-tertiary);
	}

	.manage {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		margin-top: auto;
		font-size: 11px;
		color: var(--accent);
		text-decoration: none;
	}

	.manage:hover {
		text-decoration: underline;
	}

	ul {
		list-style: none;
		margin: 0;
		padding: 0;
		display: flex;
		flex-direction: column;
		gap: 2px;
	}

	li {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 11px;
		min-width: 0;
		padding: 3px 0;
	}

	.dot {
		width: 5px;
		height: 5px;
		border-radius: 50%;
		background: var(--accent-dim, rgba(110, 86, 207, 0.4));
		outline: 1px solid var(--accent);
		flex-shrink: 0;
	}

	.action {
		color: var(--text-primary);
		flex-shrink: 0;
	}

	.meta {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--text-tertiary);
	}

	.time {
		color: var(--text-tertiary);
		flex-shrink: 0;
		font-variant-numeric: tabular-nums;
	}

	.call-label {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--text-primary);
	}

	.join {
		flex-shrink: 0;
		background: var(--accent);
		color: var(--text-inverse, #fff);
		border: none;
		border-radius: 999px;
		padding: 2px 11px;
		font-size: 10px;
		cursor: pointer;
		transition: background 0.15s;
	}

	.join:hover {
		background: var(--accent-hover, var(--accent));
	}

	.placeholder {
		margin: 0;
		color: var(--text-tertiary);
		font-size: 11px;
	}

	.oops {
		color: #f87171;
	}
	@media (max-width: 767px) {
		li { flex-wrap: wrap; }
		.action { flex: 1 1 calc(100% - 20px); min-width: 0; overflow-wrap: anywhere; }
		.meta { flex: 1 1 calc(100% - 55px); white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.call-label { flex: 1 1 100%; white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.call-label ~ .meta { flex: 1 1 auto; }
		.join { min-height: 32px; }
	}
</style>
