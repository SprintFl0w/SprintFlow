<!--
	ChatMessageList — the scrollable message column: loading/empty states,
	pinned bar, sprinty session bar, date + session dividers, the keyed
	message loop, and the trailing "pending session" divider.

	The ROW MARKUP stays in ChatBox and is rendered through the `row`
	snippet (a row closes over ~25 parent handlers/refs — splitting it into
	props would explode the façade). Snippet content is compiled in the
	DEFINING component, so row-scoped CSS stays in ChatBox; this child owns
	the list chrome styles.
-->
<script lang="ts">
	import type { Snippet } from "svelte";
	import type { Message } from "$lib/types";
	import type { StreamPinnedItem } from "$lib/services/api";
	import type { SessionDividerInfo } from "./chat-sessions";
	import EmptyState from "$lib/components/EmptyState.svelte";
	import ChatPinnedBar from "./ChatPinnedBar.svelte";
	import { formatMessageDate, isSameCalendarDay } from "./chat-message-pipeline";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import { goto } from "$app/navigation";
	import {
		collapseCallAnnounces,
		isCallAnnounceGroup,
		joinHrefOf,
		roomLabelOf,
		type CallAnnounceDisplay,
		type CallAnnounceGroup,
	} from "./call-announce";

	interface Props {
		loading: boolean;
		loadingMore: boolean;
		messages: Message[];
		topicId: string;
		/** Pins belonging to THIS topic (topic-scoped filter lives in ChatBox). */
		topicPins: StreamPinnedItem[];
		/** Collapsed/expanded — reset by ChatBox when the topic changes. */
		pinsOpen?: boolean;
		isSprintyDm: boolean;
		sessionStarts: Map<string, SessionDividerInfo>;
		/** A segment opened after every loaded message (new session / resume). */
		pendingDivider: SessionDividerInfo | null;
		sessionsBusy: boolean;
		onOpenPin: (p: StreamPinnedItem) => void;
		/** Unpin straight from the bar (2026-11-16 user ask). */
		onUnpin?: (p: StreamPinnedItem) => void;
		/** >>shortid reference clicks (jump to the referenced message). */
		onMessagesClick: (e: MouseEvent) => void;
		onNewSession: () => void;
		/** "Resume" on a historical session divider. */
		onResumeSession: (sessionId: string) => void;
		/** More history exists server-side — arms the top auto-load sentinel. */
		hasMore?: boolean;
		/** Auto-load the next-older page (guarded by the store; idempotent). */
		onLoadOlder?: () => void;
		/** True once the initial load has pinned to the newest message — the
		 *  sentinel must not race the boot pin into an extra history fetch. */
		booted?: boolean;
		/** Message grouping (Settings → Appearance → Messages): consecutive
		 *  lines from the same sender merge visually — the row snippet
		 *  receives `merged` so it can drop the repeated avatar and tighten
		 *  the seam. Active for the `merged` AND `inline` levels (`inline`
		 *  is the app default); pure UI — ids/meta/actions stay per-line. */
		groupMessages?: boolean;
		/** The scroll container — ChatBox owns the scroll/anchor effects. */
		scrollEl?: HTMLDivElement | null;
		row: Snippet<[Message, boolean]>;
	}

	let {
		loading,
		loadingMore,
		messages,
		topicId,
		topicPins,
		pinsOpen = $bindable(false),
		isSprintyDm,
		sessionStarts,
		pendingDivider,
		sessionsBusy,
		onOpenPin,
		onUnpin,
		onMessagesClick,
		onNewSession,
		onResumeSession,
		hasMore = false,
		onLoadOlder,
		booted = false,
		groupMessages = false,
		scrollEl = $bindable(null),
		row,
	}: Props = $props();

	// ── Infinite scroll (auto load more on scroll) ─────────────────────
	// A zero-impact sentinel pinned to the very top of the scroll content +
	// an IntersectionObserver (same pattern as the lobby feed). Fires the
	// guarded `onLoadOlder` whenever the reader comes within 400px of the
	// top — including fast scrollbar flings and lists whose loaded page is
	// shorter than the viewport, where a scroll-position check would never
	// see an event. The store's own loadingMore/hasMore guards make repeat
	// callbacks idempotent; `booted` keeps boot pinned cleanly to the
	// newest page before any history fetch may start.
	let sentinelEl = $state<HTMLElement | null>(null);
	$effect(() => {
		if (!booted || !hasMore || !onLoadOlder) return;
		const root = scrollEl;
		const sentinel = sentinelEl;
		if (!root || !sentinel) return;
		const observer = new IntersectionObserver(
			(entries) => {
				if (entries.some((entry) => entry.isIntersecting)) onLoadOlder();
			},
			{ root, rootMargin: "400px 0px 0px 0px" },
		);
		observer.observe(sentinel);
		return () => observer.disconnect();
	});

	// ── T1 (2026-10): collapse runs of consecutive call_started
	// announcements into one compact row. Singles pass through untouched;
	// a NEW meeting between other chat stays visible (runs only).
	// Date dividers key off a group's LAST row so a run spanning
	// midnight still splits correctly.
	const display = $derived(collapseCallAnnounces(messages));
	const createdOf = (item: CallAnnounceDisplay<Message>): string =>
		isCallAnnounceGroup(item) ? item.last.created_at : item.created_at;

	// ── Message grouping (OPTIONAL — Settings → Appearance, default off) ──
	// Rows continuing the previous row's sender merge into one visual
	// block: the avatar renders once, following lines sit closer. A run
	// breaks at anything that renders BETWEEN two rows — a date pill, a
	// Sprinty session header — and around collapsed call-announce runs or
	// any other sender. Purely cosmetic: every merged line keeps its own
	// id, timestamp, actions and body.
	const mergedIds = $derived.by(() => {
		const ids = new Set<string>();
		if (!groupMessages) return ids;
		for (let i = 1; i < display.length; i++) {
			const prev = display[i - 1];
			const item = display[i];
			if (isCallAnnounceGroup(prev) || isCallAnnounceGroup(item)) continue;
			// A session divider renders above this row — never merge across it.
			if (sessionStarts.has(item.id)) continue;
			// A calendar-day change renders the date pill above this row.
			if (!isSameCalendarDay(createdOf(prev), createdOf(item))) continue;
			if (!item.sender_id || item.sender_id !== prev.sender_id) continue;
			ids.add(item.id);
		}
		return ids;
	});
	function announceTime(iso: string): string {
		return new Date(iso).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
	}
	function openJoin(e: MouseEvent, href: string) {
		// Relative ?call= link — route it through the SPA (auto-join +
		// param strip already live in the layout); href stays for middle-click.
		e.preventDefault();
		void goto(href);
	}
