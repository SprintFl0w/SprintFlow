/**
 * ChatBox reactive state — Svelte 5 runes module.
 *
 * One class instance per concern, instantiated per ChatBox mount by the
 * component; `$state` fields keep full rune reactivity through the class
 * boundary (read/write `store.field` from components and event handlers).
 *
 * Invariants preserved from ChatBox (do not drift):
 *  - The pinned bar is TOPIC-scoped: `topicPins = p.topic_id === topicId`
 *    is computed in the component, not here.
 *  - Chips are keyed by `id`, never `message_id`.
 *  - Optimistic sends/reactions/saves roll back exactly as before.
 */
import { getApiUrl } from "$lib/api/config";
import {
	messagesApi,
	pinsApi,
	reactionsApi,
	savedApi,
	sprintyApi,
	topicsApi,
} from "$lib/services/api";
import type { SprintySession, StreamPinnedItem } from "$lib/services/api";
import type { Attachment, Message, MessageReaction } from "$lib/types";
import { watchSprintyRuns, sprintyStageLabel, stopSprintyRun, resendSprintyRun, type SprintyRun } from "$lib/services/sprinty-runs";
import type { ComposerTextInput } from "$lib/utils/composer-input";
import { AttachmentManager } from "$lib/services/attachments.svelte";
import { completeSlashCommand } from "$lib/utils/chat-commands";
import { attachmentMarkdownRef, insertSnippetAtCaret } from "$lib/utils/attachment-markdown";
import { sortMessages } from "./chat-message-pipeline";
import { pinEntryFromMessage } from "./chat-pins";
import { typingLabel } from "./chat-typing";

/** Fetch one message with a manual auth header (the events carry no body). */
export async function fetchMessageById(messageId: string): Promise<Message | null> {
	try {
		const token = localStorage.getItem("token");
		const headers: Record<string, string> = {};
		if (token) headers["Authorization"] = `Bearer ${token}`;
		const res = await fetch(getApiUrl(`/messages/${messageId}`), { headers });
		if (!res.ok) return null;
		return await res.json();
	} catch {
		return null;
	}
}

/** Message list, pagination, optimistic edits/deletes and reactions. */
export class ChatMessagesStore {
	messages = $state<Message[]>([]);
	loading = $state(true);
	loadingMore = $state(false);
	hasMore = $state(true);
	/** Topic whose list is actually loaded — ChatBox's ?message= deep-link
	 * gate reads it so a locate never runs against a PREVIOUS topic's
	 * window (in-stream switches keep the component alive; the deep-link
	 * effect runs one flush ahead of load()). */
	loadedTopicId = $state<string | null>(null);
	/** Total non-deleted messages in the topic, from the paged response. */
	totalMessages = $state(0);
	/** created_at of the oldest loaded message — cursor for loading older pages. */
	oldestLoadedAt = $state<string | null>(null);
	wsStatus = $state<"disconnected" | "connecting" | "connected" | "error">(
		"disconnected",
	);
	editingMessageId = $state<string | null>(null);
	deleteBusy = $state(false);
	readonly messagesPerPage = 50;
	// perf(2026-10-25 boot-burst): same-topic load dedup. The boot effect
	// re-fires when the route props settle and used to reset + re-fetch the
	// SAME newest page 2-3x per visit (duplicate `messages/topics/{id}?
	// pageSize=50` rows in the network log, triple the slowest request).
	// Concurrent same-topic calls share ONE request; a different topic
	// supersedes (last-wins) exactly as before.
	private loadSeq = 0;
	private loadInflight: Promise<void> | null = null;
	private loadInflightTopicId: string | null = null;

	/** Merge a realtime/optimistic message into the list (sorted).
	 *
	 * Realtime payloads may arrive WITHOUT attachments (older event shapes,
	 * payloads serialized before the claim ran) — replacing a local row that
	 * HAS attachments with one that doesn't is exactly the "the file upload
	 * ended up blank" bug, so the richer local set wins until an event that
	 * actually carries attachments lands. */
	upsert(message: Message) {
		if (!message?.id) return;
		const existing = this.messages.find((m) => m.id === message.id);
		if (existing) {
			const incoming = message;
			const blanked =
				!(incoming.attachments?.length) && !!existing.attachments?.length;
			const merged = blanked
				? { ...incoming, attachments: existing.attachments }
				: incoming;
			this.messages = this.messages.map((m) => (m.id === message.id ? merged : m));
		} else {
			this.messages = sortMessages([...this.messages, message]);
			this.totalMessages += 1;
			if (this.messages.length === 1) this.oldestLoadedAt = message.created_at;
		}
	}

