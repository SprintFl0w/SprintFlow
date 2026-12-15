<!--
	Admin — Streams management (2026-10).

	Every stream on the server (the DM host container is never listed —
	backend-enforced) in one table: identity, visibility, teams, direct
	subscribers, topics, owner, lifecycle. Row actions:

	- Open     → navigate to the stream
	- Edit     → the overhauled EditStreamModal (identity, visibility,
	             workflow, archive/delete)
	- Members  → AdminStreamMembersModal (direct team/user assignment)
	- Archive  → PUT is_active (archive hides without deleting)
	- Delete   → two-stage confirm → DELETE /api/streams/{id}
-->
<script lang="ts">
	import { browser } from "$app/environment";
	import { goto } from "$app/navigation";
	import { getApiUrl } from "$lib/api/config";
import { streamIconClass } from "$lib/utils/stream-icon";
	import { wsService } from "$lib/services/websocket";
	import { streamStatuses } from "$lib/services/stream-statuses.svelte";
	import type { Stream } from "$lib/types";
	import CreateStreamModal from "$lib/components/CreateStreamModal.svelte";
	import EditStreamModal from "$lib/components/EditStreamModal.svelte";
	import AdminStreamMembersModal from "$lib/components/AdminStreamMembersModal.svelte";

	interface AdminStreamRow {
		id: string;
		name: string;
		slug: string;
		description: string | null;
		icon: string | null;
		isPrivate: boolean;
		isActive: boolean;
		hasCustomWorkflow: boolean;
		logoUrl: string | null;
		ownerId: string | null;
		ownerName: string | null;
		teams: { id: string; name: string; slug: string }[];
		subscriberCount: number;
		topicCount: number;
		createdAt: string | null;
		updatedAt: string | null;
	}

	let rows = $state<AdminStreamRow[]>([]);
	let total = $state(0);
	let loading = $state(false);
	let error = $state("");

	// table controls
	let search = $state("");
	let visibilityFilter = $state<"all" | "public" | "private" | "archived">("all");

	const filtered = $derived.by(() => {
		const q = search.trim().toLowerCase();
		return rows.filter((r) => {
			if (visibilityFilter === "public" && r.isPrivate) return false;
			if (visibilityFilter === "private" && !r.isPrivate) return false;
			if (visibilityFilter === "archived" && r.isActive) return false;
			if (!q) return true;
			return (
				r.name.toLowerCase().includes(q) ||
				r.slug.toLowerCase().includes(q) ||
				(r.description || "").toLowerCase().includes(q) ||
				(r.ownerName || "").toLowerCase().includes(q) ||
				r.teams.some((t) => t.name.toLowerCase().includes(q))
			);
		});
	});

	const stats = $derived.by(() => {
		const active = rows.filter((r) => r.isActive);
		return {
			total: rows.length,
			public: active.filter((r) => !r.isPrivate).length,
			private: active.filter((r) => r.isPrivate).length,
			archived: rows.filter((r) => !r.isActive).length,
		};
	});

	function headers(): Record<string, string> {
		const token = localStorage.getItem("token") || "";
		return token
			? { Authorization: `Bearer ${token}`, "Content-Type": "application/json" }
			: { "Content-Type": "application/json" };
	}

	async function load() {
		loading = true;
		error = "";
		try {
			const res = await fetch(getApiUrl("/admin/streams?pageSize=500"), { headers: headers() });
			if (res.status === 403) {
				error = "Superuser access required.";
				rows = [];
				return;
			}
			if (!res.ok) throw new Error("Failed to load streams");
			const data = await res.json();
			rows = data.items ?? [];
			total = data.total ?? rows.length;
		} catch (e: any) {
			error = e.message || "Failed to load streams";
		} finally {
			loading = false;
		}
	}

	$effect(() => {
		if (browser) void load();
	});

	// Realtime keep-fresh: structural changes reload the table.
	$effect(() => {
		if (!browser) return;
		const events = ["stream.created", "stream.deleted", "stream.updated", "stream.subscription_added", "stream.subscription_removed", "stream.joined", "stream.left"] as const;
		const handlers = events.map((ev) => {
			const h = () => void load();
			wsService.on(ev, h);
			return [ev, h] as const;
		});
		return () => {
			for (const [ev, h] of handlers) wsService.off(ev, h);
		};
	});

	// ── Row actions ─────────────────────────────────────────────────────

	let showCreate = $state(false);
	let editStream = $state<Stream | null>(null);
	let membersStream = $state<AdminStreamRow | null>(null);
	let deleteArm = $state<Record<string, boolean>>({});
	let deleteTimers: Record<string, ReturnType<typeof setTimeout>> = {};

	function rowToStream(r: AdminStreamRow): Stream {
		return {
			id: r.id,
			name: r.name,
			description: r.description || "",
			icon: r.icon,
			slug: r.slug,
			subscription_count: r.subscriberCount,
			topic_count: r.topicCount,
			owner_id: r.ownerId,
			created_at: r.createdAt || "",
			updated_at: r.updatedAt || "",
			logo_url: r.logoUrl,
			is_private: r.isPrivate,
			is_active: r.isActive,
			teams: r.teams,
			statuses: null,
		};
	}

	async function toggleArchive(row: AdminStreamRow) {
		error = "";
		try {
			const res = await fetch(getApiUrl(`/streams/${row.id}`), {
				method: "PUT",
				headers: headers(),
				body: JSON.stringify({ is_active: !row.isActive }),
			});
			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				throw new Error(data.detail || data.title || "Failed to change archive state");
			}
			await load();
		} catch (e: any) {
			error = e.message || "Failed to change archive state";
		}
	}

	async function removeStream(row: AdminStreamRow) {
		if (!deleteArm[row.id]) {
			// two-stage arm — a second click within 3s fires
			deleteArm = { ...deleteArm, [row.id]: true };
			if (deleteTimers[row.id]) clearTimeout(deleteTimers[row.id]);
			deleteTimers[row.id] = setTimeout(() => {
				deleteArm = { ...deleteArm, [row.id]: false };
			}, 3000);
			return;
		}
		if (deleteTimers[row.id]) clearTimeout(deleteTimers[row.id]);
		deleteArm = { ...deleteArm, [row.id]: false };
		error = "";
		try {
			const res = await fetch(getApiUrl(`/streams/${row.id}`), {
				method: "DELETE",
				headers: headers(),
			});
			if (!res.ok && res.status !== 204) {
				const data = await res.json().catch(() => ({}));
				throw new Error(data.detail || data.title || "Failed to delete stream");
			}
			await load();
		} catch (e: any) {
			error = e.message || "Failed to delete stream";
		}
	}

	function onEdited(updated: Stream) {
		streamStatuses.set(updated.id, updated.statuses ?? null);
		void load();
	}

	function fmtDate(iso: string | null): string {
		if (!iso) return "—";
		try {
			return new Date(iso).toLocaleDateString();
		} catch {
			return "—";
		}
	}

	function initials(name: string): string {
		const parts = name.trim().split(/\s+/);
		if (parts.length >= 2) return (parts[0][0] + parts[1][0]).toUpperCase();
		return name.slice(0, 2).toUpperCase();
	}
