<script lang="ts">
	import { browser } from "$app/environment";
	import { goto } from "$app/navigation";
	import type { User } from "$lib/types";
	import { dmsApi, topicsApi } from "$lib/services/api";
	import { callStore } from "$lib/services/calls.svelte";
	import { joinLiveCall } from "$lib/services/call-join";
	import { dmPolicy } from "$lib/services/dm-policy.svelte";
	import { presenceStore } from "$lib/services/presence.svelte";
	import { closeUserListPanel, userListTab } from "$lib/stores/user-list";
	import TaskFullView from "$lib/components/TaskFullView.svelte";
	import {
		registerKeyboardSurface,
		getKeyboardZone,
		setKeyboardZone,
	} from "$lib/utils/keyboard-mode.svelte";
	import { isTypingTarget } from "$lib/utils/keyboard-list.svelte";
	import { viewport } from "$lib/utils/viewport.svelte";
	import UserListCalls from "./panel/UserListCalls.svelte";
	import UserListDockedTopic from "./panel/UserListDockedTopic.svelte";
	import UserListDmActivity from "./panel/UserListDmActivity.svelte";
	import UserListFeed from "./panel/UserListFeed.svelte";
	import UserListInvite from "./panel/UserListInvite.svelte";
	import UserListRoster from "./panel/UserListRoster.svelte";
	import UserListRow from "./panel/UserListRow.svelte";
	import { UserListState } from "./panel/userlist-state.svelte";
	import { buildMemberGroups, countRosterMembers } from "./panel/userlist-helpers";

interface Props {
	open: boolean;
	streamId?: string | null;
	currentUser?: User | null;
	/** The open topic id + DM flag (2026-11): switches the panel into its
	 *  DM variant — the conversation's two participants + the thread's own
	 *  activity feed. In DM mode ALL stream-scoped fetches stay off: the
	 *  URL's stream id is the hidden host container of everyone's private
	 *  conversations and must never surface its membership. */
	topicId?: string | null;
	topicIsDm?: boolean;
}

let {
	open,
	streamId = null,
	currentUser = null,
	topicId = null,
	topicIsDm = false,
}: Props = $props();

/** DM variant of the panel (right sidebar openable in DMs, 2026-11). */
const dmMode = $derived(Boolean(topicIsDm && topicId));

// All mutable panel state lives in one runes-state class (see panel/userlist-state.svelte.ts).
const st = new UserListState();

const callsAvailable = $derived(callStore.available !== false);

/**
 * DM policy gate — `dm-btn` AND the meeting button both open/create the DM
 * thread with the target user, so both would only 403 while a switch blocks
 * the caller. Hidden, never left clickable.
 */
const dmAllowed = $derived(dmPolicy.allowed);

/**
 * Sidebar consolidation: when a call is live/connecting the CallDock
 * overlays this panel's bottom 40% — reserve that space.
 */
const dockActive = $derived(
	Boolean(callStore.active || callStore.connecting || callStore.error),
);

// ── Grouped roster (stream view) ─────────────────────────────────────
// One row per person, grouped by assigned team name; subscribers who
// belong to no assigned team land in a trailing "No team" group. Every
// row carries the live presence status (Active/Away/Offline). Reads the
// presence store inside $derived, so groups re-sort live.
const memberGroups = $derived(
	buildMemberGroups(st.subscribers, (userId) => presenceStore.statusFor(userId)),
);
const rosterCount = $derived(countRosterMembers(memberGroups));

// Reactive zone read for the pane highlight ring
const zoneActive = $derived(getKeyboardZone() === "right");

// Off-canvas band (phone OR tablet ≤1024px): drawer overlay, not column.
const overlayNav = $derived(viewport.isOverlayChrome);

async function openDm(otherUserId: string) {
	try {
		const result = await dmsApi.open(otherUserId);
		goto(`/streams/${result.stream_id}/topics/${result.topic_id}`);
	} catch (e: any) {
		console.error("Failed to open DM:", e);
		// the server refusal carries the reason (org switch / team switch) —
		// show it instead of a generic failure, and re-sync the policy so the
		// buttons disappear with the switch that just blocked this
		st.errorMsg = e?.message || "Failed to open direct message";
		setTimeout(() => (st.errorMsg = ""), 4000);
		if (e?.status === 403) void dmPolicy.refresh();
	}
}