	/** Reconnect-gap repair (2026-11): publishes landing while the omni
	 * socket is down (pong-timeout force-reconnect, sleep/wake, backend
	 * restart) are silently dropped — history=0, no replay — so a missed
	 * `message.created` left the open conversation stale until a manual
	 * refresh ("I can see what I sent, my friend won't — F5 is needed").
	 * ONE merge-fetch of the newest page heals every gap: fetched rows are
	 * authoritative (attachments included), older loaded pages and any
	 * locally-newer rows survive via upsert's merge rules. Skips itself
	 * while a full load covers the same window. */
	async catchUp(topicId: string): Promise<void> {
		if (!topicId) return;
		if (this.loading || this.loadInflightTopicId === topicId) return;
		try {
			const page = await messagesApi.getByTopic(topicId, this.messagesPerPage);
			// the caller re-checks its own topic on the resolve side; a switch
			// mid-flight is safe anyway — upsert is keyed by id
			for (const m of page.items) this.upsert(m);
		} catch (e) {
			console.error("Reconnect catch-up fetch failed:", e);
		}
	}

	/** Local delete (own delete + realtime message.deleted). */
	removeLocal(messageId: string) {
		if (this.messages.some((m) => m.id === messageId)) {
			this.totalMessages = Math.max(0, this.totalMessages - 1);
		}
		this.messages = this.messages.filter((m) => m.id !== messageId);
	}

	/** Swap the full reaction set for one message (poll votes ride this). */
	applyReactions(messageId: string, reactions: MessageReaction[] | null) {
		this.messages = this.messages.map((m) =>
			m.id === messageId ? { ...m, reactions: reactions ?? [] } : m,
		);
	}

	/** Optimistic flip so chips feel instant; the server's full reaction
	 * set (or the realtime event for other viewers) then replaces it. */
	async toggleReaction(message: Message, emoji: string, currentUserId: string) {
		if (!emoji || !message?.id) return;
		const mine = (message.reactions ?? []).some(
			(r) => r.emoji === emoji && r.user_id === currentUserId,
		);
		const optimistic = mine
			? (message.reactions ?? []).filter(
					(r) => !(r.emoji === emoji && r.user_id === currentUserId),
				)
			: [
					...(message.reactions ?? []),
					{ emoji, user_id: currentUserId, user_name: "you" },
				];
		this.applyReactions(message.id, optimistic);
		try {
			const updated = mine
				? await reactionsApi.remove(message.id, emoji)
				: await reactionsApi.add(message.id, emoji);
			this.applyReactions(updated.id, updated.reactions ?? []);
		} catch {
			// Roll back to the pre-toggle state on failure.
			this.applyReactions(message.id, message.reactions ?? []);
		}
	}

	fetchSingleMessage(messageId: string): Promise<Message | null> {
		return fetchMessageById(messageId);
	}

	/** Reset paging state and load the newest page for the topic. The
	 * component pins the scroll AFTER this resolves (tick + flush).
	 * Same-topic concurrent callers share the in-flight request; a call for
	 * a different topic supersedes any older one (its result is dropped). */
	async load(topicId: string): Promise<void> {
		if (this.loadInflight && this.loadInflightTopicId === topicId) {
			return this.loadInflight;
		}
		this.loadSeq += 1;
		const seq = this.loadSeq;
		this.loadInflightTopicId = topicId;
		this.loading = true;
		this.loadingMore = false;
		this.hasMore = true;
		this.totalMessages = 0;
		this.oldestLoadedAt = null;
		this.loadedTopicId = null;
		this.messages = [];

		const apply = async () => {
			try {
				// The backend returns the newest page, newest-first
				const page = await messagesApi.getByTopic(topicId, this.messagesPerPage);
				if (seq !== this.loadSeq) return; // superseded by a newer load
				// MERGE, don't blind-replace: a message.created that landed live
				// while this fetch was in flight is absent from the page's
				// snapshot — replacing wholesale would wipe it until the next
				// event or a manual reload. Page rows win (authoritative —
				// attachments included); local-only rows — exactly those live
				// arrivals — survive.
				const byId = new Map<string, Message>();
				for (const m of page.items) byId.set(m.id, m);
				for (const m of this.messages) if (!byId.has(m.id)) byId.set(m.id, m);
				this.messages = sortMessages([...byId.values()]);
				this.totalMessages = Math.max(page.total, this.messages.length);

				// Cursor for loading older pages = oldest message currently loaded
				if (this.messages.length > 0) {
					this.oldestLoadedAt = this.messages[0].created_at;
				}

				// Everything already loaded → no history to page back into
				this.hasMore = this.messages.length < this.totalMessages;
			} catch (e) {
				if (seq === this.loadSeq) console.error("Failed to load messages:", e);
			} finally {
				if (seq === this.loadSeq) {
					this.loading = false;
					this.loadInflight = null;
					// The list now belongs to this topic — arms the ?message=
					// deep-link gate (set even on a failed fetch: the gate
					// exists to reject FOREIGN lists; an empty one locates
					// harmlessly).
					this.loadedTopicId = topicId;
					// clear the dedupe key too — it gates catchUp() ("a load is
					// in flight for this topic"), which must run after the load
					this.loadInflightTopicId = null;
				}
			}
		};
		this.loadInflight = apply();
		return this.loadInflight;
	}

