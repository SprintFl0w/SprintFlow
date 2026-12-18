<!--
	CallThreadCompose — the meeting thread's compose box, sitting BELOW
	the thread message list (CallThreadDrawer's `.drawer-compose` slot —
	the thread is a SIDE rail drawer now, 2026-11).
	The user asked for feature parity with the normal compose box
	(2026-11: "thread compose must have all same features of the normal
	composebox") — so this is the FULL ChatComposer machinery, not the
	old trimmed pill:

	  📎 attach (touch source menu · paste · drag&drop · crop · GIF→WebP ·
	    video→WebM · staged chips · upload-job rows) · ⏰ schedule-send
	    (+ pending badge + popover) · compact/fluid layout toggle (mobile
	    "+" sheet) · @ mention autocomplete · / slash commands (+ help
	    panel, server-executed, /ask → Sprinty DM) · reply banner with
	    per-chip ✕ (pre-seeded with the meeting-start ROOT message) ·
	    kbd hints · per-topic draft persistence · typing pills (humans +
	    the Sprinty paw) · ArrowUp flash-select of the newest row.

	Machinery — the EXACT pipeline ChatBox runs, re-pointed at the
	meeting place: ChatComposerStore + ChatSelectionStore + ChatTypingStore
	and `createChatSend` (chat-send.ts) with meeting deps. Sends POST the
	`>>{rootShortId}\n{text}` content into the meeting topic (the thread
	filter in meeting-thread.svelte.ts picks it up); a cancelled root
	target sends a plain topic message instead — standard composer
	behavior, the thread view simply shows only root replies.
-->
<script lang="ts">
	import ChatComposer from "$lib/components/chat/ChatComposer.svelte";
	import { createChatSend } from "$lib/components/chat/chat-send";
	import type { ComposerTextInput } from "$lib/utils/composer-input";
	import {
		ChatComposerStore,
		ChatSelectionStore,
		ChatTypingStore,
	} from "$lib/components/chat/chat-state.svelte";
	import { createTypingHandler } from "$lib/components/chat/chat-typing";
	import { askSprinty } from "$lib/services/ask-sprinty";
	import { meetingThread } from "$lib/services/calls/meeting-thread.svelte";
	import { callStore } from "$lib/services/calls.svelte";
	import { getSessionUserId } from "$lib/services/session";
	import { wsService } from "$lib/services/websocket";
	import { matchSlashCommands } from "$lib/utils/chat-commands";
	import type { ShortIdMaps } from "$lib/utils/chat-refs";
	import type { Topic } from "$lib/types";

	interface Props {
		/** The meeting place's stream — attachments stage onto it. */
		streamId: string | null;
		/** The meeting place topic — every send posts here. */
		topicId: string | null;
		/** The loaded meeting topic — names the composer destination. */
		topic?: Topic | null;
		/** Short-id maps over the loaded thread (root included). */
		maps: ShortIdMaps;
		/** NEW-row flash — ArrowUp select highlights the thread row
		 *  (bindable: the parent forwards it to CallThreadPanel). */
		flashId?: string | null;
	}

	let {
		streamId = null,
		topicId = null,
		topic = null,
		maps,
		flashId = $bindable(null),
	}: Props = $props();

	// Per-mount stores — the same classes ChatBox instantiates.
	const composer = new ChatComposerStore();
	const selection = new ChatSelectionStore();
	const typingStore = new ChatTypingStore();

	let messageInputRef = $state<ComposerTextInput | null>(null);
	let fileInputRef = $state<HTMLInputElement | null>(null);
	let flashTimer: ReturnType<typeof setTimeout> | null = null;

	// Declare BEFORE the effects that write it (Svelte 5 TDZ rule): the
	// root-target seed is ONE-shot per meeting topic.
	let rootSeeded = false;

	// ── Per-meeting draft + reply state (ChatBox's exact pattern) ───────
	// The composer text is tracked under the CURRENT meeting place on
	// every keystroke; on a place change, swap in the stored draft of the
	// incoming topic instead. Reply targets reset with the meeting; the
	// root re-seeds below. Reads only composer/topic primitives — never
	// the message array (resetting targets per incoming message would
	// eat the user's staged ones).
	let draftTopicId: string | null = null;
	$effect(() => {
		const tid = topicId;
		const text = composer.newMessage;
		if (tid !== draftTopicId) {
			// the in-composer text still belongs to the PREVIOUS place — it
			// was tracked there on every keystroke; restore the incoming draft
			draftTopicId = tid;
			composer.restoreDraft(tid);
			selection.replyTargets = [];
			rootSeeded = false;
			return;
		}
		composer.trackDraft(tid, text);
	});
	// ── Default reply target: the meeting-start message ─────────────────
	// The thread's replies are `>>root`-anchored; seeding the root into
	// the standard reply banner makes it visible + removable (cancel →
	// plain message). Re-armed per meeting; the guard keeps it a ONE-shot
	// per topic even as messages stream in.
	$effect(() => {
		const tid = topicId;
		const mid = callStore.meetingMessageId;
		if (!tid || !mid || rootSeeded) return;
		const root = meetingThread.messages.find((m) => m.id === mid);
		if (!root) return;
		rootSeeded = true;
		selection.replyTargets = [root];
	});

	// ── Send pipeline — the same factory ChatBox uses ───────────────────
	const send = createChatSend({
		composer,
		selection,
		dmBlocked: () => false,
		topicId: () => topicId ?? "",
		streamId: () => streamId ?? "",
		messages: () => meetingThread.messages,
		shortIdMaps: () => maps,
		messageInputRef: () => messageInputRef,
		selectMessage: (id) => {
			// ArrowUp — flash the newest thread row (the panel highlights it)
			flashId = id;
			if (flashTimer) clearTimeout(flashTimer);
			flashTimer = setTimeout(() => (flashId = null), 1600);
		},
		upsert: (m) => meetingThread.upsertPublic(m),
		reload: async () => {
			if (topicId) await meetingThread.load(topicId);
		},
		// Client-handled "/ask" → the Sprinty DM with a fresh session, the
		// receipt as the composer's neutral notice (ChatBox parity).
		askSprinty: async (question, attachmentIds) => {
			try {
				await askSprinty(question, { attachmentIds, contextStreamId: streamId });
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

	// ── Typing: broadcast the draft + acknowledge the room ───────────────
	// The same 1.5s throttle as ChatBox, scoped to the meeting place; the
	// handler filters `typing_indicator` on the topic and resolves names
	// from the loaded thread senders (no extra fetches).
	let typingEmitTimer: ReturnType<typeof setTimeout> | null = null;
	$effect(() => {
		if (composer.newMessage.trim() && topicId) {
			if (!typingEmitTimer) {
				wsService.sendTyping(topicId, streamId, true);
				typingEmitTimer = setTimeout(() => (typingEmitTimer = null), 1500);
			}
		}
	});

	$effect(() => {
		const handler = createTypingHandler({
			typing: typingStore,
			topicId: () => topicId ?? "",
			currentUserId: getSessionUserId() ?? "",
			messages: () => meetingThread.messages,
			shouldFollow: () => true,
			// the panel owns its own stick-to-bottom scroll
			scrollToBottom: () => {},
			reload: () => {
				if (topicId) void meetingThread.load(topicId);
			},
		});
		wsService.on("typing_indicator", handler);
		return () => {
			wsService.off("typing_indicator", handler);
			if (typingStore.sprintyTypingTimer) clearTimeout(typingStore.sprintyTypingTimer);
		};
	});

	// ── Slash-command suggestions (ChatBox's debounced matcher) ─────────
	$effect(() => {
		if (composer.newMessage.startsWith("/")) {
			if (composer.debounceTimer) clearTimeout(composer.debounceTimer);
			composer.debounceTimer = window.setTimeout(() => {
				composer.suggestions = matchSlashCommands(composer.newMessage);
				composer.selectedIndex = -1;
				composer.showCommands = composer.suggestions.length > 0;
			}, 50);
		} else {
			composer.showCommands = false;
			composer.showCommandHelp = false;
			composer.suggestions = [];
			if (composer.debounceTimer) clearTimeout(composer.debounceTimer);
		}
	});

	// ATT-015: the compose dies with the theater — files staged but never
	// sent must not linger as orphan rows (draft TEXT persists per topic).
	$effect(() => {
		return () => {
			if (flashTimer) clearTimeout(flashTimer);
			if (typingEmitTimer) clearTimeout(typingEmitTimer);
			composer.discardDraft();
		};
	});
</script>

<ChatComposer
	{composer}
	streamId={streamId ?? ""}
	topicId={topicId ?? ""}
	{topic}
	dmBlocked={false}
	dmBlockedReason=""
	shortIdMaps={maps}
	replyTargets={selection.replyTargets}
	onRemoveReply={(id) => (selection.replyTargets = selection.replyTargets.filter((t) => t.id !== id))}
	typingLabel={typingStore.label}
	typingCount={typingStore.usersList.length}
	sprintyTyping={typingStore.sprintyTyping}
	sprintyStage={typingStore.sprintyStage}
	sprintyStopping={typingStore.sprintyStopping}
	onStopSprinty={() => void typingStore.stopSprinty(topicId)}
	replyMessages={() => meetingThread.messages}
	onCancelReply={() => (selection.replyTargets = [])}
	onSend={(text) => send.sendWithReply(text)}
	onKeyDown={send.handleKeyDown}
	onMentionInserted={() => {}}
	bind:fileInputRef={fileInputRef}
	bind:messageInputRef={messageInputRef}
/>
