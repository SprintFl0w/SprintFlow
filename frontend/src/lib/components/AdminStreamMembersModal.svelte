<!--
	AdminStreamMembersModal — direct membership management for one stream.

	Uses the admin endpoints (superuser-only, server-enforced):
	  GET    /api/admin/streams/{id}/members
	  POST   /api/admin/streams/{id}/teams        {team_ids}
	  DELETE /api/admin/streams/{id}/teams/{tid}
	  POST   /api/admin/streams/{id}/users        {user_ids}
	  DELETE /api/admin/streams/{id}/users/{uid}
	  GET    /api/admin/streams/{id}/read-status  who read which task topic
-->
<script lang="ts">
	import { getApiUrl } from "$lib/api/config";
	import Dialog from "./Dialog.svelte";
	import { streamSubscriptionsApi, type StreamReadStatus } from "$lib/services/api";
	import type { User } from "$lib/types";

	interface MemberStream {
		id: string;
		name: string;
		icon?: string | null;
		is_private?: boolean;
		is_active?: boolean;
	}

	interface Props {
		isOpen: boolean;
		stream: MemberStream | null;
		onClose: () => void;
		/** Fired after any membership change so the table refreshes. */
		onChanged?: () => void;
	}

	let { isOpen, stream, onClose, onChanged }: Props = $props();

	interface SubscriberRow {
		user_id: string;
		name: string | null;
		email: string | null;
		is_muted: boolean;
		subscribed_at: string | null;
	}
	interface TeamRow {
		id: string;
		name: string;
		slug: string;
	}
	interface MembersPayload {
		subscribers: SubscriberRow[];
		participant_count: number;
		teams: TeamRow[];
	}

	let members = $state<MembersPayload | null>(null);
	let users = $state<User[]>([]);
	let loading = $state(false);
	let busy = $state(false);
	let error = $state("");
	let saved = $state("");

	// read-status ("who read what") — loaded on demand
	let showReadStatus = $state(false);
	let readStatus = $state<StreamReadStatus | null>(null);
	let readLoading = $state(false);

	// pickers
	let teamSearch = $state("");
	let userSearch = $state("");
	let pickedTeamIds = $state<Record<string, boolean>>({});
	let pickedUserIds = $state<Record<string, boolean>>({});

	const availableTeams = $derived.by(() => {
		const assigned = new Set((members?.teams ?? []).map((t) => t.id));
		const q = teamSearch.trim().toLowerCase();
		return usersTeamsCache
			.filter((t) => !assigned.has(t.id) && (!q || t.name.toLowerCase().includes(q)))
			.slice(0, 8);
	});
	const availableUsers = $derived.by(() => {
		const subscribed = new Set((members?.subscribers ?? []).map((s) => s.user_id));
		const q = userSearch.trim().toLowerCase();
		return users
			.filter(
				(u) =>
					(u.isActive ?? u.is_active ?? true) &&
					!u.is_bot &&
					!subscribed.has(u.id) &&
					(!q || (u.name || u.email || "").toLowerCase().includes(q)),
			)
			.slice(0, 8);
	});

	/** Teams come from the /teams list endpoint. */
	let usersTeamsCache = $state<{ id: string; name: string }[]>([]);

	function headers(): Record<string, string> {
		const token = localStorage.getItem("token") || "";
		return token ? { Authorization: `Bearer ${token}`, "Content-Type": "application/json" } : { "Content-Type": "application/json" };
	}

	async function loadMembers() {
		if (!stream) return;
		loading = true;
		error = "";
		try {
			const res = await fetch(getApiUrl(`/admin/streams/${stream.id}/members`), { headers: headers() });
			if (!res.ok) throw new Error("Failed to load members");
			members = (await res.json()) as MembersPayload;
		} catch (e: any) {
			error = e.message || "Failed to load members";
			members = null;
		} finally {
			loading = false;
		}
	}

	async function loadPickers() {
		try {
			const token = localStorage.getItem("token") || "";
			const h: Record<string, string> = token ? { Authorization: `Bearer ${token}` } : {};
			const [uRes, tRes] = await Promise.all([
				fetch(getApiUrl("/users/public"), { headers: h }),
				fetch(getApiUrl("/teams?pageSize=100"), { headers: h }),
			]);
			if (uRes.ok) {
				const data = await uRes.json();
				users = Array.isArray(data) ? data : data.items ?? [];
			}
			if (tRes.ok) {
				const data = await tRes.json();
				usersTeamsCache = (data.items ?? []).map((t: any) => ({ id: t.id, name: t.name }));
			}
		} catch {
			/* pickers are best-effort */
		}
	}

	$effect(() => {
		if (isOpen && stream) {
			members = null;
			pickedTeamIds = {};
			pickedUserIds = {};
			teamSearch = "";
			userSearch = "";
			error = "";
			saved = "";
			showReadStatus = false;
			readStatus = null;
			loadMembers();
			loadPickers();
		}
	});

	async function toggleReadStatus() {
		showReadStatus = !showReadStatus;
		if (showReadStatus && !readStatus) await loadReadStatus();
	}

	async function loadReadStatus() {
		if (!stream || readLoading) return;
		readLoading = true;
		error = "";
		try {
			const res = await streamSubscriptionsApi.readStatus(stream.id);
			if (res === null) {
				error = "Read status is a superuser surface.";
				showReadStatus = false;
			} else {
				readStatus = res;
			}
		} finally {
			readLoading = false;
		}
	}

	/** Name lookup for the unread-by chips. */
	function memberName(userId: string): string {
		return readStatus?.members.find((m) => m.user_id === userId)?.name || "someone";
	}

	function flash(msg: string) {
		saved = msg;
		setTimeout(() => (saved = ""), 2000);
	}

	async function assignTeams() {
		if (!stream || busy) return;
		const teamIds = Object.entries(pickedTeamIds).filter(([, v]) => v).map(([k]) => k);
		if (teamIds.length === 0) return;
		busy = true;
		error = "";
		try {
			const res = await fetch(getApiUrl(`/admin/streams/${stream.id}/teams`), {
				method: "POST",
				headers: headers(),
				body: JSON.stringify({ team_ids: teamIds }),
			});
			if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || "Failed to assign teams");
			pickedTeamIds = {};
			await loadMembers();
			flash(`${teamIds.length} team${teamIds.length > 1 ? "s" : ""} assigned (members subscribed)`);
			onChanged?.();
		} catch (e: any) {
			error = e.message || "Failed to assign teams";
		} finally {
			busy = false;
		}
	}

	async function unassignTeam(teamId: string, name: string) {
		if (!stream || busy) return;
		busy = true;
		error = "";
		try {
			const res = await fetch(getApiUrl(`/admin/streams/${stream.id}/teams/${teamId}`), {
				method: "DELETE",
				headers: headers(),
			});
			if (!res.ok) throw new Error("Failed to unassign team");
			await loadMembers();
			flash(`Removed ${name}`);
			onChanged?.();
		} catch (e: any) {
			error = e.message || "Failed to unassign team";
		} finally {
			busy = false;
		}
	}

	async function subscribeUsers() {
		if (!stream || busy) return;
		const userIds = Object.entries(pickedUserIds).filter(([, v]) => v).map(([k]) => k);
		if (userIds.length === 0) return;
		busy = true;
		error = "";
		try {
			const res = await fetch(getApiUrl(`/admin/streams/${stream.id}/users`), {
				method: "POST",
				headers: headers(),
				body: JSON.stringify({ user_ids: userIds }),
			});
			if (!res.ok) throw new Error("Failed to subscribe users");
			pickedUserIds = {};
			await loadMembers();
			flash(`${userIds.length} user${userIds.length > 1 ? "s" : ""} subscribed`);
			onChanged?.();
		} catch (e: any) {
			error = e.message || "Failed to subscribe users";
		} finally {
			busy = false;
		}
	}

	async function unsubscribeUser(userId: string, name: string | null) {
		if (!stream || busy) return;
		busy = true;
		error = "";
		try {
			const res = await fetch(getApiUrl(`/admin/streams/${stream.id}/users/${userId}`), {
				method: "DELETE",
				headers: headers(),
			});
			if (!res.ok && res.status !== 404) throw new Error("Failed to unsubscribe user");
			await loadMembers();
			flash(`Removed ${name || "user"}`);
			onChanged?.();
		} catch (e: any) {
			error = e.message || "Failed to unsubscribe user";
		} finally {
			busy = false;
		}
	}