</script>

<div class="admin-streams">
	<div class="page-head">
		<div>
			<h1>Streams</h1>
			<p class="sub">Every stream on this server — identity, access, membership and lifecycle.</p>
		</div>
		<button type="button" class="btn primary" onclick={() => (showCreate = true)}>
			<i class="ph ph-plus"></i> New stream
		</button>
	</div>

	{#if error}
		<div class="error-banner">{error}</div>
	{/if}

	<div class="stat-strip">
		<div class="stat-card"><span class="stat-n">{stats.total}</span><span class="stat-l">Total</span></div>
		<div class="stat-card"><span class="stat-n">{stats.public}</span><span class="stat-l">Public</span></div>
		<div class="stat-card"><span class="stat-n">{stats.private}</span><span class="stat-l">Private</span></div>
		<div class="stat-card"><span class="stat-n">{stats.archived}</span><span class="stat-l">Archived</span></div>
	</div>

	<div class="table-controls">
		<input
			type="text"
			class="search"
			bind:value={search}
			placeholder="Search by name, slug, owner or team…"
			autocomplete="off"
		/>
		<div class="vis-filter">
			{#each ["all", "public", "private", "archived"] as f (f)}
				<button
					type="button"
					class="filter-chip"
					class:active={visibilityFilter === f}
					onclick={() => (visibilityFilter = f as typeof visibilityFilter)}
				>{f[0].toUpperCase() + f.slice(1)}</button>
			{/each}
		</div>
	</div>

	{#if loading && rows.length === 0}
		<div class="loading">Loading streams…</div>
	{:else if filtered.length === 0}
		<div class="empty">
			{rows.length === 0 ? "No streams yet — create the first one." : "No streams match the current filters."}
		</div>
	{:else}
		<div class="table-wrap">
			<table>
				<thead>
					<tr>
						<th>Stream</th>
						<th>Access</th>
						<th>Teams</th>
						<th class="num">Subscribers</th>
						<th class="num">Topics</th>
						<th>Owner</th>
						<th>Created</th>
						<th class="actions-head">Actions</th>
					</tr>
				</thead>
				<tbody>
					{#each filtered as row (row.id)}
						<tr class:archived={!row.isActive}>
							<td>
								<div class="stream-cell">
									<span class="row-icon">
										{#if streamIconClass(row.icon)}
											<span class={streamIconClass(row.icon)} aria-hidden="true"></span>
										{:else if row.logoUrl}<img src={row.logoUrl} alt="" />{:else}{initials(row.name)}{/if}
									</span>
									<div class="row-text">
										<a class="row-name" href="/streams/{row.id}" title="Open stream">{row.name}</a>
										<span class="row-slug">/{row.slug}{row.hasCustomWorkflow ? " · custom workflow" : ""}</span>
									</div>
								</div>
							</td>
							<td data-label="Access">
								{#if !row.isActive}
									<span class="badge archived-badge">Archived</span>
								{:else if row.isPrivate}
									<span class="badge private-badge" title="Private — invited members only"><span class="ph ph-lock-simple" aria-hidden="true"></span> Private</span>
								{:else if row.teams.length > 0}
									<span class="badge teams-badge" title="Team-restricted — members of assigned teams"><span class="ph ph-users-three" aria-hidden="true"></span> Team</span>
								{:else}
									<span class="badge public-badge" title="Public — anyone can join"><span class="ph ph-globe-hemisphere-west" aria-hidden="true"></span> Public</span>
								{/if}
							</td>
							<td data-label="Teams">
								<div class="teams-cell">
									{#each row.teams.slice(0, 2) as team (team.id)}
										<span class="mini-chip">{team.name}</span>
									{/each}
									{#if row.teams.length > 2}
										<span class="mini-chip more" title={row.teams.map((t) => t.name).join(", ")}>+{row.teams.length - 2}</span>
									{/if}
									{#if row.teams.length === 0}
										<span class="muted">—</span>
									{/if}
								</div>
							</td>
							<td class="num" data-label="Subscribers">{row.subscriberCount}</td>
							<td class="num" data-label="Topics">{row.topicCount}</td>
							<td data-label="Owner">{row.ownerName || "—"}</td>
							<td data-label="Created">{fmtDate(row.createdAt)}</td>
							<td class="actions" data-label="Actions">
								<button type="button" class="row-btn" title="Open stream" onclick={() => goto(`/streams/${row.id}`)}>
									<i class="ph ph-arrow-square-out"></i>
								</button>
								<button type="button" class="row-btn" title="Edit stream" onclick={() => (editStream = rowToStream(row))}>
									<i class="ph ph-pencil-simple"></i>
								</button>
								<button type="button" class="row-btn" title="Manage members" onclick={() => (membersStream = row)}>
									<i class="ph ph-users-three"></i>
								</button>
								<button type="button" class="row-btn" title={row.isActive ? "Archive" : "Unarchive"} onclick={() => toggleArchive(row)}>
									<i class="ph {row.isActive ? 'ph-archive' : 'ph-arrow-counter-clockwise'}"></i>
								</button>
								<button
									type="button"
									class="row-btn danger"
									class:armed={deleteArm[row.id]}
									title={deleteArm[row.id] ? "Really delete?" : "Delete stream"}
									onclick={() => removeStream(row)}
								>
									<i class="ph ph-trash"></i>
								</button>
							</td>
						</tr>
					{/each}
				</tbody>
			</table>
		</div>
		<div class="count-line">{filtered.length} of {total} stream{total === 1 ? "" : "s"}</div>
	{/if}
</div>

{#if showCreate}
	<CreateStreamModal
		isOpen={showCreate}
		onClose={() => (showCreate = false)}
		onSuccess={(streamId) => goto(`/streams/${streamId}`)}
	/>
{/if}

{#if editStream}
	<EditStreamModal
		isOpen={true}
		stream={editStream}
		onClose={() => (editStream = null)}
		onSuccess={onEdited}
		onDeleted={() => {
			editStream = null;
			void load();
		}}
	/>
{/if}

{#if membersStream}
	<AdminStreamMembersModal
		isOpen={true}
		stream={membersStream}
		onClose={() => (membersStream = null)}
		onChanged={() => void load()}
	/>
{/if}

<style>
	.admin-streams {
		display: flex;
		flex-direction: column;
		gap: 14px;
	}

	.page-head {
		display: flex;
		align-items: flex-start;
		justify-content: space-between;
		gap: 12px;
	}

	.page-head h1 {
		margin: 0;
		font-size: 18px;
		font-weight: var(--font-bold, 700);
		color: var(--text-primary);
	}

	.sub {
		margin: 2px 0 0;
		font-size: 12px;
		color: var(--text-tertiary);
	}

	.btn {
		border: 1px solid var(--border-default);
		background: var(--bg-elevated);
		color: var(--text-primary);
		border-radius: 6px;
		font-size: 12px;
		padding: 7px 12px;
		cursor: pointer;
		display: inline-flex;
		align-items: center;
		gap: 6px;
		transition: border-color 0.15s;
	}

	.btn:hover:not(:disabled) {
		border-color: var(--accent);
	}

	.btn.primary {
		background: var(--accent, #6e56cf);
		border-color: var(--accent, #6e56cf);
		color: #fff;
	}

	.btn:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	.error-banner {
		background: var(--status-blocked-dim, rgba(248, 113, 113, 0.12));
		border: 1px solid var(--status-blocked, #f87171);
		color: var(--status-blocked, #f87171);
		border-radius: 6px;
		padding: 8px 12px;
		font-size: 12px;
	}

	/* ── Stat strip ───────────────────────────────────────────────── */
	.stat-strip {
		display: grid;
		grid-template-columns: repeat(4, 1fr);
		gap: 10px;
	}

	.stat-card {
		display: flex;
		flex-direction: column;
		gap: 2px;
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		padding: 10px 14px;
	}

	.stat-n {
		font-size: 18px;
		font-weight: var(--font-bold, 700);
		color: var(--text-primary);
		font-variant-numeric: tabular-nums;
	}

	.stat-l {
		font-size: 10.5px;
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-tertiary);
	}

	/* ── Controls ─────────────────────────────────────────────────── */
	.table-controls {
		display: flex;
		align-items: center;
		gap: 10px;
		flex-wrap: wrap;
	}

	.search {
		flex: 1;
		min-width: 220px;
		max-width: 420px;
		font-size: 12px;
	}

	.vis-filter {
		display: flex;
		gap: 4px;
	}

	.filter-chip {
		border: 1px solid var(--border-default);
		background: transparent;
		color: var(--text-secondary);
		border-radius: 999px;
		font-size: 11px;
		padding: 3px 10px;
		cursor: pointer;
		transition: all 0.15s;
	}

	.filter-chip:hover {
		border-color: var(--accent);
		color: var(--text-primary);
	}

	.filter-chip.active {
		background: var(--accent);
		border-color: var(--accent);
		color: #fff;
	}

	.loading,
	.empty,
	.count-line {
		text-align: center;
		color: var(--text-tertiary);
		font-size: 12px;
		padding: 18px;
	}

	.count-line {
		padding: 4px;
		font-style: italic;
	}

	/* ── Table ────────────────────────────────────────────────────── */
	.table-wrap {
		overflow-x: auto;
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
	}

	table {
		width: 100%;
		border-collapse: collapse;
		font-size: 12px;
	}

	thead th {
		text-align: left;
		font-size: 10.5px;
		font-weight: var(--font-semibold, 600);
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-tertiary);
		padding: 8px 10px;
		border-bottom: 1px solid var(--border-subtle);
		white-space: nowrap;
	}

	thead th.num,
	td.num {
		text-align: right;
		font-variant-numeric: tabular-nums;
	}

	tbody td {
		padding: 7px 10px;
		border-bottom: 1px solid var(--border-subtle);
		color: var(--text-secondary);
		vertical-align: middle;
	}

	tbody tr:last-child td {
		border-bottom: none;
	}

	tbody tr:hover {
		background: var(--bg-elevated);
	}

	tr.archived td {
		opacity: 0.55;
	}

	.stream-cell {
		display: flex;
		align-items: center;
		gap: 8px;
		min-width: 200px;
	}

	.row-icon {
		width: 28px;
		height: 28px;
		border-radius: 8px;
		flex-shrink: 0;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		background: hsl(220 40% 30%);
		color: #fff;
		font-size: 14px;
		overflow: hidden;
	}

	.row-icon img {
		width: 100%;
		height: 100%;
		object-fit: cover;
	}

	.row-text {
		display: flex;
		flex-direction: column;
		min-width: 0;
	}

	.row-name {
		font-size: 12.5px;
		font-weight: var(--font-medium, 500);
		color: var(--text-primary);
		text-decoration: none;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.row-name:hover {
		text-decoration: underline;
	}

	.row-slug {
		font-size: 10px;
		color: var(--text-tertiary);
	}

	.badge {
		display: inline-block;
		font-size: 10px;
		font-weight: var(--font-semibold, 600);
		border-radius: 999px;
		padding: 2px 8px;
		white-space: nowrap;
	}

	.public-badge {
		background: #34d39922;
		color: #34d399;
	}

	.private-badge {
		background: #f8717122;
		color: #f87171;
	}

	.teams-badge {
		background: #6e56cf22;
		color: #a78bfa;
	}

	.archived-badge {
		background: #fbbf2422;
		color: #fbbf24;
	}

	.teams-cell {
		display: flex;
		gap: 4px;
		flex-wrap: wrap;
		max-width: 180px;
	}

	.mini-chip {
		font-size: 10px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 1px 7px;
		color: var(--text-secondary);
		white-space: nowrap;
	}

	.mini-chip.more {
		cursor: help;
	}

	.muted {
		color: var(--text-tertiary);
	}

	.actions {
		white-space: nowrap;
		text-align: right;
	}

	.actions-head {
		text-align: right;
	}

	.row-btn {
		width: 26px;
		height: 26px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		cursor: pointer;
		border-radius: 6px;
		font-size: 13px;
		transition: all 0.15s;
	}

	.row-btn:hover:not(:disabled) {
		background: var(--bg-highlight);
		color: var(--accent);
	}

	.row-btn.danger:hover:not(:disabled) {
		color: var(--status-blocked, #f87171);
		background: #f8717115;
	}

	.row-btn.danger.armed {
		background: var(--status-blocked, #f87171);
		color: #fff;
	}

  @media (max-width: 1024px) {
    .stat-strip { grid-template-columns: repeat(2, minmax(0, 1fr)); }
    .page-head { flex-wrap: wrap; }
    .search { flex: 1 0 100%; max-width: none; }
    .vis-filter { flex-wrap: wrap; }
    .table-wrap { overflow: visible; }
    table, tbody, tr, td { display: block; width: 100%; min-width: 0; }
    thead { display: none; }
    tr { padding: 12px; border-bottom: 1px solid var(--border-subtle); }
    tbody td, tbody td.num { display: flex; align-items: center; gap: 12px; padding: 5px 0; border: 0; text-align: left; overflow-wrap: anywhere; }
    tbody td.actions { justify-content: flex-start; flex-wrap: wrap; }
    td[data-label]::before { content: attr(data-label); flex: 0 0 88px; color: var(--text-secondary); font-size: 11px; }
    .row-text { min-width: 0; }
    .row-name, .row-slug { white-space: normal; overflow-wrap: anywhere; }
  }
</style>