	/** Merge one fetched older page into the list (prepend, dedupe, cursor
	 * + hasMore bookkeeping). Shared by the sentinel's `loadOlder` and the
	 * deep-locate bulk walk. Returns how many rows actually landed. */
	private async mergeOlderPage(
		page: { items: Message[] },
		restore?: () => Promise<void> | void,
	): Promise<number> {
		const knownIds = new Set(this.messages.map((m) => m.id));
		const older = sortMessages(
			page.items.filter((m) => !knownIds.has(m.id)),
		);
		if (older.length === 0) {
			this.hasMore = false;
			return 0;
		}
		// PREPEND older messages to the existing ones
		this.messages = [...older, ...this.messages];
		this.oldestLoadedAt = older[0].created_at;
		this.hasMore = this.messages.length < this.totalMessages;
		// Preserve the reader's position (height-delta compensation) —
		// awaited so consecutive bulk merges measure the right heights.
		if (restore) await restore();
		return older.length;
	}

	/** Prepend the next-older page; `restore` re-pins the reader's position
	 * after render (the prepended block grows the list above the viewport). */
	async loadOlder(topicId: string, restore?: () => Promise<void> | void) {
		if (!this.hasMore || this.loadingMore || !this.oldestLoadedAt) return;

		try {
			this.loadingMore = true;

			// createdBefore cursor: everything strictly older than the oldest
			// message we currently hold — stable even while new messages stream in.
			const page = await messagesApi.getOlderMessages(
				topicId,
				this.oldestLoadedAt,
				this.messagesPerPage,
			);
			if (page.items.length === 0) {
				this.hasMore = false;
				return;
			}
			await this.mergeOlderPage(page, restore);
		} catch (e) {
			console.error("Failed to load older messages:", e);
		} finally {
			this.loadingMore = false;
		}
	}

	/** Deep-locate support (2026-11-11 "one click, not several"): walk
	 * history in BIG cursor pages until `targetCreatedAt` is inside the
	 * loaded span, in ONE go. The old per-click walk was capped at 40×50
	 * rows, so a deep pin needed several clicks (each walking 2000 more).
	 * Contiguous `createdBefore` pages — no gaps, no offset drift — and a
	 * large page size keeps the request count tiny. `loadingMore` rides
	 * the whole walk so the existing list indicator shows progress. */
	async loadUntil(
		topicId: string,
		targetCreatedAt: string,
		restore?: () => Promise<void> | void,
	): Promise<boolean> {
		if (!this.hasMore || !this.oldestLoadedAt) return false;
		if (this.oldestLoadedAt <= targetCreatedAt) return true; // already covered
		const PAGE = 500;
		const MAX_PAGES = 200; // 100k messages — a bound, not a destination
		this.loadingMore = true;
		try {
			for (let page = 0; page < MAX_PAGES; page += 1) {
				const oldest = this.oldestLoadedAt;
				if (!oldest || oldest <= targetCreatedAt) return true;
				const fetched = await messagesApi.getOlderMessages(
					topicId,
					oldest,
					PAGE,
				);
				if (fetched.items.length === 0) {
					this.hasMore = false;
					return false; // history exhausted — target is gone
				}
				await this.mergeOlderPage(fetched, restore);
				if (this.oldestLoadedAt && this.oldestLoadedAt <= targetCreatedAt) {
					return true;
				}
			}
			return false;
		} catch (e) {
			console.error("Failed to load history for deep locate:", e);
			return false;
		} finally {
			this.loadingMore = false;
		}
	}

	/** Persist an edit; returns the fresh message for the caller to upsert
	 * (so its follow-scroll behavior stays with the component). */
	async saveEdit(m: Message, content: string): Promise<Message | null> {
		const ok = await messagesApi.updateMessage(m.id, content);
		this.editingMessageId = null;
		if (!ok) return null;
		return await fetchMessageById(m.id);
	}
}

/**
 * Saved items + the STREAM pinned bar. `pins` holds the stream's merged
 * pinned items (pinsApi.forStream): the board's topic/doc pins, the lobby's
 * message pins AND every topic's pinned messages. The TOPIC-scoped bar
 * filter stays in the component (`p.topic_id === topicId`).
 */
export class ChatPinsStore {
	pins = $state<StreamPinnedItem[]>([]);
	pinsOpen = $state(false);
	/** Plain object (rune-reactive), keyed by message id. */
	savedMap = $state<Record<string, boolean>>({});

	/** Message ids pinned anywhere in this stream — drives the per-message 📌. */
	get pinnedMessageIds(): Set<string> {
		return new Set(this.pins.map((p) => p.message_id).filter((id): id is string => !!id));
	}

	load(streamId: string, topicId: string) {
		if (!streamId) return;
		pinsApi
			.forStream(streamId, topicId)
			.then((items) => (this.pins = items ?? []))
			.catch(() => (this.pins = []));
	}

	// perf(2026-10): sibling `message.pinned` events land in bursts and each
	// used to trigger a WHOLESALE forStream refetch. Coalesce to at most ONE
	// trailing refetch per 2s (mark-dirty + trailing debounce). The boot load
	// above stays immediate, and navigation cancels the pending trailing call
	// (cancelScheduledRefresh) so a stale topic context can't win the race.
	private pinRefreshDirty = false;
	private pinRefreshTimer: ReturnType<typeof setTimeout> | null = null;
	private pinRefreshedAt = 0;
	private static readonly PIN_REFRESH_MIN_INTERVAL = 2000;