</script>

{#snippet callAnnounceRow(group: CallAnnounceGroup<Message>)}
	<div class="call-announce-row" data-message-id={group.last.id}>
		<i class="ph ph-phone-call" aria-hidden="true"></i>
		<span class="ca-body">
			<b>Meeting call started</b>
			{#if roomLabelOf(group.last)}<span class="ca-room">· {roomLabelOf(group.last)}</span>{/if}
			{#if group.count > 1}
				<span class="ca-count">{group.count} announcements</span>
			{/if}
		</span>
		{#if joinHrefOf(group.last)}
			<!-- svelte-ignore a11y_invalid_attribute -->
			<a class="ca-join" href={joinHrefOf(group.last)!} onclick={(e) => openJoin(e, joinHrefOf(group.last)!)}>Join the meeting</a>
		{/if}
		<span class="ca-time">{announceTime(group.last.created_at)}</span>
	</div>
{/snippet}

{#if loading}
	<div class="messages-list">
		<div class="loading-messages">Loading messages...</div>
	</div>
{:else if messages.length === 0}
	<div class="messages-list">
		<!-- The pinned bar renders here too (2026-11-16 user ask): an empty
		     topic must still show + unpin its pins (opening a stream-pinned
		     empty topic hid the bar entirely before this). -->
		{#if topicPins.length > 0}
			<ChatPinnedBar pins={topicPins} {topicId} bind:open={pinsOpen} onOpenPin={onOpenPin} {onUnpin} />
		{/if}
		<EmptyState icon="💬" title="No messages yet" subtitle="Start the conversation!" />
	</div>
{:else}
	<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
	<div class="messages-list" bind:this={scrollEl} onclick={onMessagesClick}>
		{#if hasMore && onLoadOlder}
			<!-- Infinite-scroll sentinel: absolutely positioned (zero layout
			     impact), observed while `booted`. -->
			<div class="load-older-sentinel" bind:this={sentinelEl} aria-hidden="true"></div>
		{/if}
		{#if topicPins.length > 0}
			<ChatPinnedBar pins={topicPins} {topicId} bind:open={pinsOpen} onOpenPin={onOpenPin} {onUnpin} />
		{/if}
		{#if loadingMore}
			<div class="history-indicator">Loading earlier messages…</div>
		{:else if !hasMore}
			<!-- History exhausted: quiet confirmation that nothing older exists. -->
			<div class="history-end">This is the beginning of the conversation</div>
		{/if}
		{#if isSprintyDm}
			<div class="sessions-bar">
				<span class="sessions-hint">🐾 Conversations are grouped into sessions</span>
				<button class="new-session" onclick={onNewSession} disabled={sessionsBusy}
					title="Start a fresh Sprinty session — the next message opens a new conversation block">
					<i class="ph ph-plus-circle"></i> New session
				</button>
			</div>
		{/if}
		{#each display as item, i (item.id)}
			{@const itemCreated = createdOf(item)}
			{@const dateLabel = formatMessageDate(itemCreated)}
			<!-- A pill ONLY on a calendar-day change from the previous row —
			     never keyed off is_first_message (a dirty flag rendered one
			     above every DM message) and never off label equality. -->
			{#if dateLabel && (i === 0 || !isSameCalendarDay(createdOf(display[i - 1]), itemCreated))}
				<!-- Hover = full ISO datetime of the day this divider starts (date-chip contract) -->
				<div class="date-divider" title={isoChipTitle(itemCreated)}>
					<span>{dateLabel}</span>
				</div>
			{/if}
			{#if isCallAnnounceGroup(item)}
				{@render callAnnounceRow(item)}
			{:else}
				{@const sessionStart = isSprintyDm ? sessionStarts.get(item.id) : undefined}
				{#if sessionStart}
					<div class="session-divider" title="Sprinty session started {sessionStart.when} — {isoChipTitle(sessionStart.raw)}">
						<i class="ph {sessionStart.kind === 'resume' ? 'ph-arrow-counter-clockwise' : 'ph-paw-print'}"></i>
						<span class="session-title">{sessionStart.title}</span>
						<span class="session-when" title={isoChipTitle(sessionStart.raw)}>{sessionStart.when}</span>
						{#if sessionStart.resumable}
							<button
								class="session-resume"
								onclick={() => onResumeSession(sessionStart.sessionId)}
								disabled={sessionsBusy}
								title="Resume this conversation — the next message continues it (with its full history)"
							>
								<i class="ph ph-arrow-counter-clockwise"></i> Resume
							</button>
						{/if}
					</div>
				{/if}

				{@render row(item, mergedIds.has(item.id))}
			{/if}
		{/each}
		{#if pendingDivider}
			<!-- A segment opened after every loaded message (a fresh session or
			     a just-clicked Resume): its first message does not exist yet,
			     so the divider floats under the list. -->
			<div
				class="session-divider session-pending"
				title="Sprinty session started {pendingDivider.when} — {isoChipTitle(pendingDivider.raw)}"
			>
				<i class="ph {pendingDivider.kind === 'resume' ? 'ph-arrow-counter-clockwise' : 'ph-paw-print'}"></i>
				<span class="session-title">{pendingDivider.title}</span>
				<span class="session-when" title={isoChipTitle(pendingDivider.raw)}>{pendingDivider.when}</span>
			</div>
		{/if}
	</div>
{/if}

<style>
	.messages-list {
		flex: 1;
		overflow-y: auto;
		/* Anchor for the absolutely-positioned auto-load sentinel (it must
		   scroll WITH the content, which abs-pos inside the scroller does). */
		position: relative;
		/* The bottom reserve tracks the floating composer's REAL height
		   (--sf-composer-h, published by chat/composer-reserve.ts): a fixed
		   pad let the typing pill / reply banner / staged chips grow the
		   bottom-anchored overlay in front of the newest rows. The floor is
		   the old static 130px — the base layout is byte-identical; the
		   33px gap is the base composer's breathing room, kept constant. */
		padding: 16px 16px max(130px, calc(var(--sf-composer-h, 0px) + 33px));
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	/* Compact mode: cozy centered column, DSH-style */
	:global(.chat-container.compact) .messages-list {
		padding-inline: max(24px, calc((100% - 880px) / 2));
	}

	.loading-messages {
		text-align: center;
		padding: 40px;
		color: var(--text-tertiary);
		font-size: 12px;
	}

	/* ── T1: collapsed call-announcement run row ── */
	.call-announce-row {
		display: flex;
		align-items: center;
		gap: 8px;
		margin: 2px 12px;
		padding: 7px 12px;
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		background: var(--bg-surface);
		font-size: 12px;
	}

	.call-announce-row > .ph {
		color: var(--accent);
		font-size: 14px;
		flex-shrink: 0;
	}

	.ca-body {
		flex: 1;
		min-width: 0;
		display: flex;
		align-items: center;
		gap: 6px;
		color: var(--text-primary);
		overflow: hidden;
		white-space: nowrap;
	}

	.ca-room {
		color: var(--text-secondary);
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.ca-count {
		flex-shrink: 0;
		font-size: 10px;
		color: var(--text-tertiary);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 0 6px;
	}

	.ca-join {
		flex-shrink: 0;
		color: var(--accent);
		font-weight: 600;
		text-decoration: none;
		white-space: nowrap;
	}

	.ca-join:hover {
		text-decoration: underline;
	}

	.ca-time {
		flex-shrink: 0;
		font-size: 10px;
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
	}

	.date-divider {
		text-align: center;
		padding: 2px 2px;	}

	.date-divider span {
		background: var(--bg-highlight);
		color: var(--text-tertiary);
		padding: 4px 12px;
		border-radius: 999px;
		font-size: 10px;
		font-weight: 500;
	}

	/* ── Sprinty sessions (DM private chats) ── */
	.sessions-bar {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
		padding: 4px 6px;
		font-size: 10.5px;
		color: var(--text-tertiary);
	}

	.sessions-bar .new-session {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		background: transparent;
		border: 1px solid var(--border-default);
		border-radius: 999px;
		color: var(--text-secondary);
		font: inherit;
		font-size: 10.5px;
		padding: 3px 10px;
		cursor: pointer;
		white-space: nowrap;
		transition: color 0.15s, border-color 0.15s;
	}

	.sessions-bar .new-session:hover:not(:disabled) {
		color: var(--accent);
		border-color: var(--accent);
	}

	.sessions-bar .new-session:disabled {
		opacity: 0.5;
		cursor: default;
	}

	.session-divider {
		display: flex;
		align-items: center;
		gap: 6px;
		margin: 10px 0 4px;
		padding: 4px 10px;
		border-top: 1px dashed var(--border-default);
		color: var(--text-tertiary);
		font-size: 10.5px;
	}

	.session-divider > i {
		color: var(--accent);
		font-size: 12px;
	}

	.session-title {
		font-weight: var(--font-semibold, 500);
		color: var(--text-secondary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.session-when {
		margin-left: auto;
		white-space: nowrap;
		font-size: 9.5px;
	}

	/* "Resume" — only on historical (non-current) session dividers; quiet
	   until hovered so the divider keeps reading as a label first. */
	.session-resume {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		color: var(--text-tertiary);
		font-size: 9.5px;
		padding: 2px 8px;
		cursor: pointer;
		opacity: 0;
		transition:
			opacity 0.15s,
			color 0.15s,
			border-color 0.15s;
	}
	.session-divider:hover .session-resume {
		opacity: 1;
	}
	.session-divider:hover .session-when {
		margin-left: 0;
	}
	.session-resume:hover:not(:disabled) {
		color: var(--accent);
		border-color: var(--accent);
	}
	.session-resume:disabled {
		cursor: not-allowed;
		opacity: 0.4;
	}

	/* A session whose first message has not landed yet (e.g. right after
	   "New session") — the divider waits under the list, softly breathing. */
	.session-divider.session-pending {
		border-top-style: solid;
	}

	.session-divider.session-pending .session-title {
		color: var(--accent);
	}

	.session-divider.session-pending > i {
		animation: session-pulse 2.4s ease-in-out infinite;
	}

	@keyframes session-pulse {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.35;
		}
	}

	.history-indicator {
		text-align: center;
		padding: 6px;
		color: var(--text-tertiary);
		font-size: 10px;
	}

	/* ── Infinite scroll ── */
	/* Zero-impact trigger row pinned to the very top of the scroll content —
	   observed by the IntersectionObserver above, never rendered to the eye. */
	.load-older-sentinel {
		position: absolute;
		top: 0;
		left: 0;
		right: 0;
		height: 1px;
		pointer-events: none;
	}

	/* Quiet confirmation when the reader pages all the way back. */
	.history-end {
		text-align: center;
		padding: 4px 2px 6px;
		color: var(--text-tertiary);
		font-size: 10px;
	}
	.history-end::before,
	.history-end::after {
		content: "·";
		margin: 0 8px;
		opacity: 0.6;
	}

	/* ── MOBILE (≤767px) — full-width rows, thumb-size dividers ── */
	@media (max-width: 767px) {
		.messages-list {
			padding: 10px 10px max(148px, calc(var(--sf-composer-h, 0px) + 33px));
			gap: 2px;
		}
		.date-divider span { font-size: 10px; }
		.call-announce-row { flex-wrap: wrap; }
		.ca-body { flex: 1 1 calc(100% - 24px); flex-wrap: wrap; white-space: normal; overflow: visible; }
		.ca-room { min-width: 0; overflow: visible; overflow-wrap: anywhere; }
		.session-divider { flex-wrap: wrap; }
		.session-title {
			flex: 1 1 calc(100% - 24px);
			min-width: 0;
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}
		/* No hover on touch: the resume affordance must be visible */
		.session-divider .session-resume { opacity: 1; }
		.sessions-bar .new-session,
		.session-divider .session-resume {
			min-height: var(--tap-min);
			padding: 6px 12px;
			font-size: 11px;
		}
	}
</style>
