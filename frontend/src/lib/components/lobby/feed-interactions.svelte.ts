/**
 * feed-interactions.svelte.ts — LobbyFeed's message-interaction engine,
 * extracted from LobbyFeed.svelte (phase-4 modularization).
 *
 * One class owning the ChatBox-parity interaction set on lobby rows:
 *   - stream pins (load / toggle / is-pinned) + saved flags
 *   - reactions (optimistic toggle through reactionsApi)
 *   - message selection + keyboard handling (↑↓ e d r q p s R x i Enter
 *     Esc, the vim `g` prefix: gg/G/gt/gl) and the normal-mode dispatcher
 *     (`consume`) that the component's registered "stream-lobby" keyboard
 *     surface delegates to
 *   - reply/quote into the shared composer (replyTargets bind + composer
 *     text/input refs), edit + delete of own messages, >>ref jump-to
 *
 * The component keeps the keyboard surface registration (id "stream-lobby",
 * priority 10) and the reactionRefs record; everything else flows in
 * through the deps object — plain getters so every read happens at call
 * time and stays reactive (props, $bindables, derived feed data).
 */
import { messagesApi, reactionsApi, savedApi, topicsApi } from "$lib/services/api";
import type { Message, StreamActivityItem } from "$lib/types";
import { shortIdOf, type ShortIdMaps } from "$lib/utils/chat-refs";
import { createKeyboardList, isTypingTarget } from "$lib/utils/keyboard-list.svelte";
import { joinStreamCall } from "$lib/services/call-join";
import { confirmDialog } from "$lib/services/dialogs.svelte";
import {
	currentUserId,
	isOwnItem,
	itemReactionsOf,
	type FeedGroup,
	type FeedMessage,
} from "./lobby-helpers";
import type { LobbyState } from "./lobby-state.svelte";

export interface FeedInteractionsDeps {
	/** Shared lobby state — items/pendingItems/composer refs/scroll state. */
	lobby: LobbyState;
	get streamId(): string;
	/** Day-grouped feed (message rows only are navigable). */
	get feedGroups(): FeedGroup[];
	/** ChatBox-parity oldest-first message view — parent-derived. */
	get feedMessages(): FeedMessage[];
	get shortIdMaps(): ShortIdMaps;
	/** Locally-tracked edits — $bindable, written through on save. */
	get editedLocally(): Record<string, boolean>;
	set editedLocally(value: Record<string, boolean>);
	/** MULTIPLE REPLIES (2026-10-28): staged targets — each sends its own
	 * >>ref line. $bindable, consumed by the composer on send. */
	get replyTargets(): FeedMessage[];
	set replyTargets(value: FeedMessage[]);
	/** Reaction picker instances per feed item (component-owned record). */
	get reactionRefs(): Record<string, { openPicker(): void } | null>;
	get onOpenTopic(): (topicId: string) => void;
	/** Click the composer's hidden attach input (`x` quick-key). */
	get onAttach(): () => void;
	/** Open the shared user profile card by id (mention badge clicks). */
	openProfileById(id: string, nameHint: string, anchor: HTMLElement): void;
}

export class FeedInteractions {
	readonly deps: FeedInteractionsDeps;

	constructor(deps: FeedInteractionsDeps) {
		this.deps = deps;
		// Saved flags hydrate once per instance (same cadence the component's
		// script-level fire had before the extraction).
		this.historySaved();
	}

	// Convenience reactive getters — call-time reads through the deps.
	private get lobby(): LobbyState {
		return this.deps.lobby;
	}
	private get streamId(): string {
		return this.deps.streamId;
	}
	private get feedMessages(): FeedMessage[] {
		return this.deps.feedMessages;
	}
	private get shortIdMaps(): ShortIdMaps {
		return this.deps.shortIdMaps;
	}
	private get reactionRefs(): Record<string, { openPicker(): void } | null> {
		return this.deps.reactionRefs;
	}
	/** Indirection for the kbItems $derived below: field initializers may
	 *  not reference `this.deps` directly (TS use-before-init), and the
	 *  derived evaluates lazily — on first read, after construction. */
	private groups(): FeedGroup[] {
		return this.deps.feedGroups;
	}