	scheduleRefresh(streamId: string, topicId: string) {
		if (!streamId) return;
		this.pinRefreshDirty = true;
		if (this.pinRefreshTimer !== null) return; // trailing refetch already pending
		const wait = Math.max(
			0,
			ChatPinsStore.PIN_REFRESH_MIN_INTERVAL - (Date.now() - this.pinRefreshedAt),
		);
		this.pinRefreshTimer = setTimeout(() => {
			this.pinRefreshTimer = null;
			if (!this.pinRefreshDirty) return;
			this.pinRefreshDirty = false;
			this.pinRefreshedAt = Date.now();
			this.load(streamId, topicId);
		}, wait);
	}

	/** Drop any pending trailing refetch — the caller (ChatBox on stream/
	 *  topic change) issues a fresh immediate load for the new context. */
	cancelScheduledRefresh() {
		this.pinRefreshDirty = false;
		if (this.pinRefreshTimer !== null) {
			clearTimeout(this.pinRefreshTimer);
			this.pinRefreshTimer = null;
		}
	}

	async toggleSave(message: Message) {
		if (!message?.id) return;
		const isSaved = !!this.savedMap[message.id];
		this.savedMap = { ...this.savedMap, [message.id]: !isSaved };
		try {
			if (isSaved) await savedApi.remove(message.id);
			else await savedApi.add(message.id);
		} catch {
			// roll back on failure
			this.savedMap = { ...this.savedMap, [message.id]: isSaved };
		}
	}

	// ── Bookmark hydration (QA 2026-10-24) ──────────────────────────────
	// `savedMap` used to exist ONLY for messages saved in the current
	// session — a message bookmarked earlier showed no 💾 marker in the
	// thread even though it sat in the Bookmarks section. One hydration
	// fetch per TTL window keeps this off the boot-burst budget; toggles
	// stay authoritative (they write the map directly and the WS ping from
	// the personal channel re-affirms via applySavedEvent).
	private savedLoadedAt = 0;
	private savedInFlight: Promise<void> | null = null;
	private static readonly SAVED_TTL_MS = 60_000;

	/** Fill savedMap from the user's saved-items list (guarded, coalesced). */
	loadSaved(): Promise<void> {
		if (Date.now() - this.savedLoadedAt < ChatPinsStore.SAVED_TTL_MS) {
			return Promise.resolve();
		}
		if (this.savedInFlight) return this.savedInFlight;
		this.savedInFlight = (async () => {
			try {
				const page = await savedApi.list(200, 0);
				// MERGE into the current map — a toggle that landed while this
				// fetch was in flight must not be clobbered by the snapshot.
				const map: Record<string, boolean> = { ...this.savedMap };
				for (const item of page.items ?? []) {
					if (item.message_id) map[item.message_id] = true;
				}
				this.savedMap = map;
				this.savedLoadedAt = Date.now();
			} catch {
				// the markers stay off for this window; the next one retries
			} finally {
				this.savedInFlight = null;
			}
		})();
		return this.savedInFlight;
	}

	/** `message.saved` / `message.unsaved` ping from the personal channel —
	 *  keep the marker truthful across tabs without a refetch. */
	applySavedEvent(messageId: unknown, saved: boolean) {
		if (typeof messageId !== "string" || !messageId) return;
		this.savedMap = { ...this.savedMap, [messageId]: saved };
	}

	/** Unpin FROM THE BAR (2026-11-16 user ask): every pinned item must be
	 *  unpinnable right where it is pinned (topic chat, DM, lobby). A stream
	 *  pin (board topic/doc, lobby message) carries `pin_id` → the stream
	 *  endpoint; a plain message pin carries `message_id` → the message one.
	 *  The api calls invalidate the coalesced caches; this drops the local
	 *  entry so the bar reacts instantly (realtime `pin.removed` /
	 *  `message.unpinned` would also arrive, idempotently). */
	async unpinEntry(p: StreamPinnedItem) {
		try {
			if (p.pin_id) {
				await topicsApi.unpin(p.pin_id);
				this.pins = this.pins.filter((x) => x.id !== p.id);
			} else if (p.message_id) {
				await pinsApi.unpin(p.message_id);
				this.pins = this.pins.filter((x) => x.message_id !== p.message_id);
			}
		} catch (e) {
			console.error("unpin from bar failed:", e);
		}
	}

	async togglePin(
		message: Message,
		ctx: { topicId: string; topicSubject: string | null; currentUserId: string },
	) {
		if (!message?.id) return;
		const isPinned = this.pinnedMessageIds.has(message.id);
		try {
			if (isPinned) {
				await pinsApi.unpin(message.id);
				this.pins = this.pins.filter((p) => p.message_id !== message.id);
			} else {
				await pinsApi.pin(message.id);
				// The server publishes `message.pinned` BEFORE this POST response
				// resolves, so the realtime handler below may have appended the
				// pin already. Appending again here produced a DUPLICATE row in
				// the pins array (same key in the keyed each) — the bar showed
				// "2 pinned" for one pin and its chips stopped working until a
				// hard refresh (QA 2026-10-24). Only add when still absent.
				if (!this.pins.some((p) => p.message_id === message.id)) {
					this.pins = [
						...this.pins,
						pinEntryFromMessage(
							message,
							ctx.topicId,
							ctx.topicSubject,
							message.sender?.name || "someone",
							ctx.currentUserId,
						),
					];
				}
			}
		} catch (e) {
			console.error("pin toggle failed:", e);
		}
	}