/**
 * Quick call button (user list): open (or reuse) the DM with that user,
 * then start a meeting call on the DM topic. Voice-only is gone from this
 * surface too (2026-09-30) — one camera button per surface, matching the
 * topic headers and the lobby. Reuses the shared join helper — navigation
 * + join with one retry.
 */
async function quickCall(otherUserId: string, mode: "voice" | "meeting") {
	try {
		const dm = await dmsApi.open(otherUserId);
		void joinLiveCall({ mode, topicId: dm.topic_id, streamId: dm.stream_id });
	} catch (e: any) {
		console.error("Failed to start call:", e);
		st.errorMsg = e?.message || "Failed to start the call";
		setTimeout(() => (st.errorMsg = ""), 4000);
	}
}

function removeMember(userId: string) {
	if (streamId) void st.removeSubscriber(streamId, userId);
}

// ── Moderation (2026-12) ─────────────────────────────────────────────
// The roster rows carry the shared Moderate menu once the server-stamped
// right arrives (one fetch per stream per session). Ban visibility is
// display-level: ownerId === me or superuser — the server re-checks.
let canModerateHere = $state(false);
$effect(() => {
	const sid = streamId;
	if (!sid) {
		canModerateHere = false;
		return;
	}
	let cancelled = false;
	void import("$lib/services/api").then(({ streamsApi }) =>
		streamsApi
			.canModerateStream(sid)
			.then((can) => {
				if (!cancelled) canModerateHere = can;
			})
			.catch(() => {}),
	);
	return () => {
		cancelled = true;
	};
});
const isSuperuserHere = $derived(
	Boolean(currentUser?.isSuperuser ?? (currentUser as Record<string, unknown> | null)?.is_superuser),
);
const canBanHere = $derived(
	canModerateHere && (st.subscribers?.owner_id === currentUser?.id || isSuperuserHere),
);

function sendInvites(userIds: string[], teamIds: string[]) {
	if (streamId) void st.sendInvites(streamId, userIds, teamIds);
}

// ── DM variant data (2026-11) ────────────────────────────────────────
// The conversation's two people: ME (the session user) + the peer (from
// the DM list payload, which carries display info the uuid-pair topic
// subject hides). The list excludes hidden threads — a thread the user
// closed/deleted falls back to the topic's participant ids + the plain
// users list, and finally to anonymous labels.
interface DmPerson {
	id: string;
	name: string | null;
	email: string | null;
	avatarUrl: string | null;
	isSuperuser: boolean;
	isBot: boolean;
}

let dmMe = $state<DmPerson | null>(null);
let dmPeer = $state<DmPerson | null>(null);

async function loadDmPeople() {
	if (!topicId) return;
	// me — from the session user prop
	dmMe = currentUser
		? {
				id: currentUser.id,
				name: currentUser.name ?? null,
				email: currentUser.email ?? null,
				avatarUrl: currentUser.avatar_url ?? null,
				isSuperuser: !!(currentUser.isSuperuser || (currentUser as any).is_superuser),
				isBot: false,
			}
		: null;

	// peer — the DM list carries the peer's display info per thread
	try {
		const list = await dmsApi.list();
		const thread = list.items.find((t) => t.topic_id === topicId);
		if (thread) {
			dmPeer = {
				id: thread.other_user_id,
				name: thread.other_user_name ?? null,
				email: thread.other_user_email ?? null,
				avatarUrl: thread.other_user_avatar_url ?? null,
				isSuperuser: false,
				isBot: thread.is_bot,
			};
			return;
		}
	} catch {
		/* fall through to the ids route */
	}

	// hidden/absent thread: resolve the topic's participant ids through the
	// plain users list (best-effort — anonymous labels are the last resort)
	try {
		const topic = await topicsApi.getById(topicId);
		const meId = currentUser?.id ?? "";
		const peerId = String(topic.reporter_id) === meId ? String(topic.assignee_id) : String(topic.reporter_id);
		if (!st.users.length) await st.loadUsers();
		const u = st.users.find((x) => x.id === peerId);
		dmPeer = u
			? {
					id: u.id,
					name: u.name ?? null,
					email: u.email ?? null,
					avatarUrl: u.avatar_url ?? null,
					isSuperuser: !!(u.isSuperuser || (u as any).is_superuser),
					isBot: false,
				}
			: { id: peerId, name: null, email: null, avatarUrl: null, isSuperuser: false, isBot: false };
	} catch {
		dmPeer = null;
	}
}