	// ── Lobby pins (stream-scoped message pins — pinned at top of lobby) ──
	lobbyPins = $state<any[]>([]);
	pinBusy = $state(false);
	lobbyMessagePins = $derived(this.lobbyPins.filter((pin) => pin.kind === "message" && pin.message_id));

	async loadLobbyPins() {
		if (!this.streamId) return;
		try {
			this.lobbyPins = (await topicsApi.listPins(this.streamId)) as any[];
		} catch {
			this.lobbyPins = [];
		}
	}

	async toggleLobbyPin(item: { id: string; message_id?: string; topic_id?: string; type?: string }) {
		const messageId = item.message_id ?? (item.type === "message.created" ? item.id : null);
		if (!messageId || this.pinBusy) return;
		this.pinBusy = true;
		try {
			const existing = this.lobbyMessagePins.find((pin) => pin.message_id === messageId);
			if (existing) await topicsApi.unpin(existing.id);
			else await topicsApi.pin(this.streamId, { message_id: messageId });
			await this.loadLobbyPins();
		} finally {
			this.pinBusy = false;
		}
	}

	isLobbyPinned(item: { id: string; message_id?: string }) {
		return this.lobbyMessagePins.some((pin) => pin.message_id === (item.id));
	}

	/** Unpin straight from the lobby pinned bar (2026-11-16 user ask —
	 *  every pinned item must be unpinnable where it is pinned). The raw
	 *  listPins entries key by the stream-pin id, exactly what the delete
	 *  endpoint takes; topicsApi.unpin also invalidates the coalesced
	 *  pinned-items caches, so the topic bars stay truthful. */
	async unpinLobbyPin(pin: { id: string }) {
		if (this.pinBusy) return;
		this.pinBusy = true;
		try {
			await topicsApi.unpin(pin.id);
			await this.loadLobbyPins();
		} finally {
			this.pinBusy = false;
		}
	}

	// ── Reactions + save on lobby rows (ChatBox parity) ──
	lobbySaved = $state<Record<string, boolean>>({});

	/** Hydrate the saved flags once per instance (fire-and-forget). */
	historySaved() {
		void savedApi.list(200).then(
			(r) => {
				const map: Record<string, boolean> = {};
				for (const it of r.items) map[it.message_id] = true;
				this.lobbySaved = map;
			},
			() => {},
		);
	}

	itemReactions(item: StreamActivityItem) {
		return itemReactionsOf(item);
	}

	async toggleLobbyReaction(item: StreamActivityItem, emoji: string) {
		if (!emoji) return;
		const messageId = item.id;
		const mine = this.itemReactions(item).some((r) => r.emoji === emoji && r.user_id === currentUserId);
		const optimistic = mine
			? this.itemReactions(item).filter((r) => !(r.emoji === emoji && r.user_id === currentUserId))
			: [...this.itemReactions(item), { emoji, user_id: currentUserId, user_name: "you" }];
		this.lobby.items = this.lobby.items.map((i) => (i.id === item.id ? { ...i, reactions: optimistic } : i));
		try {
			if (mine) await reactionsApi.remove(messageId, emoji);
			else await reactionsApi.add(messageId, emoji);
		} catch {
			this.lobby.items = this.lobby.items.map((i) => (i.id === item.id ? { ...i, reactions: this.itemReactions(item) } : i));
		}
	}

	async toggleLobbySave(item: StreamActivityItem) {
		const messageId = item.id;
		const isSaved = !!this.lobbySaved[messageId];
		this.lobbySaved = { ...this.lobbySaved, [messageId]: !isSaved };
		try {
			if (isSaved) await savedApi.remove(messageId);
			else await savedApi.add(messageId);
		} catch {
			this.lobbySaved = { ...this.lobbySaved, [messageId]: isSaved };
		}
	}