	/**
	 * Other viewers' pins arrive via realtime. Same-topic events patch
	 * locally; a pin in a SIBLING topic refetches, because the server owns
	 * the merged order and the label. Events carry stream_id only for
	 * non-DM topics, so a DM event matches on topic id (DMs never pool
	 * across threads anyway).
	 */
	async handlePinEvent(
		data: any,
		ctx: {
			topicId: string;
			streamId: string;
			topicSubject: string | null;
			currentUserId: string;
			fetchMessage: (messageId: string) => Promise<Message | null>;
		},
	) {
		if (!data.message_id) return;
		const mine = data.topic_id === ctx.topicId;
		const sibling = !mine && !!data.stream_id && data.stream_id === ctx.streamId;
		if (!mine && !sibling) return;
		if (data.type === "message.unpinned") {
			this.pins = this.pins.filter((p) => p.message_id !== data.message_id);
			return;
		}
		if (data.type !== "message.pinned") return;
		if (sibling) {
			this.scheduleRefresh(ctx.streamId, ctx.topicId);
			return;
		}
		if (this.pins.some((p) => p.message_id === data.message_id)) return;
		// the event carries no body — the message endpoint is the single source
		const fresh = (await ctx.fetchMessage(data.message_id)) as Message | null;
		if (!fresh) return;
		// The fetch above is async: the actor's own togglePin append (or a
		// second copy of this event) may have landed meanwhile — re-check so
		// a pin is never appended twice (duplicate each key breaks the bar).
		if (this.pins.some((p) => p.message_id === data.message_id)) return;
		this.pins = [
			...this.pins,
			pinEntryFromMessage(
				{ ...fresh, id: data.message_id } as Message,
				ctx.topicId,
				ctx.topicSubject,
				fresh.sender?.name ?? "",
				data.pinned_by ?? null,
			),
		];
	}
}

/** Everyone-typing + Sprinty typing acknowledgement state. */
export class ChatTypingStore {
	// Sprinty agent typing acknowledgement (typing... animation while the
	// agent works on a mention or DM — the run watcher keeps the pill
	// alive across long background runs and shows the live stage).
	sprintyTyping = $state(false);
	sprintyStage = $state("");
	sprintyTypingTimer: ReturnType<typeof setTimeout> | null = null;
	// Flow control (2026-12): the live run's id (Stop targets it) and the
	// last TERMINAL run (a failed/stopped one offers a Resend row).
	sprintyRunId = $state<string | null>(null);
	sprintyLastRun = $state<SprintyRun | null>(null);
	sprintyStopping = $state(false);
	// Everyone-typing: user_id → display name (self excluded, 5s silence timeout).
	typingUsers = $state<Record<string, { name: string; bot: boolean; timer: ReturnType<typeof setTimeout> }>>({});
	// Set when a bot message lands while the pill is up — the reply is the
	// typing's end, so the stop-typing failsafe refetch must not fire.
	botRepliedDuringTyping = false;

	get usersList(): [string, { name: string; bot: boolean; timer: ReturnType<typeof setTimeout> }][] {
		return Object.entries(this.typingUsers);
	}

	get label(): string {
		return typingLabel(this.usersList);
	}

	/** True when the last terminal run can be re-sent (failed or stopped). */
	get sprintyResendable(): boolean {
		return this.sprintyLastRun?.status === "failed" || this.sprintyLastRun?.status === "stopped";
	}

	// ChatBox instances are REUSED across in-stream topic switches — the
	// finished-run row must never leak from one topic into the next.
	private activeTopicId: string | null = null;

	resetForTopic(topicId: string) {
		if (this.activeTopicId !== topicId) {
			this.activeTopicId = topicId;
			this.sprintyLastRun = null;
			this.clearSprintyPill();
		}
	}

	private clearSprintyPill() {
		this.sprintyTyping = false;
		this.sprintyStage = "";
		this.sprintyRunId = null;
		this.sprintyStopping = false;
		if (this.sprintyTypingTimer) {
			clearTimeout(this.sprintyTypingTimer);
			this.sprintyTypingTimer = null;
		}
	}

	/** The agent's reply landed — stop the typing animation. */
	onBotReply() {
		this.botRepliedDuringTyping = true;
		this.clearSprintyPill();
	}

	/** Flow control: ask the backend to stop the current run. */
	async stopSprinty(topicId: string | null | undefined) {
		if (!this.sprintyRunId && !topicId) return;
		this.sprintyStopping = true;
		this.sprintyStage = "stopping";
		const jobId = this.sprintyRunId;
		this.clearSprintyPill();
		await stopSprintyRun(topicId ?? "", jobId);
	}

