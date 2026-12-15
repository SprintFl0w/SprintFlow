<!--
	/inbox — the full Activity view behind the notification bell (Tier 1).

	All notification types with filters (All / Unread / Mentions /
	Assignments / Calls), mark-read on open, and deep links into the
	owning topic or stream. The bell keeps its compact dropdown and
	links here via "View all".
-->
<script lang="ts">
	import NotificationIcon from "$lib/components/NotificationIcon.svelte";
	import { onMount } from "svelte";
	import { goto } from "$app/navigation";
	import { notificationsApi } from "$lib/services/api";
	import { notificationRoute } from "$lib/services/notifications";
	import EmptyState from "$lib/components/EmptyState.svelte";
	import { createKeyboardList } from "$lib/utils/keyboard-list.svelte";
	import { registerKeyboardSurface } from "$lib/utils/keyboard-mode.svelte";
	import type { Notification, NotificationList } from "$lib/types";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import SprintyAvatar from "$lib/components/SprintyAvatar.svelte";
	type Tab = "all" | "unread" | "mention" | "assignment" | "call";

	const TABS: { id: Tab; label: string; icon: string }[] = [
		{ id: "all", label: "All", icon: "ph-tray" },
		{ id: "unread", label: "Unread", icon: "ph-envelope-simple-open" },
		{ id: "mention", label: "Mentions", icon: "ph-at" },
		{ id: "assignment", label: "Assignments", icon: "ph-user-plus" },
		{ id: "call", label: "Calls", icon: "ph-phone-call" },
	];

	const ASSIGNMENT_TYPES = new Set([
		"topic_assigned",
		"assignment",
		"task_assignment",
	]);
	const CALL_TYPES = new Set(["call_active", "call_ended", "call", "call.active"]);
	// "reply" (2026-11): someone >>ref-ed one of your messages — same
	// directed-at-you family as mentions.
	const MENTION_TYPES = new Set(["mention", "message_mention", "reply"]);

	let items = $state<Notification[]>([]);
	let total = $state(0);
	let loading = $state(true);
	let error = $state("");
	let tab = $state<Tab>("all");

	function matches(n: Notification): boolean {
		switch (tab) {
			case "all":
				return true;
			case "unread":
				return !n.is_read;
			case "mention":
				return MENTION_TYPES.has(n.type);
			case "assignment":
				return ASSIGNMENT_TYPES.has(n.type);
			case "call":
				return CALL_TYPES.has(n.type);
		}
	}

	const visible = $derived(items.filter(matches));

	async function load() {
		loading = true;
		error = "";
		try {
			const res: NotificationList = await notificationsApi.list(false, 100);
			items = res.items ?? [];
			total = res.total ?? items.length;
		} catch (e: any) {
			error = e?.message ?? "Failed to load notifications";
		} finally {
			loading = false;
		}
	}

	async function markRead(n: Notification) {
		if (n.is_read) return;
		try {
			await notificationsApi.markRead(n.id);
			items = items.map((i) => (i.id === n.id ? { ...i, is_read: true } : i));
		} catch {
			/* non-fatal */
		}
	}

	async function markAll() {
		try {
			await notificationsApi.markAllRead();
			items = items.map((i) => ({ ...i, is_read: true }));
		} catch {
			/* non-fatal */
		}
	}

	function open(n: Notification) {
		void markRead(n);
		// topic first — a topic-tied row NEVER lands on the board (2026-10)
		const route = notificationRoute(n);
		if (route) void goto(route);
	}

	// ── Quick keys: ↑/↓ or j/k, Enter opens (marks read), x marks read ──
	const kbList = createKeyboardList<Notification>({
		items: () => visible,
		onOpen: (n) => open(n),
		onAction: (key, n) => {
			if (key === "x") {
				void markRead(n);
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
			id: "inbox",
			consume: (e) => kbList.consume(e),
		});
	});

	function notifIcon(n: Notification): string {
		if (ASSIGNMENT_TYPES.has(n.type)) return "🧑‍💻";
		if (MENTION_TYPES.has(n.type)) return "💬";
		if (CALL_TYPES.has(n.type)) return "📞";
		if (n.type === "sprint_started") return "🏁";
		if (n.type === "stream_added") return "➕";
		return "🔔";
	}

	function fmt(iso: string): string {
		const diff = Date.now() - new Date(iso).getTime();
		const m = Math.floor(diff / 60000);
		if (m < 1) return "just now";
		if (m < 60) return `${m}m ago`;
		const h = Math.floor(m / 60);
		if (h < 24) return `${h}h ago`;
		return new Date(iso).toLocaleDateString(undefined, {
			month: "short",
			day: "numeric",
		});
	}

	onMount(load);
</script>

