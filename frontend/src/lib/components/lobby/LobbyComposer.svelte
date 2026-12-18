<script lang="ts">
	/**
	 * LobbyComposer — the lobby's reply composer, extracted from
	 * StreamLobby.svelte (phase-2/3 modularization).
	 *
	 * Wraps SharedComposer with the lobby extras: the hidden file input +
	 * attach button, the topic-target picker combo (which topic a reply
	 * lands in), the keyboard hint row, the reply banner, Sprinty's typing
	 * pill, staged attachments, slash-command suggestions and the mention
	 * autocomplete.
	 *
	 * Ownership contract (amended): this component OWNS the composer
	 * behavior — slash-command autocomplete + key routing, textarea
	 * auto-grow, composerOptions + target validity, and SENDING
	 * (sendFromComposer / sendWithReply with the optimistic feed insert).
	 * It also owns the AUTO-REPLY-LAST-THREAD follow effect (R mode,
	 * 2026-12): when `lobby.replyLastThread` is on, the composer target
	 * tracks the newest feed message's thread; a manual target pick turns
	 * the mode off. Text/target/slash/typing state lives in the shared
	 * LobbyState (`lobby`); replyTarget binds down from the parent (set by
	 * LobbyFeed's reply actions, consumed here on send/cancel);
	 * feedMessages/shortIdMaps are the parent's shared ChatBox-parity
	 * view-model. The shared attachment pipeline (`lobby.files`) owns the
	 * crop/upload; picked, pasted AND dropped files reach it through onFiles.
	 */
	import { IS_MOBILE, getApiUrl } from "$lib/api/config";
	import { attachmentImage } from "$lib/utils/attachment-image";
	import { messagesApi, topicsApi } from "$lib/services/api";
	import { convertGifToWebp } from "$lib/utils/animated-media";
	import { convertVideoToWebm } from "$lib/utils/video-convert";
	import { getTopicEmojis } from "$lib/utils/emoji-utils";
	import {
		matchSlashCommands,
		exactSlashCommand,
		completeSlashCommand,
		parseAskCommand,
	} from "$lib/utils/chat-commands";
	import { askSprinty } from "$lib/services/ask-sprinty";
	import { shortIdOf, type ShortIdMaps } from "$lib/utils/chat-refs";
	import { attachmentIcon, formatSize } from "$lib/utils/chat-format";
	import type { Attachment, StreamActivityItem, Topic } from "$lib/types";
	import type { FeedMessage, FeedTopic } from "./lobby-helpers";
	import type { LobbyState } from "./lobby-state.svelte";
	import { streamTopicLabel } from "$lib/utils/compose-context";
	import { callStore } from "$lib/services/calls.svelte";
	import SharedComposer from "$lib/components/SharedComposer.svelte";
	import SlashCommandSuggestions from "$lib/components/SlashCommandSuggestions.svelte";
	import MentionAutocomplete from "$lib/components/MentionAutocomplete.svelte";
	import Popover from "$lib/components/Popover.svelte";
	import AttachmentSourceMenu from "$lib/components/attachment/AttachmentSourceMenu.svelte";
	import UploadJobRow from "$lib/components/UploadJobRow.svelte";
	import DoodleButton from "$lib/components/chat/DoodleButton.svelte";
	import DoodleModal from "$lib/components/chat/DoodleModal.svelte";
	import VoiceRecordingBar from "$lib/components/chat/VoiceRecordingBar.svelte";
	import { voiceRecorder } from "$lib/services/voice-recorder.svelte";
	import { isTouchLike } from "$lib/utils/mobile";

	interface ComposerOption {
		id: string;
		subject: string;
		emoji: string;
		isLobby?: boolean;
	}

	interface Props {
		/** Shared lobby state — composer text/target/refs bind into it. */
		lobby: LobbyState;
		streamId: string;
		/** Owning stream's display name — the composer placeholder's
		 *  "Stream › Target" breadcrumb (empty until the page loads it). */
		streamName?: string;
		/** Topics loaded by the parent — composerOptions source. */
		topics: Topic[];
		/** Distinct topics seen in the feed — fallback options + subject lookup. */
		feedTopics: FeedTopic[];
		/** ChatBox-parity oldest-first message view (↑ selects the newest). */
		feedMessages: FeedMessage[];
		shortIdMaps: ShortIdMaps;
		uploadingFiles: boolean;
		/** Hidden file input — the feed's `x` quick-key clicks it via the parent. */
		fileInputRef?: HTMLInputElement | null;
		/** Set by LobbyFeed's reply actions; consumed on send / cancel. */
		/** MULTIPLE REPLIES (2026-10-28): staged targets — one >>ref line
		 * each on send; the banner lists chips with per-chip ✕. */
		replyTargets?: FeedMessage[];
		onRemoveReply?: (id: string) => void;
		/** Feed-owned selection — ArrowUp from the first composer line selects the newest message. */
		onSelectMessage: (id: string | null) => void;
		/** Files (picked / pasted / dropped) → the shared `lobby.files` manager. */
		onFiles: (files: File[]) => void | Promise<void>;
		/** Resolves when all in-flight uploads landed — send awaits it so
		 *  Enter during an upload sends WITH the attachment. */
		waitPendingUploads?: () => Promise<void>;
	}

	let {
		lobby,
		streamId,
		streamName = "",
		topics,
		feedTopics,
		feedMessages,
		shortIdMaps,
		uploadingFiles,
		fileInputRef = $bindable<HTMLInputElement | null>(null),
		replyTargets = $bindable<FeedMessage[]>([]),
		onRemoveReply,
		onSelectMessage,
		onFiles,
		waitPendingUploads = async () => {},
	}: Props = $props();

	// ── Typing pills (ChatBox parity — state lives in lobby.typing, the
	//    SAME ChatTypingStore the topic/DM chat uses; StreamLobby feeds it
	//    through createTypingHandler with the composer target as topic) ────
	const typingCount = $derived(lobby.typing.usersList.length);
	const typingLabel = $derived(lobby.typing.label);
	const sprintyStage = $derived(lobby.typing.sprintyStage);

	// ── Slash commands at stream level ──────────────────────────────────
	// Same autocomplete contract as the topic chat (Tab / click to complete,
	// Esc / ✕ to close). Commands POST through the same message endpoint, so
	// the backend executes them against the targeted topic (the lobby topic
	// by default) and posts results into the channel.
	$effect(() => {
		if (lobby.composerText.startsWith("/")) {
			if (lobby.cmdDebounce) clearTimeout(lobby.cmdDebounce);
			lobby.cmdDebounce = setTimeout(() => {
				lobby.cmdSuggestions = matchSlashCommands(lobby.composerText);
				lobby.cmdSelected = -1;
				lobby.showCommands = lobby.cmdSuggestions.length > 0;
			}, 50);
		} else {
			lobby.showCommands = false;
			lobby.cmdSuggestions = [];
			if (lobby.cmdDebounce) clearTimeout(lobby.cmdDebounce);
		}
	});

	function composerKeyDown(e: KeyboardEvent) {
		if (e.key === "ArrowUp" && !lobby.showCommands && handleComposerArrowUp(e)) {
			e.preventDefault();
			return;
		}
		if (e.key === "ArrowDown" && lobby.showCommands) {
			e.preventDefault();
			lobby.cmdSelected = Math.min(lobby.cmdSelected + 1, lobby.cmdSuggestions.length - 1);
		} else if (e.key === "ArrowUp" && lobby.showCommands) {
			e.preventDefault();
			lobby.cmdSelected = Math.max(lobby.cmdSelected - 1, 0);
		} else if (e.key === "Tab" && lobby.showCommands && lobby.cmdSuggestions.length > 0) {
			e.preventDefault();
			lobby.composerText = completeSlashCommand(lobby.cmdSuggestions[lobby.cmdSelected] ?? lobby.cmdSuggestions[0]);
			lobby.showCommands = false;
			lobby.cmdSelected = -1;
		} else if (e.key === "Enter" && lobby.cmdSelected >= 0 && lobby.showCommands) {
			e.preventDefault();
			lobby.composerText = completeSlashCommand(lobby.cmdSuggestions[lobby.cmdSelected]);
			lobby.showCommands = false;
			lobby.cmdSelected = -1;
		} else if (
			e.key === "Enter" &&
			!e.shiftKey &&
			lobby.composerText.trim().startsWith("/") &&
			lobby.showCommands &&
			lobby.cmdSuggestions.length > 0 &&
			!exactSlashCommand(lobby.composerText)
		) {
			// Partial command + Enter completes instead of posting junk.
			e.preventDefault();
			lobby.composerText = completeSlashCommand(lobby.cmdSuggestions[0]);
			lobby.showCommands = false;
			lobby.cmdSelected = -1;
		} else if (e.key === "Escape") {
			lobby.showCommands = false;
			lobby.cmdSelected = -1;
		}
	}

	/** ArrowUp from the composer's first line: select the newest message
	 *  (selection itself is LobbyFeed's — reached via onSelectMessage). */
	function handleComposerArrowUp(e: KeyboardEvent): boolean {
		const ta = lobby.composerInputRef;
		if (!ta) return false;
		const beforeCaret = ta.value.slice(0, ta.selectionStart);
		if (beforeCaret.includes("\n")) return false;
		if (feedMessages.length === 0) return false;
		onSelectMessage(feedMessages[feedMessages.length - 1].id);
		ta.blur();
		return true;
	}

	// typing after a receipt clears it (composer growth is CM's job now)
	$effect(() => {
		if (lobby.composerText.trim() && lobby.composerNotice) lobby.composerNotice = "";
	});

	/**
	 * Read-only lobby (2026-10-26): the lobby-topic GET carries the
	 * caller's per-user `lobby_can_post` capability — FALSE disables the
	 * composer (textarea + send render disabled, not removed). Undefined
	 * (legacy/other paths) never locks; the authoritative 403 still
	 * guards the API for anything that slips through.
	 */
	const lobbyCanPost = $derived(lobby.lobbyTopic?.lobby_can_post !== false);

	// Options: the parent's topics first, feed-only topics as fallback.
	const composerOptions = $derived.by<
		Array<{ id: string; subject: string; emoji: string; isLobby?: boolean }>
	>(() => {
		const rows: Array<{
			id: string;
			subject: string;
			emoji: string;
			isLobby?: boolean;
		}> = [];
		// F7 v3: the stream-global (lobby) chat leads the list — it is the
		// default target when no topic is chosen.
		if (lobby.lobbyTopic) {
			rows.push({
				id: lobby.lobbyTopic.id,
				subject: lobby.lobbyTopic.subject,
				emoji: "◉",
				isLobby: true,
			});
		}
		for (const t of topics) {
			if (t.topic_type === "lobby") continue;
			rows.push({
				id: t.id,
				subject: t.subject,
				emoji: getTopicEmojis(t).status,
			});
		}
		if (rows.length > 0) return rows;
		return feedTopics.map((ft) => ({
			id: ft.id,
			subject: ft.subject,
			emoji: ft.topic_type === "lobby" ? "◉" : "💬",
			isLobby: ft.topic_type === "lobby",
		}));
	});

	// Keep a valid target: prefer the narrowed topic, else the (lobby) chat.
	// lobby.targetPicked lives in LobbyState.
	$effect(() => {
		const options = composerOptions;
		if (options.length === 0) {
			if (lobby.composerTarget !== "") lobby.composerTarget = "";
			return;
		}
		const stillValid = options.some((o) => o.id === lobby.composerTarget);
		// F7 v3: until the user explicitly picks, follow the auto default —
		// the (lobby) chat once it resolves, else the first option.
		if (!stillValid || (!lobby.targetPicked && !lobby.narrowTopicId)) {
			lobby.composerTarget =
				lobby.narrowTopicId && options.some((o) => o.id === lobby.narrowTopicId)
					? lobby.narrowTopicId
					: (options.find((o) => o.isLobby)?.id ?? options[0].id);
		}
	});

	// ── AUTO-REPLY-LAST-THREAD mode (R, 2026-12) ─────────────────────────
	// When on, the composer target FOLLOWS the thread of the newest feed
	// message — but NEVER the (lobby) chat itself (user mandate 2026-12):
	// a lobby message is just the firehose, not "the thread the
	// conversation happened in", so the target holds instead of snapping
	// back to the lobby. Unknown topics (not in the option list yet) are
	// also skipped so the default-target effect stays consistent.
	$effect(() => {
		if (!lobby.replyLastThread) return;
		// Walk backwards for the newest message in a NON-lobby thread —
		// lobby firehose rows never count as "last thread" (user mandate).
		for (let i = feedMessages.length - 1; i >= 0; i--) {
			const tid = feedMessages[i]?.topic_id;
			if (!tid) continue;
			const opt = composerOptions.find((o) => o.id === tid);
			if (!opt || opt.isLobby) continue;
			if (lobby.composerTarget !== tid) {
				lobby.composerTarget = tid;
				lobby.targetPicked = true;
			}
			return;
		}
	});

	async function sendFromComposer() {
		if (!lobby.composerTarget || lobby.composerSending) return;
		// Enter during an in-flight upload must send WITH the attachment —
		// snapshotting the tray early dropped everything still uploading.
		await waitPendingUploads();
		// Snapshot the draft AFTER the wait (typing during the wait must
		// count) — and a staged attachment sends on its own, the text may
		// be empty.
		const content = lobby.composerText.trim();
		// ATT-016/017: staged files make an empty draft sendable — text alone
		// is no longer required, exactly as in chat (§5.11). The target and
		// the in-flight lock still gate the send (checked on entry above).
		if (!content && lobby.stagedAttachments.length === 0) return;

		// Client-handled "/ask <question>": route to the Sprinty DM with a
		// fresh session instead of posting into the stream (the server never
		// parses it — services/ask-sprinty.ts owns the flow). Staged
		// attachments ride along into the DM, like the ChatBox path.
		const askQuestion = parseAskCommand(content);
		if (askQuestion !== null) {
			const askAttachmentIds = lobby.stagedAttachments.map((a) => a.id);
			lobby.composerText = "";
			lobby.stagedAttachments = [];
			lobby.showCommands = false;
			lobby.cmdSuggestions = [];
			lobby.composerSending = true;
			lobby.composerError = "";
			try {
				await askSprinty(askQuestion, { attachmentIds: askAttachmentIds });
				lobby.composerNotice = "Sent to Sprinty — the reply lands in your Sprinty DM";
				setTimeout(() => {
					if (lobby.composerNotice.startsWith("Sent to Sprinty")) lobby.composerNotice = "";
				}, 6000);
			} catch (e: any) {
				lobby.composerError = e?.message || "Could not reach Sprinty.";
			} finally {
				lobby.composerSending = false;
			}
			return;
		}

		lobby.composerSending = true;
		lobby.composerError = "";
		const attachmentIds = lobby.stagedAttachments.map((a) => a.id);
		// ATT-015: ids riding into a request are claimed content — a teardown
		// purge must never delete a row the message about to exist references.
		if (attachmentIds.length > 0) lobby.files.markClaimed(attachmentIds);
		try {
			const message = await messagesApi.create(
				lobby.composerTarget,
				content,
				false,
				streamId,
				attachmentIds,
			);
			lobby.composerText = "";
			lobby.stagedAttachments = [];
			lobby.clearInsertedRefs();
			lobby.showCommands = false;
			lobby.cmdSuggestions = [];
			// Optimistic insert — the POST response is authoritative for this
			// message; the debounced head refetch only reconciles (dedup by id).
			if (message?.id) {
				const subject =
					topics.find((t) => t.id === lobby.composerTarget)?.subject ??
					feedTopics.find((t) => t.id === lobby.composerTarget)?.subject ??
					"";
				const optimistic: StreamActivityItem = {
					id: String(message.id),
					type: "message.created",
					topic_id: lobby.composerTarget,
					topic_subject: subject,
					topic_status: null,
					actor: message.sender
						? {
								id: String(message.sender.id),
								name: message.sender.name,
								username: message.sender.username,
								is_bot: message.sender.is_bot,
							}
						: null,
					content: message.content,
					is_first_message: false,
					attachments: message.attachments ?? [],
					created_at:
						typeof message.created_at === "string"
							? message.created_at
							: new Date().toISOString(),
				};
				// Skip the optimistic row when Messages are filtered out — the
				// server query won't include it either.
				const messagesVisible =
					!lobby.typesParam || lobby.typesParam.split(",").includes("message.created");
				if (messagesVisible && !lobby.items.some((i) => i.id === optimistic.id)) {
					lobby.items = [optimistic, ...lobby.items];
					lobby.total += 1;
				}
			}
			lobby.scheduleHeadRefresh(streamId, lobby.typesParam); // reconcile with the server's canonical feed
		} catch (e) {
			// Nothing claimed the rows — the chips stay staged and purgeable.
			lobby.files.releaseClaims(attachmentIds);
			console.error("Lobby composer send failed:", e);
			lobby.composerError = "Could not send — try again.";
		} finally {
			lobby.composerSending = false;
		}
	}

	/** Prepend ONE >>shortid LINE PER staged reply target (multiple
	 * replies — 2026-10-28). */
	async function sendWithReply() {
		if (replyTargets.length > 0) {
			const refs = replyTargets.map((t) => `>>${shortIdOf(shortIdMaps, t.id)}`).join("\n");
			lobby.composerText = lobby.composerText.trim()
				? `${refs}\n${lobby.composerText}`
				: lobby.composerText;
			replyTargets = [];
		}
		await sendFromComposer();
	}

	function cancelReply() {
		replyTargets = [];
	}

	// ── Topic-target combo box (themed autocomplete) ────────────────────
	const filteredTargetOptions = $derived.by(() => {
		const q = lobby.targetFilter.trim().toLowerCase();
		const list = q
			? composerOptions.filter((o) => o.subject.toLowerCase().includes(q))
			: composerOptions;
		return list.slice(0, 50);
	});

	const composerTargetSubject = $derived(
		composerOptions.find((o) => o.id === lobby.composerTarget)?.subject ?? "",
	);
	/** Placeholder breadcrumb: "Stream › Target" (target alone when the
	 *  stream name hasn't landed yet). */
	const composerTargetBreadcrumb = $derived(
		streamTopicLabel(streamName, composerTargetSubject),
	);
	const composerTargetIsLobby = $derived(
		composerOptions.find((o) => o.id === lobby.composerTarget)?.isLobby === true,
	);

	// ── Meeting link (2026-11-13) — same affordance as the chat composer ─
	// Calls are optional — the button renders only on configured deployments
	// (the coalesced /api/calls/config gate; no request flood). The invite
	// follows the SELECTED TARGET: the lobby target invites into the
	// stream's lobby room (`/streams/{sid}?call=meeting`, the same href the
	// backend's lobby call-start announcement posts), a topic target into
	// that topic's room. PLAIN TEXT in the draft: submitting is a normal
	// message — text + @mentions + link, NO join, NO ring; the room comes
	// alive when the first participant clicks through.
	callStore.checkAvailable();
	const callsAvailable = $derived(callStore.available === true);

	function insertMeetingLink() {
		const el = lobby.composerInputRef;
		if (!el) return;
		const href =
			composerTargetIsLobby || !lobby.composerTarget
				? `/streams/${streamId}?call=meeting`
				: `/streams/${streamId}/topics/${lobby.composerTarget}?call=meeting`;
		const md = `[🎧 Join the meeting](${href})`;
		const value = el.value;
		const start = el.selectionStart ?? value.length;
		const end = el.selectionEnd ?? start;
		// keep the markdown from gluing onto the word before the caret
		const sep = start > 0 && !/\s$/.test(value.slice(0, start)) ? " " : "";
		el.value = value.slice(0, start) + sep + md + value.slice(end);
		el.dispatchEvent(new Event("input", { bubbles: true }));
		const pos = start + sep.length + md.length;
		el.setSelectionRange(pos, pos);
		el.focus();
	}

	function toggleTargetPicker() {
		lobby.targetOpen = !lobby.targetOpen;
		if (lobby.targetOpen) {
			lobby.targetFilter = "";
			const selected = composerOptions.findIndex(
				(o) => o.id === lobby.composerTarget,
			);
			lobby.targetHighlight = selected >= 0 ? selected : 0;
		}
	}

	function pickTarget(id: string) {
		// A manual pick takes control back from auto-last-thread mode —
		// the follow effect must not yank the target away from the user's
		// explicit choice (re-enable via the chip or shift+R).
		if (lobby.replyLastThread) lobby.toggleReplyLastThread();
		lobby.composerTarget = id;
		lobby.targetPicked = true;
		lobby.targetOpen = false;
		lobby.composerError = "";
		lobby.composerInputRef?.focus();
	}

	function comboKeydown(e: KeyboardEvent) {
		const n = filteredTargetOptions.length;
		if (e.key === "ArrowDown") {
			e.preventDefault();
			lobby.targetHighlight = n > 0 ? (lobby.targetHighlight + 1) % n : 0;
		} else if (e.key === "ArrowUp") {
			e.preventDefault();
			lobby.targetHighlight = n > 0 ? (lobby.targetHighlight - 1 + n) % n : 0;
		} else if (e.key === "Enter") {
			e.preventDefault();
			const opt = filteredTargetOptions[lobby.targetHighlight];
			if (opt) pickTarget(opt.id);
		} else if (e.key === "Escape") {
			e.preventDefault();
			lobby.targetOpen = false;
		}
	}

	// Keep the highlight valid, the row in view, and the filter focused.
	$effect(() => {
		const n = filteredTargetOptions.length;
		if (lobby.targetHighlight >= n) lobby.targetHighlight = Math.max(0, n - 1);
	});
	$effect(() => {
		if (!lobby.targetOpen) return;
		void lobby.targetHighlight;
		const el = document.querySelector(".topic-combo .combo-item.hl");
		el?.scrollIntoView({ block: "nearest" });
	});
	$effect(() => {
		if (lobby.targetOpen) lobby.targetFilterRef?.focus();
	});

	function handleFileSelected(event: Event) {
		const input = event.currentTarget as HTMLInputElement;
		const files = Array.from(input.files || []);
		input.value = "";
		if (files.length === 0) return;
		void onFiles(files);
	}

	// ── Mobile source menu (ATT-008) ────────────────────────────────────────
	// Desktop: `activate()` clicks the input above, exactly as before. Touch:
	// the same button opens the camera / photo-library / files menu, and those
	// picks arrive through the SAME staging path the paste and drop use.
	const touchFirst = isTouchLike();
	let sourceMenu = $state<{ activate: (trigger: HTMLElement | null) => void } | null>(null);

	function stageFiles(files: File[]): void {
		void onFiles(files);
	}

	function removeStagedAttachment(id: string) {
		lobby.removeStagedAttachment(id);
	}

	// ── Voice messages (2026-11) — same contract as the chat composer ──────
	// The pill body swaps to the recording bar, attach/doodle become trash,
	// and the send button finishes + sends the note into the CURRENT target
	// (stage → attachments-only send through sendWithReply, so staged >>refs
	// still ride). One recorder per session — this composer cancels it on
	// unmount so a lobby switch can't strand a hot mic.
	let sendingVoice = $state(false);
	/** ⤢ EXPANDED compose — the draft in a full CodeMirror editor. */
	let expanded = $state(false);

	$effect(() => {
		return () => {
			if (voiceRecorder.capturing) voiceRecorder.cancel();
		};
	});

	async function startVoice() {
		if (!lobbyCanPost || !lobby.composerTarget || sendingVoice) return;
		await voiceRecorder.start();
	}

	function cancelVoice() {
		voiceRecorder.cancel();
	}

	async function sendVoiceNote() {
		if (sendingVoice) return;
		sendingVoice = true;
		try {
			const rec = await voiceRecorder.finish();
			if (!rec) return; // accidental sub-second tap — error already set
			const att = await lobby.files.stageVoiceNote(rec.file, rec.durationMs);
			if (!att) return; // upload failure — lobby.composerError carries it
			await sendWithReply();
		} finally {
			sendingVoice = false;
		}
	}

	/** Esc discards an in-flight recording (the textarea is hidden, so the
	 *  composer's own Escape handling is not armed). */
	function windowKeydown(e: KeyboardEvent) {
		if (e.key === "Escape" && voiceRecorder.capturing) {
			e.preventDefault();
			cancelVoice();
			return;
		}
		// ⤢ EXPAND (2026-12): Ctrl/Cmd+Shift+E TOGGLES the in-place grown
		// composer (no dialog). Esc keeps owning an in-flight recording.
		if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "e") {
			if (voiceRecorder.capturing || !lobbyCanPost) return;
			e.preventDefault();
			expanded = !expanded;
		}
	}

	// ── staged-media conversion (2026-10) — same contract as the shared
	//    staging tray: GIF→animated WebP and video→WebM both run ENTIRELY
	//    IN THE BROWSER (custom WebP encoder · WASM ffmpeg). The lobby keeps
	//    its own tray, so the swap logic lives here.
	let convertingIds = $state<string[]>([]);
	let convertingProgress = $state<Record<string, number>>({});
	let conversionError = $state<string | null>(null);

	function convertTargetOf(att: Attachment): "webp" | "webm" | null {
		if (att.preview_kind === "video") return "webm";
		if (
			att.preview_kind === "image" &&
			(att.animated === true ||
				att.mime_type === "image/gif" ||
				/\.(gif|webp)$/i.test(att.filename) ||
				/\.(gif|webp)(?:[?#]|$)/i.test(att.raw_url))
		) {
			return "webp";
		}
		return null;
	}

	async function convertStaged(att: Attachment) {
		if (convertingIds.includes(att.id)) return;
		convertingIds = [...convertingIds, att.id];
		convertingProgress = { ...convertingProgress, [att.id]: 0 };
		conversionError = null;
		try {
			if (convertTargetOf(att) === "webm") {
				const res = await fetch(IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url, { credentials: "include" });
				if (!res.ok) {
					conversionError = "Could not fetch the video for conversion";
					return;
				}
				const blob = await res.blob();
				const out = await convertVideoToWebm(
					new File([blob], att.filename, { type: att.mime_type || "video/mp4" }),
					{
						onProgress: (pct) => {
							convertingProgress = { ...convertingProgress, [att.id]: pct };
						},
					},
				);
				const uploaded = await topicsApi.uploadAttachment(out.file, streamId);
				if (!uploaded) {
					conversionError = "Upload of the converted WebM failed";
					return;
				}
				lobby.stagedAttachments = lobby.stagedAttachments.filter((a) => a.id !== att.id);
				lobby.stagedAttachments = [...lobby.stagedAttachments, uploaded];
			} else {
				const res = await fetch(IS_MOBILE ? getApiUrl(att.raw_url) : att.raw_url, { credentials: "include" });
				if (!res.ok) {
					conversionError = "Could not fetch the GIF for conversion";
					return;
				}
				const blob = await res.blob();
				const out = await convertGifToWebp(new File([blob], att.filename, { type: att.mime_type || "image/gif" }));
				const uploaded = await topicsApi.uploadAttachment(out.file, streamId);
				if (!uploaded) {
					conversionError = "Upload of the converted WebP failed";
					return;
				}
				lobby.stagedAttachments = lobby.stagedAttachments.filter((a) => a.id !== att.id);
				lobby.stagedAttachments = [...lobby.stagedAttachments, uploaded];
			}
		} catch (e: any) {
			conversionError = e?.message || "Conversion failed";
		} finally {
			convertingIds = convertingIds.filter((c) => c !== att.id);
			const { [att.id]: _dropped, ...rest } = convertingProgress;
			convertingProgress = rest;
		}
	}
</script>

{#if composerOptions.length > 0}
	{#snippet composerLeading()}
		<input
			type="file"
			multiple
			bind:this={fileInputRef}
			onchange={handleFileSelected}
			style="display: none"
			aria-hidden="true"
		/>
		{#if voiceRecorder.capturing}
			<!-- While a voice note records, every other intake affordance becomes
			     the discard button — the note is the only thing being composed. -->
			<button
				class="attach-button discard"
				onclick={cancelVoice}
				aria-label="Discard voice message"
				title="Discard recording"
			>
				<i class="ph ph-trash"></i>
			</button>
		{:else}
			<button
				class="attach-button"
				onclick={(e) => sourceMenu?.activate(e.currentTarget)}
				disabled={uploadingFiles}
				aria-label={touchFirst ? "Attach a photo, video or file" : "Attach documents"}
				title={touchFirst ? "Add to this message" : "Attach documents (x)"}
			>
				<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
					<path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/>
				</svg>
			</button>
			<button
				class="attach-button"
				onclick={() => (expanded = !expanded)}
				aria-label={expanded ? 'Collapse composer' : 'Expand composer'}
				aria-pressed={expanded}
				title={expanded ? 'Collapse composer (Ctrl+Shift+E)' : 'Expand composer (Ctrl+Shift+E)'}
			>
				<i class="ph {expanded ? 'ph-corners-in' : 'ph-corners-out'}"></i>
			</button>
			<!-- Doodle/graph editor (2026-10-30): exports a PNG straight into the
			     shared lobby.files manager (direct staging — no crop step) and it
			     rides the normal lobby send. -->
			<DoodleButton
				disabled={uploadingFiles}
				title="Doodle"
				onfile={(file) => void lobby.files.stageFilesDirect([file])}
			/>
			<button
				class="attach-button mic-button"
				onclick={startVoice}
				disabled={uploadingFiles || !lobbyCanPost || !lobby.composerTarget || sendingVoice}
				aria-label="Record a voice message"
				title="Voice message"
			>
				<i class="ph ph-microphone"></i>
			</button>
			<!-- MEETING LINK (2026-11-13): stages the selected target's
			     ?call=meeting invite into the draft at the caret. Submitting
			     sends a NORMAL message (text + mentions + link) — no join, no
			     ring; anyone holding the link joins via the ?call=meeting
			     auto-join, and the room lives from the first participant. -->
			{#if callsAvailable}
				<button
					class="attach-button meeting-link-button"
					onclick={insertMeetingLink}
					disabled={uploadingFiles || !lobbyCanPost || !lobby.composerTarget}
					aria-label="Add meeting link"
					title="Add meeting link — anyone with the link can join"
				>
					<i class="ph ph-video-camera"></i>
				</button>
			{/if}
		{/if}
		<!-- ATT-008: touch-first attach entry — camera / photo library / files -->
		<AttachmentSourceMenu
			bind:this={sourceMenu}
			onFiles={stageFiles}
			onOpenFiles={() => fileInputRef?.click()}
		/>
		<!-- AUTO-REPLY-LAST-THREAD mode chip (R): when on, sends follow the
		     newest thread in the feed instead of parking on the (lobby)
		     chat. Same toggle as shift+R on the feed; a manual target pick
		     turns the mode off. -->
		<button
			type="button"
			class="reply-last-toggle"
			class:on={lobby.replyLastThread}
			onclick={() => lobby.toggleReplyLastThread()}
			aria-pressed={lobby.replyLastThread}
			title={lobby.replyLastThread
				? "Auto-reply to last thread is ON — sends follow the newest thread (click to turn off; a manual target pick also takes control back)"
				: "Auto-reply to last thread — sends follow the newest thread instead of the lobby (Shift+R enables)"}
		>
			<i class="ph ph-arrow-bend-up-left"></i>
			<span class="reply-last-label">last thread</span>
		</button>
		<div class="topic-target-wrap" class:mobile={IS_MOBILE}>
				<button
					bind:this={lobby.targetTrigger}
					type="button"
					class="topic-target"
					class:open={lobby.targetOpen}
					onclick={toggleTargetPicker}
					aria-expanded={lobby.targetOpen}
					aria-haspopup="listbox"
					title="Topic this reply will be posted into"
				>
					<i class="ph ph-arrow-bend-down-right"></i>
					{#if composerTargetIsLobby}
						<span class="topic-target-label lobby-target" title="Stream-global chat">
							<i class="ph ph-eye"></i> {composerTargetSubject}
						</span>
					{:else}
						<span class="topic-target-label">{composerTargetSubject}</span>
					{/if}
					<i class="ph ph-caret-down caret"></i>
				</button>
				{#if lobby.targetOpen}
					<Popover bind:open={lobby.targetOpen} trigger={lobby.targetTrigger} align="left" width={320}>
					<div class="topic-combo" role="listbox" aria-label="Pick a topic">
						<div class="combo-search">
							<i class="ph ph-magnifying-glass"></i>
							<input
								bind:value={lobby.targetFilter}
								bind:this={lobby.targetFilterRef}
								placeholder="Filter topics…"
								aria-label="Filter topics"
								onkeydown={comboKeydown}
							/>
						</div>
						<div class="combo-list">
							{#each filteredTargetOptions as opt, i (opt.id)}
								<button
									type="button"
									role="option"
									aria-selected={opt.id === lobby.composerTarget}
									class="combo-item"
									class:hl={i === lobby.targetHighlight}
									class:lobby-opt={opt.isLobby}
									onmouseenter={() => (lobby.targetHighlight = i)}
									onclick={() => pickTarget(opt.id)}
								>
									<span class="combo-emo">{opt.emoji}</span>
									<span class="combo-subject" title={opt.isLobby ? `${opt.subject} — stream-global chat` : opt.subject}>{opt.subject}</span>
									{#if opt.id === lobby.composerTarget}
										<i class="ph ph-check"></i>
									{/if}
								</button>
							{:else}
								<div class="combo-empty">No matching topics</div>
							{/each}
						</div>
					</div>
					</Popover>
				{/if}
			</div>
	{/snippet}

	{#snippet composerHints()}
			<div class="input-hint" aria-hidden="true">
				{#if !lobby.composerText.trim()}
					<span class="hint-sep"></span>
					<span><kbd>Enter</kbd> to send</span>
					<span><kbd>Shift+Enter</kbd> for new line</span>
					<span><kbd>@</kbd> mention</span>
					<span><kbd>#</kbd> stream/topic</span>
					<span><kbd>>></kbd> quote msg</span>
					<span>into <b>{composerTargetSubject}</b></span>
					<span class="hint-sep"></span>
					<span><kbd>↑</kbd> select msg</span>
					<span><kbd>r</kbd> reply</span>
					<span><kbd>R</kbd> last thread</span>
					<span><kbd>q</kbd> quote</span>
					<span><kbd>e</kbd> edit</span>
					<span><kbd>d</kbd> delete</span>
					<span><kbd>f</kbd> narrow</span>
					<span><kbd>?</kbd> all keys</span>
				{/if}
			</div>
	{/snippet}

	{#snippet lobbyAbove()}
		{#if replyTargets.length > 0}
			<div class="reply-banner">
				<i class="ph ph-arrow-bend-up-left"></i>
				{#if replyTargets.length === 1}
					<span class="reply-banner-text">
						Replying to <b>{replyTargets[0].sender?.name || "user"}</b>
						<span class="reply-banner-id">#{shortIdOf(shortIdMaps, replyTargets[0].id)}</span>
					</span>
				{:else}
					<span class="reply-banner-refs">
						{#each replyTargets as t (t.id)}
							<span
								class="reply-banner-ref"
								title="Replying to {t.sender?.name || "user"} (#{shortIdOf(shortIdMaps, t.id)})"
							>
								<span class="reply-banner-id">&gt;&gt;{shortIdOf(shortIdMaps, t.id)}</span>
								<button class="reply-banner-remove" title="Remove this reply" onclick={() => onRemoveReply?.(t.id)}>
									<i class="ph ph-x"></i>
								</button>
							</span>
						{/each}
					</span>
				{/if}
				<button class="reply-banner-cancel" onclick={cancelReply} title="Cancel all replies (Esc)">
					<i class="ph ph-x"></i>
				</button>
			</div>
		{/if}
		{#if typingCount > 0}
			<div class="bot-typing user-typing" aria-live="polite">
				<span class="bot-typing-label">{typingLabel}</span>
				<span class="typing-dots" aria-hidden="true"><i></i><i></i><i></i></span>
			</div>
		{:else if lobby.typing.sprintyTyping}
			<div class="bot-typing" aria-live="polite">
				<span class="bot-typing-paw">🐾</span>
				<span class="bot-typing-label">Sprinty is typing{sprintyStage ? ` · ${sprintyStage}` : ""}</span>
				<span class="typing-dots" aria-hidden="true"><i></i><i></i><i></i></span>
			</div>
		{/if}
		{#if lobby.uploadJobs.length > 0}
			<!-- ATT-010/011: one row per file — real bytes, Cancel while it runs,
			     Retry when a failure could still be rescued. -->
			<div class="pending-attachments" role="status">
				{#each lobby.uploadJobs as job (job.id)}
					<UploadJobRow
						{job}
						oncancel={() => lobby.cancelUpload(job.id)}
						onretry={() => lobby.retryUpload(job.id)}
						ondismiss={() => lobby.dismissUpload(job.id)}
					/>
				{/each}
			</div>
		{/if}
		{#if lobby.stagedAttachments.length > 0}
			<div class="pending-attachments">
				{#each lobby.stagedAttachments as att (att.id)}
					<div class="staged-chip" title={att.filename}>
						{#if att.preview_kind === "image"}
							<img class="staged-thumb" use:attachmentImage={att.raw_url} alt={att.filename} />
						{:else}
							<span class="staged-icon">{attachmentIcon(att.preview_kind)}</span>
						{/if}
						<span class="staged-name">{att.filename}</span>
						<span class="staged-size">{formatSize(att.size_bytes)}</span>
						{#if att.preview_kind === "image"}
							<button
								class="staged-annotate"
								title="Annotate this image — draw over it before sending"
								aria-label="Annotate image"
								onclick={() => void lobby.files.annotateStaged(att.id)}
							>
								<span class="ph ph-pencil-line"></span>
							</button>
						{/if}
						{#if convertTargetOf(att)}
							{@const target = convertTargetOf(att)}
							<button
								class="staged-convert"
								title={target === "webp"
									? "Convert this GIF to an animated WebP right in your browser (usually much smaller)"
									: "Convert this video to WebM right in your browser (WASM ffmpeg, VP8 ≤720p)"}
								disabled={convertingIds.includes(att.id)}
								onclick={() => convertStaged(att)}
							>
								{#if convertingIds.includes(att.id)}
									{#if (convertingProgress[att.id] ?? 0) > 0}
										{convertingProgress[att.id]}%
									{:else}
										<span class="ph ph-spinner-gap spin" aria-hidden="true"></span>
									{/if}
								{:else}
									→ {target === "webp" ? "WebP" : "WebM"}
								{/if}
							</button>
						{/if}
						<button
							class="staged-remove"
							title="Remove attachment"
							onclick={() => removeStagedAttachment(att.id)}
						>✕</button>
					</div>
				{/each}
				{#if conversionError}
					<span class="convert-error" role="alert">{conversionError}</span>
				{/if}
			</div>
		{/if}
		{#if lobby.showCommands && lobby.cmdSuggestions.length > 0}
			<SlashCommandSuggestions
				suggestions={lobby.cmdSuggestions}
				selectedIndex={lobby.cmdSelected}
				onPick={(cmd) => {
					lobby.composerText = completeSlashCommand(cmd);
					lobby.showCommands = false;
					lobby.cmdSelected = -1;
				}}
				onClose={() => {
					lobby.showCommands = false;
					lobby.cmdSelected = -1;
				}}
				popOut
			/>
		{/if}
	{/snippet}

	{#snippet composerBelow()}
		<!-- The slash panel lives in lobbyAbove (inside the pill, above the
		     input) — chat parity. A SECOND instance here rendered the panel
		     twice (2026-12-18 regression). -->
	{/snippet}

	{#snippet voiceCaptureBar()}
		<!-- Pill body while recording — pulsing dot, clock, live mic levels. -->
		<VoiceRecordingBar
			elapsedMs={voiceRecorder.elapsedMs}
			levels={voiceRecorder.levels}
			stopped={voiceRecorder.status === "stopped"}
		/>
	{/snippet}

	{#if !lobbyCanPost}
		<div class="ro-notice">
			<i class="ph ph-megaphone"></i>
			<span>Read-only lobby — updates keep flowing here, but chatting is limited to the stream owner and team admins.</span>
		</div>
	{/if}
	<SharedComposer
		bind:value={lobby.composerText}
		bind:textareaRef={lobby.composerInputRef}
		expanded={expanded}
		placeholder={lobbyCanPost
			? `Reply into ${composerTargetBreadcrumb || "the stream"}…`
			: "Read-only lobby — chat is disabled"}
		onSend={sendWithReply}
		onKeyDown={composerKeyDown}
		replyMessages={() => feedMessages}
		replyMaps={() => shortIdMaps}
		sending={lobby.composerSending || sendingVoice}
		error={voiceRecorder.error || lobby.composerError}
		notice={lobby.composerNotice}
		disabled={!lobbyCanPost}
		// staged (or still-uploading) attachments are sendable without a draft
		hasAttachments={uploadingFiles || lobby.stagedAttachments.length > 0}
		onFiles={onFiles}
		// voice capture: the pill body becomes the recording bar and the send
		// button finishes + sends the note (Enter is paused meanwhile)
		replaceInput={voiceRecorder.capturing ? voiceCaptureBar : undefined}
		sendOverride={voiceRecorder.capturing ? sendVoiceNote : null}
		leading={composerLeading}
		hints={composerHints}
		above={lobbyAbove}
		below={composerBelow}
	/>
{/if}

<svelte:window onkeydown={windowKeydown} />


{#if lobby.files.pendingAnnotate}
	<!-- ANNOTATE A STAGED IMAGE (2026-10-31): the tray's ✎ opens the
	     whiteboard over the uploaded bytes; the export swaps the row. -->
	<DoodleModal
		title="Annotate image"
		annotateFile={lobby.files.pendingAnnotate}
		onsave={(file) => void lobby.files.acceptAnnotation(file)}
		oncancel={() => lobby.files.cancelAnnotation()}
	/>
{/if}
<style>
	/* NOTE: .composer-error / .message-input / .send-button rules that used
	   to sit in StreamLobby were dead code — Svelte scopes styles per
	   component, so a parent's selectors never reach SharedComposer's
	   internal markup. Only rules for markup this component actually
	   renders live here. */
	/* Read-only lobby notice — one quiet line above the locked composer. */
	.ro-notice {
		display: flex;
		align-items: center;
		gap: 6px;
		font-size: 11px;
		color: var(--text-tertiary);
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 5px 9px;
		margin-bottom: 6px;
	}

	.ro-notice i {
		color: var(--tag-text-accent);
		flex-shrink: 0;
	}

	.lobby-target {
		color: var(--tag-text-accent);
	}

	.lobby-target i {
		font-size: 9px;
	}

	.combo-item.lobby-opt .combo-subject {
		color: var(--tag-text-accent);
	}

	.combo-item.lobby-opt .combo-emo {
		color: var(--tag-text-accent);
	}

	.topic-target-wrap {
		position: relative;
		flex-shrink: 0;
		max-width: 280px;
	}

	.topic-target {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		color: var(--text-tertiary);
		padding: 4px 9px;
		border-radius: 999px;
		cursor: pointer;
		transition: all 0.15s;
		max-width: 260px;
		background: transparent;
		border: none;
		font-family: inherit;
	}

	.topic-target:hover,
	.topic-target.open {
		color: var(--accent);
		background: var(--bg-highlight);
	}

	/* AUTO-REPLY-LAST-THREAD mode chip (R) — sits beside the target picker,
	   dim when off, accent-tinted when the mode is live. */
	.reply-last-toggle {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		color: var(--text-tertiary);
		padding: 4px 9px;
		border-radius: 999px;
		cursor: pointer;
		transition: all 0.15s;
		background: transparent;
		border: 1px dashed var(--border-subtle);
		font-family: inherit;
		font-size: 10.5px;
		flex-shrink: 0;
	}

	.reply-last-toggle:hover {
		color: var(--accent);
		background: var(--bg-highlight);
	}

	.reply-last-toggle i {
		font-size: 12px;
		flex-shrink: 0;
	}

	.reply-last-toggle.on {
		color: var(--tag-text-accent);
		border-style: solid;
		border-color: var(--tag-text-accent);
		background: var(--accent-dim);
	}

	.reply-last-toggle .reply-last-label {
		white-space: nowrap;
	}

	.topic-target i {
		font-size: 13px;
		flex-shrink: 0;
	}

	.topic-target i.caret {
		font-size: 10px;
		opacity: 0.7;
	}

	.topic-target-label {
		max-width: 180px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-size: 10.5px;
	}

	.topic-combo {
		/* The Popover owns a 1px border on each side. */
		width: min(318px, calc(100vw - 18px));
		overflow: hidden;
	}

	.combo-search {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 8px 10px;
		border-bottom: 1px solid var(--border-subtle);
		color: var(--text-tertiary);
	}

	.combo-search i {
		font-size: 12px;
		flex-shrink: 0;
	}

	.combo-search input {
		flex: 1;
		min-width: 0;
		background: transparent;
		border: none;
		outline: none;
		color: var(--text-primary);
		font-family: inherit;
		font-size: 11px;
	}

	.combo-search input::placeholder {
		color: var(--text-tertiary);
	}

	.combo-list {
		max-height: 240px;
		overflow-y: auto;
		padding: 4px;
	}

	.combo-item {
		display: flex;
		align-items: center;
		gap: 8px;
		width: 100%;
		text-align: left;
		background: transparent;
		border: none;
		color: var(--text-secondary);
		font-family: inherit;
		font-size: 11px;
		padding: 7px 8px;
		border-radius: 6px;
		cursor: pointer;
	}

	.combo-item:hover,
	.combo-item.hl {
		background: var(--accent-dim);
		color: var(--text-primary);
	}

	.combo-emo {
		flex-shrink: 0;
		font-size: 11px;
	}

	.combo-subject {
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.combo-item .ph-check {
		color: var(--tag-text-accent);
		flex-shrink: 0;
		font-size: 12px;
	}

	.combo-empty {
		padding: 14px;
		text-align: center;
		font-size: 10.5px;
		color: var(--text-tertiary);
	}

	.input-hint {
		display: inline-flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
	}

	.input-hint b {
		color: var(--text-secondary);
		font-weight: 700;
		/* variable-width target subject — clamp instead of growing the row
		   (2026-12-12: raised 220px → 640px so long topics read, ellipsis
		   still guards absurd lengths) */
		max-width: 640px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.input-hint kbd {
		background: var(--bg-highlight);
		padding: 2px 6px;
		border-radius: 3px;
		font-size: 8.5px;
		border: 1px solid var(--border-default);
	}

	@media (max-width: 860px) {
		.input-hint {
			display: none;
		}
	}

	.reply-banner-refs {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: 2px 10px;
		min-width: 0;
		flex: 1;
	}

	.reply-banner-ref {
		display: inline-flex;
		align-items: center;
		gap: 1px;
	}

	.reply-banner-remove {
		display: inline-flex;
		align-items: center;
		margin-left: 6px;
		padding: 0 2px;
		border: none;
		background: none;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 10px;
	}

	.reply-banner-remove:hover {
		color: var(--danger, #e5484d);
	}

	.reply-banner {
		display: flex;
		align-items: center;
		gap: 6px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-left: 2px solid var(--accent);
		border-radius: 8px 8px 0 0;
		padding: 5px 10px;
		font-size: 11px;
		color: var(--text-secondary);
	}

	.reply-banner-id {
		font-family: var(--font-mono, monospace);
		color: var(--accent);
		font-size: 10px;
	}

	.reply-banner-cancel {
		margin-left: auto;
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		width: 18px;
		height: 18px;
		display: grid;
		place-items: center;
		border-radius: 4px;
	}

	.reply-banner-cancel:hover {
		color: var(--text-primary);
		background: var(--bg-highlight);
	}

	/* Typing pills POP OUT of the composer pill (2026-12 user spec):
	   absolutely positioned, base snapped to .input-container's TOP edge —
	   outside the box. The feed's bottom reserve tracks the composer's real
	   height via --sf-composer-h (chat/composer-reserve.ts), and the pill
	   itself is pointer-transparent. */
	.bot-typing {
		position: absolute;
		bottom: 100%;
		left: 10px;
		margin: 0 0 6px 0;
		display: inline-flex;
		align-items: center;
		gap: 7px;
		padding: 4px 12px;
		border-radius: 999px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		font-size: 10.5px;
		color: var(--text-secondary);
		pointer-events: none;
	}

	.bot-typing-paw {
		font-size: 12px;
	}

	.typing-dots {
		display: inline-flex;
		gap: 3px;
	}

	.typing-dots i {
		width: 4px;
		height: 4px;
		border-radius: 50%;
		background: var(--accent);
		animation: lobby-typing-bounce 1.2s infinite;
	}

	.typing-dots i:nth-child(2) {
		animation-delay: 0.15s;
	}

	.typing-dots i:nth-child(3) {
		animation-delay: 0.3s;
	}

	@keyframes lobby-typing-bounce {
		0%, 60%, 100% { transform: translateY(0); opacity: 0.5; }
		30% { transform: translateY(-3px); opacity: 1; }
	}

	.attach-button {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		padding: 6px;
		border-radius: 6px;
		display: grid;
		place-items: center;
		flex-shrink: 0;
		transition: background 0.15s, color 0.15s;
	}

	.attach-button:hover:not(:disabled) {
		background: var(--bg-highlight);
		color: var(--accent);
	}

	.attach-button:disabled {
		opacity: 0.5;
		cursor: wait;
	}

	/* Voice capture (2026-11): the mic rides the attach-button affordance
	   (phosphor glyph); the discard state goes recording-dot red. */
	.mic-button {
		font-size: 15px;
		line-height: 1;
	}

	/* Meeting link (2026-11-13): same pill-affordance glyph sizing. */
	.meeting-link-button {
		font-size: 15px;
		line-height: 1;
	}

	.attach-button.discard {
		color: var(--danger, #e5484d);
	}

	.attach-button.discard:hover:not(:disabled) {
		color: #fff;
		background: var(--danger, #e5484d);
	}

	/* Thumb-sized hit area for the attach control on touch-first devices
	   (ATT-009); inert on desktop, where the query cannot match. */
	@media (hover: none) and (pointer: coarse) {
		.attach-button {
			min-width: 40px;
			min-height: 40px;
			-webkit-tap-highlight-color: transparent;
		}
	}

	.pending-attachments {
		display: flex;
		flex-wrap: wrap;
		gap: 4px;
		padding: 0 4px 6px;
	}

	/* The upload board rows (`.upload-job`) carry their own styles —
	   UploadJobRow.svelte (ATT-010/011). */

	.staged-chip {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 9.5px;
		color: var(--text-primary);
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 3px 8px;
		max-width: 300px;
	}

	.staged-thumb {
		width: 26px;
		height: 26px;
		object-fit: cover;
		border-radius: 5px;
		border: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.staged-icon {
		font-size: 14px;
		flex-shrink: 0;
	}

	.staged-name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		max-width: 160px;
	}

	.staged-size {
		color: var(--text-tertiary);
		font-size: 8.5px;
		flex-shrink: 0;
	}

	.staged-remove {
		background: none;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 10px;
		padding: 0 2px;
		flex-shrink: 0;
	}

	.staged-remove:hover {
		color: var(--status-blocked);
	}

	/* annotate action (image chips — open the whiteboard over the bytes) */
	.staged-annotate {
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 5px;
		color: var(--text-tertiary);
		font-size: 10px;
		padding: 1px 4px;
		cursor: pointer;
		flex-shrink: 0;
		line-height: 1;
		transition: border-color 0.15s, color 0.15s;
	}
	.staged-annotate:hover {
		border-color: var(--accent);
		color: var(--accent);
	}

	/* convert action (gif → webp in-browser · video → webm server-side) */
	.staged-convert {
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 5px;
		color: var(--text-tertiary);
		font-family: inherit;
		font-size: 8.5px;
		padding: 1px 5px;
		cursor: pointer;
		flex-shrink: 0;
		white-space: nowrap;
		transition: border-color 0.15s, color 0.15s;
	}

	.staged-convert:hover:not(:disabled) {
		border-color: var(--accent);
		color: var(--accent);
	}

	.staged-convert:disabled {
		opacity: 0.6;
		cursor: default;
	}

	.staged-convert .spin {
		animation: lobby-staged-spin 0.9s linear infinite;
	}

	@keyframes lobby-staged-spin {
		to {
			transform: rotate(360deg);
		}
	}

	.convert-error {
		flex-basis: 100%;
		font-size: 9.5px;
		color: var(--status-blocked, #ef4444);
	}

	.hint-sep {
		width: 1px;
		height: 10px;
		background: var(--border-default);
		margin: 0 2px;
	}

  @media (max-width: 767px) {
    .topic-target-wrap.mobile { flex-shrink: 1; min-width: 0; }
    .topic-target-wrap.mobile .topic-target { max-width: 100%; }
    .topic-target-wrap.mobile .topic-target-label { min-width: 0; }
    .topic-target-wrap.mobile .topic-combo { max-width: 100%; }

    /* 40px touch targets on the composer chrome */
    .topic-target { min-height: var(--tap-min, 40px); }
    .attach-button { min-width: var(--tap-min, 40px); min-height: var(--tap-min, 40px); }
    .reply-banner { padding: 6px 10px; }
    .reply-banner-cancel { width: 40px; height: 40px; }
    .combo-item { min-height: var(--tap-min, 40px); }
    .combo-subject { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
    .combo-search input { min-height: var(--tap-min, 40px); }
    /* inline ✕ keeps its visual size — the hit area grows via padding */
    .staged-remove { padding: 10px 8px; margin: -8px -4px; }
  }
</style>