</script>

{#if isOpen && stream}
	<Dialog open={isOpen} title="Members — {(stream.icon ? stream.icon + ' ' : '') + stream.name}" onClose={onClose} width="lg">
		{#if error}<div class="error-banner">{error}</div>{/if}
		{#if saved && !error}<div class="saved-banner">{saved}</div>{/if}

		{#if loading && !members}
			<div class="loading">Loading members…</div>
		{:else if members}
			<div class="stats-line">
				<span class="stat"><b>{members.participant_count}</b> participants</span>
				<span class="stat"><b>{members.subscribers.length}</b> direct subscribers</span>
				<span class="stat"><b>{members.teams.length}</b> assigned teams</span>
				<button type="button" class="read-toggle" class:open={showReadStatus} onclick={toggleReadStatus}>
					<i class="ph ph-check-circle"></i>
					{showReadStatus ? "Hide read status" : "Read status"}
				</button>
			</div>

			{#if showReadStatus}
				<!-- WHO READ WHAT — member progress + per-topic unread chips -->
				<div class="section read-status">
					<div class="section-title">Member progress <span class="opt">(task topics)</span></div>
					{#if readLoading && !readStatus}
						<div class="muted-line">Loading read status…</div>
					{:else if readStatus}
						{#if readStatus.members.length === 0}
							<div class="muted-line">No members to report on.</div>
						{:else}
							<div class="read-members">
								{#each readStatus.members as m (m.user_id)}
									<div class="read-member">
										<span class="read-member-name" title={m.name || ""}>{m.name || "Unknown"}</span>
										<div class="read-bar">
											<div
												class="read-bar-fill"
												class:full={m.total > 0 && m.read_count >= m.total}
												style="width: {m.total > 0 ? Math.round((m.read_count / m.total) * 100) : 0}%"
											></div>
										</div>
										<span class="read-count" class:behind={m.read_count < m.total}>
											{m.read_count}/{m.total} read
										</span>
									</div>
								{/each}
							</div>
						{/if}

						<div class="section-title topics-title">Topics with unread members</div>
						{#if readStatus.topics.length === 0}
							<div class="muted-line">This stream has no task topics.</div>
						{:else}
							<div class="read-topics">
								{#each readStatus.topics as t (t.id)}
									{@const unreadBy = readStatus.unread_by_topic[t.id] ?? []}
									<div class="read-topic" class:all-read={unreadBy.length === 0}>
										<span class="read-topic-name" title={t.subject}>{t.subject}</span>
										{#if unreadBy.length === 0}
											<span class="read-topic-state done"><i class="ph ph-check-circle"></i> all read</span>
										{:else}
											<span class="read-topic-state" title={unreadBy.map(memberName).join(", ")}>
												<i class="ph ph-circle-dashed"></i> {unreadBy.length} unread
											</span>
										{/if}
									</div>
								{/each}
							</div>
						{/if}
					{/if}
				</div>
			{/if}

			<!-- Assign teams -->
			<div class="section">
				<div class="section-title">Assign teams <span class="opt">(members are auto-subscribed)</span></div>
				<input class="picker-search" bind:value={teamSearch} placeholder="Search teams…" autocomplete="off" />
				<div class="pick-list">
					{#each availableTeams as team (team.id)}
						<label class="pick-row">
							<input type="checkbox" bind:checked={pickedTeamIds[team.id]} />
							<span class="pick-name">👥 {team.name}</span>
						</label>
					{:else}
						<div class="muted-line">No unassigned teams match.</div>
					{/each}
				</div>
				{#if Object.values(pickedTeamIds).some(Boolean)}
					<button type="button" class="btn primary" disabled={busy} onclick={assignTeams}>
						{busy ? "Assigning…" : `Assign ${Object.values(pickedTeamIds).filter(Boolean).length} team(s)`}
					</button>
				{/if}
				{#if members.teams.length}
					<div class="chips">
						{#each members.teams as team (team.id)}
							<span class="chip">
								👥 {team.name}
								<button type="button" class="chip-x" disabled={busy} onclick={() => unassignTeam(team.id, team.name)} title="Unassign">✕</button>
							</span>
						{/each}
					</div>
				{/if}
			</div>

			<!-- Subscribe users -->
			<div class="section">
				<div class="section-title">Subscribe users</div>
				<input class="picker-search" bind:value={userSearch} placeholder="Search users…" autocomplete="off" />
				<div class="pick-list">
					{#each availableUsers as user (user.id)}
						<label class="pick-row">
							<input type="checkbox" bind:checked={pickedUserIds[user.id]} />
							<span class="pick-name">{user.name || user.email}</span>
							<span class="pick-mail">{user.email}</span>
						</label>
					{:else}
						<div class="muted-line">No unsubscribed users match.</div>
					{/each}
				</div>
				{#if Object.values(pickedUserIds).some(Boolean)}
					<button type="button" class="btn primary" disabled={busy} onclick={subscribeUsers}>
						{busy ? "Subscribing…" : `Subscribe ${Object.values(pickedUserIds).filter(Boolean).length} user(s)`}
					</button>
				{/if}

				<div class="subscriber-list">
					{#each members.subscribers as sub (sub.user_id)}
						<div class="subscriber-row">
							<span class="sub-name">{sub.name || sub.email || "Unknown"}</span>
							<span class="sub-mail">{sub.email}</span>
							<button type="button" class="chip-x" disabled={busy} onclick={() => unsubscribeUser(sub.user_id, sub.name)} title="Unsubscribe">✕</button>
						</div>
					{:else}
						<div class="muted-line">No direct subscribers.</div>
					{/each}
				</div>
			</div>
		{/if}

		{#snippet footer()}
			<button class="btn" onclick={onClose}>Close</button>
		{/snippet}
	</Dialog>
{/if}

<style>
	.error-banner {
		background: var(--status-blocked-dim, rgba(248, 113, 113, 0.12));
		border: 1px solid var(--status-blocked, #f87171);
		color: var(--status-blocked, #f87171);
		border-radius: 6px;
		padding: 8px 12px;
		font-size: 12px;
		margin-bottom: 12px;
	}

	.saved-banner {
		background: color-mix(in srgb, var(--status-completed, #34d399) 14%, transparent);
		border: 1px solid var(--status-completed, #34d399);
		color: var(--status-completed, #34d399);
		border-radius: 6px;
		padding: 6px 12px;
		font-size: 11.5px;
		margin-bottom: 12px;
	}

	.loading,
	.muted-line {
		text-align: center;
		color: var(--text-tertiary);
		font-style: italic;
		font-size: 12px;
		padding: 10px;
	}

	.stats-line {
		display: flex;
		gap: 14px;
		flex-wrap: wrap;
		margin-bottom: 12px;
		align-items: center;
	}

	.read-toggle {
		margin-left: auto;
		display: inline-flex;
		align-items: center;
		gap: 5px;
		border: 1px solid var(--border-default);
		background: transparent;
		color: var(--text-secondary);
		border-radius: 999px;
		font-size: 11px;
		padding: 3px 10px;
		cursor: pointer;
		transition: all 0.15s;
	}

	.read-toggle:hover,
	.read-toggle.open {
		border-color: var(--accent);
		color: var(--text-primary);
	}

	.read-status {
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		padding: 8px 10px;
	}

	.topics-title {
		margin-top: 10px;
	}

	.read-members {
		display: flex;
		flex-direction: column;
		gap: 3px;
		max-height: 180px;
		overflow-y: auto;
	}

	.read-member {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 11.5px;
		color: var(--text-primary);
	}

	.read-member-name {
		flex: 0 0 130px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.read-bar {
		flex: 1;
		height: 6px;
		background: var(--bg-highlight, rgba(255, 255, 255, 0.08));
		border-radius: 3px;
		overflow: hidden;
	}

	.read-bar-fill {
		height: 100%;
		background: var(--accent, #6e56cf);
		transition: width 0.3s;
	}

	.read-bar-fill.full {
		background: var(--status-completed, #34d399);
	}

	.read-count {
		flex: 0 0 68px;
		text-align: right;
		font-size: 10.5px;
		color: var(--text-secondary);
		font-variant-numeric: tabular-nums;
	}

	.read-count.behind {
		color: #fbbf24;
	}

	.read-topics {
		display: flex;
		flex-direction: column;
		gap: 2px;
		max-height: 180px;
		overflow-y: auto;
	}

	.read-topic {
		display: flex;
		align-items: center;
		gap: 8px;
		font-size: 11.5px;
		padding: 2px 0;
		color: var(--text-primary);
	}

	.read-topic-name {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.read-topic-state {
		flex-shrink: 0;
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 10.5px;
		color: #fbbf24;
	}

	.read-topic-state.done {
		color: var(--status-completed, #34d399);
	}

	.stat {
		font-size: 11.5px;
		color: var(--text-secondary);
	}

	.stat b {
		color: var(--text-primary);
	}

	.section {
		margin-bottom: 16px;
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	.section-title {
		font-size: 11px;
		font-weight: var(--font-semibold, 600);
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-secondary);
	}

	.section-title .opt {
		text-transform: none;
		letter-spacing: normal;
		color: var(--text-tertiary);
		font-weight: 400;
	}

	.picker-search {
		font-size: 12px;
	}

	.pick-list {
		display: flex;
		flex-direction: column;
		gap: 2px;
		max-height: 150px;
		overflow-y: auto;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 4px;
	}

	.pick-row {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 4px 6px;
		border-radius: 6px;
		cursor: pointer;
		font-size: 12px;
		color: var(--text-primary);
	}

	.pick-row:hover {
		background: var(--bg-highlight);
	}

	.pick-row input[type="checkbox"] {
		appearance: none;
		-webkit-appearance: none;
		width: 15px;
		height: 15px;
		flex-shrink: 0;
		border: 1px solid var(--border-default);
		border-radius: 4px;
		background: var(--bg-deep);
		display: grid;
		place-content: center;
		cursor: pointer;
		padding: 0;
		margin: 0;
	}

	.pick-row input[type="checkbox"]:checked {
		background: var(--accent);
		border-color: var(--accent);
	}

	.pick-row input[type="checkbox"]:checked::after {
		content: "✓";
		color: var(--text-inverse);
		font-size: 10px;
		font-weight: 700;
		line-height: 1;
	}

	.pick-name {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.pick-mail {
		font-size: 10.5px;
		color: var(--text-tertiary);
	}

	.btn {
		border: 1px solid var(--border-default);
		background: var(--bg-elevated);
		color: var(--text-primary);
		border-radius: 6px;
		font-size: 12px;
		padding: 6px 12px;
		cursor: pointer;
		align-self: flex-start;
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

	.chips {
		display: flex;
		flex-wrap: wrap;
		gap: 6px;
	}

	.chip {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-default);
		border-radius: 999px;
		padding: 2px 10px;
		font-size: 11px;
		color: var(--text-secondary);
	}

	.chip-x {
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 10px;
		padding: 0;
	}

	.chip-x:hover:not(:disabled) {
		color: var(--status-blocked);
	}

	.chip-x:disabled {
		opacity: 0.4;
		cursor: not-allowed;
	}

	.subscriber-list {
		display: flex;
		flex-direction: column;
		gap: 2px;
		max-height: 200px;
		overflow-y: auto;
	}

	.subscriber-row {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 4px 6px;
		border-radius: 6px;
		font-size: 12px;
		color: var(--text-primary);
	}

	.subscriber-row:hover {
		background: var(--bg-elevated);
	}

	.sub-name {
		flex-shrink: 0;
		font-weight: var(--font-medium, 500);
	}

	.sub-mail {
		flex: 1;
		min-width: 0;
		font-size: 10.5px;
		color: var(--text-tertiary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
</style>