	/** Flow control: re-send a failed/stopped run's original request. */
	async resendSprinty(topicId: string | null | undefined) {
		const jobId = this.sprintyLastRun?.job_id ?? null;
		this.sprintyLastRun = null;
		if (!topicId) return;
		// Optimistic pill — the watcher re-arms from the new run's first
		// progress event/poll within its normal cadence.
		this.sprintyTyping = true;
		this.sprintyStage = "warming up";
		this.sprintyRunId = null;
		this.sprintyStopping = false;
		if (this.sprintyTypingTimer) clearTimeout(this.sprintyTypingTimer);
		this.sprintyTypingTimer = setTimeout(() => this.clearSprintyPill(), 600000);
		await resendSprintyRun(topicId, jobId);
	}

	/**
	 * Sprinty background-run watcher: keeps the paw pill alive across long
	 * agent runs (SAQ job), shows the live stage and refetches on completion
	 * even when the worker couldn't broadcast (dev memory-channels mode).
	 * Returns the unregister function for the effect cleanup.
	 */
	runWatchers(
		topicId: string,
		deps: { shouldFollow: () => boolean; scrollToBottom: () => void; reload: () => void },
	): () => void {
		this.resetForTopic(topicId);
		return watchSprintyRuns(
			() => topicId,
			{
				onActive: (run: SprintyRun) => {
					// a new run supersedes any finished one — the Resend row goes away
					this.sprintyLastRun = null;
					this.sprintyTyping = true;
					this.sprintyStopping = run.status === "stopping";
					this.sprintyRunId = run.job_id;
					this.sprintyStage = sprintyStageLabel(run);
					if (this.sprintyTypingTimer) clearTimeout(this.sprintyTypingTimer);
					this.sprintyTypingTimer = setTimeout(() => {
						this.clearSprintyPill();
					}, 600000); // 10 min failsafe (runs are uncapped)
					if (deps.shouldFollow()) deps.scrollToBottom();
				},
				onProgress: (run: SprintyRun) => {
					this.sprintyRunId = run.job_id;
					this.sprintyStopping = run.status === "stopping";
					if (!this.sprintyTyping) {
						this.sprintyTyping = true;
						if (this.sprintyTypingTimer) clearTimeout(this.sprintyTypingTimer);
						this.sprintyTypingTimer = setTimeout(() => {
							this.clearSprintyPill();
						}, 600000);
					}
					this.sprintyStage = sprintyStageLabel(run);
				},
				onFinished: (run: SprintyRun) => {
					this.clearSprintyPill();
					this.sprintyLastRun = run;
					if (run.status === "failed") {
						console.warn("[ChatBox] Sprinty run failed:", run.error);
					}
					// the reply broadcast usually lands via message.created; in
					// deployments where the worker can't broadcast (dev), this
					// refetch is how the answer shows up
					deps.reload();
				},
			}
		);
	}
}

/** Keyboard message navigation state (↑/↓ select, reply, flash highlight). */
export class ChatSelectionStore {
	selectedMessageId = $state<string | null>(null);
	/** MULTIPLE REPLIES (2026-10-28): a message may stage several targets —
	 * each renders as its own >>ref line on send. */
	replyTargets = $state<Message[]>([]);
	flashId = $state<string | null>(null);

	/** Compat: the first staged target (single-reply call sites). */
	get replyTarget(): Message | null {
		return this.replyTargets[0] ?? null;
	}

	set replyTarget(m: Message | null) {
		this.replyTargets = m ? [m] : [];
	}
}

// ── Per-topic draft persistence (QA 2026-10-24 "draft messages don't work") ─
// The composer text used to live only in `newMessage`: it leaked across
// in-stream topic switches (the ChatBox instance is reused) and died on
// every navigation/refresh. Drafts now persist per topic in localStorage
// and are restored whenever their topic reopens.
const DRAFTS_STORAGE_KEY = "sf-topic-drafts";
const DRAFTS_PERSIST_DEBOUNCE_MS = 400;
let draftsPersistTimer: ReturnType<typeof setTimeout> | null = null;

function loadStoredDrafts(): Record<string, string> {
	try {
		const raw = localStorage.getItem(DRAFTS_STORAGE_KEY);
		if (!raw) return {};
		const parsed = JSON.parse(raw);
		return parsed && typeof parsed === "object" ? (parsed as Record<string, string>) : {};
	} catch {
		return {};
	}
}

function persistDrafts(drafts: Record<string, string>) {
	if (draftsPersistTimer) clearTimeout(draftsPersistTimer);
	draftsPersistTimer = setTimeout(() => {
		draftsPersistTimer = null;
		try {
			localStorage.setItem(DRAFTS_STORAGE_KEY, JSON.stringify(drafts));
		} catch {
			/* private mode / quota — drafts just live in memory */
		}
	}, DRAFTS_PERSIST_DEBOUNCE_MS);
}