$effect(() => {
	if (open) {
		if (dmMode) {
			// DM variant: participants + presence only — never the host
			// container's membership state (its roster is everyone's DMs),
			// and no teams/users lists (the DM template renders neither;
			// loadDmPeople's fallback path loads users itself if it must).
			// Skipping these kept two host-stream requests on every DM open
			// (2026-10-25 boot-burst).
			void loadDmPeople();
		} else {
			void st.loadUsers();
			void st.loadTeams();
			if (streamId) void st.loadStreamState(streamId);
		}
		void presenceStore.hydrate();
		void callStore.checkAvailable();
		// gate the DM/meeting buttons on the same decision the server enforces
		void dmPolicy.load();
	}
});

// Reload membership when the selected stream changes (stream variant only)
$effect(() => {
	void streamId;
	if (open && !dmMode && streamId) void st.loadStreamState(streamId);
});

// Realtime: refresh when membership changes on this stream (stream variant only)
$effect(() => {
	if (!browser || st.wsHooked) return;
	st.wsHooked = true;
	(async () => {
		const { wsService } = await import("$lib/services/websocket");
		const bumpAndReload = (sid: string | null | undefined) => {
			if (!sid || dmMode) return;
			// perf(2026-10-25): the 60s membership/participants windows swallow
			// un-bumped reloads — event-driven refreshes must bump first.
			import("$lib/services/api").then(({ bumpMembershipViewCache, bumpParticipantsCache }) => {
				bumpMembershipViewCache(sid);
				bumpParticipantsCache(sid);
				void st.loadStreamState(sid);
			});
		};
		wsService.on("stream.joined", () => bumpAndReload(streamId));
		wsService.on("stream.left", () => bumpAndReload(streamId));
		wsService.on("stream.subscription_added", () => bumpAndReload(streamId));
		wsService.on("stream.subscription_removed", () => bumpAndReload(streamId));
	})();
});

// ── Right focus-zone (`]`) — keyboard drives the right panel ─────────
// j/k or arrows cycle the live-call Join rows (real buttons: Enter
// activates natively), `]` toggles the zone, Esc returns to main.
let rootEl: HTMLElement | null = $state(null);
let rlIdx = -1;

function rlRows(): HTMLElement[] {
	if (!rootEl) return [];
	return [...rootEl.querySelectorAll<HTMLElement>(".call-row")].filter(
		(el) => el.offsetParent !== null,
	);
}

function rlMove(dir: 1 | -1): boolean {
	const rows = rlRows();
	if (rows.length === 0) return false;
	rlIdx = (rlIdx + dir + rows.length) % rows.length;
	rows[rlIdx].focus();
	return true;
}

$effect(() => {
	if (!open) return;
	return registerKeyboardSurface({
		id: "right-panel",
		priority: -5,
		zone: "right",
		consume: (e) => {
			if (isTypingTarget(e.target)) return false;
			if (e.metaKey || e.ctrlKey || e.altKey) return false;
			if (e.key === "]") {
				e.preventDefault();
				setKeyboardZone(getKeyboardZone() === "right" ? "main" : "right");
				return true;
			}
			if (getKeyboardZone() !== "right") return false;
			if (e.key === "ArrowDown" || e.key === "j") {
				e.preventDefault();
				return rlMove(1);
			}
			if (e.key === "ArrowUp" || e.key === "k") {
				e.preventDefault();
				return rlMove(-1);
			}
			return false;
		},
	});
});
</script>