	// ── ChatBox-parity message interactions ─────────────────────────────
	// The lobby's message rows share the topic ChatBox's feature set:
	// >>shortid reply refs, reply/quote, edit/delete own messages,
	// keyboard navigation (↑↓ e d r q x), mention autocomplete, document
	// attachments and the Sprinty typing pill. Extracted rendering lives in
	// ChatMessageBody so both surfaces look identical.
	// currentUserId / isBotItem / isOwnItem live in lobby-helpers.ts.
	selectedMessageId = $state<string | null>(null);
	flashId = $state<string | null>(null);
	editingItemId = $state<string | null>(null);
	deleteBusy = $state(false);

	// vim `g` prefix while a message is selected (ChatBox feedGPrefix parity)
	selectedPendingG = false;
	selectedGTimer: ReturnType<typeof setTimeout> | null = null;

	// ── Quick keys over the lobby feed (↑/↓ or j/k CYCLE, Enter opens,
	// f narrows, r replies, c/C quick calls, gt/gl views) ──
	// Only message rows are navigable — system activities (status changes
	// etc.) render as .fi rows without data-kb-row and must not receive
	// the selection, or ↑/↓ would land on an invisible index.
	kbItems = $derived(
		this.groups().flatMap((g) => g.items).filter((i) => i.type === "message.created"),
	);
	kbList = createKeyboardList<StreamActivityItem>({
		items: () => this.kbItems,
		// ↑/↓ CYCLE through the whole feed (user preference 2026-10) —
		// newest wraps to oldest and back instead of stopping at the ends
		wrap: true,
		onOpen: (item) => this.deps.onOpenTopic(item.topic_id),
		onGCommand: (key) => {
			// gt → task board · gl → stay in the lobby (no-op, consumed)
			if (key === "t") {
				document.dispatchEvent(new CustomEvent("sf-stream-view", { detail: "tasks" }));
				return true;
			}
			if (key === "l") return true;
			return false;
		},
		onAction: (key, item) => {
			if (key === "f") {
				this.lobby.narrow(item.topic_id);
				return true;
			}
			if (key === "r") {
				const m = this.itemFor(item.id);
				if (m) {
					this.startReply(m);
					return true;
				}
			}
			return false;
		},
		rowSelector: "[data-kb-row]",
	});
	kbIndex = $derived(this.kbList.index);

	itemIndex(id: string): number {
		return this.feedMessages.findIndex((m) => m.id === id);
	}

	itemFor(id: string) {
		return this.feedMessages.find((m) => m.id === id) ?? null;
	}

	/** Select a message row — also reached from LobbyComposer (ArrowUp from
	 *  the composer's first line selects the newest message). */
	selectMessage(id: string | null) {
		this.selectedMessageId = id;
		if (id) {
			// Message-level selection takes over from the quick-key list —
			// clear its highlight so arrows never drive both at once.
			this.kbList.clear();
			const el = document.querySelector(`.message[data-message-id="${id}"]`);
			el?.scrollIntoView({ block: "nearest", behavior: "smooth" });
		}
	}

	jumpToMessage(id: string) {
		// a jumped-to ref may live in an older page — load history until the
		// target is present (bounded), then flash it
		let hops = 0;
		const tryJump = () => {
			if (this.itemFor(id)) {
				this.selectMessage(id);
				this.flashId = id;
				setTimeout(() => {
					if (this.flashId === id) this.flashId = null;
				}, 1400);
			} else if (this.lobby.hasMore && hops < 6) {
				hops += 1;
				void this.lobby.loadMore(this.streamId, this.lobby.typesParam).then(tryJump);
			}
		};
		tryJump();
	}