/** Composer draft, staged attachments, upload state and slash-command UI.
 *
 * The upload/staging half is DELEGATED to the shared AttachmentManager
 * ($lib/services/attachments.svelte.ts — the universal-attachments
 * pipeline: upload-limits gate, per-file upload jobs, staged chips).
 * This class keeps its historical public surface (stageFiles /
 * stagedAttachments / pendingCrop / …) so every chat call site is
 * untouched; upload failures surface on `uploadError`. */
export class ChatComposerStore {
	newMessage = $state("");
	/** Per-topic unsent drafts (persisted; see the module comment above). */
	private _drafts: Record<string, string> = loadStoredDrafts();

	/** Live-track the composer text under its topic (called on every
	 *  keystroke via ChatBox; the localStorage write is debounced). */
	trackDraft(topicId: string | null | undefined, text: string) {
		if (!topicId) return;
		const current = this._drafts[topicId] ?? "";
		if (text === current) return;
		if (text) this._drafts[topicId] = text;
		else delete this._drafts[topicId];
		persistDrafts(this._drafts);
	}

	/** Swap in the stored draft for a topic (topic switch / ChatBox mount). */
	restoreDraft(topicId: string | null | undefined) {
		this.newMessage = (topicId && this._drafts[topicId]) || "";
	}

	/** Write any pending draft to localStorage NOW (2026-12: the composer text
	 *  could be lost when the chat was destroyed mid-debounce — the 400ms
	 *  persist window outlived a route-switch destroy). Called on unmount and
	 *  pagehide; idempotent and safe to call repeatedly. */
	flushDrafts() {
		if (draftsPersistTimer) {
			clearTimeout(draftsPersistTimer);
			draftsPersistTimer = null;
		}
		try {
			localStorage.setItem(DRAFTS_STORAGE_KEY, JSON.stringify(this._drafts));
		} catch {
			/* private mode / quota — drafts just live in memory */
		}
	}
	showCommands = $state(false);
	suggestions = $state<any[]>([]);
	selectedIndex = $state(-1);
	showCommandHelp = $state(false);
	commandError = $state<{ command: string; message: string } | null>(null);
	/** Neutral receipt line under the composer (client-handled commands —
	 *  e.g. "/ask" sent to Sprinty). Distinct from commandError: it renders
	 *  without the /help panel and never in red. */
	commandNotice = $state("");
	debounceTimer: number | null = null;

	/**
	 * THE attachment pipeline (ATTACHMENTS.md §3): the 📎 picker, the
	 * Ctrl+V/Cmd+V clipboard paste and the desktop drag-and-drop all land here,
	 * so the size gate, the single-image crop editor and the upload loop exist
	 * exactly once. Chat stages files on the stream (`streamId` rides in with
	 * every call) and never deletes server rows for files that were never sent.
	 */
	readonly files = new AttachmentManager({
		deletesStagedOnRemove: true,
		// 2026-12: attachments ride the BODY — the landed upload's markdown ref
		// splices into the draft at the caret (image embeds inline, files link).
		// The staging chip STAYS until send (user mandate).
		onUploaded: (att) => this.spliceUploadRef(att),
	});

	/** Textarea ref provider — ChatBox wires this so caret-splices land where
	 *  the user is typing. Null → append at the end. */
	composerRef: (() => ComposerTextInput | null) | null = null;
	/** id → the exact markdown snippet spliced (chip ✕ strips it back out). */
	private insertedRefs = new Map<string, string>();

	/** Splice an uploaded attachment's markdown reference into the draft. */
	spliceUploadRef(att: Attachment) {
		const el = this.composerRef?.() ?? null;
		const snippet = attachmentMarkdownRef(att);
		const caret = el ? (el.selectionStart ?? this.newMessage.length) : this.newMessage.length;
		const res = insertSnippetAtCaret(this.newMessage, caret, snippet);
		this.newMessage = res.text;
		this.insertedRefs.set(att.id, snippet);
		// restore the caret after Svelte flushes the new value in
		if (el) {
			const target = res.caret;
			requestAnimationFrame(() => {
				if (document.activeElement === el.element || el.element === document.activeElement) {
					el.setSelectionRange(target, target);
				}
			});
		}
	}

	/** Send succeeded — the refs rode the body; drop the ledger. */
	clearInsertedRefs() {
		this.insertedRefs.clear();
	}

	/** Rows staged for the pending message — their ids ride into attachment_ids. */
	get stagedAttachments(): Attachment[] {
		return this.files.items;
	}
	set stagedAttachments(items: Attachment[]) {
		if (items.length === 0) this.files.clearItems();
		else this.files.items = items;
	}

	/** True while an upload batch is in flight (attach button + pending chip). */
	get uploadingFiles(): boolean {
		return this.files.uploading;
	}

	/** A picked/pasted/dropped image waiting in the crop editor. */
	get pendingCrop(): File | null {
		return this.files.pendingCrop;
	}
	set pendingCrop(file: File | null) {
		this.files.pendingCrop = file;
	}

	/** Last refusal / upload failure — surfaces on the composer's error line. */
	get uploadError(): string | null {
		return this.files.error;
	}

	/** Clear the command surfaces (Escape). */
	dismissAll() {
		this.showCommands = false;
		this.showCommandHelp = false;
		this.commandError = null;
		this.commandNotice = "";
	}

