/**
 * Chat keyboard logic — pure module, no Svelte imports.
 *
 * Two surfaces live here:
 *  - the topic keyboard surface (↑/↓ select, e edit, d delete, r reply,
 *    q quote, x attach, Enter compose, p pin, s save, R picker, vim `g`
 *    prefix, topic quick verbs) — installed through the central keyboard
 *    router by the component;
 *  - the composer textarea keys (slash-suggestion navigation, Enter
 *    send / command dispatch, Escape dismiss).
 *
 * All reactive reads go through getters/deps so handlers always see
 * CURRENT values at event time (topic switches must not strand stale ids).
 */
import { uiPrefSetEnum } from "$lib/utils/ui-prefs";
import type { Message, Topic } from "$lib/types";
import type { ComposerTextInput } from "$lib/utils/composer-input";
import type { ChatComposerStore } from "./chat-state.svelte";
import { chatCommands, exactSlashCommand, completeSlashCommand } from "$lib/utils/chat-commands";
import {
	normalizePriority,
	normalizeProgress,
	normalizeStatus,
	PRIORITY_ORDER,
	PROGRESS_ORDER,
	STATUS_ORDER,
} from "$lib/utils/emoji-utils";
import { isOwnMessage } from "./chat-message-pipeline";
import { streamStatuses } from "$lib/services/stream-statuses.svelte";
import { topicsApi } from "$lib/services/api";

/** True while the caret sits in a text field (the router must stand down). */
export function isTypingTarget(t: EventTarget | null): boolean {
	const el = t as HTMLElement | null;
	return !!el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.isContentEditable);
}

export interface TopicKeyboardDeps {
	messages: () => Message[];
	topic: () => Topic | null;
	/** Live getters — handlers must read CURRENT values at event time. */
	topicId: () => string;
	streamId: () => string;
	currentUserId: string;
	editingId: () => string | null;
	clearEditing: () => void;
	selectedId: () => string | null;
	selectMessage: (id: string | null) => void;
	startEdit: (m: Message) => void;
	askDelete: (m: Message) => void;
	startReply: (m: Message) => void;
	quote: (m: Message) => void;
	togglePin: (m: Message) => void;
	toggleSave: (m: Message) => void;
	openPicker: (messageId: string) => void;
	focusComposer: () => void;
	openFilePicker: () => void;
	quickCall: () => void;
	navigate: (path: string) => void;
	/** Getter — the wiring effect must not track the object identity. */
	topicActions: () => { due?: () => void; updated?: () => void } | undefined;
}

/**
 * The topic-level keyboard surface. Returns `consume` for the central
 * router's staged dispatch plus `onEscapeStage` (stage 1 — cancel the
 * nearest editing state before blurring).
 */
