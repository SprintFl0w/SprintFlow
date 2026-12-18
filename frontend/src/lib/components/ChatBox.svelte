<!--
	ChatBox — the sprint-topic / DM conversation surface (orchestrator).

	The 3.3k-line monolith was modularized (behavior-preserving); the parts
	(all under components/chat/ unless noted):

	  chat-state.svelte.ts        reactive stores (messages, pins, typing,
	                              selection, composer, sprinty sessions)
	  chat-message-pipeline.ts    pure: sender classification + dividers/time
	  chat-scroll.ts              pure: scroll anchoring / reveal math
	  chat-typing.ts              pure: typing label + typing_indicator handler
	  chat-sessions.ts            pure: Sprinty DM session divider math
	  chat-pins.ts                pure: pinned-chip text/foreign/entry builders
	  chat-slash.ts               pure: post-message / slash-command HTTP glue
	  chat-keyboard.ts            pure: topic keyboard surface + composer keys
	  chat-send.ts                pure: send pipeline (sendMessage/slash/reply)
	  ChatMessageList.svelte      list chrome (loading/empty/pins/sessions/
	                              dividers); rows arrive via the `row` snippet
	                              (row markup + its CSS stay HERE — snippet
	                              content compiles in the defining component)
	  ChatMessageActions.svelte   per-row hover/selected action strip
	  ChatMessageMeta.svelte      per-row sender line (roles/mention/time) + the body-row #shortid variant
	  ChatPinnedBar.svelte        the pinned strip (TOPIC-scoped, cap 3 server-side)
	  ChatComposer.svelte         composer pill + banners + attachments + help
	  ChatCommandHelp.svelte      the /help command reference panel

	Hard invariants (AGENTS.md — do not regress):
	  - the pinned bar is TOPIC-scoped (`topicPins = p.topic_id === topicId`),
	    chips keyed by `id`, `?message=` deep link consumed once then stripped;
	  - the DM policy banner keeps history readable and only disables writing;
	  - typing events, attachment uploads and slash commands behave identically;
	  - the #shortid (reply affordance) rides NEXT TO THE BODY via
	    ChatMessageMeta variant="id" — the hover action strip parks on the
	    meta corner, which carries ONLY the (non-clickable) timestamp
	    (2026-10-31); ANY message-row change re-tests ALL THREE merge styles
	    (node frontend/message-grouping-e2e.tmp.mjs).

	NOTE: the old component carried ~30 dead CSS rules (pruned at compile —
	every one appeared in the baseline "Unused CSS selector" warning list,
	e.g. .status-dot/.suggestion-item/.mention-badge-*). They are deleted
	here; rendered output is unchanged.
