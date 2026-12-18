/**
 * Lobby state — reactive state container extracted from StreamLobby.svelte.
 *
 * A class (NOT exported `let` bindings): exported `$state` reassignment
 * never crosses module boundaries, but class-field assignment
 * (`lobby.items = [...]`) is reactive everywhere. The feed-lifecycle
 * functions (load/paginate/refresh/merge/delete) moved in verbatim —
 * they own this state; they only take the stream context as parameters
 * and the scroll-pinning callback as an injected field.
 */
import { tick } from "svelte";
import { streamsApi, topicsApi } from "$lib/services/api";
import { ChatTypingStore } from "$lib/components/chat/chat-state.svelte";
import { AttachmentManager } from "$lib/services/attachments.svelte";
import type { Attachment, StreamActivityItem, Topic } from "$lib/types";
import { attachmentMarkdownRef, insertSnippetAtCaret } from "$lib/utils/attachment-markdown";
import type { ComposerTextInput } from "$lib/utils/composer-input";
import type { ChatCommand } from "$lib/utils/chat-commands";
import { uiPrefBool, uiPrefSetBool } from "$lib/utils/ui-prefs";
import {
	FILTER_KEYS,
	FILTER_META,
	PAGE_SIZE,
	TYPE_FILTER_KEYS,
	type FilterKey,
} from "./lobby-helpers";

export class LobbyState {
	/** Injected by the component: pins the feed to the newest row. */
	scrollToBottom: (smooth?: boolean) => void = () => {};

	// ── Feed state ──────────────────────────────────────────────────────
	items = $state<StreamActivityItem[]>([]);
	total = $state(0);
	nextPage = $state(2);
	hasMore = $state(false);
	loading = $state(true);
	loadingMore = $state(false);
	loadError = $state("");
	/** Gates the infinite-scroll sentinel during the initial load. */
	booting = $state(true);

	// ── Filters ─────────────────────────────────────────────────────────
	filters = $state<Record<FilterKey, boolean>>({
		messages: true,
		status: uiPrefBool("lobbyStatusActivity", false),
		sprint: true,
		transcripts: false, // call artifacts stay out of the lobby by default
	});

	/** Toggle helper — persists the status-filter choice so "hidden by
	 *  default" never fights a user who deliberately re-enabled it. */
	setFilters(next: Record<FilterKey, boolean>) {
		this.filters = next;
		uiPrefSetBool("lobbyStatusActivity", next.status);
	}

	allOn = $derived(FILTER_KEYS.every((k) => this.filters[k]));

	/** csv `types` param — null when every server type (or none) is on. */
	typesParam = $derived.by(() => {
		const wanted = TYPE_FILTER_KEYS.filter((k) => this.filters[k]).map(
			(k) => FILTER_META[k].type,
		);
		return wanted.length === TYPE_FILTER_KEYS.length || wanted.length === 0 ? null : wanted.join(",");
	});

	// ── Narrowing (R3) ──────────────────────────────────────────────────
	narrowTopicId = $state<string | null>(null);

	narrow(topicId: string) {
		if (topicId === this.narrowTopicId) return;
		this.narrowTopicId = topicId;
	}
	clearNarrow() {
		this.narrowTopicId = null;
		this.targetPicked = false; // exiting narrow re-defaults to the (lobby) chat
	}

	// ── Live / pause ────────────────────────────────────────────────────
	live = $state(true);
	/** Timestamp of the last "jump to latest" — briefly treats the view as
	 *  at-bottom so an in-flight refetch can't re-fill the pill right after. */
	lastFlushAt = 0;
	atBottom = $state(true);
	pendingItems = $state<StreamActivityItem[]>([]);
	feedEl = $state<HTMLDivElement | null>(null);

	toggleLive() {
		this.live = !this.live;
		if (this.live) this.flushPending();
	}