	/** Reset before a send / create-topic. */
	resetDraft() {
		this.newMessage = "";
		this.insertedRefs.clear();
		this.dismissAll();
	}

	/** Close the slash-suggestion dropdown. */
	closeSuggestions() {
		this.showCommands = false;
		this.selectedIndex = -1;
	}

	/** Complete the highlighted (or first) suggestion into the textarea. */
	pickSuggestion(cmd: any) {
		this.newMessage = completeSlashCommand(cmd);
		this.closeSuggestions();
	}

	/** "Did you mean" chip inside the help modal. */
	pickHelpSuggestion(name: string) {
		this.newMessage = name + " ";
		this.showCommandHelp = false;
	}

	dismissHelp() {
		this.showCommandHelp = false;
		this.commandError = null;
	}

	handleInput() {
		this.selectedIndex = -1;
		// typing after a receipt clears it
		if (this.commandNotice) this.commandNotice = "";
	}

	/** Upload files and stage them onto the pending message — shared by the
	 * 📎 picker, the clipboard paste (Ctrl+V / Cmd+V of a screenshot) AND the
	 * desktop drop; all three arrive as plain File[] and run the same gauntlet. */
	async stageFiles(files: File[], streamId?: string) {
		if (files.length === 0) return;
		this.useStream(streamId);
		await this.files.stageFiles(files);
	}

	/** Direct staging (skips the crop editor) — callers that pre-process
	 * files (conversion, crop flows) land here; the manager still gates
	 * size/duplicates and runs the upload jobs. */
	async stageFilesDirect(files: File[], streamId?: string) {
		this.useStream(streamId);
		await this.files.stageFilesDirect(files);
	}

	/** 📎 input change handler — forwards to stageFiles and resets the input. */
	stageFromInput(event: Event, streamId?: string) {
		this.useStream(streamId);
		void this.files.stageFromInput(event);
	}

	removeStagedAttachment(id: string) {
		// the chip's ref leaves the body with it (compose stays in sync)
		const snippet = this.insertedRefs.get(id);
		if (snippet) {
			this.newMessage = this.newMessage.replace(snippet, "").replace(/  +/g, " ");
			this.insertedRefs.delete(id);
		}
		void this.files.removeItem(id);
	}

	acceptCrop(cropped: File, streamId?: string) {
		this.useStream(streamId);
		this.files.acceptCrop(cropped);
	}

	useOriginal(original: File, streamId?: string) {
		this.useStream(streamId);
		this.files.useOriginal(original);
	}

	cancelCrop() {
		this.files.cancelCrop();
	}

	/** ATT-010/011: the upload board (progress / cancel / retry rows). */
	get uploadJobs() {
		return this.files.jobs;
	}
	cancelUpload(jobId: string) {
		this.files.cancelJob(jobId);
	}
	retryUpload(jobId: string) {
		void this.files.retryJob(jobId);
	}
	dismissUpload(jobId: string) {
		this.files.dismissJob(jobId);
	}

	/** Enter during an in-flight upload must send WITH the attachment: the
	 * send path awaits this (bounded) so the tray is snapshotted only once
	 * every staged upload has landed — a stuck job can't block forever. */
	async waitPendingUploads(timeoutMs = 45000) {
		const deadline = Date.now() + timeoutMs;
		while (this.files.uploading && Date.now() < deadline) {
			await new Promise((resolve) => setTimeout(resolve, 100));
		}
	}

	/** Tear the composer down: abort in flight, discard draft rows. */
	discardDraft() {
		void this.files.discardHeld();
	}

	/** Composer calls carry the stream they stage onto; the manager reads the
	 *  owner id at UPLOAD time, so a topic switch can never strand an upload. */
	private useStream(streamId?: string) {
		if (streamId) this.files.streamId = streamId;
	}
}

/** Sprinty DM session state (divider math lives in chat-sessions.ts). */
export class ChatSessionStore {
	sprintySessions = $state<SprintySession[]>([]);
	isSprintyDm = $state(false);
	sessionsBusy = $state(false);

	async refresh(topicId: string, isDm: boolean) {
		if (!topicId || !isDm) return;
		try {
			// `all` — the DM thread is one shared conversation; the endpoint
			// resolves the DM peer automatically (also covers the Sprinty side).
			this.sprintySessions = await sprintyApi.sessions(topicId, true);
		} catch {
			this.sprintySessions = [];
		}
	}

	/** "New session" — opens a fresh Sprinty conversation block. */
	async newSession(topicId: string): Promise<SprintySession | null> {
		return await sprintyApi.newSession(topicId);
	}

	/** "Resume" — re-opens an older session; the next message continues it. */
	async resume(sessionId: string): Promise<SprintySession | null> {
		const resumed = await sprintyApi.resume(sessionId);
		if (resumed) {
			// is_current moves to the resumed row — swap it in place so every
			// divider's resume affordance and the pending block reflect the
			// new reality (the caller refetches for the authoritative list).
			this.sprintySessions = [
				resumed,
				...this.sprintySessions.filter((s) => s.id !== resumed.id),
			];
		}
		return resumed;
	}
}