export function createTopicKeyboard(deps: TopicKeyboardDeps): {
	keyboardHandler: (e: KeyboardEvent) => boolean;
	onEscapeStage: () => boolean;
} {
	// ── vim `g` prefix — gg/G jumps + gb/gl/gt view motions ──
	let pendingG = false;
	let gTimer: ReturnType<typeof setTimeout> | null = null;
	function feedGPrefix(e: KeyboardEvent): boolean {
		if (e.metaKey || e.ctrlKey || e.altKey) {
			pendingG = false;
			return false;
		}
		if (e.key === "g") {
			if (pendingG) {
				pendingG = false;
				const first = deps.messages()[0];
				if (first) deps.selectMessage(first.id);
				return true;
			}
			pendingG = true;
			if (gTimer) clearTimeout(gTimer);
			gTimer = setTimeout(() => (pendingG = false), 1000);
			return true;
		}
		if (e.key === "G") {
			pendingG = false;
			const last = deps.messages()[deps.messages().length - 1];
			if (last) deps.selectMessage(last.id);
			return true;
		}
		if (pendingG && (e.key === "b" || e.key === "t")) {
			// gb/gt — back to the task board · gl — lobby view
			pendingG = false;
			e.preventDefault();
			deps.navigate(`/streams/${deps.streamId()}`);
			return true;
		}
		if (pendingG && e.key === "l") {
			pendingG = false;
			e.preventDefault();
			// gl = go LOBBY: the bare route opens the remembered surface, so
			// the jump writes memory=lobby first (no ?view=lobby exists)
			uiPrefSetEnum("streamView", "lobby");
			deps.navigate(`/streams/${deps.streamId()}`);
			return true;
		}
		pendingG = false;
		return false;
	}

	function navigateSelection(dir: 1 | -1) {
		const messages = deps.messages();
		const selectedMessageId = deps.selectedId();
		if (!selectedMessageId) return;
		if (messages.length === 0) return;
		// CYCLE: the selection wraps around both ends (newest → oldest),
		// so ↑/↓ always moves — Enter/i return to the composer instead.
		const idx = messages.findIndex((m) => m.id === selectedMessageId);
		const next = (idx + dir + messages.length) % messages.length;
		deps.selectMessage(messages[next].id);
	}

	// ── Topic-level quick verbs (normal mode, no message selected) ──
	// s/S cycle status · P cycles priority · = cycles progress ·
	// a assigns me · d opens the due editor · c/C quick call.
	async function runTopicVerb(verb: string): Promise<void> {
		const topic = deps.topic();
		if (!topic) return;
		const cycle = (order: readonly string[], current: string, dir: 1 | -1): string => {
			const idx = order.indexOf(current);
			return order[(idx + dir + order.length) % order.length];
		};
		try {
			if (verb === "status-next" || verb === "status-prev") {
				const dir: 1 | -1 = verb === "status-next" ? 1 : -1;
				// the stream's custom workflow vocabulary wins over the global
				const custom = streamStatuses.get(topic.stream_id);
				const order =
					custom && custom.length > 0 ? custom.map((s) => s.value) : STATUS_ORDER;
				const next = cycle(order, normalizeStatus(topic.status), dir);
				await topicsApi.update(deps.topicId(), { status: next } as Partial<Topic>);
			} else if (verb === "priority-next") {
				const next = cycle(PRIORITY_ORDER, normalizePriority(topic.priority), 1);
				await topicsApi.update(deps.topicId(), { priority: next } as Partial<Topic>);
			} else if (verb === "progress-next") {
				const next = cycle(PROGRESS_ORDER, normalizeProgress(topic.progress), 1);
				await topicsApi.update(deps.topicId(), { progress: next } as Partial<Topic>);
			} else if (verb === "assign-me") {
				const isMine = topic.assignee_id === deps.currentUserId;
				await topicsApi.update(deps.topicId(), {
					assignee_id: isMine ? null : deps.currentUserId,
				} as Partial<Topic>);
			} else if (verb === "due") {
				deps.topicActions()?.due?.();
				return;
			}
			deps.topicActions()?.updated?.();
		} catch (e) {
			console.error("keyboard topic verb failed:", e);
		}
	}

	function keyboardHandler(e: KeyboardEvent): boolean {
		if (deps.editingId()) return false;
		if (isTypingTarget(e.target)) return false;
		if (!e.metaKey && !e.ctrlKey && !e.altKey && feedGPrefix(e)) {
			return true;
		}
		const plain = !e.metaKey && !e.ctrlKey && !e.altKey;
		// Topic-level quick call — `c`/`C` (meeting mode: mic + camera + screen).
		if (plain && (e.key === "c" || e.key === "C")) {
			e.preventDefault();
			deps.quickCall();
			return true;
		}
		if (!deps.selectedId()) {
			// Focus-recovery: with focus lost (clicked elsewhere, Esc'd out),
			// ArrowUp/Down re-enter the message list at the newest message and
			// Enter/i drops the caret back into the composer.
			if (e.key === "ArrowUp" || e.key === "ArrowDown") {
				e.preventDefault();
				const messages = deps.messages();
				const last = messages[messages.length - 1];
				if (last) {
					(document.activeElement as HTMLElement | null)?.blur?.();
					deps.selectMessage(last.id);
				}
				return true;
			}
			if (e.key === "Enter" || e.key === "i") {
				e.preventDefault();
				deps.focusComposer();
				return true;
			}
			// Topic quick verbs — only when no message is selected so the
			// message keys (s save, p pin…) keep winning on a selection.
			// ⭐ DMs are conversations, not tasks: these verbs PATCH task
			// fields onto the thread, and `a` (assign-me) overwrote the DM's
			// peer participant with the sender — silently turning the thread
			// into a self-DM (peer 404s everywhere, realtime fan-out keyed on
			// the pair never reaches them, header shows the sender's own
			// name). The backend refuses these PATCHes for DMs too — this
			// gate keeps the keys dead instead of surfacing a 400 toast.
			const isDmThread = (deps.topic()?.topic_type ?? "") === "dm";
			const topicVerb = !isDmThread && (
				e.key === "s"
					? "status-next"
					: e.key === "S"
						? "status-prev"
						: e.key === "P"
							? "priority-next"
							: e.key === "="
								? "progress-next"
								: e.key === "a"
									? "assign-me"
									: e.key === "d"
										? "due"
										: null
			);
			if (topicVerb) {
				e.preventDefault();
				void runTopicVerb(topicVerb);
				return true;
			}
			return false;
		}
		const selected = deps.messages().find((m) => m.id === deps.selectedId());
		if (!selected) {
			deps.selectMessage(null);
			return false;
		}
		if (e.key === "ArrowUp") {
			e.preventDefault();
			navigateSelection(-1);
		} else if (e.key === "ArrowDown") {
			e.preventDefault();
			navigateSelection(1);
		} else if (e.key === "e" && plain) {
			if (isOwnMessage(selected, deps.currentUserId)) {
				const id = selected.id;
				deps.selectMessage(null);
				deps.startEdit(deps.messages().find((m) => m.id === id) ?? selected);
			} else {
				return false;
			}
		} else if (e.key === "d" && plain) {
			if (isOwnMessage(selected, deps.currentUserId)) {
				deps.askDelete(selected);
			} else {
				return false;
			}
		} else if (e.key === "r" && plain) {
			deps.startReply(selected);
		} else if (e.key === "q" && plain) {
			deps.quote(selected);
		} else if (e.key === "p" && plain) {
			deps.togglePin(selected);
		} else if (e.key === "s" && plain) {
			deps.toggleSave(selected);
		} else if (e.key === "R" && plain) {
			deps.openPicker(selected.id);
		} else if (e.key === "x" && plain) {
			deps.selectMessage(null);
			deps.openFilePicker();
		} else if (e.key === "i" && plain) {
			deps.selectMessage(null);
			deps.focusComposer();
		} else if (e.key === "Enter") {
			deps.selectMessage(null);
			deps.focusComposer();
		} else if (e.key === "Escape") {
			deps.selectMessage(null);
		} else {
			return false;
		}
		e.preventDefault();
		return true;
	}

	function onEscapeStage(): boolean {
		// Stage 1 — cancel the nearest editing state before blurring.
		if (deps.editingId()) {
			deps.clearEditing();
			return true;
		}
		return false;
	}

	return { keyboardHandler, onEscapeStage };
}