	flushPending() {
		if (this.pendingItems.length === 0) return;
		const seen = new Set(this.items.map((i) => i.id));
		const fresh = this.pendingItems.filter((i) => !seen.has(i.id));
		this.items = [...fresh, ...this.items];
		this.pendingItems = [];
		// Mark at-bottom immediately so an in-flight head refresh appends
		// directly instead of re-filling the pill right after the jump.
		this.lastFlushAt = Date.now();
		this.atBottom = true;
		// DECISIVE jump (2026-12 user ask): instant, no smooth glide — the
		// animation used to restart under itself (0/rAF/150ms) and land short
		// while fresh rows were still settling. Instant + atBottom=true lets
		// the MutationObserver pin keep gluing the feed while content grows.
		this.scrollToBottom(false);
	}

	// ── Loading ─────────────────────────────────────────────────────────
	async loadFeed(streamId: string, typesParam: string | null) {
		this.loading = true;
		this.loadError = "";
		this.booting = true;
		try {
			const page = await streamsApi.getActivity(streamId, {
				pageSize: PAGE_SIZE,
				currentPage: 1,
				topicId: this.narrowTopicId,
				types: typesParam,
				// transcript topics are filtered out server-side unless the
				// Transcripts chip is on (OFF by default)
				includeTranscripts: this.filters.transcripts,
			});
			this.items = page.items;
			this.total = page.total;
			this.nextPage = 2;
			this.hasMore = this.items.length < this.total;
			this.pendingItems = [];
			// Chat-like order (oldest top → newest bottom): open pinned to the
			// latest activity at the bottom. Drop the skeleton BEFORE the tick
			// so the first jump lands on real rows, then hold the bottom while
			// the late async pieces (pins block, unread rows, fonts, images)
			// grow the feed.
			this.loading = false;
			await tick();
			this.scrollToBottom();
			setTimeout(() => (this.booting = false), 350);
		} catch (e) {
			console.error("Failed to load activity feed:", e);
			this.loadError = "Could not load the activity feed.";
			this.booting = false;
		} finally {
			this.loading = false;
		}
	}

	async loadMore(streamId: string, typesParam: string | null) {
		if (!this.hasMore || this.loadingMore || this.loading) return;
		this.loadingMore = true;
		try {
			// Older pages prepend (they render at the TOP in the chat-like
			// order) — anchor the viewport so the content the user is reading
			// doesn't jump.
			const el = this.feedEl;
			const prevHeight = el?.scrollHeight ?? 0;
			const prevTop = el?.scrollTop ?? 0;
			const older = await streamsApi.getActivity(streamId, {
				pageSize: PAGE_SIZE,
				currentPage: this.nextPage,
				topicId: this.narrowTopicId,
				types: typesParam,
				includeTranscripts: this.filters.transcripts,
			});
			const known = new Set(this.items.map((i) => i.id));
			const fresh = older.items.filter((i) => !known.has(i.id));
			this.items = [...this.items, ...fresh];
			this.nextPage += 1;
			this.hasMore = this.items.length < this.total;
			if (el) {
				await tick();
				el.scrollTop = prevTop + (el.scrollHeight - prevHeight);
			}
		} catch (e) {
			console.error("Failed to load more activity:", e);
		} finally {
			this.loadingMore = false;
		}
	}

	// ── Live updates: WS events → debounced head refetch (REST is truth) ──
	refreshTimer: ReturnType<typeof setTimeout> | null = null;
	headRefreshing = false;