-->
<script lang="ts">
	import { onDestroy, tick, untrack } from "svelte";
	import { fly } from "svelte/transition";
	import { cubicOut } from "svelte/easing";
	import { browser } from "$app/environment";
	import { page } from "$app/stores";
	import { goto } from "$app/navigation";
	import { messagesApi, dashboardApi } from "$lib/services/api";
	import type { StreamPinnedItem } from "$lib/services/api";
	import type { Message, Topic } from "$lib/types";
	import { wsService } from "$lib/services/websocket";
	import { dmPolicy } from "$lib/services/dm-policy.svelte";
	import { composerMode } from "$lib/stores/composer-mode";
	import { joinTopicCall } from "$lib/services/call-join";
	import { confirmDialog } from "$lib/services/dialogs.svelte";
	import {
		stableShortIdMaps,
		renderMessageHtml,
		resolveShortId,
		shortIdOf,
		splitReplyRefs,
		buildBacklinks,
		buildLeadingRefHtml,
		type ShortIdMaps,
	} from "$lib/utils/chat-refs";
	import { matchSlashCommands } from "$lib/utils/chat-commands";
	import { askSprinty } from "$lib/services/ask-sprinty";
	import { insertMention } from "$lib/utils/mentions";
	import { registerKeyboardSurface } from "$lib/utils/keyboard-mode.svelte";
	import EditMessageComposer from "$lib/components/EditMessageComposer.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import SprintyAvatar from "$lib/components/SprintyAvatar.svelte";
	import ChatMessageBody from "$lib/components/ChatMessageBody.svelte";
	import ReactionBar from "$lib/components/ReactionBar.svelte";
	import PollCard from "$lib/components/PollCard.svelte";
	import RefPreviewPopup from "./chat/RefPreviewPopup.svelte";
	import { createRefHover, type RefPreviewData } from "./chat/ref-hover";
	import ChatMessageList from "./chat/ChatMessageList.svelte";
	import ChatMessageActions from "./chat/ChatMessageActions.svelte";
	import ChatMessageMeta from "./chat/ChatMessageMeta.svelte";
	import ChatComposer from "./chat/ChatComposer.svelte";
	import type { ComposerTextInput } from "$lib/utils/composer-input";
	import {
		ChatMessagesStore,
		ChatPinsStore,
		ChatTypingStore,
		ChatSelectionStore,
		ChatComposerStore,
		ChatSessionStore,
	} from "./chat/chat-state.svelte";
	import { isBotMessage, isOwnMessage, mentionsMe, buildFlatLeadingMeta } from "./chat/chat-message-pipeline";
	import { messageGrouping } from "./chat/message-grouping.svelte";
	import MoveMessageDialog from "./chat/MoveMessageDialog.svelte";
	import { getSessionUser } from "$lib/services/session";
	import { nearBottom, revealMessage, createMediaLoadAnchor } from "./chat/chat-scroll";
	import { createTypingHandler } from "./chat/chat-typing";
	import { createComposerReserve } from "./chat/composer-reserve";
	import { orderSessions, sessionStartsMap, pendingDivider } from "./chat/chat-sessions";
	import { pinIsForeign } from "./chat/chat-pins";
	import { createChatSend } from "./chat/chat-send";
	import { createTopicKeyboard } from "./chat/chat-keyboard";
	import { profileCard } from "$lib/components/user/user-profile-card.svelte";

	// ── Message grouping levels (Settings → Appearance → Messages) ──
	// off | merged (avatar once per run) | inline (name once per run too;
	// every line carries its own timestamp + #shortid at the end of the
	// message body). DEFAULT is `inline`. Rows themselves stay per-line —
	// ids/actions untouched.
	const groupingOn = $derived(messageGrouping.mode !== "off");
	const inlineMode = $derived(messageGrouping.mode === "inline");
	// >>ref placement follows the level (2026-10-31 user spec): off → the
	// header meta BEFORE the timestamp; merged → the body row beside the
	// #shortid; inline → the trailing corner cluster (time right-most).
	const offMode = $derived(messageGrouping.mode === "off");

	interface Props {
		streamId: string;
		topicId: string;
		/** The open topic (used to detect reactions-powered poll topics). */
		topic?: Topic | null;
		/** Topic-level quick actions wired by the page: `d` opens the due
		    editor, `updated` refreshes the page's topic after a keyboard
		    status/priority/progress cycle. */
		topicActions?: { due?: () => void; updated?: () => void };
	}

	let { streamId, topicId, topic = null, topicActions }: Props = $props();


	// ── Stores — see chat/chat-state.svelte.ts ──────────────────────────
	const msgStore = new ChatMessagesStore();
	const pinsStore = new ChatPinsStore();
	const typingStore = new ChatTypingStore();
	const selection = new ChatSelectionStore();
	const composer = new ChatComposerStore();
	const sessions = new ChatSessionStore();

	// ATT-015: leaving the thread with files still staged must not leave their
	// rows and bytes behind. In flight uploads are aborted and every held row
	// that is still the caller's own UNCLAIMED upload is deleted server-side;
	// rows a send already claimed are protected (see ChatComposerStore/chat-send).
	onDestroy(() => {
		// flush the draft BEFORE teardown (2026-12: the debounced persist could
		// outlive the destroy and drop the last keystrokes on a route switch)
		composer.flushDrafts();
		composer.discardDraft();
	});
	// …and on reload/close, where the SPA never unmounts (pagehide fires for
	// both bfcache-able and final navigations — flushing is idempotent).
	if (typeof window !== "undefined") {
		window.addEventListener("pagehide", () => composer.flushDrafts());
	}

	// Read-only aliases for the template/handlers — writes always go
	// through the store fields above.
	const messages = $derived(msgStore.messages);
	const selectedMessageId = $derived(selection.selectedMessageId);
	const flashId = $derived(selection.flashId);
	const replyTargets = $derived(selection.replyTargets);
	const editingMessageId = $derived(msgStore.editingMessageId);
	const topicPins = $derived.by(() => {
		// A pin can transiently exist twice (local entry + the realtime event
		// that raced the POST response) — a duplicate key in the bar's keyed
		// each breaks it ("2 pinned" for one pin, dead chips). Dedupe by
		// message id, falling back to the entry id for board/topic pins.
		const seen = new Set<string>();
		const out: typeof pinsStore.pins = [];
		for (const p of pinsStore.pins) {
			if (p.topic_id !== topicId) continue;
			const key = p.message_id || p.id;
			if (seen.has(key)) continue;
			seen.add(key);
			out.push(p);
		}
		return out;
	});
	const pinnedMessageIds = $derived(pinsStore.pinnedMessageIds);
	const savedMap = $derived(pinsStore.savedMap);
	const typingUsersList = $derived(typingStore.usersList);
	const typingLabel = $derived(typingStore.label);
	const isSprintyDm = $derived(sessions.isSprintyDm);
	const orderedSessions = $derived.by(() => orderSessions(sessions.sprintySessions));
	const sessionStarts = $derived.by(() =>
		isSprintyDm
			? sessionStartsMap(orderedSessions, messages)
			: new Map<string, import("./chat/chat-sessions").SessionDividerInfo>(),
	);
	// a segment opened after every loaded message — the fresh-session OR
	// just-clicked-Resume pending block under the list
	const pendingDividerInfo = $derived.by(() =>
		isSprintyDm ? pendingDivider(orderedSessions, messages) : null,
	);

	// Stream owner — powers the OWNER role badge on message senders. One
	// cheap fetch per stream (streamsApi.getById now carries owner_id).
	// DM threads skip it: the hidden host stream's owner is meaningless in
	// the DM view, and the fetch used to ride every DM open (2026-11).
	// perf(2026-10-25): session-level per-stream cache — ChatBox remounts
	// on every SPA topic navigation, and the 4s service TTL didn't cover
	// multi-second nav legs (one /streams/{id} per leg).
	let streamOwnerId = $state<string | null>(null);
	$effect(() => {
		const sid = streamId;
		if (!sid) return;
		if ((topic?.topic_type ?? "") === "dm") return;
		let cancelled = false;
		import("$lib/services/api").then(({ streamsApi }) =>
			streamsApi
				.getStreamOwner(sid)
				.then((owner) => {
					if (!cancelled) streamOwnerId = owner;
				})
				.catch(() => {}),
		);
		return () => {
			cancelled = true;
		};
	});

	// Reactions-powered polls: `topic_type="poll"` topics render their first
	// message as a PollCard and vote through message reactions.
	const isPollTopic = $derived((topic?.topic_type ?? "") === "poll");

	// ── Direct-message policy gate ───────────────────────────────────────
	// A DM that the policy refuses keeps its HISTORY (reading is never revoked)
	// and loses the ABILITY TO WRITE: the server 403s every post, so the input
	// and the send button go disabled and the refusal reason is shown instead.
	// Hiding the thread here would contradict the server's own semantics.
	const isDmTopic = $derived((topic?.topic_type ?? "") === "dm");
	$effect(() => {
		if (isDmTopic) void dmPolicy.load();
	});
	const dmBlocked = $derived(isDmTopic && dmPolicy.allowed === false);
	const dmBlockedReason = $derived(
		dmPolicy.reason || "Direct messages are disabled — this thread is read-only.",
	);

	const currentUserId = (() => {
		try {
			return JSON.parse(localStorage.getItem("user") || "{}")?.id || "";
		} catch {
			return "";
		}
	})();

	// ── Move message UI (2026-10-30) ────────────────────────────────────
	// The strip's Move button (own messages + superusers, never first
	// messages) opens the dialog; the LOCAL removal in handleMoved wins over
	// our own `message.moved` WS event (which may arrive before or after the
	// POST response resolves).
	const isSuperuser = (() => {
		const me = getSessionUser();
		return Boolean(me?.isSuperuser ?? (me as Record<string, unknown> | null)?.is_superuser);
	})();
	let movingMessage = $state<Message | null>(null);

	// ── Moderation (2026-12) ────────────────────────────────────────────
	// The strip's Moderate menu renders for FOREIGN messages once the
	// server-stamped right arrives (one fetch per stream per session, same
	// contract as the owner badge). Ban visibility is display-level only —
	// the server re-checks structure (owner/SU) on every call.
	let canModerate = $state(false);
	let canBan = $state(false);
	$effect(() => {
		const sid = streamId;
		if (!sid || (topic?.topic_type ?? "") === "dm") {
			canModerate = false;
			canBan = false;
			return;
		}
		let cancelled = false;
		void import("$lib/services/api").then(({ streamsApi }) =>
			streamsApi
				.canModerateStream(sid)
				.then((can) => {
					if (!cancelled) {
						canModerate = can;
						canBan = can && (streamOwnerId === currentUserId || isSuperuser);
					}
				})
				.catch(() => {}),
		);
		return () => {
			cancelled = true;
		};
	});

	/** Move confirmed server-side: drop the row from the open topic when it
	 *  left it (local removal wins over our own WS event), else upsert. */
	function handleMoved(updated: Message) {
		if (String(updated.topic_id ?? "") !== String(topicId)) {
			msgStore.removeLocal(updated.id);
		} else {
			upsertMessage(updated);
		}
	}

	// Reaction picker instances per message — `R` opens the selected one.
	let reactionRefs: Record<string, { openPicker(): void } | null> = {};

	/** Short-id maps over the loaded messages (>>refs resolve within them). */
	const shortIdMaps = $derived.by(() => stableShortIdMaps(messages.map((m) => m.id)));

	// ── Cross refs (4chan-style) ─────────────────────────────────────────
	// Backlinks: target message → the loaded replies that >>ref it. Shown on
	// the target's top bar (ChatMessageMeta) so a message with several
	// replies can hop back and forth between them.
	const backlinks = $derived.by(() => buildBacklinks(messages, shortIdMaps));

	// Ref-hover popup: hovering >>refs, backlink chips or a #shortid previews
	// the message behind the id (shared controller in chat/ref-hover.ts).
	let refPreview = $state<RefPreviewData | null>(null);
	const refHover = createRefHover((data) => (refPreview = data), {
		container: () => scrollContainer,
		resolve: (id) => messages.find((m) => m.id === id) ?? null,
		// refs can point into unloaded history — fetch the snapshot for the
		// preview (the endpoint 404s strangers, so the leak surface is nil)
		fetchMissing: (id) => msgStore.fetchSingleMessage(id),
	});
	$effect(() => {
		const container = scrollContainer;
		if (!container) return;
		return refHover.attach(container);
	});

	// ── Scroll anchoring ────────────────────────────────────────────────
	let scrollContainer: HTMLDivElement | null = $state(null);
	let messageInputRef: ComposerTextInput | null = $state(null);
	// upload markdown-refs splice at the caret — the composer owns the input
	composer.composerRef = () => messageInputRef;
	let fileInputRef: HTMLInputElement | null = $state(null);
	/** Reader parked at the bottom — latched on scroll events and programmatic
	 *  pins. The pure geometry check goes stale when media ABOVE the viewport
	 *  decodes and grows the content (scrollHeight inflates without a scroll
	 *  event), which used to silently stop "follow new messages" mid-chat. */
	let atBottom = $state(true);

	/** Follow new content when the reader is at the bottom: the latched flag OR
	 *  the live geometry check (either true means "not reading history"). */
	function shouldFollow(): boolean {
		return atBottom || nearBottom(scrollContainer);
	}

	function scrollToBottom() {
		if (!scrollContainer) return;
		// Sync with Svelte's DOM flush (tick) and then the browser's layout pass
		// (double rAF) — replaces the old blind 50ms timeout that raced image
		// decode and landed the view short of the newest message. Runs once per
		// call; media that decodes later is handled by the media-load re-anchor
		// effect below.
		void tick().then(() => {
			requestAnimationFrame(() => {
				requestAnimationFrame(() => {
					if (!scrollContainer) return;
					scrollContainer.scrollTop = scrollContainer.scrollHeight;
					atBottom = true;
				});
			});
		});
	}

	// ── Composer reserve sync ────────────────────────────────────────────
	// The floating composer is bottom-anchored and pure CSS can only reserve
	// a FIXED pad in the message list — sized for the base composer. The
	// typing pill, the reply banner, staged attachments and multi-line
	// drafts all grow the overlay at runtime, which used to slide it in
	// front of the newest messages. Measure the overlay and expose it as
	// --sf-composer-h so `.messages-list` pads to the REAL height, and
	// follow the growth while the reader is parked at the bottom.
	let chatEl = $state<HTMLElement | null>(null);
	$effect(() => {
		if (!chatEl) return;
		return createComposerReserve(
			() => chatEl,
			() => shouldFollow(),
			() => scrollToBottom(),
		);
	});

	// ── Selection / navigation / reply ─────────────────────────────────
	function selectMessage(id: string | null) {
		selection.selectedMessageId = id;
		if (id) {
			revealMessage(id);
		}
	}

	function jumpNow(id: string) {
		jumpGuardUntil = Date.now() + 1500;
		selectMessage(id);
		selection.flashId = id;
		setTimeout(() => {
			if (selection.flashId === id) selection.flashId = null;
		}, 1400);
	}

	/** True while a deep-history locate is paging (guards re-entry). */
	let locatingDeep = false;
	/** Sentinel suppression window around a jump: an auto-load page whose
	 * restore lands right AFTER the jump's scrollTop write would override
	 * it (the reader lands short of the row — "jump needs several clicks").
	 * loadMoreMessages refuses to run inside the window. */
	let jumpGuardUntil = 0;

	/** Height-delta scroll compensation shared by the sentinel's page walk
	 * and the deep-locate bulk walk (the prepended block grows the list
	 * above the viewport — re-pin so the reader's content stays put). */
	async function preserveScroll() {
		const container = scrollContainer;
		const previousHeight = container?.scrollHeight ?? 0;
		const previousTop = container?.scrollTop ?? 0;
		await tick();
		if (container) {
			container.scrollTop = container.scrollHeight - previousHeight + previousTop;
		}
	}

	/** LOCATE (2026-11-11): every pinned item lands on its original
	 *  message. A target outside the rendered window (deep history) loads
	 *  the missing span IN ONE GO — `msgStore.loadUntil` walks history in
	 *  big cursor pages until the target's window is covered (the old
	 *  40-page-per-click cap needed several clicks on deep pins) — then
	 *  jumps. One cheap request resolves the target first: it proves the
	 *  message exists (deleted → silent no-op), yields its created_at for
	 *  the walk bound, and covers the boundary case via upsert. */
	async function locateDeep(id: string) {
		if (locatingDeep) return;
		locatingDeep = true;
		try {
			if (!document.querySelector(`.message[data-message-id="${id}"]`)) {
				const target = await msgStore.fetchSingleMessage(id);
				if (target) {
					await msgStore.loadUntil(topicId, target.created_at, preserveScroll);
					// the walk stops AT the target's window; a target sitting
					// exactly on the covered boundary may still be missing
					if (!msgStore.messages.some((m) => m.id === id)) {
						msgStore.upsert(target);
					}
				}
				// Prepended rows ride the global in:fly entry (y:10, 220ms) — a
				// scrollIntoView measured mid-fly lands ~10px off once it ends.
				// Let the entry transition settle before the jump measures.
				await tick();
				await new Promise((r) => setTimeout(r, 260));
			}
		} finally {
			locatingDeep = false;
		}
		if (document.querySelector(`.message[data-message-id="${id}"]`)) jumpNow(id);
	}

	function jumpToMessage(id: string) {
		if (document.querySelector(`.message[data-message-id="${id}"]`)) {
			jumpNow(id);
			return;
		}
		void locateDeep(id);
	}

	function handleMessagesClick(e: MouseEvent) {
		// @mentions (2026-12): a user-mention badge opens the profile card —
		// same contract as avatar/name clicks. data-mention-type="user".
		const mention = (e.target as HTMLElement).closest?.(".mention-badge-user");
		if (mention) {
			const id = mention.getAttribute("data-mention-id");
			if (id) {
				e.preventDefault();
				profileCard.open(
					{ id, name: (mention.textContent ?? "").replace(/^@/, "") },
					mention as HTMLElement,
					{ streamId, topicId, composer: () => messageInputRef },
				);
			}
			return;
		}
		const ref = (e.target as HTMLElement).closest?.(".msg-ref, .msg-backlink");
		if (!ref) return;
		const targetId = ref.getAttribute("data-target-id");
		if (!targetId) return;
		e.preventDefault();
		jumpToMessage(targetId);
	}

	/** MULTIPLE REPLIES (2026-10-28): repeated reply clicks STAGE more
	 * targets (one >>ref line each on send); the banner ✕ removes one. */
	function startReply(m: Message) {
		if (!selection.replyTargets.some((t) => t.id === m.id)) {
			selection.replyTargets = [...selection.replyTargets, m].slice(-5);
		}
		selectMessage(null);
		messageInputRef?.focus();
	}

	function cancelReply(id?: string) {
		if (id == null) selection.replyTargets = [];
		else selection.replyTargets = selection.replyTargets.filter((t) => t.id !== id);
	}

	function quoteMessage(m: Message) {
		// quote the text the user selected inside the message, else the whole body
		const sel = window.getSelection();
		const quoted = (() => {
			const text = sel?.toString().trim();
			if (text && sel?.anchorNode) {
				const host = (sel.anchorNode.nodeType === 3 ? sel.anchorNode.parentElement : (sel.anchorNode as HTMLElement))?.closest(".message");
				if (host?.getAttribute("data-message-id") === m.id) return text.slice(0, 500);
			}
			return m.content.slice(0, 500);
		})();
		const quoteBlock = `>>${shortIdOf(shortIdMaps, m.id)}\n${quoted.split("\n").map((l) => `> ${l}`).join("\n")}`;
		composer.newMessage = composer.newMessage.trim() ? `${composer.newMessage.trimEnd()}\n\n${quoteBlock}\n` : `${quoteBlock}\n`;
		selectMessage(null);
		messageInputRef?.focus();
	}

	// ── Edit / delete own messages ─────────────────────────────────────
	function startEdit(m: Message) {
		msgStore.editingMessageId = m.id;
	}

	async function saveEdit(m: Message, content: string) {
		const fresh = await msgStore.saveEdit(m, content);
		if (fresh) upsertMessage(fresh);
	}

	/** Confirm + delete — the confirm UI is the shared dialog service
	    (DialogHost), replacing the per-component ConfirmDialog instance. */
	async function askDeleteMessage(target: Message): Promise<void> {
		const ok = await confirmDialog({
			title: "Delete message",
			message: "This message will be removed for everyone. This cannot be undone.",
			confirmText: "Delete",
			danger: true,
		});
		if (!ok) return;
		msgStore.deleteBusy = true;
		const removed = await messagesApi.deleteMessage(target.id);
		msgStore.deleteBusy = false;
		if (removed) {
			msgStore.removeLocal(target.id);
		}
	}

	// ── Sprinty sessions (DM private chats group the conversation) ─────
	async function refreshSprintySessions() {
		await sessions.refresh(topicId, sessions.isSprintyDm);
	}

	// Detect the Sprinty DM once the topic is known: a dm topic whose peer
	// (the participant that is not me) is a system bot.
	$effect(() => {
		const currentTopic = topic;
		const id = topicId;
		if (!currentTopic || !id || (currentTopic.topic_type ?? "") !== "dm") {
			sessions.isSprintyDm = false;
			return;
		}
		let cancelled = false;
		(async () => {
			try {
				const bots = await dashboardApi.bots();
				if (cancelled) return;
				const botIds = new Set(bots.map((b) => String(b.user_id)));
				const peers = [currentTopic.reporter_id, currentTopic.assignee_id].map(String);
				sessions.isSprintyDm = peers.some((pid) => pid && botIds.has(pid) && pid !== currentUserId);
				if (sessions.isSprintyDm) await refreshSprintySessions();
			} catch {
				sessions.isSprintyDm = false;
			}
		})();
		return () => {
			cancelled = true;
		};
	});

	async function startNewSprintySession() {
		if (!topicId || sessions.sessionsBusy) return;
		sessions.sessionsBusy = true;
		try {
			const fresh = await sessions.newSession(topicId);
			if (fresh) {
				sessions.sprintySessions = [fresh, ...sessions.sprintySessions];
				// the fresh block renders at the list's end — bring it into view
				await tick();
				scrollContainer?.scrollTo({
					top: scrollContainer.scrollHeight,
					behavior: "smooth",
				});
			}
		} finally {
			sessions.sessionsBusy = false;
		}
	}

	async function resumeSprintySession(sessionId: string) {
		if (!topicId || sessions.sessionsBusy) return;
		sessions.sessionsBusy = true;
		try {
			const resumed = await sessions.resume(sessionId);
			if (resumed) {
				// the authoritative list re-marks is_current + dividers; the
				// store's optimistic swap already shows the pending block
				await sessions.refresh(topicId, true);
				await tick();
				scrollContainer?.scrollTo({
					top: scrollContainer.scrollHeight,
					behavior: "smooth",
				});
			}
		} finally {
			sessions.sessionsBusy = false;
		}
	}

	// ── Reactions ────────────────────────────────────────────────────────
	// reaction.added/removed carry the full updated reaction set for the
	// message — swap it in place, no refetch. Works for polls too (votes
	// ARE reactions, so poll tallies update live through the same events).
	const reactionHandler = (data: any) => {
		if (data.topic_id !== topicId) return;
		if (!data.message_id) return;
		msgStore.applyReactions(data.message_id, data.reactions ?? []);
	};

	async function toggleReaction(message: Message, emoji: string) {
		await msgStore.toggleReaction(message, emoji, currentUserId);
	}

	// ── Saved items & the STREAM pinned bar ─────────────────────────────
	// `pins` holds the STREAM's merged pinned items (pinsApi.forStream): the
	// board's topic/doc pins, the lobby's message pins AND every topic's
	// pinned messages. The bar therefore shows the same list on every topic
	// of the stream — a pin made elsewhere navigates there, a pin in this
	// topic scrolls to it in place. TOPIC-SCOPED (2026-10-01): `topicPins`
	// above keeps only `p.topic_id === topicId`.

	/** Chip click — jump in place for this topic's message pins, navigate
	 *  (with the ?message= deep link) for sibling/board pins. */
	function openPin(p: StreamPinnedItem) {
		if (!p.topic_id) return;
		if (p.kind === "topic" || p.kind === "doc") {
			void goto(`/streams/${streamId}/topics/${p.topic_id}`);
			return;
		}
		if (!pinIsForeign(p, topicId) && p.message_id) {
			jumpToMessage(p.message_id);
			return;
		}
		void goto(
			p.message_id
				? `/streams/${streamId}/topics/${p.topic_id}?message=${p.message_id}`
				: `/streams/${streamId}/topics/${p.topic_id}`,
		);
	}

	async function toggleSave(message: Message) {
		await pinsStore.toggleSave(message);
	}

	async function togglePin(message: Message) {
		await pinsStore.togglePin(message, {
			topicId,
			topicSubject: topic?.subject ?? null,
			currentUserId,
		});
	}

	/** Unpin straight from the pinned bar (2026-11-16 user ask — every
	 *  pinned item must be unpinnable where it is pinned, topic + DM). */
	async function unpinFromBar(p: StreamPinnedItem) {
		await pinsStore.unpinEntry(p);
	}

	// Other viewers' pins arrive via realtime (sibling-topic events refetch).
	const pinHandler = (data: any) => {
		void pinsStore.handlePinEvent(data, {
			topicId,
			streamId,
			topicSubject: topic?.subject ?? null,
			currentUserId,
			fetchMessage: (id) => msgStore.fetchSingleMessage(id),
		});
	};

	// Bookmark pings ride the personal channel (message.saved/unsaved) —
	// keep the per-message 💾 marker truthful across tabs.
	const savedHandler = (data: any) => {
		pinsStore.applySavedEvent(data?.message_id, data?.type === "message.saved");
	};

	// Everything pinned in this stream (the bar is stream-wide by design).
	$effect(() => {
		if (!streamId) return;
		if (!topicId) return;
		pinsStore.pins = [];
		pinsStore.pinsOpen = false;
		// a pending debounced sibling-pin refetch belongs to the PREVIOUS
		// context — drop it so it can't clobber this fresh load
		pinsStore.cancelScheduledRefresh();
		typingStore.typingUsers = {};
		pinsStore.load(streamId, topicId);
		// hydrate the bookmark markers (TTL-guarded inside the store — the
		// per-topic-switch re-runs never re-fetch inside the window)
		void pinsStore.loadSaved();
	});

	// ── Per-topic drafts (QA 2026-10-24 "draft messages don't work") ────
	// The composer instance survives in-stream topic switches (the text used
	// to leak into the next topic) and died on navigation/refresh. Track the
	// text under the CURRENT topic on every keystroke; on a topic change,
	// swap in the stored draft of the incoming topic instead.
	let draftTopicId: string | null = null;
	$effect(() => {
		const tid = topicId;
		const text = composer.newMessage;
		if (tid !== draftTopicId) {
			// the in-composer text still belongs to the PREVIOUS topic — it was
			// tracked there on every keystroke; restore the incoming draft
			draftTopicId = tid;
			composer.restoreDraft(tid);
			return;
		}
		composer.trackDraft(tid, text);
	});

	// Deep link `?message=<id>` — how a chip from a sibling topic lands on its
	// message. Waits for the list to actually contain it, then strips the param.
	// A target outside the loaded window (deep history) pages for it via
	// locateDeep — the pin must ALWAYS land on its original message
	// (2026-11-11); the once-guard resets when no param is present so
	// re-clicking the same pin locates again.
	let handledDeepLink: string | null = null;
	/** Pending reconnect catch-up (one per gap — rapid reconnects coalesce). */
	let catchUpTimer: number | null = null;
	$effect(() => {
		const target = $page.url.searchParams.get("message");
		if (!target) {
			if (handledDeepLink !== null) handledDeepLink = null;
			return;
		}
		if (handledDeepLink === target) return;
		if (msgStore.loading || msgStore.loadingMore) return;
		// The loaded list must belong to THIS topic — an in-stream topic
		// switch keeps the component alive and re-fires this effect one
		// flush BEFORE load() runs, so acting on the previous topic's
		// window strips the param and loses the link (2026-11-11 search
		// deep-links; same guard arms on first mount since load() nulls it).
		if (msgStore.loadedTopicId !== topicId) return;
		handledDeepLink = target;
		if (messages.some((m) => m.id === target)) {
			void tick().then(() => jumpToMessage(target));
		} else {
			// deep history — the row is outside the loaded window; paging
			// starts now and jumps when the row renders
			void locateDeep(target);
		}
		const url = new URL($page.url);
		url.searchParams.delete("message");
		void goto(url, { replaceState: true, noScroll: true, keepFocus: true });
	});

	// ── Incremental realtime updates ────────────────────────────────────

	/** Apply a message locally (the WS event for it is deduplicated by id). */
	function upsertMessage(message: Message) {
		if (!message?.id || message.topic_id !== topicId) return;
		msgStore.upsert(message);
		// Follow new messages only when the reader is already near the bottom —
		// never yank someone out of older history they paged back to.
		if (shouldFollow()) scrollToBottom();
	}

	// True once the initial load has been pinned to the newest message —
	// arms the ChatMessageList auto-load sentinel so it can never race the
	// boot pin into an extra history fetch.
	let booted = $state(false);

	async function loadMessages(deepLinkPending = false) {
		booted = false;
		await msgStore.load(topicId);
		// Pin AFTER the loading gate clears: the scroll container only binds
		// once the real list renders, so an earlier scrollToBottom() call
		// would hit a null container. tick() → flush → bind → pin, exactly
		// once per (re)load — no per-mutation re-scroll. A ?message= deep
		// link riding THIS navigation OWNS the scroll — the bottom pin would
		// land after the jump and yank the reader off the located row
		// (2026-11-11 search deep-links); the locate/jump fires instead.
		await tick();
		if (!deepLinkPending) scrollToBottom();
		// Arm the auto-load sentinel on the same frame the pin lands (the
		// pin itself is a double rAF — see scrollToBottom).
		requestAnimationFrame(() => requestAnimationFrame(() => (booted = true)));
	}

	async function loadMoreMessages() {
		// Preserve the reader's position: the prepended block grows the list
		// above the viewport, so compensate by the height delta after render.
		// A load landing inside a jump's guard window would override the
		// jump's scrollTop write — skip this cycle instead.
		if (Date.now() < jumpGuardUntil) return;
		await msgStore.loadOlder(topicId, preserveScroll);
	}

	// Load messages initially (and reload when the topic changes).
	// The deep-link decision is captured at switch time UNTRACKED — reading
	// $page.url tracked here would re-fire this effect when the deep-link
	// handler strips the ?message= param, reloading (and wiping the just-
	// paged history) out from under the located row.
	$effect(() => {
		if (topicId) {
			const deep = untrack(() => $page.url.searchParams.get("message"));
			void loadMessages(!!deep);
		}
	});

	// ── Realtime + keyboard wiring ──────────────────────────────────────
	// WS events carry the full message payload; apply it locally instead of
	// refetching the whole list. Only events for the open topic are applied.
	$effect(() => {
		const createdHandler = async (data: any) => {
			if (data.topic_id !== topicId) return;
			if (data.sender_type === "bot") {
				// the agent's reply landed — stop the typing animation
				typingStore.onBotReply();
			}
			const payload = data.message;
			if (payload?.id) {
				upsertMessage(payload);
			} else if (data.message_id) {
				const fetched = await msgStore.fetchSingleMessage(data.message_id);
				if (fetched) upsertMessage(fetched);
			}
			// a fresh Sprinty reply may have advanced/started a session — keep
			// the DM's session dividers in sync
			if (isSprintyDm) void refreshSprintySessions();
		};

		const editedHandler = async (data: any) => {
			if (data.topic_id !== topicId) return;
			if (data.message?.id) {
				upsertMessage(data.message);
			} else if (data.message_id) {
				const fetched = await msgStore.fetchSingleMessage(data.message_id);
				if (fetched) upsertMessage(fetched);
			}
		};

		const typingHandler = createTypingHandler({
			typing: typingStore,
			topicId: () => topicId,
			currentUserId,
			messages: () => messages,
			shouldFollow,
			scrollToBottom,
			reload: () => void loadMessages(true),
		});

		const deletedHandler = (data: any) => {
			if (data.topic_id !== topicId) return;
			if (data.message_id) {
				msgStore.removeLocal(data.message_id);
			}
		};

		// message.moved (2026-10-30): broadcast on BOTH topics' channels
		// (+ stream channels for non-DMs). Leaving the open topic → drop
		// locally; arriving into it → upsert the full payload.
		const movedHandler = (data: any) => {
			if (data.from_topic_id === topicId) msgStore.removeLocal(data.message_id);
			else if (data.to_topic_id === topicId && data.message?.id) upsertMessage(data.message);
		};

		const keyboard = createTopicKeyboard({
			messages: () => messages,
			topic: () => topic,
			topicId: () => topicId,
			streamId: () => streamId,
			currentUserId,
			editingId: () => msgStore.editingMessageId,
			clearEditing: () => (msgStore.editingMessageId = null),
			selectedId: () => selection.selectedMessageId,
			selectMessage,
			startEdit,
			askDelete: (m) => void askDeleteMessage(m),
			startReply,
			quote: quoteMessage,
			togglePin: (m) => void togglePin(m),
			toggleSave: (m) => void toggleSave(m),
			openPicker: (messageId) => reactionRefs[messageId]?.openPicker(),
			focusComposer: () => messageInputRef?.focus(),
			openFilePicker: () => fileInputRef?.click(),
			quickCall: () =>
				void joinTopicCall(topicId, "meeting").catch((err) =>
					console.error("quick call failed:", err),
				),
			navigate: (path) => void goto(path),
			topicActions: () => topicActions,
		});

		// Routed through the central keyboard router (keyboard-mode.svelte.ts)
		// instead of a private window listener — staged Esc, priority dispatch.
		const unregisterKeyboard = registerKeyboardSurface({
			id: "topic-chat",
			priority: 10,
			onEscapeStage: keyboard.onEscapeStage,
			consume: keyboard.keyboardHandler,
		});

		wsService.on("message.created", createdHandler);
		wsService.on("message.edited", editedHandler);
		wsService.on("message.deleted", deletedHandler);
		wsService.on("message.moved", movedHandler);
		wsService.on("typing_indicator", typingHandler);
		wsService.on("reaction.added", reactionHandler);
		wsService.on("reaction.removed", reactionHandler);
		wsService.on("message.pinned", pinHandler);
		wsService.on("message.unpinned", pinHandler);
		wsService.on("message.saved", savedHandler);
		wsService.on("message.unsaved", savedHandler);

		return () => {
			wsService.off("message.created", createdHandler);
			wsService.off("message.edited", editedHandler);
			wsService.off("message.deleted", deletedHandler);
			wsService.off("message.moved", movedHandler);
			unregisterKeyboard();
			wsService.off("typing_indicator", typingHandler);
			wsService.off("reaction.added", reactionHandler);
			wsService.off("reaction.removed", reactionHandler);
			wsService.off("message.pinned", pinHandler);
			wsService.off("message.unpinned", pinHandler);
			wsService.off("message.saved", savedHandler);
			wsService.off("message.unsaved", savedHandler);
			if (typingStore.sprintyTypingTimer) clearTimeout(typingStore.sprintyTypingTimer);
		};
	});

	// Sprinty background-run watcher: keeps the paw pill alive across long
	// agent runs (SAQ job), shows the live stage and refetches on completion
	// even when the worker couldn't broadcast (dev memory-channels mode).
	$effect(() => {
		const id = topicId; // tracked — re-armed per topic
		return typingStore.runWatchers(id, {
			shouldFollow,
			scrollToBottom,
			reload: () => void loadMessages(true),
		});
	});

	// Track WebSocket status from the centralized service
	$effect(() => {
		// NOTE: wsService emits its own "connected" (on socket open, payload
		// {resourcePath}) AND relays the server's "connection.established"
		// frame under its own dotted name — two DIFFERENT event names. The
		// old handler checked data.type inside a "connected"-only listener,
		// so its body never ran (wsStatus was stuck on "disconnected" and
		// the reconnect catch-up below would never have fired).
		const connectHandler = () => {
			const wasDown = msgStore.wsStatus !== "connected";
			msgStore.wsStatus = "connected";
			// Reconnect-gap repair (2026-11): publishes landing while the
			// socket was down are dropped forever (no server replay), so a
			// missed message.created left the open thread stale until F5.
			// ONE debounced merge-fetch heals it; skipped on the FIRST
			// connect (the boot load covers that window) and while a load
			// is already in flight.
			if (!wasDown || !booted || msgStore.loading) return;
			const tid = topicId;
			catchUpTimer && clearTimeout(catchUpTimer);
			catchUpTimer = window.setTimeout(() => {
				catchUpTimer = null;
				if (topicId === tid) void msgStore.catchUp(tid);
			}, 400);
		};

		const disconnectHandler = () => {
			msgStore.wsStatus = "disconnected";
		};

		const errorHandler = (error: any) => {
			msgStore.wsStatus = "error";
		};

		wsService.on("connected", connectHandler);
		wsService.on("connection.established", connectHandler);
		wsService.on("disconnected", disconnectHandler);
		wsService.on("error", errorHandler);

		// Set initial status
		msgStore.wsStatus = wsService.isConnected() ? "connected" : "disconnected";

		return () => {
			wsService.off("connected", connectHandler);
			wsService.off("connection.established", connectHandler);
			wsService.off("disconnected", disconnectHandler);
			wsService.off("error", errorHandler);
			if (catchUpTimer) {
				clearTimeout(catchUpTimer);
				catchUpTimer = null;
			}
		};
	});

	// ── Composer keys + send pipeline (chat-send.ts) ────────────────────
	const send = createChatSend({
		composer,
		selection,
		dmBlocked: () => dmBlocked,
		topicId: () => topicId,
		streamId: () => streamId,
		messages: () => messages,
		shortIdMaps: () => shortIdMaps,
		messageInputRef: () => messageInputRef,
		selectMessage,
		upsert: upsertMessage,
		reload: loadMessages,
		// Client-handled "/ask <question>" → the Sprinty DM with a fresh
		// session (services/ask-sprinty.ts). The receipt renders as the
		// composer's neutral notice line (commandError only shows inside
		// the /help panel); the reply itself lands in the DM (bell + cue).
		askSprinty: async (question, attachmentIds) => {
			try {
				await askSprinty(question, { attachmentIds });
				composer.commandNotice = "Sent to Sprinty — the reply lands in your Sprinty DM";
				setTimeout(() => {
					if (composer.commandNotice.startsWith("Sent to Sprinty")) composer.commandNotice = "";
				}, 6000);
				return "ok";
			} catch (e: any) {
				composer.commandNotice = `⚠️ ${e?.message || "Could not reach Sprinty."}`;
				setTimeout(() => {
					if (composer.commandNotice.startsWith("⚠️")) composer.commandNotice = "";
				}, 8000);
				return "";
			}
		},
	});
	const sendWithReply = send.sendWithReply;
	const handleKeyDown = send.handleKeyDown;
	const handleCreateTopic = send.handleCreateTopic;

	function handleMentionInserted(mention: {
		name: string;
		type: string;
		id: string;
	}) {
		console.log("Mention inserted:", mention);
		// The mention is already inserted into the textarea by the component
		// We can add additional handling here if needed
	}

	// ── User profile card (2026-12): avatar + name in every message row
	// open the identity card anchored to the click, carrying this
	// surface's context (stream for Invite/Call/Nudge, the composer for
	// Mention). Bots render no card (Sprinty is not a person).
	function openSenderProfile(
		sender: { id?: string; name?: string | null; email?: string | null; avatar_url?: string | null; profile_fields?: { label: string; value: string }[] | null } | null | undefined,
		anchor: EventTarget | null,
	): void {
		if (!sender?.id) return;
		profileCard.open(
			sender as Parameters<typeof profileCard.open>[0],
			(anchor as HTMLElement) ?? null,
			{
				streamId,
				topicId,
				composer: () => messageInputRef,
			},
		);
	}

	// ── Scroll + typing broadcast + autocomplete effects ────────────────

	$effect(() => {
		const container = scrollContainer;
		if (container) {
			// Infinite scroll up: load the next-older page near the top.
			const handleScroll = () => {
				atBottom = nearBottom(container, 120);
				if (
					!msgStore.loading &&
					!msgStore.loadingMore &&
					msgStore.hasMore &&
					container.scrollTop < 100
				) {
					loadMoreMessages();
				}
			};

			container.addEventListener("scroll", handleScroll, { passive: true });

			return () => {
				container.removeEventListener("scroll", handleScroll);
			};
		}
	});

	// Media (attachment images, markdown images, videos) decodes AFTER its
	// message row has rendered and been scrolled to — re-anchor (math in
	// chat-scroll.ts).
	$effect(() => {
		const container = scrollContainer;
		if (!container) return;
		const onMediaLoad = createMediaLoadAnchor(container, () => atBottom);
		container.addEventListener("load", onMediaLoad, true);
		container.addEventListener("loadedmetadata", onMediaLoad, true);
		return () => {
			container.removeEventListener("load", onMediaLoad, true);
			container.removeEventListener("loadedmetadata", onMediaLoad, true);
		};
	});

	// Typing broadcast: throttle to one 'typing' event per 1.5s of activity.
	let typingEmitTimer: ReturnType<typeof setTimeout> | null = null;
	$effect(() => {
		if (composer.newMessage.trim() && topicId) {
			if (!typingEmitTimer) {
				wsService.sendTyping(topicId, streamId, true);
				typingEmitTimer = setTimeout(() => (typingEmitTimer = null), 1500);
			}
		}
	});

	// Optimized autocomplete with debounce
	$effect(() => {
		if (composer.newMessage.startsWith("/")) {
			// Clear existing timer
			if (composer.debounceTimer) {
				clearTimeout(composer.debounceTimer);
			}

			// Debounce to prevent freezing
			composer.debounceTimer = window.setTimeout(() => {
				// "/help" is a real channel command now — the backend posts the
				// full command reference into the topic as a Sprinty message, so
				// keep the normal suggestion flow instead of hijacking to a modal.
				composer.suggestions = matchSlashCommands(composer.newMessage);
				composer.selectedIndex = -1;
				composer.showCommands = composer.suggestions.length > 0;
			}, 50); // 50ms debounce
		} else {
			composer.showCommands = false;
			composer.showCommandHelp = false;
			composer.suggestions = [];
			if (composer.debounceTimer) {
				clearTimeout(composer.debounceTimer);
			}
		}
	});