<div class="inbox-page">
	<!-- App chrome (Sidebar/TopBar) is owned by the (dashboard) root layout. -->
	<div class="inbox-content">
				<header class="inbox-head">
					<h1><i class="ph ph-tray"></i> Inbox</h1>
					<div class="inbox-actions">
						<button class="ghost-btn" onclick={load} title="Refresh">
							<i class="ph ph-arrows-clockwise"></i>
						</button>
						<button class="ghost-btn" onclick={markAll} title="Mark everything read">
							<i class="ph ph-checks"></i> Mark all read
						</button>
					</div>
				</header>

				<nav class="inbox-tabs" data-testid="inbox-tabs">
					{#each TABS as t (t.id)}
						<button
							class="tab-btn"
							class:active={tab === t.id}
							onclick={() => (tab = t.id)}
						>
							<i class="ph {t.icon}"></i> {t.label}
						</button>
					{/each}
				</nav>

				{#if error}
					<div class="inbox-error">{error}</div>
				{/if}

				{#if loading}
					<div class="inbox-loading">Loading…</div>
				{:else if visible.length === 0}
					<EmptyState
						icon="📭"
						title={tab === "unread" ? "All caught up" : "Nothing here"}
						subtitle="Notifications land here — mentions, assignments, calls and alerts."
					/>
				{:else}
					<section class="inbox-list" data-testid="inbox-list">
						{#each visible as n, i (n.id)}
							<article
								class="inbox-row"
								class:kbsel={kbIndex === i}
								class:unread={!n.is_read}
								data-kb-row
								data-kb-index={i}
								role="button"
								tabindex="0"
								onclick={() => open(n)}
								onkeydown={(e) => e.key === "Enter" && open(n)}
								data-testid="inbox-row"
							>
								<NotificationIcon>
									{#if n.actor?.is_bot}
										<span class="row-icon"><SprintyAvatar size={26} badge title="Sprinty" /></span>
									{:else}
										<span class="row-icon">{notifIcon(n)}</span>
									{/if}
								</NotificationIcon>
								<div class="row-body">
									<div class="row-title">
										<strong>{n.title}</strong>
										{#if n.body}<span class="row-body-text"> — {n.body}</span>{/if}
									</div>
									<div class="row-meta">
										<span class="row-type">{n.type}</span>
										<!-- Hover = full ISO datetime (date-chip contract) -->
										<span class="row-time" title={isoChipTitle(n.created_at)}>{fmt(n.created_at)}</span>
									</div>
								</div>
								{#if !n.is_read}
									<span class="unread-dot" title="Unread"></span>
								{/if}
							</article>
						{/each}
					</section>
				{/if}
	</div>
</div>

<style>
	/* Page root — scrolls inside the hoisted shell's content area. */
	.inbox-page {
		height: 100%;
		overflow-y: auto;
	}
	.inbox-content {
		max-width: 760px;
		width: 100%;
		margin: 0 auto;
		padding: 28px 24px 60px;
	}
	.back-link {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		font-size: 11.5px;
		cursor: pointer;
		padding: 0;
		margin-bottom: 10px;
		text-align: left;
		display: block;
	}
	.back-link:hover {
		color: var(--accent);
	}
	.inbox-head {
		display: flex;
		align-items: center;
		justify-content: space-between;
		margin-bottom: 14px;
	}
	.inbox-head h1 {
		display: flex;
		align-items: center;
		gap: 10px;
		font-size: 20px;
		font-weight: 700;
		color: var(--text-primary);
		margin: 0;
	}
	.inbox-head h1 i {
		color: var(--accent);
	}
	.inbox-actions {
		display: flex;
		gap: 8px;
	}
	.ghost-btn {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		color: var(--text-secondary);
		font-size: 11.5px;
		padding: 6px 10px;
		cursor: pointer;
	}
	.ghost-btn:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}
	.inbox-tabs {
		display: flex;
		gap: 6px;
		margin-bottom: 16px;
		flex-wrap: wrap;
	}
	.tab-btn {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		color: var(--text-secondary);
		font-size: 12px;
		padding: 6px 13px;
		cursor: pointer;
		transition: background 120ms ease, border-color 120ms ease;
	}
	.tab-btn:hover {
		background: var(--bg-highlight);
	}
	.tab-btn.active {
		background: var(--accent-dim, rgba(110, 86, 207, 0.15));
		border-color: var(--accent);
		color: var(--text-primary);
	}
	.inbox-error {
		background: rgba(248, 113, 113, 0.1);
		border: 1px solid rgba(248, 113, 113, 0.3);
		border-radius: 8px;
		padding: 10px 14px;
		color: var(--status-blocked);
		font-size: 12px;
		margin-bottom: 12px;
	}
	.inbox-loading {
		padding: 40px;
		text-align: center;
		color: var(--text-tertiary);
		font-size: 12px;
	}
	.inbox-list {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}
	.inbox-row {
		display: flex;
		align-items: center;
		gap: 12px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		padding: 10px 14px;
		cursor: pointer;
		transition: border-color 120ms ease, background 120ms ease;
	}
	.inbox-row:hover {
		border-color: var(--accent-dim, var(--border-default));
		background: var(--bg-highlight);
	}
	.inbox-row.kbsel {
		outline: 2px solid var(--accent);
		outline-offset: 1px;
	}

	.inbox-row.unread {
		border-left: 3px solid var(--accent);
	}
	.row-icon {
		flex-shrink: 0;
		font-size: 18px;
		display: grid;
		place-items: center;
		width: 30px;
		height: 30px;
	}
	.row-body {
		flex: 1;
		min-width: 0;
	}
	.row-title {
		font-size: 12.5px;
		color: var(--text-primary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.row-body-text {
		color: var(--text-secondary);
		font-weight: 400;
	}
	.row-meta {
		display: flex;
		gap: 8px;
		margin-top: 2px;
		font-size: 10.5px;
		color: var(--text-tertiary);
	}
	.row-type {
		font-family: var(--font-mono, monospace);
		font-size: 9.5px;
	}
	.unread-dot {
		width: 8px;
		height: 8px;
		border-radius: 50%;
		background: var(--accent);
		flex-shrink: 0;
	}

  @media (max-width: 767px) {
    .inbox-content { padding: 16px 12px; }
    .inbox-head, .inbox-actions, .inbox-tabs, .row-meta { flex-wrap: wrap; }
    .row-title { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
  }
</style>