	async refreshHead(streamId: string, typesParam: string | null) {
		if (this.headRefreshing) return;
		this.headRefreshing = true;
		try {
			const head = await streamsApi.getActivity(streamId, {
				pageSize: PAGE_SIZE,
				currentPage: 1,
				topicId: this.narrowTopicId,
				types: typesParam,
				includeTranscripts: this.filters.transcripts,
			});
			const known = new Set(this.items.map((i) => i.id));
			const fresh = head.items.filter((i) => !known.has(i.id));
			if (fresh.length > 0) {
				if (
					this.live &&
					(this.atBottom || Date.now() - this.lastFlushAt < 1500) &&
					this.pendingItems.length === 0
				) {
					this.items = [...fresh, ...this.items];
					this.total += fresh.length;
					// Newest items render at the bottom (chat order) — stay pinned.
					await tick();
					this.scrollToBottom();
				} else {
					this.pendingItems = [...fresh.reverse(), ...this.pendingItems];
				}
			}
			this.total = head.total;
			this.hasMore = this.items.length < this.total;
		} catch (e) {
			console.error("Activity head refresh failed:", e);
		} finally {
			this.headRefreshing = false;
		}
	}

	scheduleHeadRefresh(streamId: string, typesParam: string | null) {
		if (this.refreshTimer) clearTimeout(this.refreshTimer);
		this.refreshTimer = setTimeout(
			() => this.refreshHead(streamId, typesParam),
			250,
		);
	}

	// Local, instant removal for deleted messages (authoritative refetch follows).
	handleDeleted(data: { message_id?: string }) {
		if (!data.message_id) return;
		this.items = this.items.filter((i) => i.id !== data.message_id);
		this.pendingItems = this.pendingItems.filter((i) => i.id !== data.message_id);
	}

	// Local, instant removal for messages MOVED OUT of this stream
	// (message.moved / 2026-10-30). A message moved IN arrives through the
	// normal debounced head refresh — StreamLobby schedules it from
	// to_stream_id.
	handleMoved(data: { message_id?: string }) {
		if (!data.message_id) return;
		this.items = this.items.filter((i) => i.id !== data.message_id);
		this.pendingItems = this.pendingItems.filter((i) => i.id !== data.message_id);
	}

	// ── F7 v2: per-user read-state ("new since your last visit") ────────
	lastSeenAt = $state<string | null>(null);
	markReadTimer: ReturnType<typeof setTimeout> | null = null;

	// ── F7 v2: composer — reply into a topic from the lobby ─────────────
	composerTarget = $state<string>("");
	/** F7 v3: the stream's (lobby) topic — default composer target. */
	lobbyTopic = $state<Topic | null>(null);
	composerText = $state("");
	composerSending = $state(false);
	composerError = $state("");
	/** Neutral success flash ("/ask" receipts) — distinct from the red error. */
	composerNotice = $state("");
	composerInputRef = $state<ComposerTextInput | null>(null);

	// Slash-command palette state
	showCommands = $state(false);
	cmdSuggestions = $state<ChatCommand[]>([]);
	cmdSelected = $state(-1);
	cmdDebounce: ReturnType<typeof setTimeout> | null = null;

	// Target picker (topic combo) state
	targetOpen = $state(false);
	/** Picker trigger refs MUST be $state — plain-let bindings are
	 *  untracked (see Popover.svelte). */
	targetTrigger = $state<HTMLButtonElement | null>(null);
	targetFilter = $state("");
	targetHighlight = $state(0);
	targetFilterRef = $state<HTMLInputElement | null>(null);
	/** True once the user explicitly picked a target (stops auto-default). */
	targetPicked = $state(false);

	// ── AUTO-REPLY-LAST-THREAD mode (R, 2026-12) ────────────────────────
	// When ON, the composer target FOLLOWS the thread of the newest feed
	// message instead of parking on the (lobby) chat — "reply where the
	// conversation last happened". Toggled by shift+R on the feed (no
	// selection) or the in-composer chip; persisted like the filter chips
	// so the mode survives reloads. LobbyComposer owns the target-follow
	// effect; a MANUAL target pick turns the mode off (the user took
	// control back).
	replyLastThread = $state(uiPrefBool("lobbyReplyLastThread", false));