</script>

<div class="chat-container" class:compact={$composerMode === "compact"} class:fluid={$composerMode === "fluid"} class:inline-mode={inlineMode} bind:this={chatEl}>
	<!-- The body/edit/poll branch, shared by the classic and inline
	     (deep-merge) row layouts. Declared at template top level so it is
	     plain lexical scope, NOT a ChatMessageList prop. -->
	{#snippet bodyContent(message: Message, inline: boolean, leadingHtml?: string | null)}
		{#if editingMessageId === message.id}
			<EditMessageComposer
				initial={message.content}
				replyMessages={() => messages}
				replyMaps={() => shortIdMaps}
				onsave={(content) => saveEdit(message, content)}
				oncancel={() => (msgStore.editingMessageId = null)}
			/>
		{:else if isPollTopic && message.is_first_message}
			<!-- Reactions-powered poll: vote surface replaces plain body -->
			<PollCard
				{message}
				{currentUserId}
				ontoggle={(emoji) => toggleReaction(message, emoji)}
			/>
		{:else}
			<ChatMessageBody
				content={splitReplyRefs(message.content).body}
				attachments={message.attachments}
				maps={shortIdMaps}
				onreply={() => startReply(message)}
				selfId={inline ? { full: message.id, short: shortIdOf(shortIdMaps, message.id) } : null}
				onSelfIdClick={() => startReply(message)}
				leadingChipsHtml={leadingHtml ?? (inline ? buildLeadingRefHtml(shortIdMaps, splitReplyRefs(message.content).refs, backlinks.get(message.id) ?? null) : null)}
				onSenderClick={(e) => openSenderProfile(message.sender, e.currentTarget)}
			/>
		{/if}
	{/snippet}
	<ChatMessageList
		bind:scrollEl={scrollContainer}
		loading={msgStore.loading}
		loadingMore={msgStore.loadingMore}
		{messages}
		{topicId}
		{topicPins}
		bind:pinsOpen={pinsStore.pinsOpen}
		{isSprintyDm}
		{sessionStarts}
		pendingDivider={pendingDividerInfo}
		sessionsBusy={sessions.sessionsBusy}
		onOpenPin={openPin}
		onUnpin={unpinFromBar}
		onMessagesClick={handleMessagesClick}
		onNewSession={startNewSprintySession}
		onResumeSession={resumeSprintySession}
		hasMore={msgStore.hasMore}
		onLoadOlder={loadMoreMessages}
		{booted}
		groupMessages={groupingOn}
	>
		{#snippet row(message, merged)}
			<div
				class="message {message.is_edited ? 'edited' : ''}"
				class:selected={selectedMessageId === message.id}
				class:flash={flashId === message.id}
				class:bot={isBotMessage(message)}
				class:mentioned={mentionsMe(message, currentUserId)}
				class:merged
				data-message-id={message.id}
				in:fly|global={{ y: 10, duration: 220, easing: cubicOut, opacity: 0 }}
			>
				<!-- SEPARATE LINES (off) hides the avatar column ENTIRELY
				     (2026-12 user ask): every line already carries its own
				     full header, so the repeated icon read as noise — rows
				     start at the left edge. The merge levels keep the
				     column: run starts show the icon, merged rows keep the
				     empty spacer so text stays aligned. -->
				{#if !offMode}
					<div class="message-avatar">
						{#if !merged}
							{#if isBotMessage(message)}
								<SprintyAvatar size={36} title="Sprinty — system bot" />
							{:else}
								<UserAvatar
									name={message.sender?.name || message.sender?.email}
									avatarUrl={message.sender?.avatar_url}
									size={36}
									title={message.sender?.name || undefined}
									colorKey={message.sender?.id}
									profileUser={message.sender}
									profileCtx={{ streamId, topicId, composer: () => messageInputRef }}
								/>
							{/if}
						{:else if !isBotMessage(message)}
							<!-- MERGED (mid-run) rows carry no avatar by design, but the
							     run's identity stays clickable: a transparent trigger
							     fills the spacer (same sender as the run start). -->
							<button
								type="button"
								class="avatar-spacer-profile"
								title="View profile"
								onclick={(e) => openSenderProfile(message.sender, e.currentTarget)}
								aria-label="View profile"
							></button>
						{/if}
					</div>
				{/if}
				<div class="message-content-wrapper">
					<ChatMessageActions
						{message}
						{currentUserId}
						selected={selectedMessageId === message.id}
						editing={editingMessageId === message.id}
						isPollFirst={isPollTopic && message.is_first_message}
						pinned={pinnedMessageIds.has(message.id)}
						saved={!!savedMap[message.id]}
						{isSuperuser}
						{canModerate}
						{canBan}
						streamId={streamId}
						onmove={() => (movingMessage = message)}
						refs={reactionRefs}
						ontoggle={(emoji) => toggleReaction(message, emoji)}
						onpin={() => togglePin(message)}
						onsave={() => toggleSave(message)}
						onreply={() => startReply(message)}
						onedit={() => startEdit(message)}
						ondelete={() => void askDeleteMessage(message)}
					/>
					{#if inlineMode}
						<!-- INLINE META (deep merge): the name shows once per run
						     (header meta on the run start only) and every line
						     carries its own timestamp + #shortid at the END of the
						     message. Actions/reactions stay per-line. -->
						{#if !merged}
							<ChatMessageMeta
								{message}
								{currentUserId}
								{streamOwnerId}
								maps={shortIdMaps}
								variant="header"
								replyRefs={splitReplyRefs(message.content).refs}
								onreply={() => startReply(message)}
								onprofile={(e) => openSenderProfile(message.sender, e.currentTarget)}
							/>
						{/if}
						<div class="inline-body-row">
							<div class="inline-body">
							{@render bodyContent(message, inlineMode)}
						</div>
							<ChatMessageMeta
								{message}
								{currentUserId}
								{streamOwnerId}
								maps={shortIdMaps}
								variant="inline"
								onreply={() => startReply(message)}
							/>
						</div>
					{:else if offMode}
						<!-- SINGLE-LINE (Separate lines, 2026-12 user ask): the
						     meta cluster is INJECTED INTO THE TEXT FLOW —
						     `#id time name` lead the first text line and wraps
						     return to the left edge NATURALLY. No float, no
						     column, no wrapper row. -->
						{@render bodyContent(message, false, buildFlatLeadingMeta({
							id: message.id,
							senderId: message.sender_id,
							senderName: message.sender?.name,
							createdAt: message.created_at,
							isEdited: message.is_edited,
							isBot: isBotMessage(message),
							isOwn: isOwnMessage(message, currentUserId),
							maps: shortIdMaps,
							refs: splitReplyRefs(message.content).refs,
							backlinkIds: backlinks.get(message.id) ?? null,
						}))}
					{:else}
						<!-- MERGED level: the header meta keeps name+time (the
						     >>refs ride beside the body's #id, per the 2026-10-31
						     contract this layout keeps). -->
						<ChatMessageMeta
								{message}
								{currentUserId}
								{streamOwnerId}
								maps={shortIdMaps}
								variant="full"
								replyRefs={[]}
								onreply={() => startReply(message)}
								onprofile={(e) => openSenderProfile(message.sender, e.currentTarget)}
							/>
						<div class="classic-body-row">
							<div class="classic-body">
								{@render bodyContent(message, inlineMode)}
							</div>
							<ChatMessageMeta
								{message}
								{currentUserId}
								{streamOwnerId}
								maps={shortIdMaps}
								variant="id"
								replyRefs={splitReplyRefs(message.content).refs}
								backlinks={backlinks.get(message.id) ?? null}
								onreply={() => startReply(message)}
							/>
						</div>
					{/if}
					{#if !(isPollTopic && message.is_first_message)}
						<!-- Poll first messages vote via their options instead;
						     chips render only when reactions exist (no gap row) -->
						<ReactionBar
							{message}
							{currentUserId}
							ontoggle={(emoji) => toggleReaction(message, emoji)}
						/>
					{/if}
				</div>
			</div>
		{/snippet}
	</ChatMessageList>

	<ChatComposer
		{composer}
		{streamId}
		{topicId}
		{topic}
		{dmBlocked}
		{dmBlockedReason}
		{shortIdMaps}
		{replyTargets}
		{typingLabel}
		typingCount={typingUsersList.length}
		sprintyTyping={typingStore.sprintyTyping}
		sprintyStage={typingStore.sprintyStage}
		sprintyStopping={typingStore.sprintyStopping}
		onStopSprinty={() => void typingStore.stopSprinty(topicId)}
		sprintyResendable={typingStore.sprintyResendable}
		sprintyLastRunStatus={typingStore.sprintyLastRun?.status ?? null}
		onResendSprinty={() => void typingStore.resendSprinty(topicId)}
		replyMessages={() => messages}
		onCancelReply={cancelReply}
		onRemoveReply={(id) => cancelReply(id)}
		onSend={sendWithReply}
		onKeyDown={handleKeyDown}
		onMentionInserted={handleMentionInserted}
		bind:fileInputRef={fileInputRef}
		bind:messageInputRef={messageInputRef}
	/>

	<!-- Hover overview for >>refs / backlink chips / #shortids -->
	<RefPreviewPopup data={refPreview} maps={shortIdMaps} />

	<!-- User profile card is mounted ONCE in the (dashboard) layout — every
	     surface opens it through the shared store. -->


	{#if movingMessage}
		<MoveMessageDialog
			message={movingMessage}
			currentTopicId={topicId}
			currentStreamId={streamId}
			onmoved={handleMoved}
			onclose={() => (movingMessage = null)}
		/>
	{/if}
</div>

<style>
	.chat-container {
		position: relative;
		display: flex;
		flex-direction: column;
		height: 100%;
		background: var(--bg-deep);
	}

	.message {
		display: flex;
		gap: 12px;
		border-radius: 8px;
		transition: background 0.1s;
		position: relative;
	}

	/* Profile-card trigger (2026-12): the avatar is a button that opens the
	   identity card — reset the browser chrome to the bare avatar. */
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

	/* MERGED (mid-run) rows: the avatar spacer is a transparent trigger —
	   the run's sender identity stays one click away everywhere in the run
	   (2026-12 user ask: card works in ALL grouping modes). */
	.avatar-spacer-profile {
		display: block;
		width: 100%;
		height: 100%;
		min-height: 36px;
		background: none;
		border: none;
		padding: 0;
		margin: 0;
		cursor: pointer;
		border-radius: var(--rounded-full);
	}
	/* lift the hovered row so its action strip stays clickable above siblings */
	.message:hover {
		z-index: 2;
	}

	.message:hover {
		background: var(--bg-surface);
	}

	/* Bot messages (Sprinty, transcriber, webhooks): system output is DEMOTED
	   so a wall of it never competes with humans — thin NEUTRAL rail instead
	   of accent, secondary name, outline badge. The avatar already says "bot". */
	.message.bot {
		border-left: 3px solid var(--border-default);
		border-radius: 4px 8px 8px 4px;
		padding: 5px 10px 5px 9px;
	}

	.message.bot .message-avatar {
		background: transparent;
		border-radius: 50%;
		width: 30px;
		height: 30px;
		padding: 0;
	}

	/* ── PROMOTED: rows that mention the current user ───────────────────
	   With bots demoted, THIS is the accent's job in chat: an @-mention of
	   you gets the rail + faint tint + a persistent chip, so the thing
	   that needs taking care is the loudest thing in the thread. */
	.message.mentioned {
		border-left: 3px solid var(--accent);
		border-radius: 4px 8px 8px 4px;
		padding: 5px 10px 5px 9px;
		background: color-mix(in srgb, var(--accent) 7%, transparent);
	}

	.message.mentioned:hover {
		background: color-mix(in srgb, var(--accent) 11%, transparent);
	}

	.message-avatar {
		width: 30px;
		height: 30px;
		border-radius: 6px;
		background: transparent; /* accent backdrop disabled: it haloed avatar artwork (user report) */
		display: flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
		font-size: 13px;
		font-weight: 600;
		color: white;
	}

	.message-content-wrapper {
		flex: 1;
		min-width: 0;
		/* anchor the hover action strip to THIS message, not the scroll container */
		position: relative;
	}

	/* ── MERGED rows (optional message grouping, Settings → Appearance,
	   default OFF) ── Consecutive lines from the same sender: the avatar
	   shows on the FIRST line only; later lines keep the (empty) avatar
	   column so text stays aligned, and the seam above pulls tight (list
	   gap 4px − 3px = 1px). NOTHING else changes — each line keeps its own
	   meta (name/time/#shortid), hover actions, reactions and body. */
	.message.merged {
		margin-top: -3px;
	}
	/* The empty avatar spacer must not hold its 30px HEIGHT on merged rows —
	   that dead space read as a ~11px seam between grouped lines (user
	   report: gaps must match the tight header seam). Width stays, so text
	   alignment is unchanged. */
	.message.merged .message-avatar,
	.message.bot.merged .message-avatar {
		height: 0;
		min-height: 0;
	}
	/* .message-meta renders inside ChatMessageMeta — must cross the
	   component boundary, scoped to the merged row. Applies ONLY to the
	   header (full) meta of the classic layout — the trailing id/timestamp
	   metas carry their own rules. */
	.chat-container:not(.inline-mode) .message.merged :global(.message-meta.meta-full) {
		margin-bottom: 2px;
	}

	/* ── BODY ROWS (both merge layouts, 2026-10-31) ── The #shortid rides
	   NEXT TO THE BODY (the hover action strip parks on the meta corner
	   and made "click #id to reply" impossible); the timestamp — not
	   clickable, nothing lost — is the only meta that stays in the corner
	   column. The body therefore shrink-wraps its content so the id hugs
	   the body's END, while editors and poll cards stretch back to the
	   full row via :has(). */
	.inline-body-row,
	.classic-body-row {
		display: flex;
		align-items: flex-end;
		gap: 8px;
		/* NO flex-wrap: a wrapping body used to push the #shortid and the
		   timestamp onto their own extra row (2026-11-02 user report).
		   The body shrinks instead (flex: 0 1 auto + min-width: 0) so the
		   meta always fits beside its last line — a bottom-right gutter
		   on multi-line messages, unchanged inline flow on short ones. */
	}
	.inline-body,
	.classic-body {
		flex: 0 1 auto;
		min-width: 0;
	}
	.inline-body:has(.edit-composer),
	.classic-body:has(.edit-composer),
	.inline-body:has(.poll-card),
	.classic-body:has(.poll-card) {
		flex: 1 1 100%;
	}
	.inline-body,
	.classic-body {
		display: flow-root;
	}

	/* the trailing timestamp meta is the row's right column (inline) */
	.inline-body-row :global(.message-meta.meta-inline) {
		margin-bottom: 0;
		margin-left: auto;
	}
	/* the #shortid hugs the body's end — never a meta-line bottom margin */
	.inline-body-row :global(.message-meta.meta-id),
	.classic-body-row :global(.message-meta.meta-id) {
		margin-bottom: 0;
	}
	/* the id/time metas keep their natural width — only the BODY shrinks.
	   Without this the squeezed time wrapped internally ("11:33"/"AM").
	   (2026-11-02, no-wrap body rows) */
	.inline-body-row :global(.message-meta),
	.classic-body-row :global(.message-meta) {
		flex: none;
	}

	/* arrival flash when jumping to a referenced message */
	.message.flash {
		animation: msg-flash 1.3s ease-out;
	}

	@keyframes msg-flash {
		0% { background: var(--accent-dim); box-shadow: inset 2px 0 0 var(--accent); }
		100% { background: transparent; }
	}

	/* Keyboard-selected message */
	.message.selected {
		background: var(--accent-subtle);
		box-shadow:
			inset 2px 0 0 var(--accent),
			0 0 0 1px var(--accent-dim);
		border-radius: 8px;
	}

	/* ── MOBILE (≤767px) — full-width rows, readable body text, thumb-size
	   composer controls. Desktop keeps every rule above untouched. ── */
	@media (max-width: 767px) {
		.message { gap: 8px; }
		/* list gap is 2px on phones — pull merged seams to 1px */
		.message.merged { margin-top: -1px; }
		.message.bot,
		.message.mentioned {
			padding: 4px 6px 4px 8px;
			border-radius: 4px 8px 8px 4px;
		}
		/* 30–34px avatar slot on phones */
		.message-avatar,
		.message.bot .message-avatar {
			width: 32px;
			height: 32px;
			font-size: 12px;
		}
		/* …but merged rows still collapse the spacer's height (1px seams). */
		.message.merged .message-avatar,
		.message.bot.merged .message-avatar {
			height: 0;
			min-height: 0;
		}

		/* Body text 14px (ChatMessageBody owns its own component styles —
		   this is the row-level override for the phone breakpoint). */
		.chat-container :global(.message-text) {
			font-size: 14px;
			line-height: 1.55;
		}

		/* Composer chrome (SharedComposer is shared with the lobby — all
		   rules are scoped under this surface's .chat-container): sticky
		   pill pinned into the safe area, thumb-size send, low-priority
		   layout toggle hidden (reachable via the composer's ⋯ sheet). */
		.chat-container :global(.composer-overlay) {
			padding:
				0
				max(10px, var(--safe-right))
				max(8px, var(--safe-bottom))
				max(10px, var(--safe-left));
		}
		.chat-container :global(.composer-toolbar) {
			min-height: 44px;
			gap: 2px;
		}
		.chat-container :global(.send-button) {
			width: 44px;
			height: 44px;
		}
		.chat-container :global(.mode-toggle) { display: none; }
	}
</style>