	// Bound as a class field: the template passes the method reference
	// straight to onclick (onclick={interactions.handleFeedClick}) — a
	// regular method would run with `this` = the element and lose the
	// instance (every lobby >>ref click threw jumpToMessage-not-a-function).
	handleFeedClick = (e: MouseEvent) => {
		// @mentions (2026-12): a user-mention badge opens the profile card —
		// same contract as the chat surface's delegation.
		const mention = (e.target as HTMLElement).closest?.(".mention-badge-user");
		if (mention) {
			const id = mention.getAttribute("data-mention-id");
			if (id) {
				e.preventDefault();
				this.deps.openProfileById(id, (mention.textContent ?? "").replace(/^@/, ""), mention as HTMLElement);
				return;
			}
		}
		// .msg-ref = >>ref in a body · .msg-backlink = cross-ref chip on the
		// top bar (4chan-style backlinks) — both carry data-target-id
		const ref = (e.target as HTMLElement).closest?.(".msg-ref, .msg-backlink");
		if (!ref) return;
		const targetId = ref.getAttribute("data-target-id");
		if (!targetId) return;
		e.preventDefault();
		this.jumpToMessage(targetId);
	};

	startReply(m: Message) {
		const targets = this.deps.replyTargets;
		if (!targets.some((t) => t.id === m.id)) {
			this.deps.replyTargets = [...targets, m as FeedMessage].slice(-5);
		}
		// REPLY INTO THE SOURCE TOPIC (2026-12-12 user ask): a lobby reply to
		// a message from topic X posts INTO topic X — not into the composer's
		// current target. Flip the composer target to the message's own topic
		// (marked picked so the default-target effect can't steal it back);
		// lobby-topic rows keep the lobby target, so replies to lobby chat
		// behave exactly as before. The target breadcrumb updates reactively.
		if (m.topic_id && m.topic_id !== this.lobby.composerTarget) {
			this.lobby.composerTarget = m.topic_id;
			this.lobby.targetPicked = true;
		}
		this.selectMessage(null);
		this.lobby.composerInputRef?.focus();
	}

	quoteItem(m: Message) {
		const sel = window.getSelection();
		const quoted = (() => {
			const text = sel?.toString().trim();
			if (text && sel?.anchorNode) {
				const host = (
					sel.anchorNode.nodeType === 3
						? sel.anchorNode.parentElement
						: (sel.anchorNode as HTMLElement)
				)?.closest(".message");
				if (host?.getAttribute("data-message-id") === m.id)
					return text.slice(0, 500);
			}
			return m.content.slice(0, 500);
		})();
		const quoteBlock = `>>${shortIdOf(this.shortIdMaps, m.id)}\n${quoted.split("\n").map((l: string) => `> ${l}`).join("\n")}`;
		this.lobby.composerText = this.lobby.composerText.trim()
			? `${this.lobby.composerText.trimEnd()}\n\n${quoteBlock}\n`
			: `${quoteBlock}\n`;
		this.selectMessage(null);
		this.lobby.composerInputRef?.focus();
	}

	navigateSelection(dir: 1 | -1) {
		if (!this.selectedMessageId) return;
		if (this.feedMessages.length === 0) return;
		// CYCLE: wraps newest → oldest so ↑/↓ always moves (Enter/i go to
		// the composer instead).
		const idx = this.itemIndex(this.selectedMessageId);
		const next = (idx + dir + this.feedMessages.length) % this.feedMessages.length;
		this.selectMessage(this.feedMessages[next].id);
	}

