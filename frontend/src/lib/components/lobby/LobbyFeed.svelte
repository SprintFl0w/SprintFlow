<script lang="ts">
	/**
	 * LobbyFeed — the lobby's activity feed body, extracted from
	 * StreamLobby.svelte (phase-2/3 modularization).
	 *
	 * Renders everything inside `.lobby-body`: loading skeleton, error +
	 * empty states, load-more sentinel, unread banner + watermark divider,
	 * pinned messages, day groups, ChatBox-parity message rows, system
	 * activity rows, and the floating "new activity" pill.
	 *
	 * Ownership contract (amended): this component OWNS the feed-side
	 * behavior — the keyboard router (quick-key list + ChatBox-parity
	 * message selection + the registered "stream-lobby" keyboard surface),
	 * the message interactions (reply/quote/edit/delete/pin/save/react),
	 * stream pins, saved flags, and the scroll anchoring effects
	 * (at-bottom tracking, media re-pin, MutationObserver pin,
	 * infinite-scroll sentinel; scrollFeedToBottom is injected into
	 * LobbyState so the load/refresh lifecycle stays pinned). The feed DOM
	 * element binds into the shared LobbyState (`lobby.feedEl`); the
	 * shared ChatBox-parity view-model (feedMessages/shortIdMaps) and
	 * replyTarget are the parent's and flow down via $bindable; the
	 * crop/upload pipeline stays in the parent (onAttach clicks the
	 * composer's hidden file input).
	 *
	 * Modularization (phase-4): the interaction handlers live in
	 * feed-interactions.svelte.ts (FeedInteractions class), the scroll
	 * anchoring effects in feed-scroll.svelte.ts, and system-activity rows
	 * render via LobbyActivityRow.svelte. This component keeps the
	 * keyboard surface registration (id "stream-lobby" priority 10), the
	 * feed element binding, and the day-grouped markup.
	 */
	import type { Topic, StreamActivityItem } from "$lib/types";
	import {
		buildBacklinks,
		buildLeadingRefHtml,
		capBacklinks,
		escChipText,
		shortIdOf,
		splitReplyRefs,
		type ShortIdMaps,
	} from "$lib/utils/chat-refs";
	import { registerKeyboardSurface } from "$lib/utils/keyboard-mode.svelte";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import { senderNameStyle } from "$lib/components/chat/name-colors.svelte";
	import {
		currentUserId,
		fmtTime,
		groupFeedByDay,
		isBotItem,
		isOwnItem,
		itemReactionsOf,
		newSinceVisitOf,
		type FeedMessage,
		type FeedTopic,
	} from "./lobby-helpers";
	import type { LobbyState } from "./lobby-state.svelte";
	import { createScrollAnchoring } from "./feed-scroll.svelte";
	import { FeedInteractions } from "./feed-interactions.svelte";
	import EmptyState from "$lib/components/EmptyState.svelte";
	import SprintyAvatar from "$lib/components/SprintyAvatar.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import MarkdownRenderer from "$lib/components/MarkdownRenderer.svelte";
	import ReactionActions from "$lib/components/ReactionActions.svelte";
	import ReactionBar from "$lib/components/ReactionBar.svelte";
	import ChatMessageBody from "$lib/components/ChatMessageBody.svelte";
	import { buildFlatLeadingMeta } from "$lib/components/chat/chat-message-pipeline";
	import CopySourceButton from "$lib/components/CopySourceButton.svelte";
	import EditMessageComposer from "$lib/components/EditMessageComposer.svelte";
	import LobbyActivityRow from "./LobbyActivityRow.svelte";
	import RefPreviewPopup from "$lib/components/chat/RefPreviewPopup.svelte";
	import { createRefHover, type RefPreviewData } from "$lib/components/chat/ref-hover";
	import { fetchMessageById } from "$lib/components/chat/chat-state.svelte";
	import { goto } from "$app/navigation";
	import {
		collapseCallAnnounces,
		isCallAnnounceGroup,
		joinHrefOf,
		roomLabelOf,
		type CallAnnounceGroup,
	} from "$lib/components/chat/call-announce";
	import { messageGrouping } from "$lib/components/chat/message-grouping.svelte";
	import { profileCard } from "$lib/components/user/user-profile-card.svelte";

	interface Props {
		/** Shared lobby state — the feed element binds to `lobby.feedEl`. */
		lobby: LobbyState;
		streamId: string;
		topics: Topic[];
		feedTopics: FeedTopic[];
		/** ChatBox-parity oldest-first message view — parent-derived, shared with the composer. */
		feedMessages: FeedMessage[];
		shortIdMaps: ShortIdMaps;
		/** Locally-tracked edits — binds up so the shared view-model badges them. */
		editedLocally?: Record<string, boolean>;
		/** MULTIPLE REPLIES (2026-10-28) — staged targets, one >>ref line
		 * each on send; set by this component's reply actions. */
		replyTargets?: FeedMessage[];
		/** Remove one staged target from the banner. */
		onRemoveReply?: (id: string) => void;
		onOpenTopic: (topicId: string) => void;
		/** Click the composer's hidden attach input (`x` quick-key) — the crop/upload pipeline stays in the parent. */
		onAttach: () => void;
	}

	let {
		lobby,
		streamId,
		topics,
		feedTopics,
		feedMessages,
		shortIdMaps,
		editedLocally = $bindable({}),
		replyTargets = $bindable<FeedMessage[]>([]),
		onRemoveReply,
		onOpenTopic,
		onAttach,
	}: Props = $props();

	// ── Scroll anchoring (feed-scroll.svelte.ts) ────────────────────────
	// The triple-jump bottom pin, the at-bottom tracker, the MutationObserver
	// / media re-pin effects and the infinite-scroll sentinel live there —
	// created during this component's init so their $effects bind to the
	// component lifecycle. The `lobby` instance never changes, so the
	// init-time capture the compiler warns about is exactly what we want.
	// svelte-ignore state_referenced_locally
	const { scrollFeedToBottom, jumpToItem } = createScrollAnchoring(lobby, () => streamId);

	// Inject the bottom-pin into the shared state — the parent's
	// load/refresh lifecycle (loadFeed/refreshHead/flushPending) calls
	// lobby.scrollToBottom, and this component owns the element it scrolls.
	// Assigned during init (NOT in an $effect): the parent's load effect
	// flushes BEFORE this component's effects would run, so the injection
	// must land during creation. The `lobby` instance never changes, so the
	// init-time capture the compiler warns about is exactly what we want.
	// svelte-ignore state_referenced_locally
	lobby.scrollToBottom = scrollFeedToBottom;

	// ── PINNED ITEMS LOCATE TO THEIR ORIGINAL MESSAGE (2026-11-11) ─────
	// A lobby pinned row must never just "open the conversation": it jumps
	// to the pinned message — interactions.jumpToMessage pages lobby
	// history (bounded) when the row is outside the loaded window and
	// flashes the row; a pin with no message falls back to its topic.
	function openLobbyPin(pin: { message_id?: string | null; topic_id?: string | null }): void {
		if (pin.message_id) {
			interactions.jumpToMessage(pin.message_id);
			return;
		}
		if (pin.topic_id) onOpenTopic(pin.topic_id);
	}

	// ── PINNED BAR: markdown + read-more + unpin (2026-11-16 user ask) ──
	// Every pinned item renders its markdown body (clamped while collapsed)
	// and is unpinnable right from the bar.
	const LONG_PIN_CHARS = 160;
	let expandedPins = $state<Set<string>>(new Set());

	function pinSourceText(pin: { content?: string | null; label?: string | null }): string {
		return pin.content || pin.label || "";
	}

	function pinIsLong(pin: { content?: string | null; label?: string | null }): boolean {
		const text = pinSourceText(pin);
		return text.length > LONG_PIN_CHARS || text.includes("\n");
	}

	function togglePinExpanded(id: string) {
		const next = new Set(expandedPins);
		if (next.has(id)) next.delete(id);
		else next.add(id);
		expandedPins = next;
	}


	// ── Derived rendering data ──────────────────────────────────────────
	const feedGroups = $derived(groupFeedByDay(lobby.items));
	// T1 (2026-10): runs of ≥2 consecutive call_started announcements per
	// day group collapse into one compact row (singles pass through).
	const displayGroups = $derived(
		feedGroups.map((g) => ({ ...g, items: collapseCallAnnounces(g.items) })),
	);

	const pendingCount = $derived(lobby.pendingItems.length);
	const newSinceVisit = $derived(newSinceVisitOf(lobby.items, lobby.lastSeenAt));

	// ── Message grouping (Settings → Appearance → Messages — the SAME
	// preference ChatBox uses; `inline` is the default) ── Consecutive
	// lobby lines from the SAME actor merge into one visual block: the
	// avatar shows on the FIRST line only (`merged`), and `inline` also
	// moves the name there — every line keeps its own trailing meta
	// (time, refs, topic chip, created flag). Runs break at day sections,
	// the unread divider, call-announce runs, activity rows, and any
	// other actor. Pure UI — ids/actions stay per-line.
	const groupingOn = $derived(messageGrouping.mode !== "off");
	const inlineMode = $derived(messageGrouping.mode === "inline");
	// SEPARATE LINES (2026-12 user spec): a single-line Discord-style row —
	// #id · time · name lead cluster, body flowing after it (ChatBox parity).
	const flatMode = $derived(messageGrouping.mode === "off");

	// ── Self vs Other sender colors (2026-12 user ask, ChatMessageMeta
	// parity): name colors follow the Settings → Appearance → Name colors
	// preference via senderNameStyle — ONE helper for every surface. Bots
	// stay muted.
	const senderHueStyleFor = (actorId: string | null | undefined, isOwn: boolean): string | undefined =>
		senderNameStyle(actorId, isOwn);
	const mergedIds = $derived.by(() => {
		const ids = new Set<string>();
		if (!groupingOn) return ids;
		for (const group of displayGroups) {
			let prevActor: string | null = null;
			let prevIsMessage = false;
			for (const item of group.items) {
				if (isCallAnnounceGroup(item)) {
					prevIsMessage = false;
					prevActor = null;
					continue;
				}
				if (item.type !== "message.created") {
					// activity rows render between messages — they break runs
					prevIsMessage = false;
					prevActor = null;
					continue;
				}
				// the unread divider renders ABOVE this row — never merge across it
				const hasUnreadDiv = newSinceVisit.count > 0 && item.id === newSinceVisit.firstId;
				const actorId = item.actor?.id ?? null;
				if (!hasUnreadDiv && prevIsMessage && actorId && actorId === prevActor) {
					ids.add(item.id);
				}
				prevIsMessage = true;
				prevActor = actorId;
			}
		}
		return ids;
	});

	function openJoin(e: MouseEvent, href: string) {
		// Relative ?call= link — route it through the SPA; href stays for middle-click.
		e.preventDefault();
		void goto(href);
	}

	// ── INLINE trailing chips ride the BODY's END (2026-11-05 user report)
	// The topic chip + created flag used to sit in the `.meta-inline` corner
	// cluster — a `flex: none` sibling that carved its width straight out of
	// the body column, so a long topic title shrank the body to ~60%. They
	// now inject AFTER the #shortid (ChatMessageBody `trailingChipsHtml`)
	// and wrap WITH the text; the corner keeps only (edited) + timestamp,
	// so the body column always spans to the timestamp. Same markup the
	// header metas render (255-char slice, lobby ◉ accent) — escaped, since
	// it rides {@html}.
	/** Hover tooltip on a thread chip (2026-12): the Open affordance + the
	 *  FULL thread name — the chip's visible text truncates (255-char slice,
	 *  CSS ellipsis) but the tooltip never does. Shared by all three row
	 *  renderers so the wording stays identical. */
	function openThreadTitle(item: StreamActivityItem): string {
		return `Open : ${item.topic_subject ?? ""}`;
	}

	function inlineTrailingChipsHtml(item: StreamActivityItem): string | null {
		const subject = item.topic_subject ?? "";
		const parts: string[] = [];
		if (subject) {
			const short = subject.slice(0, 255) + (subject.length > 255 ? "…" : "");
			const lobbyCls = item.topic_type === "lobby" ? " lobby-chip" : "";
			parts.push(
				`<span class="tchip topic-chip-inline${lobbyCls}" data-open-topic="${escChipText(item.topic_id)}" title="${escChipText(openThreadTitle(item))}">` +
				`<span class="tid">${escChipText(short)}</span></span>`,
			);
		}
		if (item.is_first_message) parts.push(`<span class="created-flag-inline">✨ created task</span>`);
		return parts.length ? parts.join(" ") : null;
	}

	// ── Cross refs (ChatBox parity) ─────────────────────────────────────
	// Backlinks per loaded message: the replies that >>ref it, shown on the
	// target's top bar; hovering any ref id previews the referenced message.
	const backlinkMap = $derived.by(() => buildBacklinks(feedMessages, shortIdMaps));
	const backlinkChipsMap = $derived.by(() => {
		const out = new Map<string, { ids: string[]; extra: number }>();
		for (const [target, ids] of backlinkMap) {
			const chips = capBacklinks(ids);
			if (chips) out.set(target, chips);
		}
		return out;
	});
	let refPreview = $state<RefPreviewData | null>(null);
	const refHover = createRefHover((data) => (refPreview = data), {
		container: () => lobby.feedEl,
		resolve: (id) => interactions.itemFor(id),
		// a ref may point into an older, unloaded page (or another topic's
		// message quoted here) — fetch the snapshot for the preview only
		fetchMissing: (id) => fetchMessageById(id),
	});
	$effect(() => {
		const container = lobby.feedEl;
		if (!container) return;
		return refHover.attach(container);
	});

	// Reaction picker instances per feed item — keyboard `R` opens the
	// selected one (the interactions class reads this record; bind:this
	// targets stay in the template).
	let reactionRefs: Record<string, { openPicker(): void } | null> = {};
	let pickerOpenById = $state<Record<string, boolean>>({});

	// ── Message interactions (feed-interactions.svelte.ts) ─────────────
	// Stream pins, saved flags, reactions, reply/quote/edit/delete,
	// message selection, the quick-key list and the keyboard consume live
	// in the FeedInteractions class. Props and $bindables flow in through
	// getters so every read happens at call time and stays reactive. The
	// `lobby` instance never changes, so the init-time capture the compiler
	// warns about is exactly what we want.
	// svelte-ignore state_referenced_locally
	const interactions = new FeedInteractions({
		lobby,
		get streamId() {
			return streamId;
		},
		get feedGroups() {
			return feedGroups;
		},
		get feedMessages() {
			return feedMessages;
		},
		get shortIdMaps() {
			return shortIdMaps;
		},
		get editedLocally() {
			return editedLocally;
		},
		set editedLocally(value) {
			editedLocally = value;
		},
		get replyTargets() {
			return replyTargets;
		},
		set replyTargets(value) {
			replyTargets = value;
		},
		get reactionRefs() {
			return reactionRefs;
		},
		get onOpenTopic() {
			return onOpenTopic;
		},
		get onAttach() {
			return onAttach;
		},
		openProfileById(id, nameHint, anchor) {
			profileCard.open({ id, name: nameHint }, anchor, { streamId });
		},
	});

	// Pins load once per stream — the same cadence the parent's WS
	// registration effect used to drive (loadLobbyPins re-runs when
	// streamId changes; toggles reload via loadLobbyPins itself).
	$effect(() => {
		void interactions.loadLobbyPins();
	});

	// Routed through the central keyboard router (keyboard-mode.svelte.ts)
	// instead of private window listeners — staged Esc, priority dispatch.
	// The registration stays in the component (id/priority/zone contract,
	// consume delegated to the interactions class).
	// ⚠ registered inside $effect so the surface UNREGISTERS when the
	// lobby unmounts (view switch / route change) — a top-level
	// registration leaked a stale consume that ate keys everywhere.
	$effect(() => {
		const unregisterKeyboard = registerKeyboardSurface({
			id: "stream-lobby",
			priority: 10,
			onEscapeStage: () => {
				// Stage 1 — cancel the nearest editing state before blurring.
				if (interactions.editingItemId) {
					interactions.editingItemId = null;
					return true;
				}
				return false;
			},
			consume: (e) => interactions.consume(e),
		});
		return () => unregisterKeyboard();
	});

	/** Select a message row — also reached from LobbyComposer (ArrowUp from
	 *  the composer's first line selects the newest message) and from the
	 *  parent via bind:this (feedApi.selectMessage). */
	export function selectMessage(id: string | null) {
		interactions.selectMessage(id);
	}

	/** The unread-run summary — the TOOLBAR renders its compact pill; the
	 *  big banner row is gone (2026-12 user ask: "this can fit into there"). */
	export function unreadSummary() {
		return newSinceVisit;
	}

	/** Jump to the first unread item (the pill's click). */
	export function jumpToFirstUnread() {
		if (newSinceVisit.firstId) jumpToItem(newSinceVisit.firstId);
	}
