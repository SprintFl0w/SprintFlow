/**
 * Typing-indicator logic for the chat: the aggregate label and the
 * `typing_indicator` realtime handler. Pure module — no Svelte imports;
 * reactive state arrives through the ChatTypingStore instance (type-only
 * import) and DOM/scroll hooks through callbacks.
 */
import type { Message } from "$lib/types";
import type { ChatTypingStore } from "./chat-state.svelte";

/** One line for N typing users (self excluded by the handler). */
export function typingLabel(
	entries: [string, { name: string; bot: boolean }][],
): string {
	const names = entries.map(([, u]) => u.name);
	if (names.length === 0) return "";
	if (names.length === 1) return `${names[0]} is typing`;
	if (names.length === 2) return `${names[0]} and ${names[1]} are typing`;
	return `${names.length} people are typing`;
}

export interface TypingHandlerDeps {
	typing: ChatTypingStore;
	/** Live getters — handlers must read CURRENT values at event time. */
	topicId: () => string;
	currentUserId: string;
	messages: () => Message[];
	shouldFollow: () => boolean;
	scrollToBottom: () => void;
	/** Safety refetch when typing stops without a bot message event. */
	reload: () => void;
}

/**
 * `typing_indicator` handler. Bots drive the dedicated paw pill + reply
 * failsafe; humans get a 5s-silence-timeout name entry.
 */
export function createTypingHandler(deps: TypingHandlerDeps) {
	const typing = deps.typing;
	return (data: any) => {
		if (data.topic_id && data.topic_id !== deps.topicId()) return;
		const isBot = data.sender_type === "bot";
		const uid = String(data.user_id ?? (isBot ? "bot:sprinty" : ""));
		if (!uid) return;
		// never show your own typing
		if (!isBot && uid === deps.currentUserId) return;

		if (isBot) {
			// Sprinty keeps the dedicated paw pill + reply failsafe
			typing.sprintyTyping = !!data.is_typing;
			if (!typing.sprintyTyping) typing.sprintyStage = "";
			if (typing.sprintyTypingTimer) {
				clearTimeout(typing.sprintyTypingTimer);
				typing.sprintyTypingTimer = null;
			}
			if (typing.sprintyTyping) {
				typing.botRepliedDuringTyping = false;
				// runs are uncapped now — the run watcher keeps the pill alive;
				// this timer is only a worst-case failsafe
				typing.sprintyTypingTimer = setTimeout(() => (typing.sprintyTyping = false), 600000);
				if (deps.shouldFollow()) deps.scrollToBottom();
			} else if (!typing.botRepliedDuringTyping) {
				deps.reload();
			}
			return;
		}

		// resolve from the loaded message senders first (typing users are
		// participants of this topic), fall back to a generic label
		const known = deps
			.messages()
			.map((m) => m.sender)
			.find((snd) => snd?.id === uid);
		// Display name is ALWAYS the profile name — username is for login/
		// mentions only and must never surface as a person's name.
		const name = known?.name || "Someone";
		if (data.is_typing) {
			if (typing.typingUsers[uid]) clearTimeout(typing.typingUsers[uid].timer);
			const timer = setTimeout(() => {
				const { [uid]: _gone, ...rest } = typing.typingUsers;
				typing.typingUsers = rest;
			}, 5000);
			typing.typingUsers = { ...typing.typingUsers, [uid]: { name, bot: false, timer } };
			if (deps.shouldFollow()) deps.scrollToBottom();
		} else if (typing.typingUsers[uid]) {
			clearTimeout(typing.typingUsers[uid].timer);
			const { [uid]: _gone, ...rest } = typing.typingUsers;
			typing.typingUsers = rest;
		}
	};
}
