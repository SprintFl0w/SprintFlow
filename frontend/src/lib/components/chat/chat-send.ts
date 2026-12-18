/**
 * Chat send pipeline — composer keys dispatch, message posting and the
 * slash-command flow. Pure module, no Svelte imports: all reactive reads
 * go through getters/deps so every call sees CURRENT values (topic
 * switches must not strand stale ids). The bodies are transplanted
 * verbatim from ChatBox.
 */
import type { Message } from "$lib/types";
import type { ShortIdMaps } from "$lib/utils/chat-refs";
import { shortIdOf } from "$lib/utils/chat-refs";
import type { ChatComposerStore, ChatSelectionStore } from "./chat-state.svelte";
import { postTopicMessage, parseSlashCommand, requestSlashExecute, createTopicRequest } from "./chat-slash";
import { parseAskCommand } from "$lib/utils/chat-commands";
import type { ComposerTextInput } from "$lib/utils/composer-input";
import { composerArrowUp, composerKeyDown } from "./chat-keyboard";

export interface ChatSendDeps {
	composer: ChatComposerStore;
	selection: ChatSelectionStore;
	/** Live getters — handlers must read CURRENT values at call time. */
	dmBlocked: () => boolean;
	topicId: () => string;
	streamId: () => string;
	messages: () => Message[];
	shortIdMaps: () => ShortIdMaps;
	messageInputRef: () => ComposerTextInput | null;
	selectMessage: (id: string | null) => void;
	/** Apply a message locally (follow-scroll included). */
	upsert: (message: Message) => void;
	/** Refetch the list (slash commands may create/edit tasks). */
	reload: () => Promise<void>;
	/** Client-handled "/ask <question>" — routes to the Sprinty DM with a
	 *  fresh session (services/ask-sprinty.ts). Returns a human line for
	 *  the composer's success flash. */
	askSprinty?: (question: string, attachmentIds: string[]) => Promise<string>;
}