	toggleReplyLastThread() {
		this.replyLastThread = !this.replyLastThread;
		uiPrefSetBool("lobbyReplyLastThread", this.replyLastThread);
		if (this.replyLastThread) {
			// The mode owns the target from now on — stop the default-target
			// effect from snapping back to the (lobby) chat.
			this.targetPicked = true;
		} else {
			// Hand control back to the default-target effect: it re-defaults
			// to the narrowed topic (or the lobby chat) on its next run.
			this.targetPicked = false;
		}
	}

	// ── Typing acknowledgement (composer target scoped) ─────────────────
	// The SAME store the topic/DM ChatBox uses (chat-state.svelte.ts) —
	// everyone-typing entries + the Sprinty paw pill + reply failsafe.
	// StreamLobby registers createTypingHandler against it with the
	// composer's current target as "the topic".
	typing = new ChatTypingStore();

	// ── Composer attachments ────────────────────────────────────────────
	/** Route param, synced by StreamLobby so a stream switch can never strand
	 *  an upload on a stale owner id. Read at upload time only. */
	streamId = "";

	/**
	 * THE attachment pipeline (ATTACHMENTS.md §3): the 📎 picker, the
	 * Ctrl+V/Cmd+V paste and the desktop drop all feed this one manager, with
	 * the same size gate and single-image crop the chat composer uses. Files
	 * stage on the stream and un-sent ones are never deleted server-side
	 * (parity with the hand-rolled copy this replaces). Refusals land in
	 * `composerError`, which the composer already renders — the lobby used to
	 * swallow upload failures entirely.
	 */
	readonly files = new AttachmentManager({
		upload: (file, context) =>
			topicsApi.uploadAttachmentDetailed(file, {
				streamId: this.streamId || undefined,
				onProgress: context.onProgress,
				signal: context.signal,
			}),
		deletesStagedOnRemove: true,
		// 2026-12: attachments ride the BODY — the landed upload's markdown ref
		// splices into the draft at the caret. The chip STAYS until send.
		onUploaded: (att) => this.spliceUploadRef(att),
		onError: (message) => {
			this.composerError = message;
		},
	});

	/** id → the exact markdown snippet spliced (chip ✕ strips it back out). */
	private insertedRefs = new Map<string, string>();

	/** Splice an uploaded attachment's markdown reference into the draft. */
	spliceUploadRef(att: Attachment) {
		const el = this.composerInputRef;
		const snippet = attachmentMarkdownRef(att);
		const caret = el ? (el.selectionStart ?? this.composerText.length) : this.composerText.length;
		const res = insertSnippetAtCaret(this.composerText, caret, snippet);
		this.composerText = res.text;
		this.insertedRefs.set(att.id, snippet);
		if (el) {
			const target = res.caret;
			requestAnimationFrame(() => {
				if (document.activeElement === el.element) el.setSelectionRange(target, target);
			});
		}
	}

	/** Send succeeded — the refs rode the body; drop the ledger. */
	clearInsertedRefs() {
		this.insertedRefs.clear();
	}

	/** Rows staged for the pending lobby message (ids → attachment_ids). */
	get stagedAttachments(): Attachment[] {
		return this.files.items;
	}
	set stagedAttachments(items: Attachment[]) {
		if (items.length === 0) this.files.clearItems();
		else this.files.items = items;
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
	/**
	 * Remove one staged chip. Goes THROUGH the manager (not a local filter) so
	 * the chip's own unclaimed server row is purged too — filtering the array by
	 * hand was the lobby's orphan source (ATT-015).
	 */
	removeStagedAttachment(id: string) {
		// the chip's ref leaves the body with it (compose stays in sync)
		const snippet = this.insertedRefs.get(id);
		if (snippet) {
			this.composerText = this.composerText.replace(snippet, "").replace(/  +/g, " ");
			this.insertedRefs.delete(id);
		}
		void this.files.removeItem(id);
	}
	/** Tear the lobby composer down: abort in flight, discard drafts. */
	discardDraft() {
		void this.files.discardHeld();
	}
}