{#if open}
	<!-- Mobile (≤767px): the panel is a right-hand overlay drawer — the dim
	     backdrop tap closes it (the store write the TopBar toggle shares).
	     Desktop never renders it (isMobile-gated). -->
	{#if overlayNav}
		<button class="drawer-backdrop" aria-label="Close panel" onclick={closeUserListPanel}></button>
	{/if}
	<div class="right-panel" class:kb-zone={zoneActive} bind:this={rootEl}>
		<div class="panel-header">
			{#if dmMode}
				<h3>Direct message{dmMe && dmPeer ? " · 2" : ""}</h3>
			{:else if streamId}
				<h3>Members{rosterCount ? ` · ${rosterCount}` : ""}</h3>
			{:else}
				<h3>Users{st.users.length ? ` · ${st.users.length}` : ""}</h3>
			{/if}
			{#if overlayNav}
				<button class="panel-close" onclick={closeUserListPanel} aria-label="Close panel">
					<span class="ph ph-x"></span>
				</button>
			{/if}
		</div>

		<!-- Tabbed dock: Topic | Users | Activities (CallDock keeps the
		     bottom reserve while a call is live). A DM drops the Topic tab —
		     a private conversation has no task metadata to dock. -->
		<div class="dock-tabs" role="tablist">
			{#if !dmMode}
				<button
					class="dock-tab"
					class:active={$userListTab === "topic"}
					role="tab"
					aria-selected={$userListTab === "topic"}
					onclick={() => userListTab.set("topic")}
				>Topic</button>
			{/if}
			<button
				class="dock-tab"
				class:active={$userListTab === "users"}
				role="tab"
				aria-selected={$userListTab === "users"}
				onclick={() => userListTab.set("users")}
			>Users</button>
			<button
				class="dock-tab"
				class:active={$userListTab === "activities"}
				role="tab"
				aria-selected={$userListTab === "activities"}
				onclick={() => userListTab.set("activities")}
			>Activities</button>
		</div>

		<!-- ── MEETINGS LIST (2026-10-29): the bottom user list carries the
		     meetings list above EVERY tab — while the call dock lives in
		     this panel's bottom 40% the "where do I join?" rows must stay
		     visible, and with no calls anywhere the section self-hides.
		     (Previously it rendered inside the Users/DM branches only,
		     which made the docked dock the only thing on the Topic tab.) -->
		<div class="dock-meetings">
			<UserListCalls />
		</div>

		<div class="panel-content">
			{#if $userListTab === "topic" && !dmMode}
				<UserListDockedTopic onOpen={(topicId) => (st.fullViewId = topicId)} />
			{:else if $userListTab === "activities"}
				{#if dmMode}
					<!-- The conversation's own events (2026-11: activity in DMs) —
					     the stream feed excludes DM rows by design. -->
					<UserListDmActivity {topicId} />
				{:else}
					<UserListFeed {streamId} />
				{/if}
			{:else if dmMode}
				<!-- DM participants: me + the peer. Presence dot + the
				     "offline for N days" hover ride the shared UserListRow; no
				     DM/call actions here — this IS the conversation. -->
				<div class="user-list">
					{#if dmMe}
						<UserListRow
							userId={dmMe.id}
							name={dmMe.name}
							email={dmMe.email}
							avatarUrl={dmMe.avatarUrl}
							isSuperuser={dmMe.isSuperuser}
							{currentUser}
							busy={st.busy}
							dmAllowed={false}
							{callsAvailable}
							unknownLabel="You"
							onDm={() => {}}
							onCall={() => {}}
						/>
					{/if}
					{#if dmPeer}
						<UserListRow
							userId={dmPeer.id}
							name={dmPeer.isBot ? dmPeer.name || "Sprinty" : dmPeer.name}
							email={dmPeer.isBot ? null : dmPeer.email}
							avatarUrl={dmPeer.avatarUrl}
							isSuperuser={dmPeer.isSuperuser}
							{currentUser}
							busy={st.busy}
							dmAllowed={false}
							{callsAvailable}
							unknownLabel={dmPeer.isBot ? "Sprinty (bot)" : "Direct message participant"}
							onDm={() => {}}
							onCall={() => {}}
						/>
					{:else}
						<div class="loading">Loading participants…</div>
					{/if}
				</div>
			{:else}
				<!-- Active calls render in the pinned .dock-meetings section
				     above; this branch is the membership view. -->
				{#if streamId}
					<!-- stream membership view -->
					{#if st.streamLoading && !st.subscribers}
						<div class="loading">Loading members…</div>
					{:else if st.subscribers}
						<div class="member-strip">
							<span
								class="badge {st.subscribers.is_public ? 'public' : 'teams'}"
								title={st.subscribers.is_public
									? 'Public stream — anyone can join'
									: 'Team-restricted stream — only members of assigned teams'}
							>{st.subscribers.is_public ? '🌐' : '🔒'}</span>
							{#if st.subState}
								{#if st.subState.is_subscribed}
									<button class="strip-btn" disabled={st.busy} onclick={() => streamId && void st.leaveStream(streamId)} title="Leave this stream">Leave</button>
								{:else if st.subState.can_join}
									<button class="strip-btn join" disabled={st.busy} onclick={() => streamId && void st.joinStream(streamId)} title="Join this stream">Join</button>
								{:else}
									<span class="me-flag muted" title="Ask a member to invite you">🔒 Invite-only</span>
								{/if}
							{/if}
							{#if st.subState?.can_manage}
								<button
									class="strip-btn invite"
									class:open={st.showInvite}
									onclick={() => st.toggleInvite()}
									title="Invite users or teams to this stream"
								>{st.showInvite ? '✕ Close' : '+ Invite'}</button>
							{/if}
						</div>

						{#if st.errorMsg}<div class="error">{st.errorMsg}</div>{/if}

						{#if st.subState?.can_manage && st.showInvite}
							<UserListInvite
								users={st.users}
								teams={st.teams}
								busy={st.busy}
								result={st.inviteResult}
								currentUserId={currentUser?.id ?? null}
								onSend={sendInvites}
							/>
						{/if}

						<!-- Grouped roster: one section per assigned team (its ACTIVE
						     members with live presence), then subscribers outside any
						     team under "No team". -->
						<UserListRoster
							groups={memberGroups}
							{currentUser}
							ownerId={st.subscribers?.owner_id ?? null}
							teamAdminIds={st.subscribers?.team_admin_ids ?? null}
							canManage={!!st.subState?.can_manage}
							canModerate={canModerateHere}
							canBan={canBanHere}
							{streamId}
							busy={st.busy}
							{dmAllowed}
							{callsAvailable}
							onDm={openDm}
							onCall={(userId) => void quickCall(userId, "meeting")}
							onRemove={removeMember}
						/>
					{/if}
				{:else}
					<!-- plain users list (no stream selected) -->
					{#if st.loading}
						<div class="loading">Loading users...</div>
					{:else if st.users.length === 0}
						<div class="empty">No users found</div>
					{:else}
						<div class="user-list">
							{#each st.users as user (user.id)}
								<UserListRow
									userId={user.id}
									name={user.name}
									email={user.email}
									avatarUrl={user.avatar_url}
									isSuperuser={!!(user.isSuperuser || user.is_superuser)}
									inactive={!user.isActive}
									{currentUser}
									busy={st.busy}
									{dmAllowed}
									{callsAvailable}
									unknownLabel="Unknown User"
									onDm={openDm}
									onCall={(userId) => void quickCall(userId, "meeting")}
								/>
							{/each}
						</div>
					{/if}
				{/if}
			{/if}
		</div>

		<TaskFullView
			open={st.fullViewId !== null}
			topicId={st.fullViewId ?? ""}
			onclose={() => (st.fullViewId = null)}
		/>

		{#if dockActive}
			<!-- The CallDock overlays this bottom 40% (sidebar consolidation) —
			     reserve the space so the list scrolls above it, never behind it. -->
			<div class="dock-reserve" aria-hidden="true"></div>
		{/if}
	</div>
{/if}

<style>
	/* ── Compact redesign (2026-10) ──────────────────────────────────────
	   Minimal roster: 240px rail, ONE line per user (~32px), flat list
	   with hover highlight only. The name owns the row width; identity
	   chips trail it; call/DM/remove actions appear on hover at the row's
	   edge, so no space is reserved for chrome the rest of the time. */

	.right-panel {
		width: 240px;
		min-width: 240px;
		background: var(--bg-deep);
		border-left: 1px solid var(--border-subtle);
		display: flex;
		flex-direction: column;
		height: 100%;
		overflow: hidden;
		animation: slideIn 0.3s ease-out;
	}

	@keyframes slideIn {
		from {
			transform: translateX(100%);
			opacity: 0;
		}
		to {
			transform: translateX(0);
			opacity: 1;
		}
	}

	.panel-header {
		padding: 8px 12px 7px;
		border-bottom: 1px solid var(--border-subtle);
	}

	.panel-header h3 {
		margin: 0;
		font-size: 10px;
		font-weight: 700;
		letter-spacing: 0.6px;
		text-transform: uppercase;
		color: var(--text-tertiary);
	}

	/* Sidebar consolidation reserve: the CallDock overlays this panel's
	   bottom 40% while a call is live — the list shrinks above it. */
	.dock-reserve {
		height: 40%;
		flex-shrink: 0;
		border-top: 1px solid var(--border-subtle);
	}

	/* Full-bleed scroll: rows carry the horizontal padding so their hover
	   highlight runs edge to edge. */
	.panel-content {
		flex: 1;
		overflow-y: auto;
		padding: 2px 0 10px;
	}

	/* ── Tabbed dock (Topic | Users | Activities) — minimalist underline
	   tabs; the CallDock keeps its bottom reserve while a call is live */
	.dock-tabs {
		display: flex;
		gap: 2px;
		padding: 4px 12px 0;
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}
	.dock-tab {
		flex: 1;
		background: transparent;
		border: none;
		border-bottom: 2px solid transparent;
		color: var(--text-tertiary);
		font-size: 11px;
		font-weight: 600;
		padding: 5px 4px;
		cursor: pointer;
		transition: color 0.15s, border-color 0.15s;
	}
	.dock-tab:hover { color: var(--text-primary); }
	.dock-tab.active {
		color: var(--accent);
		border-bottom-color: var(--accent);
	}

	/* ── Pinned meetings list (2026-10-29) ─────────────────────────────
	   Sits between the tabs and the tab content; caps its height and
	   scrolls its own rows so a long list can never push the tab body
	   (and the dock's 40% reserve) out of the panel. */
	.dock-meetings {
		flex-shrink: 0;
		max-height: 200px;
		overflow-y: auto;
		overscroll-behavior: contain;
	}

	.loading,
	.empty {
		text-align: center;
		color: var(--text-tertiary);
		padding: 24px 16px;
		font-style: italic;
		font-size: 11.5px;
	}

	.user-list {
		display: flex;
		flex-direction: column;
		gap: 1px;
	}

	/* ── Stream membership widgets ─────────────────────────────────────── */

	.badge {
		display: inline-block;
		padding: 1px 6px;
		border-radius: 10px;
		font-size: 9px;
		font-weight: 600;
		text-transform: uppercase;
	}

	.badge.public {
		background: #34d39922;
		color: #34d399;
	}

	.badge.teams {
		background: #6e56cf22;
		color: #a78bfa;
	}

	/* ONE row: access badge · actions (Leave/Join are self-explanatory —
	   no count pill, no state flag in front of them) */
	.member-strip {
		display: flex;
		align-items: center;
		flex-wrap: nowrap;
		gap: 5px;
		padding: 0 12px;
		margin: 8px 0 6px;
		min-width: 0;
	}
	.member-strip .badge { flex-shrink: 0; }
	.me-flag {
		font-size: 10.5px;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.me-flag.muted { color: var(--text-tertiary); }

	.strip-btn {
		flex-shrink: 0;
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-primary);
		border-radius: 5px;
		font-size: 10px;
		padding: 2px 7px;
		cursor: pointer;
		transition: all 0.15s;
		white-space: nowrap;
	}
	.strip-btn:hover:not(:disabled) {
		background: var(--bg-elevated);
		border-color: var(--accent);
	}
	.strip-btn.join {
		background: #6e56cf;
		border-color: #6e56cf;
		color: #fff;
	}
	.strip-btn.join:hover:not(:disabled) { background: #7c66d9; }
	.strip-btn.invite { margin-left: auto; }
	.strip-btn.open { border-color: var(--accent); color: var(--accent); }
	.strip-btn:disabled { opacity: 0.5; cursor: not-allowed; }

	.error {
		font-size: 11px;
		color: var(--status-blocked);
		padding: 5px 8px;
		background: rgba(248, 113, 113, 0.08);
		border-radius: 6px;
		margin: 0 12px 6px;
	}

	/* Right focus-zone ring — `]` puts the keyboard in this panel */
	.right-panel.kb-zone {
		outline: 2px solid var(--accent);
		outline-offset: -2px;
	}

	/* ── Mobile (≤767px): RIGHT-HAND OVERLAY DRAWER ──────────────────────
	   Out of the shell's flex row (position: fixed) so the chat stays
	   full-width; slides in from the right over a dim backdrop (tap =
	   close). Desktop keeps the docked 240px column — none of this
	   applies above 767px. */
	.drawer-backdrop {
		display: none;
	}

	@media (max-width: 1024px) {
		.drawer-backdrop {
			display: block;
			position: fixed;
			inset: 0;
			z-index: 499;
			border: none;
			padding: 0;
			background: rgba(0, 0, 0, 0.55);
			animation: backdropIn 0.25s ease-out;
			cursor: pointer;
		}

		@keyframes backdropIn {
			from {
				opacity: 0;
			}
			to {
				opacity: 1;
			}
		}

		.right-panel {
			position: fixed;
			top: 0;
			bottom: 0;
			right: 0;
			width: min(88vw, 360px);
			min-width: 0;
			height: 100dvh;
			z-index: 500;
			box-shadow: -16px 0 40px rgba(0, 0, 0, 0.55);
			padding-top: var(--safe-top, 0px);
			padding-bottom: var(--safe-bottom, 0px);
		}

		.panel-header {
			display: flex;
			align-items: center;
			justify-content: space-between;
			gap: 8px;
			padding: 8px 8px 7px 14px;
		}

		.panel-header h3 {
			font-size: 12px;
		}

		.panel-close {
			flex-shrink: 0;
			width: var(--tap-min, 40px);
			height: var(--tap-min, 40px);
			display: grid;
			place-items: center;
			background: transparent;
			border: none;
			border-radius: 8px;
			color: var(--text-tertiary);
			font-size: 17px;
			cursor: pointer;
		}

		.panel-close:active {
			background: var(--bg-highlight);
			color: var(--text-primary);
		}

		.panel-content {
			min-height: 0;
		}

		/* 40px touch targets across the drawer chrome */
		.dock-tabs {
			padding: 2px 8px 0;
		}

		.dock-tab {
			min-height: var(--tap-min, 40px);
			font-size: 12px;
		}

		.strip-btn {
			min-height: var(--tap-min, 40px);
			padding: 4px 10px;
			font-size: 11px;
		}

		.member-strip {
			flex-wrap: wrap;
			row-gap: 6px;
		}

		.loading,
		.empty {
			font-size: 12.5px;
		}
	}

	@media (min-width: 1025px) {
		/* Belt + suspenders: the backdrop element only mounts in the
		   off-canvas band (≤1024px) — never paint it on desktop. */
		.drawer-backdrop {
			display: none !important;
		}
	}
</style>
