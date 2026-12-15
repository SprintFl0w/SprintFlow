<script lang="ts">
	import { topicsApi } from "$lib/services/api";
	import { confirmDialog } from "$lib/services/dialogs.svelte";
	import type { SprintStats, SprintSummary, Topic } from "$lib/types";
	import {
		getTopicEmojis,
		normalizeStatus,
		STATUS_META,
		STATUS_ORDER,
	} from "$lib/utils/emoji-utils";

	interface Props {
		streamId: string;
		topicId: string;
		/** The open topic's type — sprint chrome never applies to DM threads
		 *  (the hidden host stream) or private notes; skipping the load also
		 *  keeps the host-stream sprints request out of the DM boot burst. */
		topicType?: string | null;
	}

	let { streamId, topicId, topicType = null }: Props = $props();

	let summary = $state<SprintSummary | null>(null);
	let stats = $state<SprintStats | null>(null);
	let members = $state<Topic[]>([]);
	let archived = $state<SprintSummary[]>([]);
	let busy = $state(false);
	let extending = $state(false);
	let newEndsAt = $state("");
	// full sprint info stays collapsed until asked for
	let expanded = $state(
		typeof localStorage !== "undefined"
			? localStorage.getItem("sprint-dash-expanded") === "1"
			: false,
	);
	let isHub = $derived(summary !== null);

	function toggleExpanded() {
		expanded = !expanded;
		try {
			localStorage.setItem("sprint-dash-expanded", expanded ? "1" : "0");
		} catch {
			/* private mode */
		}
	}

	async function load() {
		if (!streamId || !topicId) return;
		if (topicType === "dm" || topicType === "note") return;
		try {
			const sprints = await topicsApi.listSprints(streamId);
			const mine = sprints.find((s) => s.doc_topic_id === topicId) ?? null;
			summary = mine;
			archived = sprints.filter(
				(s) => s.doc_topic_id !== topicId && s.status === "closed",
			);
			if (mine) {
				stats = await topicsApi.sprintStats(mine.sprint_id);
				// perf(topic-visit 2026-10-22): this used to pull EVERY topic
				// of the stream (fetchAllPages — 14 x 100-item pages on a
				// 1400-topic stream) just to filter one sprint's members.
				// The server can filter: one coalesced page per sprint.
				const page = await topicsApi.getGroupPage(streamId, 1, 200, {
					sprintId: mine.sprint_id,
					excludeLobby: true,
				});
				members = page.items.filter((t) => t.topic_type !== "doc");
			}
		} catch (e) {
			console.error("Failed to load sprint dashboard:", e);
			summary = null;
		}
	}

	$effect(() => {
		load();
	});

	// live refresh — membership, statuses and lifecycle all re-render the rail.
	// perf(2026-10): these events arrive in bursts and EACH used to refetch
	// sprints + stats + the topic list wholesale. Mark dirty instead; ONE
	// trailing reload fires, at least 2s after the previous one.
	let reloadDirty = false;
	let reloadTimer: ReturnType<typeof setTimeout> | null = null;
	let lastReloadAt = 0;
	const RELOAD_MIN_INTERVAL = 2000;

	function scheduleReload() {
		reloadDirty = true;
		if (reloadTimer !== null) return; // a trailing reload is already pending
		const wait = Math.max(0, RELOAD_MIN_INTERVAL - (Date.now() - lastReloadAt));
		reloadTimer = setTimeout(() => {
			reloadTimer = null;
			if (!reloadDirty) return;
			reloadDirty = false;
			lastReloadAt = Date.now();
			// perf(2026-10-25): the sprint caches hold a 60s window now — an
			// un-bumped event reload inside it would be swallowed.
			void import("$lib/services/api").then(({ bumpSprintCaches }) => {
				bumpSprintCaches(streamId);
				void load();
			});
		}, wait);
	}

	$effect(() => {
		let cleanup = () => {};
		(async () => {
			const { wsService } = await import("$lib/services/websocket");
			const refetch = () => scheduleReload();
			// topic.created: new tasks (e.g. /task slash command) join the scope
			// live; topic.updated: edits (description, fields) refresh chips.
			wsService.on("topic.created", refetch);
			wsService.on("topic.updated", refetch);
			wsService.on("topic.status_changed", refetch);
			wsService.on("topic.sprint_changed", refetch);
			wsService.on("sprint.started", refetch);
			wsService.on("sprint.closed", refetch);
			cleanup = () => {
				wsService.off("topic.created", refetch);
				wsService.off("topic.updated", refetch);
				wsService.off("topic.status_changed", refetch);
				wsService.off("topic.sprint_changed", refetch);
				wsService.off("sprint.started", refetch);
				wsService.off("sprint.closed", refetch);
				// never reload past death (the timer's load() would be a stray
				// boot-burst-style request from a dead component)
				if (reloadTimer !== null) {
					clearTimeout(reloadTimer);
					reloadTimer = null;
				}
			};
		})();
		return () => cleanup();
	});

	// segmented progress bar widths (done / active / blocked / new)
	const segments = $derived.by(() => {
		if (!stats?.by_status) return [];
		const b = stats.by_status;
		const done = (b.completed || 0) + (b.deployed || 0);
		const inprog = (b.in_progress || 0) + (b["checked-in"] || 0);
		const blocked = b.blocked || 0;
		const fresh = (b.not_started || 0) + (b.cancelled || 0) + (b.review || 0);
		const total = done + inprog + blocked + fresh || 1;
		return [
			{ n: done, w: (done / total) * 100, cls: "seg-done" },
			{ n: inprog, w: (inprog / total) * 100, cls: "seg-inprog" },
			{ n: blocked, w: (blocked / total) * 100, cls: "seg-blocked" },
			{ n: fresh, w: (fresh / total) * 100, cls: "seg-new" },
		].filter((s) => s.n > 0);
	});

	const scopeGroups = $derived.by(() => {
		const groups: Array<{ emoji: string; label: string; items: Topic[] }> = [];
		for (const status of STATUS_ORDER) {
			const items = members.filter((t) => normalizeStatus(t.status) === status);
			if (items.length > 0) {
				groups.push({ ...STATUS_META[status], items });
			}
		}
		const known = new Set(groups.flatMap((g) => g.items.map((t) => t.id)));
		const rest = members.filter((t) => !known.has(t.id));
		if (rest.length > 0) groups.push({ emoji: "•", label: "Other", items: rest });
		return groups;
	});

	const blockedMembers = $derived(members.filter((t) => normalizeStatus(t.status) === "blocked"));
	const unassignedCount = $derived(members.filter((t) => !t.assignee_id).length);

	function daysLeft(endsAt: string): number {
		return Math.max(0, Math.ceil((new Date(endsAt).getTime() - Date.now()) / 86400000));
	}

	function fmt(iso: string | undefined): string {
		if (!iso) return "";
		return new Date(iso).toLocaleDateString("en", { month: "short", day: "numeric" });
	}

	function startExtend() {
		extending = true;
		newEndsAt = summary ? summary.ends_at.slice(0, 10) : "";
	}

	async function saveExtend() {
		if (!summary || !newEndsAt || busy) return;
		busy = true;
		try {
			await topicsApi.extendSprint(
				summary.sprint_id,
				new Date(newEndsAt + "T23:59:59").toISOString(),
			);
			extending = false;
			await load();
		} finally {
			busy = false;
		}
	}

	async function closeSprint() {
		if (!summary || busy) return;
		if (
			!(await confirmDialog({
				title: "Close sprint",
				message: `Close ${summary.name}? Incomplete topics carry to the backlog.`,
				confirmText: "Close sprint",
			}))
		)
			return;
		busy = true;
		try {
			await topicsApi.closeSprint(summary.sprint_id);
			await load();
		} finally {
			busy = false;
		}
	}