/** ArrowUp from the composer's first line: select the newest message. */
export function composerArrowUp(
	e: KeyboardEvent,
	ta: ComposerTextInput | null,
	messages: Message[],
	select: (id: string | null) => void,
): boolean {
	if (!ta) return false;
	const beforeCaret = ta.value.slice(0, ta.selectionStart);
	if (beforeCaret.includes("\n")) return false; // multiline caret: normal movement
	if (messages.length === 0) return false;
	select(messages[messages.length - 1].id);
	ta.blur();
	return true;
}

export interface ComposerKeyDeps {
	composer: ChatComposerStore;
	send: (text: string) => void | Promise<void>;
	createTopic: () => void;
}

/** Composer textarea keys: suggestion nav, Enter dispatch, Escape dismiss. */
export function composerKeyDown(e: KeyboardEvent, deps: ComposerKeyDeps): void {
	const composer = deps.composer;
	if (e.key === "ArrowDown" && composer.showCommands) {
		e.preventDefault();
		composer.selectedIndex = Math.min(composer.selectedIndex + 1, composer.suggestions.length - 1);
	} else if (e.key === "ArrowUp" && composer.showCommands) {
		e.preventDefault();
		composer.selectedIndex = Math.max(composer.selectedIndex - 1, 0);
	} else if (e.key === "Tab" && composer.showCommands && composer.suggestions.length > 0) {
		// Tab completes the highlighted suggestion (or the first one).
		e.preventDefault();
		const cmd = composer.suggestions[composer.selectedIndex] ?? composer.suggestions[0];
		composer.pickSuggestion(cmd);
	} else if (e.key === "Enter" && composer.selectedIndex >= 0 && composer.showCommands) {
		e.preventDefault();
		composer.pickSuggestion(composer.suggestions[composer.selectedIndex]);
	} else if (
		e.key === "Enter" &&
		!e.shiftKey &&
		composer.newMessage.startsWith("/") &&
		composer.showCommands &&
		composer.suggestions.length > 0 &&
		!exactSlashCommand(composer.newMessage)
	) {
		// Partial command + Enter completes instead of failing as unknown.
		e.preventDefault();
		composer.pickSuggestion(composer.suggestions[0]);
	} else if (e.key === "Enter" && !e.shiftKey) {
		e.preventDefault();
		if (composer.newMessage.startsWith("/")) {
			const cmd = composer.newMessage.trim();
			const validCommand = chatCommands.find(
				(c) => c.name === cmd || cmd.startsWith(c.name + " "),
			);

			if (validCommand && validCommand.name === "/create-topic") {
				// Create topic in current stream
				e.stopPropagation();
				deps.createTopic();
				return;
			}

			if (!validCommand) {
				e.stopPropagation();
				composer.commandError = {
					command: cmd,
					message: "Invalid command. Type /help to see available commands.",
				};
				composer.showCommandHelp = true;
				return;
			}

			// Check if command has required parameters
			if (validCommand.params && !cmd.includes(" ")) {
				e.stopPropagation();
				composer.commandError = {
					command: cmd,
					message: `Missing parameters. Usage: ${validCommand.name} ${validCommand.params}`,
				};
				composer.showCommandHelp = true;
				return;
			}
		}

		void deps.send(composer.newMessage.trim());
	} else if (e.key === "Escape") {
		composer.dismissAll();
	}
}