	// ── vim `g` prefix while a message is selected (ChatBox feedGPrefix parity) ──
	// gg → oldest (first message) · G → newest · gt → task board ·
	// gl → already here (consumed no-op). Driving the message selection
	// here keeps a selected state from leaking vim keys down into the
	// no-selection quick-key list — that moved a second, frozen .kbsel
	// highlight while the real selection stayed put ("vim keys broken").
	selectedGPrefix(e: KeyboardEvent): boolean {
		if (e.metaKey || e.ctrlKey || e.altKey) {
			this.selectedPendingG = false;
			return false;
		}
		if (e.key === "g") {
			if (this.selectedPendingG) {
				this.selectedPendingG = false;
				const first = this.feedMessages[0];
				if (first) this.selectMessage(first.id);
				return true;
			}
			this.selectedPendingG = true;
			if (this.selectedGTimer) clearTimeout(this.selectedGTimer);
			this.selectedGTimer = setTimeout(() => (this.selectedPendingG = false), 1000);
			return true;
		}
		if (e.key === "G") {
			this.selectedPendingG = false;
			const last = this.feedMessages[this.feedMessages.length - 1];
			if (last) this.selectMessage(last.id);
			return true;
		}
		if (this.selectedPendingG && e.key === "t") {
			this.selectedPendingG = false;
			e.preventDefault();
			document.dispatchEvent(new CustomEvent("sf-stream-view", { detail: "tasks" }));
			return true;
		}
		if (this.selectedPendingG && e.key === "l") {
			this.selectedPendingG = false; // already in the lobby — consumed no-op
			return true;
		}
		this.selectedPendingG = false;
		return false;
	}

	keyboardHandler(e: KeyboardEvent): boolean {
		if (!this.selectedMessageId) return false;
		if (this.editingItemId) return false;
		if (isTypingTarget(e.target)) return false;
		const selected = this.itemFor(this.selectedMessageId);
		if (!selected) {
			this.selectMessage(null);
			return false;
		}
		const plain = !e.metaKey && !e.ctrlKey && !e.altKey;
		if (plain && this.selectedGPrefix(e)) {
			return true;
		}
		// feedMessages is oldest-first (ChatBox parity): ↓/j = newer =
		// visually DOWN, ↑/k = older = visually UP. CYCLE wraps both ends.
		if (e.key === "ArrowUp" || e.key === "k") {
			e.preventDefault();
			this.navigateSelection(-1);
		} else if (e.key === "ArrowDown" || e.key === "j") {
			e.preventDefault();
			this.navigateSelection(1);
		} else if (e.key === "e" && plain) {
			if (isOwnItem(selected.activity)) {
				e.preventDefault();
				this.selectMessage(null);
				this.editingItemId = selected.id;
			}
		} else if (e.key === "d" && plain) {
			if (isOwnItem(selected.activity)) {
				e.preventDefault();
				void this.askDeleteMessage(selected);
			}
		} else if (e.key === "r" && plain) {
			e.preventDefault();
			this.startReply(selected);
		} else if (e.key === "q" && plain) {
			e.preventDefault();
			this.quoteItem(selected);
		} else if (e.key === "p" && plain) {
			e.preventDefault();
			void this.toggleLobbyPin(selected.activity);
		} else if (e.key === "s" && plain) {
			e.preventDefault();
			void this.toggleLobbySave(selected.activity);
		} else if (e.key === "R" && plain) {
			e.preventDefault();
			this.reactionRefs[selected.id]?.openPicker();
		} else if (e.key === "x" && plain) {
			e.preventDefault();
			this.selectMessage(null);
			this.deps.onAttach();
		} else if ((e.key === "Enter" || e.key === "i") && plain) {
			e.preventDefault();
			this.selectMessage(null);
			this.lobby.composerInputRef?.focus();
		} else if (e.key === "Escape") {
			e.preventDefault();
			this.selectMessage(null);
		} else {
			return false; // not a message key — let the quick-key list try
		}
		return true;
	}