</script>

{#if isHub && summary}
	<div class="sprint-dash">
		<!-- collapsed: one compact row; click to expand full sprint info -->
		<button class="dash-collapsed" onclick={toggleExpanded} aria-expanded={expanded}>
			<span class="dash-icon">⚡</span>
			<span class="dash-name">{summary.name}</span>
			<span class="dash-badge {summary.status}">{summary.status.toUpperCase()}</span>
			<!-- mini bar only while collapsed: the expanded body has the full bar -->
			{#if !expanded}
				<div class="dash-mini">
					<div class="dash-bar mini">
						{#each segments as s}
							<div class="seg {s.cls}" style="width: {s.w}%"></div>
						{/each}
					</div>
					<span class="mini-pct">{stats?.percent ?? 0}%</span>
				</div>
			{/if}
			<span class="dash-meta">
				{summary.status === "active" ? `${daysLeft(summary.ends_at)}d left` : summary.status === "planned" ? "planned" : "closed"}
			</span>
			<span class="chevron">{expanded ? "▾" : "▸"}</span>
		</button>

		{#if expanded && stats}
			<div class="dash-body">
		<div class="dash-head">
			<span class="dash-dates">{fmt(summary.starts_at)} → {fmt(summary.ends_at)}</span>

			<div class="dash-actions">
				{#if summary.status === "active"}
					{#if extending}
						<input type="date" class="dash-date" bind:value={newEndsAt} />
						<button class="dash-btn primary" onclick={saveExtend} disabled={busy}>Save</button>
						<button class="dash-btn" onclick={() => (extending = false)}>Cancel</button>
					{:else}
						<!-- Description editing lives in the Task Details sidebar now -->
						<button class="dash-btn" onclick={startExtend}>+ Extend</button>
						<button class="dash-btn danger" onclick={closeSprint} disabled={busy}>Close sprint</button>
					{/if}
				{:else if summary.status === "closed"}
					<span class="dash-ended">Ended {fmt(summary.ends_at)}</span>
				{/if}
			</div>
		</div>

		<div class="dash-bar">
			{#each segments as s}
				<div class="seg {s.cls}" style="width: {s.w}%"></div>
			{/each}
		</div>

		<div class="dash-stats">
			<div class="stat"><span class="n">✅ {stats.completed}</span><span class="l">DONE</span></div>
			<div class="stat"><span class="n">🛠 {(stats.by_status?.in_progress || 0) + (stats.by_status?.["checked-in"] || 0)}</span><span class="l">ACTIVE</span></div>
			<div class="stat"><span class="n">🚫 {stats.by_status?.blocked || 0}</span><span class="l">BLOCKED</span></div>
			<div class="stat"><span class="n">⚡ {stats.velocity}</span><span class="l">VELOCITY</span></div>
			<div class="stat"><span class="n">{stats.percent}%</span><span class="l">COMPLETE</span></div>
			<div class="stat"><span class="n">{summary.status === "active" ? `${daysLeft(summary.ends_at)}d` : "—"}</span><span class="l">{summary.status === "active" ? "REMAINING" : "ENDED"}</span></div>
		</div>

		<div class="dash-scope">
			<div class="scope-title">SCOPE — LIVE</div>
			{#if members.length === 0}
				<div class="scope-empty">No topics yet.</div>
			{:else}
				{#each scopeGroups as g}
					<div class="scope-group">
						<span class="scope-label">{g.emoji} {g.label} ({g.items.length})</span>
						<div class="scope-chips">
							{#each g.items as t (t.id)}
								<a class="scope-chip" href="/streams/{streamId}/topics/{t.id}">
									<span class="chip-emojis">{getTopicEmojis(t).priority}{getTopicEmojis(t).progress}{getTopicEmojis(t).status}</span>
									{t.subject}
								</a>
							{/each}
						</div>
					</div>
				{/each}
			{/if}
		</div>

		{#if blockedMembers.length > 0 || unassignedCount > 0}
			<div class="dash-attention">
				⚠ <b>Needs attention:</b>
				{#if blockedMembers.length > 0}
					<span class="att-item">{blockedMembers.length} blocked</span>
				{/if}
				{#if unassignedCount > 0}
					<span class="att-item">{unassignedCount} unassigned</span>
				{/if}
			</div>
		{/if}

		{#if archived.length > 0}
			<div class="dash-archive">
				<span class="cap">PAST SPRINTS</span>
				{#each archived as s (s.sprint_id)}
					<a class="arch-link" href="/streams/{streamId}/topics/{s.doc_topic_id}">{s.name}</a>
				{/each}
			</div>
		{/if}
			</div>
		{/if}
	</div>
{/if}

<style>
	.sprint-dash {
		background: var(--bg-surface);
		border-bottom: 1px solid var(--border-subtle);
		padding: 10px 20px;
		flex-shrink: 0;
		animation: dashReveal 0.35s ease-out backwards;
	}

	@keyframes dashReveal {
		from {
			opacity: 0;
			transform: translateY(-6px);
		}
		to {
			opacity: 1;
			transform: translateY(0);
		}
	}

	.dash-head {
		display: flex;
		align-items: center;
		gap: 8px;
		margin-bottom: 8px;
	}

	.dash-icon {
		font-size: 14px;
		line-height: 1;
	}

	.dash-name {
		font-size: 13px;
		font-weight: var(--font-bold);
		color: var(--text-primary);
	}

	.dash-badge {
		font-size: 8.5px;
		font-weight: var(--font-bold);
		letter-spacing: 0.06em;
		color: #fff;
		border-radius: 4px;
		padding: 1px 6px;
	}

	.dash-badge.active {
		background: var(--status-completed);
	}

	.dash-badge.closed {
		background: var(--text-tertiary);
	}

	.dash-badge.planned {
		background: var(--accent);
	}

	.dash-dates {
		font-size: 10px;
		color: var(--text-tertiary);
	}

	.dash-actions {
		margin-left: auto;
		display: flex;
		gap: 6px;
		align-items: center;
	}

	.dash-date {
		background: var(--bg-deep);
		border: 1px solid var(--border-default);
		border-radius: 4px;
		color: var(--text-primary);
		font-size: 10px;
		padding: 3px 6px;
	}

	.dash-btn {
		background: transparent;
		border: 1px solid var(--border-default);
		border-radius: 4px;
		color: var(--text-secondary);
		font-size: 9.5px;
		font-weight: var(--font-medium);
		padding: 3px 9px;
		cursor: pointer;
		transition: all 0.15s;
		white-space: nowrap;
	}

	.dash-btn:hover:not(:disabled) {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.dash-btn:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	.dash-btn.primary {
		color: var(--accent);
		border-color: var(--accent);
	}

	.dash-btn.primary:hover:not(:disabled) {
		background: var(--accent);
		color: white;
	}

	.dash-btn.danger {
		color: var(--status-blocked);
		border-color: var(--status-blocked);
	}

	.dash-btn.danger:hover:not(:disabled) {
		background: var(--status-blocked);
		color: white;
	}

	.dash-ended {
		font-size: 9.5px;
		color: var(--text-tertiary);
	}

	/* collapsed one-row header */
	.dash-collapsed {
		display: flex;
		align-items: center;
		gap: 8px;
		width: 100%;
		background: transparent;
		border: none;
		padding: 0;
		cursor: pointer;
		text-align: left;
		color: inherit;
		font: inherit;
	}

	.dash-collapsed:hover .chevron {
		color: var(--accent);
	}

	.dash-mini {
		display: flex;
		align-items: center;
		gap: 6px;
		flex: 1;
		min-width: 0;
	}

	.dash-bar.mini {
		flex: 1;
		max-width: 220px;
		height: 4px;
		margin-bottom: 0;
	}

	.mini-pct {
		font-size: 9.5px;
		color: var(--text-tertiary);
		flex-shrink: 0;
	}

	.dash-meta {
		font-size: 9.5px;
		color: var(--text-tertiary);
		white-space: nowrap;
	}

	.chevron {
		font-size: 9px;
		color: var(--text-tertiary);
		transition: color 0.15s;
	}

	.dash-body {
		padding-top: 10px;
	}

	.dash-bar {
		display: flex;
		height: 6px;
		border-radius: 999px;
		overflow: hidden;
		background: var(--bg-highlight);
		margin-bottom: 8px;
	}

	.seg {
		height: 100%;
		transition: width 0.4s var(--ease-out-soft, ease-out);
	}

	.seg-done {
		background: var(--status-completed);
	}

	.seg-inprog {
		background: #fb923c;
	}

	.seg-blocked {
		background: var(--status-blocked);
	}

	.seg-new {
		background: var(--bg-elevated);
	}

	.dash-stats {
		display: flex;
		gap: 18px;
		margin-bottom: 10px;
		flex-wrap: wrap;
	}

	.stat {
		display: flex;
		flex-direction: column;
		gap: 1px;
	}

	.stat .n {
		font-size: 12px;
		font-weight: var(--font-bold);
		color: var(--text-primary);
		line-height: 1.2;
	}

	.stat .l {
		font-size: 8px;
		letter-spacing: 0.08em;
		color: var(--text-tertiary);
	}

	.dash-scope {
		border-top: 1px solid var(--border-subtle);
		padding-top: 8px;
	}

	.scope-title {
		font-size: 9.5px;
		font-weight: var(--font-bold);
		letter-spacing: 0.08em;
		color: var(--text-tertiary);
		margin-bottom: 6px;
	}

	.scope-hint {
		font-weight: var(--font-normal);
		letter-spacing: 0;
		text-transform: none;
		margin-left: 6px;
	}

	.scope-hint code {
		color: var(--accent);
		font-size: 9px;
	}

	.scope-empty {
		font-size: 10px;
		color: var(--text-tertiary);
		font-style: italic;
	}

	.scope-empty code,
	.scope-tip code {
		color: var(--accent);
		font-size: 9.5px;
	}

	.scope-group {
		margin-bottom: 6px;
	}

	.scope-label {
		display: block;
		font-size: 9.5px;
		font-weight: var(--font-semibold);
		color: var(--text-secondary);
		margin-bottom: 3px;
	}

	.scope-chips {
		display: flex;
		flex-wrap: wrap;
		gap: 4px;
	}

	.scope-chip {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 9.5px;
		color: var(--text-primary);
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 2px 9px;
		text-decoration: none;
		transition: border-color 0.15s, background 0.15s;
		max-width: 420px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.scope-chip:hover {
		border-color: var(--accent);
		background: var(--bg-highlight);
	}

	.chip-emojis {
		font-size: 9px;
		line-height: 1;
	}

	.scope-tip {
		font-size: 9.5px;
		color: var(--text-tertiary);
		margin-top: 4px;
	}

	.dash-attention {
		margin-top: 8px;
		font-size: 9.5px;
		color: var(--status-blocked);
		display: flex;
		gap: 8px;
		align-items: center;
	}

	.dash-attention b {
		color: var(--text-primary);
	}

	.att-item {
		background: color-mix(in srgb, var(--status-blocked) 12%, transparent);
		border-radius: 999px;
		padding: 1px 8px;
	}

	.dash-archive {
		margin-top: 8px;
		display: flex;
		align-items: center;
		gap: 8px;
		flex-wrap: wrap;
	}

	.dash-archive .cap {
		font-size: 8.5px;
		font-weight: var(--font-bold);
		letter-spacing: 0.08em;
		color: var(--text-tertiary);
	}

	.arch-link {
		font-size: 9.5px;
		color: var(--text-secondary);
		background: var(--bg-elevated);
		border-radius: 4px;
		padding: 2px 8px;
		text-decoration: none;
		transition: color 0.15s;
	}

	.arch-link:hover {
		color: var(--accent);
	}
	@media (max-width: 767px) {
		.sprint-dash { padding-inline: 12px; min-width: 0; }
		.dash-collapsed { flex-wrap: wrap; }
		.dash-name { flex: 1 1 calc(100% - 30px); min-width: 0; overflow-wrap: anywhere; }
		.dash-head, .dash-actions, .dash-attention { flex-wrap: wrap; }
		.dash-dates { flex-basis: 100%; }
		.dash-actions { margin-left: 0; }
		.scope-chip { max-width: 100%; white-space: normal; overflow: visible; overflow-wrap: anywhere; border-radius: 8px; align-items: flex-start; }
		.chip-emojis { flex-shrink: 0; }
		.arch-link { max-width: 100%; overflow-wrap: anywhere; }
	}
</style>