</script>

{#snippet lobbyAnnounceRow(group: CallAnnounceGroup<StreamActivityItem>)}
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
		<span class="ca-time">{fmtTime(group.last.created_at)}</span>
	</div>
{/snippet}

<div class="lobby-body">
	<div class="feed" bind:this={lobby.feedEl} onclick={interactions.handleFeedClick}>
		{#if lobby.loading}
			<div class="feed-loading">
				{#each Array(6) as _, i (i)}
					<div class="skel">
						<div class="skel-av"></div>
						<div class="skel-lines">
							<div class="skel-line w60"></div>
							<div class="skel-line w90"></div>
						</div>
					</div>
				{/each}
			</div>
		{:else if lobby.loadError}
			<EmptyState icon="⚠️" title={lobby.loadError}>
				<button class="retry-btn" onclick={() => lobby.loadFeed(streamId, lobby.typesParam)}>Retry</button>
			</EmptyState>
		{:else if lobby.items.length === 0}
			<EmptyState
				icon="👁"
				title="All quiet in this stream"
				subtitle={lobby.narrowTopicId
					? "No activity in this topic yet — messages and status changes will appear here live."
					: !lobby.allOn
						? "Every activity type is filtered out — turn a chip back on."
						: "Open any topic and start chatting — every message, status flip and sprint change across the stream lands in this lobby live."}
			/>
		{:else}
			{#if lobby.hasMore || lobby.loadingMore}
				<!-- chat-like order: older pages load at the TOP -->
				<div class="load-more-sentinel">
					{#if lobby.loadingMore}
						<span class="load-more-text">Loading more activity…</span>
					{:else}
						<button class="load-more-btn" onclick={() => lobby.loadMore(streamId, lobby.typesParam)}>
							Load earlier activity ({lobby.items.length} of {lobby.total})
						</button>
					{/if}
				</div>
			{/if}
			<!-- The standalone unread banner moved into the TOOLBAR as a compact
			     pill (2026-12: "this can fit into there") — the feed keeps only
			     the in-stream divider (newSinceVisit.firstId marker above). -->
			{#if interactions.lobbyMessagePins.length > 0}
				<div class="lobby-pinned" data-testid="lobby-pinned">
					<div class="lobby-pinned-head">
						<i class="ph ph-push-pin-fill"></i>
						{interactions.lobbyMessagePins.length} pinned
					</div>
					{#each interactions.lobbyMessagePins as pin (pin.id)}
						{@const pinTopic = topics.find((t) => t.id === pin.topic_id) ?? feedTopics.find((ft) => ft.id === pin.topic_id)}
						{@const long = pinIsLong(pin)}
						<div class="lobby-pinned-row">
							<!-- Jump/open affordance stays its own button — never
							     nested inside another button. -->
							<button
								class="lobby-pinned-main"
								onclick={() => openLobbyPin(pin)}
								title="Jump to the original message"
							>
								<span class="lobby-pinned-topic">{pinTopic?.subject ?? "Message"}</span>
								{#if pinSourceText(pin)}
									<span
										class="lobby-pinned-md"
										class:clamped={long && !expandedPins.has(pin.id)}
									>
										<MarkdownRenderer content={pinSourceText(pin)} class="lobby-pinned-md-body" />
									</span>
								{/if}
								<span class="lobby-pinned-jump">Jump <i class="ph ph-arrow-bend-up-left"></i></span>
							</button>
							{#if long}
								<button
									class="lobby-pinned-more"
									onclick={() => togglePinExpanded(pin.id)}
									title={expandedPins.has(pin.id) ? "Show less" : "Show the full pinned item"}
								>
									{expandedPins.has(pin.id) ? "Show less" : "Read more"}
								</button>
							{/if}
							<button
								class="lobby-pinned-unpin"
								data-testid="lobby-pin-unpin"
								onclick={() => interactions.unpinLobbyPin(pin)}
								title="Unpin"
								aria-label="Unpin pinned item"
							>
								<i class="ph ph-x"></i>
							</button>
						</div>
					{/each}
				</div>
			{/if}
			<!-- Shared row fragments (declared at template top level so they
			     are plain lexical scope, NOT props): the >>replyRefs that
			     ride NEXT TO THE BODY beside the #shortid (2026-10-31 user
			     report — a replying ID belongs beside the msg shortid, not
			     at the timestamp corner), the backlink/edited chip set, and
			     the body+#shortid row — used by BOTH merge layouts. -->
			{#snippet lobbyReplyRefs(item: StreamActivityItem)}
				{#each splitReplyRefs(item.content ?? "").refs as ref (ref)}
					<button
						type="button"
						class="msg-backlink reply-ref"
						data-target-id={shortIdMaps.byShort.get(ref) ?? null}
						title="Jump to the replied-to message"
					>&gt;&gt;{ref}</button>
				{/each}
			{/snippet}
			{#snippet lobbyEditedBadge(item: StreamActivityItem)}
				{#if editedLocally[item.id]}
					<span class="edited-badge">(edited)</span>
				{/if}
			{/snippet}
			{#snippet lobbyBodyRow(item: StreamActivityItem, withRefs: boolean)}
				{@const inlineChips = backlinkChipsMap.get(item.id) ?? null}
				<div class="classic-body" class:id-inline={inlineMode}>
					{#if interactions.editingItemId === item.id}
						<EditMessageComposer
							initial={item.content ?? ""}
							replyMessages={() => feedMessages}
							replyMaps={() => shortIdMaps}
							onsave={(content) => {
								const m = interactions.itemFor(item.id);
								if (m) void interactions.saveEdit(m, content);
							}}
							oncancel={() => (interactions.editingItemId = null)}
						/>
					{:else}
						<ChatMessageBody
							content={splitReplyRefs(item.content ?? "").body}
							attachments={item.attachments}
							maps={shortIdMaps}
							onreply={() => { const m = interactions.itemFor(item.id); if (m) interactions.startReply(m); }}
							selfId={inlineMode ? { full: item.id, short: shortIdOf(shortIdMaps, item.id) } : null}
							onSelfIdClick={() => { const m = interactions.itemFor(item.id); if (m) interactions.startReply(m); }}
							leadingChipsHtml={flatMode
								? buildFlatLeadingMeta({
										id: item.id,
										senderId: item.actor?.id,
										senderName: item.actor?.name,
										createdAt: item.created_at,
										isBot: isBotItem(item),
										isOwn: isOwnItem(item),
										maps: shortIdMaps,
										refs: splitReplyRefs(item.content ?? "").refs,
										backlinkIds: backlinkChipsMap.get(item.id)?.ids ?? null,
									})
								: inlineMode ? buildLeadingRefHtml(shortIdMaps, splitReplyRefs(item.content ?? "").refs, inlineChips ? inlineChips.ids : null) : null}
							trailingChipsHtml={flatMode || inlineMode ? inlineTrailingChipsHtml(item) : null}
							onTopicOpen={inlineMode || flatMode ? () => onOpenTopic(item.topic_id) : undefined}
							onSenderClick={(e) => profileCard.open(item.actor as any, e.currentTarget as HTMLElement, { streamId })}
						/>
					{/if}
				</div>
				{#if !inlineMode && !flatMode}
				{#if withRefs}{@render lobbyReplyRefs(item)}{/if}
				{@const rowChips = backlinkChipsMap.get(item.id) ?? null}
				{#if rowChips}
					<!-- Backlinks ride the BODY ROW too (2026-11-02 user report:
					     a >>backlink in the header while >>refs sat beside the id
					     read as the same chip in two different places). -->
					<span class="msg-backlinks">
						{#each rowChips.ids as rid (rid)}
							<button
								type="button"
								class="msg-backlink"
								data-target-id={rid}
								title="Jump to reply #{shortIdOf(shortIdMaps, rid)}"
							>&gt;&gt;{shortIdOf(shortIdMaps, rid)}</button>
						{/each}
						{#if rowChips.extra > 0}
							<span class="msg-backlink-extra" title="{rowChips.extra} more replies">+{rowChips.extra}</span>
						{/if}
					</span>
				{/if}
				{/if}
				{#if !inlineMode && !flatMode}
					<button
						type="button"
						class="msg-short-id"
						title="Reply to #{shortIdOf(shortIdMaps, item.id)}"
						data-self-id={item.id}
						onclick={() => { const m = interactions.itemFor(item.id); if (m) interactions.startReply(m); }}
					>#{shortIdOf(shortIdMaps, item.id)}</button>
				{/if}
			{/snippet}
			{#each displayGroups as group (group.label)}
				<!-- Hover = full ISO datetime where this day section starts (date-chip contract) -->
				<div class="day-div" title={isoChipTitle(group.iso)}>{group.label}</div>
				{#each group.items as item, i (item.id)}
					{#if newSinceVisit.count > 0 && item.id === newSinceVisit.firstId}
						<div class="unread-div">
							{newSinceVisit.count} new since your last visit
						</div>
					{/if}
					{#if isCallAnnounceGroup(item)}
						{@render lobbyAnnounceRow(item)}
					{:else if item.type === "message.created"}
						<!-- ChatBox-parity chat row (same look & interactions as
						     the topic view; lobby extras: topic chip + Open) -->
						<div
							class="message"
							class:bot={isBotItem(item)}
							class:selected={interactions.selectedMessageId === item.id}
							class:flash={interactions.flashId === item.id}
							class:kbsel={interactions.kbIndex === interactions.kbItems.indexOf(item)}
							class:merged={mergedIds.has(item.id)}
							data-kb-row
							data-kb-index={interactions.kbItems.indexOf(item)}
							data-message-id={item.id}
						>
							<!-- SEPARATE LINES (off) hides the avatar column
							     ENTIRELY (2026-12 user ask, ChatBox parity): every
							     line carries its own full header, so the repeated
							     icon read as noise. The merge levels keep the
							     column: run starts show the icon, merged rows keep
							     the empty spacer so text stays aligned. -->
							{#if groupingOn}
								<div class="message-avatar">
									{#if !mergedIds.has(item.id)}
										{#if isBotItem(item)}
											<SprintyAvatar size={36} title="Sprinty — system bot" />
										{:else}
											<button
												type="button"
												class="avatar-profile-btn"
												title="View profile"
												onclick={(e) => profileCard.open(item.actor as any, e.currentTarget as HTMLElement, { streamId })}
											>
												<UserAvatar name={item.actor?.name} avatarUrl={item.actor?.avatar_url} size={36} title={item.actor?.name || undefined} colorKey={item.actor?.id} profileUser={item.actor as any} profileCtx={{ streamId }} />
											</button>
										{/if}
									{/if}
								</div>
							{/if}
							<div class="message-content-wrapper">
								{#if !isBotItem(item)}
									<div class="msg-actions" class:show={interactions.selectedMessageId === item.id} class:picker-open={!!pickerOpenById[item.id]}>
										{#if interactions.editingItemId !== item.id}
											<ReactionActions
												bind:this={reactionRefs[item.id]}
													onPickerOpenChange={(open) => (pickerOpenById[item.id] = open)}
												message={{ id: item.id, reactions: itemReactionsOf(item) }}
												currentUserId={currentUserId}
												ontoggle={(emoji) => interactions.toggleLobbyReaction(item, emoji)}
												pinned={interactions.isLobbyPinned(item)}
												saved={!!interactions.lobbySaved[item.id]}
												onpin={() => interactions.toggleLobbyPin(item)}
												onsave={() => interactions.toggleLobbySave(item)}
											/>
											<button class="msg-action" title="Reply (r)" onclick={() => { const m = interactions.itemFor(item.id); if (m) interactions.startReply(m); }}>
												<i class="ph ph-arrow-bend-up-left"></i>
											</button>
											<!-- Copy source: the RAW markdown (item.content) to the clipboard -->
											<CopySourceButton source={item.content ?? ""} />
											{#if isOwnItem(item)}
												<button class="msg-action" title="Edit message (e)" onclick={() => (interactions.editingItemId = item.id)}>
													<i class="ph ph-pencil-simple"></i>
												</button>
												<button class="msg-action danger" title="Delete message (d)" onclick={() => { const m = interactions.itemFor(item.id); if (m) void interactions.askDeleteMessage(m); }}>
													<i class="ph ph-trash"></i>
												</button>
											{/if}
										{/if}
										<button
											class="msg-action"
											title={interactions.isLobbyPinned(item) ? "Unpin from lobby" : "Pin to lobby top"}
											onclick={() => interactions.toggleLobbyPin(item)}
										>
											<i class="ph ph-push-pin"></i>
										</button>
										<button class="msg-action" title={openThreadTitle(item)} onclick={() => onOpenTopic(item.topic_id)}>
											<i class="ph ph-arrow-up-right"></i>
										</button>
									</div>
								{:else}
									<div class="msg-actions" class:show={interactions.selectedMessageId === item.id} class:picker-open={!!pickerOpenById[item.id]}>
										<ReactionActions
											bind:this={reactionRefs[item.id]}
											onPickerOpenChange={(open) => (pickerOpenById[item.id] = open)}
											message={{ id: item.id, reactions: itemReactionsOf(item) }}
											currentUserId={currentUserId}
											ontoggle={(emoji) => interactions.toggleLobbyReaction(item, emoji)}
											pinned={interactions.isLobbyPinned(item)}
											saved={!!interactions.lobbySaved[item.id]}
											onpin={() => interactions.toggleLobbyPin(item)}
											onsave={() => interactions.toggleLobbySave(item)}
										/>
										<button class="msg-action" title="Reply (r)" onclick={() => { const m = interactions.itemFor(item.id); if (m) interactions.startReply(m); }}>
											<i class="ph ph-arrow-bend-up-left"></i>
										</button>
										<!-- Copy source: the RAW markdown (item.content) to the clipboard -->
										<CopySourceButton source={item.content ?? ""} />
										<button
											class="msg-action"
											title={interactions.isLobbyPinned(item) ? "Unpin from lobby" : "Pin to lobby top"}
											onclick={() => interactions.toggleLobbyPin(item)}
										>
											<i class="ph ph-push-pin"></i>
										</button>
										<button class="msg-action" title={openThreadTitle(item)} onclick={() => onOpenTopic(item.topic_id)}>
											<i class="ph ph-arrow-up-right"></i>
										</button>
									</div>
								{/if}
								{#if inlineMode}
									<!-- INLINE META (deep merge): the name shows once per
									     run — this header renders on the run START only;
									     every line carries its own trailing meta in the
									     body row's right column — since 2026-11-05 that
									     is (edited) + the TIMESTAMP (always right-most):
									     the topic chip + created flag ride the body's
									     END so a long title can't shrink the body.
									     Actions/reactions stay per-line. -->
									{#if !mergedIds.has(item.id)}
										<div class="message-meta">
											{#if isBotItem(item)}
												<span class="message-sender bot-name">{item.actor?.name ?? "Sprinty"}</span>
												<span class="bot-badge" title="Automated system message">BOT</span>
											{:else}
												<span class="message-sender" class:own-sender={isOwnItem(item)} style={senderHueStyleFor(item.actor?.id, isOwnItem(item))}>{item.actor?.name || "Someone"}</span>
											{/if}
										</div>
									{/if}
								{:else if mergedIds.has(item.id)}
									<!-- MERGED level: full header meta per line, but the
									     >>refs ride the body row (after the message,
									     beside the #shortid). -->
									<div class="message-meta">
										{#if isBotItem(item)}
											<span class="message-sender bot-name">{item.actor?.name ?? "Sprinty"}</span>
											<span class="bot-badge" title="Automated system message">BOT</span>
										{:else}
											<span class="message-sender" class:own-sender={isOwnItem(item)} style={senderHueStyleFor(item.actor?.id, isOwnItem(item))}>{item.actor?.name || "Someone"}</span>
										{/if}
										<span class="message-time" title={isoChipTitle(item.created_at)}>{fmtTime(item.created_at)}</span>
										{@render lobbyEditedBadge(item)}
										<button
											class="tchip"
											class:lobby-chip={item.topic_type === "lobby"}
											onclick={() => onOpenTopic(item.topic_id)}
											title={openThreadTitle(item)}
										>
											<span class="tid">{item.topic_subject.slice(0, 255)}{item.topic_subject.length > 255 ? "…" : ""}</span>
										</button>
										{#if item.is_first_message}
											<span class="created-flag">✨ created task</span>
										{/if}
									</div>
								{:else if flatMode}
									<!-- SINGLE-LINE (Separate lines, 2026-12 user ask):
									     meta INJECTED INTO THE TEXT FLOW via
									     lobbyBodyRow's leadingChipsHtml — wraps return
									     to the left edge naturally. -->
									{@render lobbyBodyRow(item, false)}
								{:else}
									<!-- MERGED level header (run STARTS land here too —
									     the continuations take the
									     `{:else if mergedIds.has(...)}` branch above):
									     full header meta, topic chip + created flag
									     included (as the old catch-all else rendered
									     for merged run-starts). -->
									<div class="message-meta">
										{#if isBotItem(item)}
											<span class="message-sender bot-name">{item.actor?.name ?? "Sprinty"}</span>
											<span class="bot-badge" title="Automated system message">BOT</span>
										{:else}
											<span class="message-sender" class:own-sender={isOwnItem(item)} style={senderHueStyleFor(item.actor?.id, isOwnItem(item))}>{item.actor?.name || "Someone"}</span>
										{/if}
										<span class="message-time" title={isoChipTitle(item.created_at)}>{fmtTime(item.created_at)}</span>
										{@render lobbyEditedBadge(item)}
										<button
											class="tchip"
											class:lobby-chip={item.topic_type === "lobby"}
											onclick={() => onOpenTopic(item.topic_id)}
											title={openThreadTitle(item)}
										>
											<span class="tid">{item.topic_subject.slice(0, 255)}{item.topic_subject.length > 255 ? "…" : ""}</span>
										</button>
										{#if item.is_first_message}
											<span class="created-flag">✨ created task</span>
										{/if}
									</div>
								{/if}
								{#if !flatMode}
								<!-- #shortid NEXT TO THE BODY (2026-10-31, ChatBox
								     parity): the reply affordance hugs the body's end,
								     clear of the action strip's meta corner. In the
								     inline level the trailing per-line meta joins it
								     here as the row's right column; since 2026-11-05
								     the topic chip + created flag ride the body's END
								     too (trailingChipsHtml) and the corner keeps only
								     (edited) + the timestamp — always right-most. -->
								<div class="classic-body-row">
									{@render lobbyBodyRow(item, inlineMode ? false : mergedIds.has(item.id))}
									{#if inlineMode}
										<!-- Trailing corner (2026-11-05): ONLY (edited) + the
										     timestamp — the topic chip + created flag ride
										     the BODY's END (trailingChipsHtml) so a long
										     topic title wraps with the text instead of
										     shrinking the body column; the body spans to
										     the timestamp. -->
										<div class="message-meta meta-inline">
											{@render lobbyEditedBadge(item)}
											<span class="message-time" title={isoChipTitle(item.created_at)}>{fmtTime(item.created_at)}</span>
										</div>
									{/if}
								</div>
								{/if}
								{#if item.type === "message.created"}
								<!-- Chips only render when reactions exist (no gap row);
								     action buttons live in the strip via ReactionActions -->
								<ReactionBar
									message={{
										id: item.id,
										reactions: itemReactionsOf(item),
									} as any}
									currentUserId={currentUserId}
									ontoggle={(emoji) => interactions.toggleLobbyReaction(item, emoji)}
								/>
							{/if}
							</div>
						</div>
					{:else}
						<LobbyActivityRow
							item={item}
							onOpenTopic={onOpenTopic}
						/>
					{/if}
				{/each}
			{/each}
		{/if}
	</div>

	<!-- New-activity pill (paused or scrolled away) — newest lands at the
	     bottom in chat-like order, so the pill jumps DOWN to latest -->
	{#if pendingCount > 0}
		<button class="new-pill" onclick={() => lobby.flushPending()}>
			↓ {pendingCount} new — jump to latest
		</button>
	{/if}
	</div>

	<!-- Hover overview for >>refs / backlink chips / #shortids -->
	<RefPreviewPopup data={refPreview} maps={shortIdMaps} />

	<!-- User profile card is mounted ONCE in the (dashboard) layout -->


<style>
	.lobby-unread-banner {
		display: flex;
		align-items: center;
		gap: 6px;
		margin: 0 16px 10px;
		padding: 8px 12px;
		background: var(--accent-dim);
		border: 1px solid var(--accent);
		border-radius: 8px;
		color: var(--accent);
		font-size: 11px;
		font-weight: 600;
		cursor: pointer;
		text-align: left;
	}
	.lobby-pinned {
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		background: var(--bg-elevated);
		margin: 0 16px 10px;
		overflow: hidden;
	}

	/* Profile-card trigger (2026-12) — same reset as ChatBox. */
	.avatar-profile-btn {
		background: none;
		border: none;
		padding: 0;
		margin: 0;
		cursor: pointer;
		display: block;
		line-height: 0;
		border-radius: var(--rounded-full);
	}
	.lobby-pinned-head {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 8px 12px 6px;
		font-size: 10px;
		font-weight: 600;
		color: var(--text-tertiary);
		text-transform: uppercase;
		letter-spacing: 0.04em;
	}
	.lobby-pinned-row {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		padding: 4px 6px 4px 12px;
		border-top: 1px solid var(--border-subtle);
		color: var(--text-primary);
		font-size: 11px;
	}
	.lobby-pinned-row:hover {
		background: var(--bg-highlight);
	}
	.lobby-pinned-main {
		display: flex;
		align-items: baseline;
		gap: 10px;
		flex: 1;
		min-width: 0;
		background: transparent;
		border: none;
		color: inherit;
		font: inherit;
		padding: 4px 0;
		cursor: pointer;
		text-align: left;
	}
	.lobby-pinned-topic {
		font-weight: 600;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		flex-shrink: 0;
		max-width: 40%;
	}
	.lobby-pinned-md {
		flex: 1;
		min-width: 0;
		overflow: hidden;
	}
	.lobby-pinned-md.clamped {
		max-height: 4.6em;
		overflow: hidden;
	}
	.lobby-pinned-md :global(.lobby-pinned-md-body) {
		display: block;
	}
	.lobby-pinned-md :global(.lobby-pinned-md-body p) {
		margin: 0 0 2px;
	}
	.lobby-pinned-md :global(.lobby-pinned-md-body p:last-child) {
		margin-bottom: 0;
	}
	.lobby-pinned-more {
		background: transparent;
		border: none;
		color: var(--accent);
		font-size: 10.5px;
		font-weight: 600;
		padding: 4px 2px;
		cursor: pointer;
		flex-shrink: 0;
		align-self: flex-end;
		white-space: nowrap;
	}
	.lobby-pinned-more:hover { text-decoration: underline; }
	.lobby-pinned-unpin {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		font-size: 11px;
		padding: 3px 4px;
		cursor: pointer;
		flex-shrink: 0;
		border-radius: 4px;
	}
	.lobby-pinned-unpin:hover {
		color: var(--danger, #e5484d);
		background: var(--bg-highlight);
	}
	.lobby-pinned-jump {
		color: var(--accent);
		font-size: 10px;
		flex-shrink: 0;
	}
	.feed {
		flex: 1;
		overflow-y: auto;
		overflow-x: hidden;
		/* The bottom reserve tracks the floating composer's REAL height
		   (--sf-composer-h, published by chat/composer-reserve.ts) — a
		   fixed pad let the typing pill / reply banner / staged chips grow
		   the bottom-anchored overlay over the newest feed rows. The floor
		   is the old static 130px (base layout byte-identical). */
		padding: 4px 16px max(130px, calc(var(--sf-composer-h, 0px) + 33px));
	}
	:global(.lobby.compact) .feed {
		padding-inline: max(16px, calc((100% - 880px) / 2));
	}
	.day-div {
		display: flex;
		align-items: center;
		gap: 10px;
		margin: 12px 0 8px;
		color: var(--text-tertiary);
		font-size: 9px;
		letter-spacing: 0.1em;
		font-weight: 700;
	}
	.day-div::before,
	.day-div::after {
		content: "";
		flex: 1;
		height: 1px;
		background: var(--border-subtle);
	}
	/* ── T1: collapsed call-announcement run row (chat-message-list parity) ── */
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
	.call-announce-row .ca-body {
		flex: 1;
		min-width: 0;
		display: flex;
		align-items: center;
		gap: 6px;
		color: var(--text-primary);
		overflow: hidden;
		white-space: nowrap;
	}
	.call-announce-row .ca-room {
		color: var(--text-secondary);
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.call-announce-row .ca-count {
		flex-shrink: 0;
		font-size: 10px;
		color: var(--text-tertiary);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 0 6px;
	}
	.call-announce-row .ca-join {
		flex-shrink: 0;
		color: var(--accent);
		font-weight: 600;
		text-decoration: none;
		white-space: nowrap;
	}
	.call-announce-row .ca-join:hover {
		text-decoration: underline;
	}
	.call-announce-row .ca-time {
		flex-shrink: 0;
		font-size: 10px;
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
	}
	.unread-div {
		display: flex;
		align-items: center;
		gap: 10px;
		margin: 10px 0;
		color: var(--accent);
		font-size: 9.5px;
		font-weight: 700;
	}
	.unread-div::before,
	.unread-div::after {
		content: "";
		flex: 1;
		height: 1px;
		background: rgba(110, 86, 207, 0.3);
	}
	/* .fi/.sys-ic/.fi-head/.pill/.fi-open row styles moved to
	   LobbyActivityRow.svelte (Svelte scopes styles per component — a
	   parent's selectors never reach child markup). .created-flag and
	   .tchip remain: the message rows use them too. */
	.created-flag {
		font-size: 10px;
		color: var(--tag-text-accent);
		background: var(--accent-dim);
		border-radius: 5px;
		padding: 1px 7px;
		font-weight: 700;
	}
	.tchip {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 9.5px;
		cursor: pointer;
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
		border-radius: 6px;
		padding: 2px 7px;
		white-space: nowrap;
		max-width: 640px;
		overflow: hidden;
		text-overflow: ellipsis;
		transition: border-color 0.15s, color 0.15s;
	}
	.tchip:hover {
		border-color: var(--border-focus);
		color: var(--tag-text-accent);
	}
	.tchip.lobby-chip {
		border-color: color-mix(in srgb, var(--accent) 45%, transparent);
		color: var(--tag-text-accent);
	}
	.tchip.lobby-chip .tid::before {
		content: "\25C9 ";
	}
	.new-pill {
		/* ABOVE the floating composer's REAL height (composer-reserve publishes
		   --sf-composer-h on .lobby) — the static 104px used to park the pill
		   INSIDE the compose box whenever banners/chips/expand grew it. Same
		   formula the feed's bottom padding uses, + a clear gap. */
		position: absolute;
		bottom: max(130px, calc(var(--sf-composer-h, 0px) + 44px));
		left: 50%;
		transform: translateX(-50%);
		display: inline-flex;
		align-items: center;
		gap: 8px;
		background: var(--accent);
		color: var(--text-inverse);
		font-size: 10.5px;
		font-weight: 700;
		border-radius: 999px;
		padding: 7px 15px;
		cursor: pointer;
		box-shadow: 0 8px 24px rgba(0, 0, 0, 0.5);
		z-index: 60;
	}
	.lobby-body {
		flex: 1;
		display: flex;
		min-height: 0;
		position: relative;
	}
	.feed-loading {
		padding: 8px 0;
	}
	.skel {
		display: flex;
		gap: 11px;
		padding: 10px;
	}
	.skel-av {
		width: 30px;
		height: 30px;
		border-radius: 7px;
		background: var(--bg-highlight);
		animation: pulse 1.4s ease-in-out infinite;
	}
	.skel-lines {
		flex: 1;
		padding-top: 4px;
	}
	.skel-line {
		height: 9px;
		border-radius: 4px;
		background: var(--bg-highlight);
		margin-bottom: 8px;
		animation: pulse 1.4s ease-in-out infinite;
	}
	.skel-line.w60 {
		width: 60%;
	}
	.skel-line.w90 {
		width: 90%;
	}
	@keyframes pulse {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.45;
		}
	}
	@media (prefers-reduced-motion: reduce) {
		.skel-av,
		.skel-line {
			animation: none;
		}
	}
	.retry-btn {
		margin-top: 12px;
		font-size: 11px;
		background: transparent;
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
		border-radius: 6px;
		padding: 6px 14px;
		cursor: pointer;
	}
	.retry-btn:hover {
		color: var(--text-primary);
		border-color: var(--border-focus);
	}
	.load-more-sentinel {
		display: flex;
		justify-content: center;
		padding: 14px 0 6px;
	}
	.load-more-text {
		font-size: 10px;
		color: var(--text-tertiary);
	}
	.load-more-btn {
		background: transparent;
		border: 1px solid var(--border-default);
		border-radius: 6px;
		color: var(--text-secondary);
		font-size: 11px;
		padding: 6px 14px;
		cursor: pointer;
		transition: all 0.15s;
	}
	.load-more-btn:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}
	.feed .message {
		display: flex;
		gap: 12px;
		border-radius: 8px;
		padding: 3px 8px;
		transition: background 0.1s;
		position: relative;
	}

	.feed .message:hover {
		background: var(--bg-surface);
	}

	.feed .message.bot {
		/* bots DEMOTE — neutral rail instead of accent (matches ChatBox) */
		border-left: 3px solid var(--border-default);
		border-radius: 4px 8px 8px 4px;
		padding: 5px 10px 5px 9px;
	}

	.feed .message.bot .message-avatar {
		background: transparent;
		border-radius: 50%;
		width: 30px;
		height: 30px;
		padding: 0;
	}

	.feed .message-avatar {
		width: 30px;
		height: 30px;
		border-radius: 6px;
		background: transparent; /* accent backdrop disabled: it haloed avatar artwork (user report) */
		display: flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
		font-size: 12px;
		font-weight: 600;
		color: white;
	}

	.feed .message.bot .message-avatar {
		width: 30px;
		height: 30px;
	}

	.feed .message-content-wrapper {
		flex: 1;
		min-width: 0;
	}

	/* ── Message grouping (shared preference, default `inline`) ── Merged
	   rows: the avatar shows on the run START only; the empty spacer keeps
	   the text column but must NOT hold its 30px height (that read as an
	   ~11px dead seam between grouped lines). Rows carry 3px vertical
	   padding and the list has no gap, so the seam pulls 5px. */
	.feed .message.merged {
		margin-top: -5px;
	}
	.feed .message.merged .message-avatar,
	.feed .message.bot.merged .message-avatar {
		height: 0;
		min-height: 0;
	}
	/* inline level: the trailing per-line meta is the body row's right
	   column (the timestamp is the only clickable-free meta there) */
	.feed .classic-body-row .message-meta.meta-inline {
		margin-bottom: 0;
		margin-left: auto;
	}

	.feed .message-meta {
		display: flex;
		align-items: baseline;
		gap: 8px;
		margin-bottom: 2px;
		flex-wrap: wrap;
	}

	/* #shortid NEXT TO THE BODY (2026-10-31, ChatBox parity): the body
	   shrink-wraps so the reply id hugs its END, clear of the action
	   strip's meta corner; editors stretch back to the full row. */
	.feed .classic-body-row {
		display: flex;
		align-items: flex-end;
		gap: 8px;
		/* NO flex-wrap: a wrapping body used to push the #shortid and the
		   timestamp onto their own extra row (2026-11-02 user report).
		   The body shrinks instead (flex: 0 1 auto + min-width: 0) so the
		   meta always fits beside its last line — a bottom-right gutter
		   on multi-line messages, unchanged inline flow on short ones.
		   (2026-11-05: the corner carries ONLY (edited) + timestamp — the
		   topic chip + created flag moved INTO the body flow, so this
		   reserved gutter stays timestamp-wide no matter how long the
		   topic title is and the body column spans to the timestamp.) */
	}
	.feed .classic-body {
		flex: 0 1 auto;
		min-width: 0;
	}
	.feed .classic-body-row > .msg-short-id {
		flex: none;
	}
	.feed .classic-body:has(.edit-composer) {
		flex: 1 1 100%;
	}
	/* the id/time metas keep their natural width — only the BODY shrinks
	   (a squeezed time wrapped internally; 2026-11-02, no-wrap rows) */
	.feed .classic-body-row .message-meta {
		flex: none;
	}

	.feed .message-sender {
		font-weight: 600;
		font-size: 12.5px;
		color: var(--text-primary);
	}

	/* MY OWN name (2026-12 user ask, ChatMessageMeta parity): accent —
	   everyone else carries their deterministic per-id hue (inline style). */
	.feed .message-sender.own-sender {
		color: var(--accent);
	}

	.feed .bot-name {
		color: var(--text-secondary) !important;
	}

	.feed .bot-badge {
		font-size: 9px;
		font-weight: 600;
		letter-spacing: 0.06em;
		color: var(--text-tertiary);
		background: transparent;
		border: 1px solid var(--border-default);
		border-radius: 4px;
		padding: 0.5px 5px;
		line-height: 1.5;
		text-transform: uppercase;
	}

	.feed .message-time {
		font-size: 11px;
		font-weight: 400;
		color: var(--text-tertiary);
	}

	.feed .msg-short-id {
		font-family: var(--font-mono, monospace);
		font-size: 9.5px;
		color: var(--text-tertiary);
		opacity: 0.75;
		cursor: pointer;
		border: none;
		background: none;
		padding: 0;
	}

	.feed .msg-short-id:hover {
		opacity: 1;
		color: var(--accent);
		text-decoration: underline;
	}

	/* backlink chip row (cross refs to the replies of this message) */
	.feed .msg-backlinks {
		display: inline-flex;
		align-items: baseline;
		gap: 6px;
		flex-wrap: wrap;
	}
	.feed .msg-backlink {
		background: none;
		border: none;
		padding: 0;
		font: inherit;
		font-family: var(--font-mono, monospace);
		font-size: 9.5px;
		font-weight: 600;
		color: var(--accent);
		opacity: 0.8;
		text-decoration: none;
		cursor: pointer;
	}
	.feed .msg-backlink:hover {
		opacity: 1;
		text-decoration: underline;
	}
	.feed .msg-backlink-extra {
		font-size: 9px;
		color: var(--text-tertiary);
	}

	.feed .edited-badge {
		font-size: 9.5px;
		color: var(--text-tertiary);
		font-style: italic;
	}

	/* topic chip + created flag live in the meta row (lobby extras) */
	.feed .message-meta .tchip {
		position: static;
		display: inline-flex;
	}

	.feed .message.flash {
		animation: lobby-msg-flash 1.3s ease-out;
	}

	@keyframes lobby-msg-flash {
		0% { background: var(--accent-dim); box-shadow: inset 2px 0 0 var(--accent); }
		100% { background: transparent; }
	}

	.feed .message.selected {
		background: var(--accent-subtle);
		box-shadow:
			inset 2px 0 0 var(--accent),
			0 0 0 1px var(--accent-dim);
		border-radius: 8px;
	}

	.feed .message.selected .msg-actions {
		opacity: 1;
		pointer-events: auto;
	}

	/* Hover/keyboard action strip: reply · edit · delete · open */
	.feed .msg-actions {
		position: absolute;
		top: 2px; /* inside the row — a strip above the top edge faded out mid-click */
		right: 8px;
		display: flex;
		gap: 2px;
		opacity: 0;
		pointer-events: none;
		transition: opacity 0.15s;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		padding: 2px;
		box-shadow: var(--shadow-sm);
		z-index: 2;
	}

	.feed .message:hover .msg-actions,
	.feed .msg-actions:focus-within {
		opacity: 1;
		pointer-events: auto;
	}

	.feed .msg-action {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		width: 22px;
		height: 22px;
		display: grid;
		place-items: center;
		cursor: pointer;
		font-size: 12px;
		border-radius: 4px;
		transition: background 0.15s, color 0.15s;
	}

	.feed .msg-action:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.feed .msg-action.danger:hover {
		background: rgba(244, 63, 94, 0.15);
		color: #f43f5e;
	}

	/* ── Mobile (≤767px) ─────────────────────────────────────────────────
	   Tighter gutters, 40px action buttons. #short-ids are desktop
   quick-ref chrome — hidden on phones (data lives in the long-press
	   title attr / backlinks). */
	@media (max-width: 767px) {
		.feed {
			padding: 4px 12px max(130px, calc(var(--sf-composer-h, 0px) + 33px));
		}

		.lobby-unread-banner,
		.lobby-pinned {
			margin: 0 12px 10px;
		}

		.feed .message {
			gap: 9px;
		}

		/* A tapped row reveals its actions in flow, rather than covering
		   the sender line with a desktop-sized hover strip. */
		.feed .msg-actions {
			position: static;
			display: none;
			flex-wrap: wrap;
			max-width: 100%;
			width: fit-content;
			margin-bottom: 6px;
			opacity: 1;
			pointer-events: auto;
		}
		.feed .message:hover .msg-actions,
		.feed .message.selected .msg-actions,
		.feed .msg-actions.picker-open,
		.feed .msg-actions:focus-within { display: flex; }
		.feed .msg-action,
		.feed .msg-actions :global(.reaction-actions .msg-action),
		.feed .msg-actions :global(.copy-source) { width: 40px; height: 40px; font-size: 15px; }

		.feed .msg-short-id {
			display: none;
		}

		.load-more-btn,
		.retry-btn {
			min-height: var(--tap-min, 40px);
			font-size: 12px;
		}

		.new-pill {
			bottom: max(130px, calc(var(--sf-composer-h, 0px) + 48px));
			font-size: 12px;
			padding: 10px 16px;
		}

		.tchip {
			max-width: 62vw;
		}
	}
</style>