	/** Normal-mode dispatcher — the component's registered "stream-lobby"
	 *  keyboard surface delegates its `consume` here. */
	consume(e: KeyboardEvent): boolean {
		if (this.editingItemId) return false;
		if (isTypingTarget(e.target)) return false;
		const plain = !e.metaKey && !e.ctrlKey && !e.altKey;
		// A clicked / >>ref-jumped message takes precedence over the
		// quick-key list so arrows never drive both selections at once.
		if (this.selectedMessageId) {
			if (this.keyboardHandler(e)) return true;
		}
		// Topic-level quick call — `c`/`C` (stream lobby, meeting mode).
		if (plain && (e.key === "c" || e.key === "C")) {
			e.preventDefault();
			void joinStreamCall(this.streamId, "meeting").catch((err) =>
				console.error("quick call failed:", err),
			);
			return true;
		}
		// Quick reply: `r` with nothing selected replies to the NEWEST
		// message — one keypress from read-only to composing a reply.
		// (With a quick-key row selected, onAction `r` replies to it.)
		if (plain && e.key === "r" && this.kbList.index < 0 && !this.selectedMessageId) {
			const last = this.kbItems[this.kbItems.length - 1];
			if (last) {
				e.preventDefault();
				const m = this.itemFor(last.id);
				if (m) {
					this.startReply(m);
					return true;
				}
			}
		}
		// R (shift+R, 2026-12) with nothing selected ENABLES AUTO-REPLY-LAST-
		// THREAD mode — the composer follows the newest thread instead of
		// parking on the lobby. ENABLE-ONLY (2026-12 user mandate): pressing R
		// again never turns the mode OFF — to take control back, pick a target
		// manually or use the in-composer chip. With a SELECTED message R is
		// the reaction picker (keyboardHandler) and never reaches here; while
		// typing, isTypingTarget already returned.
		if (plain && e.key === "R" && !this.selectedMessageId) {
			e.preventDefault();
			if (!this.lobby.replyLastThread) this.lobby.toggleReplyLastThread();
			this.lobby.composerInputRef?.focus();
			return true;
		}
		// `i` (vim insert) from anywhere on the feed — fresh page, after Esc
		// cleared a selection, or with a quick-key row highlighted — drops
		// the caret into the composer. ChatBox/TopicView parity (the cheat
		// sheet promises `i` → insert mode everywhere); with a selected
		// message keyboardHandler handles it (deselect + focus).
		if (plain && e.key === "i" && !this.selectedMessageId) {
			e.preventDefault();
			this.lobby.composerInputRef?.focus();
			return true;
		}
		if (plain && this.kbList.index < 0) {
			// chat convention: ↑/↓ from nothing enter at the NEWEST message
			// (bottom of the feed) — ↑ then walks upward through history
			if (e.key === "ArrowUp" || e.key === "ArrowDown" || e.key === "k" || e.key === "j") {
				e.preventDefault();
				this.kbList.selectLast();
				return true;
			}
			// focus recovery (ChatBox parity): Enter from nothing returns to
			// the composer instead of doing nothing. With a quick-key row
			// highlighted Enter still opens that row's topic (kbList onOpen).
			if (e.key === "Enter") {
				e.preventDefault();
				this.lobby.composerInputRef?.focus();
				return true;
			}
		}
		return this.kbList.consume(e);
	}

	// ── edit / delete own messages (same APIs as the topic ChatBox) ─────
	async saveEdit(m: Message, content: string) {
		const ok = await messagesApi.updateMessage(m.id, content);
		this.editingItemId = null;
		if (ok) {
			this.deps.editedLocally = { ...this.deps.editedLocally, [m.id]: true };
			this.lobby.items = this.lobby.items.map((i) => (i.id === m.id ? { ...i, content } : i));
		}
	}

	/** Confirm + delete — the confirm UI is the shared dialog service
	    (DialogHost), replacing the per-component ConfirmDialog instance. */
	async askDeleteMessage(target: Message): Promise<void> {
		const ok = await confirmDialog({
			title: "Delete message",
			message: "This message will be removed for everyone. This cannot be undone.",
			confirmText: "Delete",
			danger: true,
		});
		if (!ok) return;
		this.deleteBusy = true;
		const removed = await messagesApi.deleteMessage(target.id);
		this.deleteBusy = false;
		if (removed) {
			this.lobby.items = this.lobby.items.filter((i) => i.id !== target.id);
			this.lobby.pendingItems = this.lobby.pendingItems.filter((i) => i.id !== target.id);
			if (this.deps.replyTargets.some((t) => t.id === target.id)) {
				this.deps.replyTargets = this.deps.replyTargets.filter((t) => t.id !== target.id);
			}
		}
	}
}