export function createChatSend(deps: ChatSendDeps) {
	const composer = deps.composer;

	async function handleCreateTopic() {
		if (!deps.streamId()) {
			composer.commandError = {
				command: "/create-topic",
				message: "No stream context available.",
			};
			composer.showCommandHelp = true;
			return;
		}

		const parts = composer.newMessage.trim().split(/\s+/).slice(1);
		const subject = parts.join(" ").trim();

		if (!subject) {
			composer.commandError = {
				command: "/create-topic",
				message: "Missing topic subject. Usage: /create-topic <subject>",
			};
			composer.showCommandHelp = true;
			return;
		}

		composer.resetDraft();

		try {
			const created = await createTopicRequest(deps.streamId(), subject);

			if (created) {
				await deps.reload();
			} else {
				composer.commandError = {
					command: "/create-topic",
					message: "Failed to create topic. Please try again.",
				};
			}
		} catch (e) {
			console.error("Failed to create topic:", e);
			composer.commandError = {
				command: "/create-topic",
				message: "Network error. Please check your connection.",
			};
		}
	}

	async function sendMessage() {
		// policy refuses every post into this DM — never fire the request
		if (deps.dmBlocked()) return;
		// Enter during an in-flight upload must send WITH the attachment:
		// wait for pending uploads before snapshotting the tray (snapshotting
		// early dropped every upload that hadn't landed yet — the "uploads
		// aren't showing up after sent" race). Bounded so a stuck upload
		// can't block sending forever.
		await composer.waitPendingUploads();
		if (!composer.newMessage.trim() && composer.stagedAttachments.length === 0) return;

		const content = composer.newMessage.trim();
		const attachmentIds = composer.stagedAttachments.map((a) => a.id);
		composer.resetDraft();
		// ATT-015: the moment these ids ride into a request they are claimed
		// content — a teardown purge must not delete a row the message about to
		// exist references. A path that never creates a message releases them.
		if (attachmentIds.length > 0) composer.files.markClaimed(attachmentIds);

		// Check if this is a slash command
		if (content.startsWith("/")) {
			// Client-handled command: "/ask <question>" (and "/sprinty <…>")
			// routes to the Sprinty DM with a fresh session — the browser
			// composes it, the server never parses it. The dep owns the
			// user-visible receipt (composer.commandNotice); an empty return
			// means it already flashed the failure.
			const askQuestion = parseAskCommand(content);
			if (askQuestion !== null && deps.askSprinty) {
				const receipt = await deps.askSprinty(askQuestion, attachmentIds);
				// A failed /ask never created the Sprinty DM message, so the
				// staged rows are not claimed by one (ATT-015) — release them.
				if (!receipt) composer.files.releaseClaims(attachmentIds);
				return;
			}

			// Server-executed slash commands never post a message — release
			// the claims (ATT-015); the chips stay staged for the next send.
			composer.files.releaseClaims(attachmentIds);
			const result = await executeSlashCommand(content);
			if (!result.success) {
				// Command failed, show error and don't send as message
				composer.commandError = {
					command: content,
					message: result.error || "Failed to execute command",
				};
				composer.showCommandHelp = true;
				return;
			}

			// Command executed successfully, show feedback but don't send as message
			composer.commandError = {
				command: content,
				message: `✓ ${result.preview || "Command executed successfully"}`,
			};
			// Auto-clear success message after 3 seconds
			setTimeout(() => {
				composer.commandError = null;
			}, 3000);
			return;
		}

		try {
			const posted = await postTopicMessage(deps.topicId(), content, attachmentIds);

			if (posted.ok) {
				const message = posted.message;
				composer.stagedAttachments = [];
				// the refs rode the body — clear the splice ledger
				composer.clearInsertedRefs();

				// Apply the message locally; the WS event for it is deduplicated by id
				deps.upsert(message as Message);
			} else {
				// Nothing claimed the rows — the chips stay staged and purgeable.
				composer.files.releaseClaims(attachmentIds);
				// Add to error state
				composer.commandError = {
					command: "",
					message: "Failed to send message. Please try again.",
				};
			}
		} catch (e) {
			composer.files.releaseClaims(attachmentIds);
			console.error("Failed to send message:", e);
			composer.commandError = {
				command: "",
				message: "Network error. Please check your connection.",
			};
		}
	}

	async function executeSlashCommand(content: string) {
		try {
			// First, parse the command to validate it
			const parsed = await parseSlashCommand(deps.topicId(), content);
			if (!parsed.ok) {
				return { success: false, error: parsed.error };
			}

			// Execute the command
			// (server derives the sender from the auth token; this id is a fallback)
			const user_id = (() => {
				try {
					return JSON.parse(localStorage.getItem("user") || "{}")?.id || "anonymous";
				} catch {
					return "anonymous";
				}
			})();
			const exec = await requestSlashExecute(deps.topicId(), content, user_id);
			if (!exec.ok) {
				return { success: false, error: exec.error };
			}
			if (!exec.result.success) {
				return { success: false, error: exec.result.error };
			}

			// Refresh messages to show any updates
			await deps.reload();

			return {
				success: true,
				command_type: exec.result.command_type,
				args: exec.result.args,
				preview: parsed.preview,
			};
		} catch (e) {
			console.error("Failed to execute slash command:", e);
			return {
				success: false,
				error: "Network error while executing command",
			};
		}
	}

	/** Prepend ONE >>shortid LINE PER staged reply target — multiple
	 * replies render as multiple meta-row chips (2026-10-28). */
	async function sendWithReply(text: string) {
		const targets = deps.selection.replyTargets;
		if (targets.length > 0) {
			const refs = targets.map((t) => `>>${shortIdOf(deps.shortIdMaps(), t.id)}`).join("\n");
			composer.newMessage = `${refs}\n${text}`;
			deps.selection.replyTargets = [];
		}
		await sendMessage();
	}

	function handleKeyDown(e: KeyboardEvent) {
		if (e.key === "ArrowUp" && !composer.showCommands && composerArrowUp(e, deps.messageInputRef(), deps.messages(), deps.selectMessage)) {
			e.preventDefault();
			return;
		}
		composerKeyDown(e, {
			composer,
			send: sendWithReply,
			createTopic: handleCreateTopic,
		});
	}

	return { sendMessage, executeSlashCommand, handleCreateTopic, sendWithReply, handleKeyDown };
}
