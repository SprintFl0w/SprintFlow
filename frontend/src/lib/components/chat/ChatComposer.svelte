<!--
	ChatComposer — everything around the composer pill: the attach button
	+ hidden file input, the schedule-send clock button (+ ⏰ pending badge
	and its popover — see ScheduleSendPopover.svelte), the DM policy lock
	banner, the reply banner, the typing pills (everyone + Sprinty paw),
	staged attachment chips, the slash-command dropdown, the kbd hint row,
	mention autocomplete and the /help command panel — all rendered through
	SharedComposer's snippet slots, plus the image crop modal for
	picked/pasted screenshots.

	Behavioral contract preserved from ChatBox:
	- DM policy refusal keeps history readable and only disables writing.
	- Attachments upload immediately, then stage; a single image opens the
	  crop editor first ("Attach original" escapes).
	- `/` opens the slash suggestions; typing broadcasts stay in ChatBox.
-->
<script lang="ts">
	import SharedComposer from "$lib/components/SharedComposer.svelte";
	import MentionAutocomplete from "$lib/components/MentionAutocomplete.svelte";
	import SlashCommandSuggestions from "$lib/components/SlashCommandSuggestions.svelte";
	import ImageCropModal from "$lib/components/ImageCropModal.svelte";
	import StagedAttachments from "$lib/components/StagedAttachments.svelte";
	import SprintyAvatar from "$lib/components/SprintyAvatar.svelte";
	import Popover from "$lib/components/Popover.svelte";
	import { convertGifToWebp } from "$lib/utils/animated-media";
	import { viewport } from "$lib/utils/viewport.svelte";
	import { composerMode, toggleComposerMode } from "$lib/stores/composer-mode";
	import AttachmentSourceMenu from "$lib/components/attachment/AttachmentSourceMenu.svelte";
	import UploadJobRow from "$lib/components/UploadJobRow.svelte";
	import { isTouchLike } from "$lib/utils/mobile";
	import ChatCommandHelp from "./ChatCommandHelp.svelte";
	import ScheduleSendPopover from "./ScheduleSendPopover.svelte";
	import VoiceRecordingBar from "./VoiceRecordingBar.svelte";
	import DoodleButton from "./DoodleButton.svelte";
	import DoodleModal from "./DoodleModal.svelte";
	import { voiceRecorder } from "$lib/services/voice-recorder.svelte";
	import { callStore } from "$lib/services/calls.svelte";
	import type { ChatComposerStore } from "./chat-state.svelte";
	import { shortIdOf, type ShortIdMaps } from "$lib/utils/chat-refs";
	import { streamTopicLabel } from "$lib/utils/compose-context";
	import type { ComposerTextInput } from "$lib/utils/composer-input";
	import { getSessionUserId } from "$lib/services/session";
	import type { Attachment, Message, Topic } from "$lib/types";

	interface Props {
		composer: ChatComposerStore;
		streamId: string;
		/** Current topic — scopes the schedule-send popover + ⏰ badge. */
		topicId: string;
		/** The open topic — names the composer's placeholder destination
		 *  ("Stream › Topic"; DMs show "Direct Messages › peer"). */
		topic?: Topic | null;
		dmBlocked: boolean;
		dmBlockedReason: string;
		shortIdMaps: ShortIdMaps;
		/** MULTIPLE REPLIES (2026-10-28): every staged target gets its own
		 * >>ref line on send; the banner lists them with per-chip ✕. */
		replyTargets: Message[];
		onRemoveReply?: (id: string) => void;
		typingLabel: string;
		typingCount: number;
		sprintyTyping: boolean;
		sprintyStage: string;
		/** Flow control (2026-12): true while a stop request is in flight. */
		sprintyStopping?: boolean;
		/** Ask the backend to stop the current Sprinty run. */
		onStopSprinty?: () => void;
		/** A finished failed/stopped run — offers a Resend row. */
		sprintyResendable?: boolean;
		/** Terminal status of the last run ("stopped" | "failed" | …). */
		sprintyLastRunStatus?: string | null;
		/** Re-dispatch the last failed/stopped Sprinty run. */
		onResendSprinty?: () => void;
		/** Loaded feed messages — powers the `>>` reply-mention picker. */
		replyMessages: () => Message[];
		onCancelReply: () => void;
		onSend: (text: string) => void | Promise<void>;
		onKeyDown: (e: KeyboardEvent) => void;
		onMentionInserted: (mention: { name: string; type: string; id: string }) => void;
		/** Exposed upward — keyboard `x` clicks the file input. */
		fileInputRef?: HTMLInputElement | null;
		/** Exposed upward — keyboard Enter/i focus the composer. */
		messageInputRef?: ComposerTextInput | null;
	}

	let {
		composer,
		streamId,
		topicId,
		topic = null,
		dmBlocked,
		dmBlockedReason,
		shortIdMaps,
		replyTargets,
		onRemoveReply,
		typingLabel,
		typingCount,
		sprintyTyping,
		sprintyStage,
		sprintyStopping = false,
		onStopSprinty,
		sprintyResendable = false,
		sprintyLastRunStatus = null,
		onResendSprinty,
		replyMessages,
		onCancelReply,
		onSend,
		onKeyDown,
		onMentionInserted,
		fileInputRef = $bindable(null),
		messageInputRef = $bindable(null),
	}: Props = $props();

	/** Staged-media conversion (2026-10): GIF→WebP AND video→WebM both run
	 *  entirely in the browser (custom WebP encoder · WASM ffmpeg).
	 *  Errors land inline in the tray. */
	function convertStaged(att: Attachment) {
		if (att.preview_kind === "video") void composer.files.convertStagedVideoToWebm(att.id);
		else void composer.files.convertStagedGifToWebp(att.id);
	}

	/** Crop-modal escape hatch for animated GIFs: encode an animated WebP
	 *  in the browser and stage that instead of the (cropped) GIF. */
	let convertingGif = $state(false);
	/** ⤢ EXPANDED compose — the draft in a full CodeMirror editor. */
	let expanded = $state(false);
	async function convertPendingGif(file: File) {
		if (convertingGif) return;
		convertingGif = true;
		try {
			const out = await convertGifToWebp(file);
			composer.pendingCrop = null;
			await composer.stageFilesDirect([out.file], streamId);
		} catch (e: any) {
			// keep the modal open — "Attach original" remains the escape hatch
			composer.files.conversionError = e?.message || "GIF → WebP conversion failed";
		} finally {
			convertingGif = false;
		}
	}

	// ── Meeting link (2026-11-12) ───────────────────────────────────────
	// Calls are optional — the button renders only on configured deployments
	// (the same /api/calls/config gate as the header camera button; the
	// store coalesces + caches the check, so this adds no request flood).
	callStore.checkAvailable();
	const callsAvailable = $derived(callStore.available === true);

	/** Insert this place's `?call=meeting` invite at the caret.
	 *
	 *  The link is PLAIN MESSAGE TEXT: submitting posts a normal message
	 *  (text + @mentions + link) and never touches the call endpoints, so
	 *  sending RINGS NOBODY. The room (`sf-topic-{id}`) comes alive only
	 *  when the first participant clicks through — the dashboard layout
	 *  auto-joins `?call=meeting` on arrival (and strips the param), and
	 *  that join is the capability: DM threads accept any link holder,
	 *  topic calls their stream members. Same relative href the backend's
	 *  call-start announcement posts, so the markdown renderer keeps it
	 *  same-tab and SPA-navigable.
	 *
	 *  Mechanism = the proven mention-insert path: write `el.value`,
	 *  dispatch a native `input` (bind:value → composer.newMessage syncs),
	 *  then restore the caret just after the inserted markdown. */
	function insertMeetingLink() {
		const el = messageInputRef;
		if (!el) return;
		const href = `/streams/${streamId}/topics/${topicId}?call=meeting`;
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

	// ── Placeholder destination ("Stream › Topic") ──────────────────────
	// The composer always says WHERE its content will land: the breadcrumb
	// rides the placeholder. DMs route under the hidden host stream — they
	// show "Direct Messages › peer" instead (peer resolved from the SAME
	// coalesced users list the header uses; zero extra requests).
	const isDmTopic = $derived((topic?.topic_type ?? "") === "dm");
	let dmPeerName = $state<string | null>(null);
	$effect(() => {
		if (!isDmTopic) {
			dmPeerName = null;
			return;
		}
		const t = topic;
		if (!t) return;
		// Tracked reads happen HERE (sync) — the fetch's continuation only
		// writes dmPeerName, which this effect never reads (no flood loop).
		const meId = getSessionUserId() ?? "";
		const peerId =
			String(t.reporter_id ?? "") === String(meId)
				? String(t.assignee_id ?? "")
				: String(t.reporter_id ?? "");
		let cancelled = false;
		void (async () => {
			try {
				const { fetchUsers } = await import("$lib/utils/mentions");
				const users = await fetchUsers();
				if (cancelled) return;
				const peer = users.find((u) => String(u.id) === peerId);
				dmPeerName = peer?.name || peer?.email || null;
			} catch {
				/* keep fallback */
			}
		})();
		return () => {
			cancelled = true;
		};
	});
	const contextLabel = $derived(
		isDmTopic
			? streamTopicLabel("Direct Messages", dmPeerName ?? "Direct message")
			: streamTopicLabel(topic?.stream?.name, topic?.subject),
	);
	const composePlaceholder = $derived(
		contextLabel
			? `${contextLabel} — type a message or / for commands`
			: "Type a message or /help for commands...",
	);

	// ── Schedule send ───────────────────────────────────────────────────
	// The clock button (and the ⏰ badge, once the topic has pending sends)
	// opens ScheduleSendPopover; the popover owns the pending list and
	// reports its count back through `scheduleCount`.
	let scheduleOpen = $state(false);
	let scheduleTab = $state<"schedule" | "scheduled">("schedule");
	let scheduleCount = $state(0);
	let scheduleButton = $state<HTMLButtonElement | null>(null);
	let scheduleNotice = $state("");
	let scheduleNoticeTimer: ReturnType<typeof setTimeout> | null = null;

	function openSchedule(tab: "schedule" | "scheduled") {
		if (dmBlocked) return;
		if (scheduleOpen && scheduleTab === tab) {
			scheduleOpen = false; // second click on the same entry point closes
			return;
		}
		scheduleTab = tab;
		scheduleOpen = true;
	}

	/** Popover success callback — clear the draft, close the popover and
	 *  flash a transient "scheduled" receipt above the composer (~4s). */
	function handleScheduled(scheduledAtIso: string) {
		composer.newMessage = "";
		scheduleOpen = false;
		scheduleNotice = `⏰ Scheduled for ${new Date(scheduledAtIso).toLocaleString()}`;
		if (scheduleNoticeTimer) clearTimeout(scheduleNoticeTimer);
		scheduleNoticeTimer = setTimeout(() => {
			scheduleNotice = "";
			scheduleNoticeTimer = null;
		}, 4000);
	}

	// ── Mobile ⋯ sheet (≤767px) ─────────────────────────────────────────
	// The phone keeps ONLY the paperclip + send in the toolbar row; the
	// schedule clock and the compact/fluid layout toggle move into this
	// "+" sheet (one tap away, never deleted). The desktop toolbar is
	// untouched — the sheet renders only under viewport.isMobile.
	let moreOpen = $state(false);
	let moreTrigger = $state<HTMLButtonElement | null>(null);

	function openMoreSchedule(tab: "schedule" | "scheduled") {
		moreOpen = false;
		openSchedule(tab);
	}

	// ── Mobile source menu (ATT-008) ────────────────────────────────────────
	// On desktop `activate()` just clicks the input below (today's behaviour);
	// on a phone it opens the camera / photo-library / files menu instead.
	const touchFirst = isTouchLike();
	let sourceMenu = $state<{ activate: (trigger: HTMLElement | null) => void } | null>(null);

	// ── Voice messages (2026-11) ────────────────────────────────────────────
	// WhatsApp-style capture: the pill body swaps to the recording bar (mic
	// levels + clock), the attach button becomes trash, and the send button
	// finishes + sends the note (stage → attachments-only send — the send
	// pipeline already awaits its tray and posts with empty text).
	let sendingVoice = $state(false);

	// Leaving the thread mid-recording must not leave a hot mic behind —
	// the recorder is a session singleton, so this composer cancels it on
	// unmount (zero reactive deps: mount once, clean up on destroy).
	$effect(() => {
		return () => {
			if (voiceRecorder.capturing) voiceRecorder.cancel();
		};
	});

	async function startVoice() {
		if (dmBlocked || sendingVoice) return;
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
			const att = await composer.files.stageVoiceNote(rec.file, rec.durationMs);
			if (!att) return; // upload failure — the composer error line carries it
			await onSend(""); // attachments-only send (>>reply refs still ride)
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
			if (voiceRecorder.capturing || dmBlocked) return;
			e.preventDefault();
			expanded = !expanded;
		}
	}
</script>

{#snippet composerLeading()}
	<input
		type="file"
		multiple
		bind:this={fileInputRef}
		onchange={(e) => composer.stageFromInput(e, streamId)}
		style="display: none"
		aria-hidden="true"
	/>
	<!-- While a voice note records, the attach affordance becomes trash —
	     WhatsApp's discard. The mic itself is the recording that is live. -->
	{#if voiceRecorder.capturing}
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
			disabled={composer.uploadingFiles || dmBlocked}
			aria-label={touchFirst ? "Attach a photo or file" : "Attach documents"}
			title={touchFirst ? "Add to this message" : "Attach documents"}
		>
			<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
				<path d="M21.44 11.05l-9.19 9.19a6 6 0 01-8.49-8.49l9.19-9.19a4 4 0 015.66 5.66l-9.2 9.19a2 2 0 01-2.83-2.83l8.49-8.48"/>
			</svg>
		</button>
		<button
			class="attach-button"
			onclick={() => (expanded = !expanded)}
			disabled={dmBlocked}
			aria-label={expanded ? 'Collapse composer' : 'Expand composer'}
			aria-pressed={expanded}
			title={expanded ? 'Collapse composer (Ctrl+Shift+E)' : 'Expand composer (Ctrl+Shift+E)'}
		>
			<i class="ph {expanded ? 'ph-corners-in' : 'ph-corners-out'}"></i>
		</button>
		<button
			class="attach-button mic-button"
			onclick={startVoice}
			disabled={composer.uploadingFiles || dmBlocked || sendingVoice}
			aria-label="Record a voice message"
			title="Voice message"
		>
			<i class="ph ph-microphone"></i>
		</button>
		<!-- Doodle/graph editor (2026-10-30): the exported PNG stages through
		     the SAME attachment pipeline (direct staging — the drawing is
		     finished art, no crop step) and rides the normal send. -->
		<DoodleButton
			disabled={composer.uploadingFiles || dmBlocked}
			title="Doodle"
			onfile={(file) => void composer.stageFilesDirect([file], streamId)}
		/>
		<!-- MEETING LINK (2026-11-12): stages this place's ?call=meeting
		     invite into the draft at the caret. Submitting sends a NORMAL
		     message (text + mentions + link) — no join, no ring; anyone
		     holding the link joins the room via the ?call=meeting
		     auto-join, and the room lives from the first participant. -->
		{#if callsAvailable}
			<button
				class="attach-button meeting-link-button"
				onclick={insertMeetingLink}
				disabled={composer.uploadingFiles || dmBlocked}
				aria-label="Add meeting link"
				title="Add meeting link — anyone with the link can join"
			>
				<i class="ph ph-video-camera"></i>
			</button>
		{/if}
	{/if}
	{#if viewport.isMobile}
		<!-- MOBILE "+" overflow — the phone toolbar keeps only paperclip +
		     send; the schedule clock and the layout toggle live here (one
		     tap away, never deleted). Desktop never renders this. -->
		<button
			bind:this={moreTrigger}
			class="more-button"
			aria-label="More composer actions"
			aria-expanded={moreOpen}
			onclick={() => (moreOpen = !moreOpen)}
		>
			<i class="ph ph-plus"></i>
			{#if scheduleCount > 0}<span class="more-dot"></span>{/if}
		</button>
		<Popover bind:open={moreOpen} trigger={moreTrigger} align="left">
			<div class="more-sheet">
				<button class="more-row" onclick={() => openMoreSchedule("schedule")}>
					<i class="ph ph-clock"></i><span>Schedule send…</span>
				</button>
				{#if scheduleCount > 0}
					<button class="more-row" onclick={() => openMoreSchedule("scheduled")}>
						<i class="ph ph-hourglass"></i>
						<span>Scheduled sends</span>
						<span class="more-count">{scheduleCount}</span>
					</button>
				{/if}
				<button
					class="more-row"
					onclick={() => {
						toggleComposerMode();
						moreOpen = false;
					}}
				>
					<i class="ph {$composerMode === "compact" ? "ph-arrows-out" : "ph-arrows-in"}"></i>
					<span>Layout: {$composerMode === "compact" ? "Fluid" : "Compact"}</span>
				</button>
			</div>
		</Popover>
	{/if}
	<button
		class="schedule-button"
		bind:this={scheduleButton}
		onclick={() => openSchedule("schedule")}
		disabled={dmBlocked || voiceRecorder.capturing}
		aria-label="Schedule send"
		title="Schedule send"
	>
		<i class="ph ph-clock"></i>
	</button>
	{#if scheduleCount > 0}
		<!-- Tiny pending-count badge — opens the popover on its Scheduled tab -->
		<button
			class="schedule-badge"
			onclick={() => openSchedule("scheduled")}
			disabled={dmBlocked}
			aria-label={`${scheduleCount} scheduled message${scheduleCount === 1 ? "" : "s"}`}
			title={`Scheduled sends (${scheduleCount}) — click to review`}
		>
			⏰ {scheduleCount}
		</button>
	{/if}
	<!-- Always mounted (the panel renders only while open) so a refresh
	     landing after the popover closes still updates the badge count. -->
	<ScheduleSendPopover
		{topicId}
		bind:open={scheduleOpen}
		bind:tab={scheduleTab}
		bind:pendingCount={scheduleCount}
		draft={() => composer.newMessage}
		stagedCount={() => composer.stagedAttachments.length + (composer.uploadingFiles ? 1 : 0)}
		trigger={scheduleButton}
		onScheduled={handleScheduled}
	/>
	<!-- ATT-008: touch-first attach entry — camera / photo library / files -->
	<AttachmentSourceMenu
		bind:this={sourceMenu}
		onFiles={(files) => composer.stageFiles(files, streamId)}
		onOpenFiles={() => fileInputRef?.click()}
	/>
{/snippet}

{#snippet composerAbove()}
	{#if dmBlocked}
		<!-- One line, inside the pill like the other banners: the thread
		     itself stays fully readable — only writing is refused. -->
		<div class="dm-locked" role="status">
			<i class="ph ph-lock-simple" aria-hidden="true"></i>
			<span>{dmBlockedReason}</span>
		</div>
	{/if}
	{#if replyTargets.length > 0}
		<div class="reply-banner">
			<i class="ph ph-arrow-bend-up-left"></i>
			{#if replyTargets.length === 1}
				<span class="reply-banner-text">
					Replying to <b>{replyTargets[0].sender?.name || "user"}</b>
					<span class="reply-banner-id">#{shortIdOf(shortIdMaps, replyTargets[0].id)}</span>
				</span>
			{:else}
				<!-- MULTIPLE REPLIES: just the >>ref chips, one row, horizontal
				     (user request 2026-10-28 — the stacked name rows were tall) -->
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
			<button class="reply-banner-cancel" onclick={() => onCancelReply?.()} title="Cancel all replies (Esc)">
				<i class="ph ph-x"></i>
			</button>
		</div>
	{/if}
	{#if scheduleNotice}
		<!-- Transient schedule-send receipt — fades out via CSS (4s total) -->
		<div class="schedule-notice" role="status">{scheduleNotice}</div>
	{/if}
	{#if typingCount > 0}
		<div class="bot-typing user-typing" aria-live="polite">
			<span class="bot-typing-label">{typingLabel}</span>
			<span class="typing-dots" aria-hidden="true"><i></i><i></i><i></i></span>
		</div>
	{:else if sprintyTyping}
		<div class="bot-typing" aria-live="polite">
			<span class="bot-typing-paw">🐾</span>
			<span class="bot-typing-label">Sprinty is typing{sprintyStage ? ` · ${sprintyStage}` : ""}</span>
			<span class="typing-dots" aria-hidden="true"><i></i><i></i><i></i></span>
			{#if onStopSprinty}
				<button
					class="sprinty-stop"
					title="Stop Sprinty's current run"
					aria-label="Stop Sprinty"
					disabled={sprintyStopping}
					onclick={() => onStopSprinty?.()}
				>
					<i class="ph ph-stop-circle" aria-hidden="true"></i>
					<span>Stop</span>
				</button>
			{/if}
		</div>
	{/if}
	{#if sprintyResendable && onResendSprinty}
		<!-- Flow control: a failed/stopped run left the request unanswered —
		     one click re-sends the ORIGINAL request as a fresh run (no
		     duplicate user message is written). -->
		<div class="sprinty-resend" role="status">
			<span class="sprinty-resend-label">
				{#if sprintyLastRunStatus === "stopped"}
					Sprinty was stopped before answering.
				{:else}
					Sprinty couldn't finish that request.
				{/if}
			</span>
			<button class="sprinty-resend-btn" onclick={() => onResendSprinty?.()}>
				<i class="ph ph-arrow-clockwise" aria-hidden="true"></i>
				<span>Resend</span>
			</button>
		</div>
	{/if}
	{#if composer.uploadJobs.length > 0}
		<!-- ATT-010/011: one row per file — real bytes, Cancel while it runs,
		     Retry when a failure could still be rescued. -->
		<div class="pending-attachments" role="status">
			{#each composer.uploadJobs as job (job.id)}
				<UploadJobRow
					{job}
					oncancel={() => composer.cancelUpload(job.id)}
					onretry={() => composer.retryUpload(job.id)}
					ondismiss={() => composer.dismissUpload(job.id)}
				/>
			{/each}
		</div>
	{/if}
	{#if composer.uploadingFiles || composer.stagedAttachments.length > 0}
		<StagedAttachments
			attachments={composer.stagedAttachments}
			uploading={composer.uploadingFiles}
			onremove={(id) => composer.removeStagedAttachment(id)}
			onconvert={convertStaged}
			onannotate={(att) => void composer.files.annotateStaged(att.id)}
			convertingIds={composer.files.convertingIds}
			convertingProgress={composer.files.convertingProgress}
			conversionError={composer.files.conversionError}
		/>
	{/if}
	{#if composer.showCommands && composer.suggestions.length > 0}
		<SlashCommandSuggestions
			suggestions={composer.suggestions}
			selectedIndex={composer.selectedIndex}
			onPick={(cmd) => composer.pickSuggestion(cmd)}
			onClose={() => composer.closeSuggestions()}
			popOut
		/>
	{/if}
{/snippet}

{#snippet composerHints()}
	<div class="input-hint" aria-hidden="true">
		{#if !composer.newMessage.trim()}
			<span class="hint-sep"></span>
			<span><kbd>Enter</kbd> to send</span>
			<span><kbd>Shift+Enter</kbd> for new line</span>
			<span><kbd>Tab</kbd> to complete</span>
			<span><kbd>@</kbd> mention</span>
			<span><kbd>#</kbd> stream/topic</span>
			<span><kbd>>></kbd> quote msg</span>
			<span><kbd>/</kbd> for commands</span>
			<span class="hint-sep"></span>
			<span><kbd>↑</kbd> select msg</span>
			<span><kbd>r</kbd> reply</span>
			<span><kbd>q</kbd> quote</span>
			<span><kbd>e</kbd> edit</span>
			<span><kbd>d</kbd> del/save</span>
			<span><kbd>s</kbd> status</span>
			<span><kbd>c</kbd> call</span>
			<span><kbd>gb</kbd> board</span>
			<span><kbd>?</kbd> all keys</span>
		{/if}
	</div>
{/snippet}

{#snippet composerBelow()}
	{#if composer.showCommandHelp}
		<ChatCommandHelp
			error={composer.commandError}
			onDismiss={() => composer.dismissHelp()}
			onPick={(name) => composer.pickHelpSuggestion(name)}
		/>
	{/if}
{/snippet}

{#snippet voiceCaptureBar()}
	<!-- Pill body while recording — pulsing dot, clock, live mic levels. -->
	<VoiceRecordingBar
		elapsedMs={voiceRecorder.elapsedMs}
		levels={voiceRecorder.levels}
		stopped={voiceRecorder.status === "stopped"}
	/>
{/snippet}

<SharedComposer
	bind:value={composer.newMessage}
	bind:textareaRef={messageInputRef}
	expanded={expanded}
	placeholder={dmBlocked
		? "Direct messages are disabled — this thread is read-only"
		: viewport.isMobile ? "Type a message or / for commands" : composePlaceholder}
	disabled={dmBlocked}
	// client-handled command receipts ("/ask" → Sprinty DM)
	notice={composer.commandNotice}
	// staged (or still-uploading) attachments are sendable without a draft
	hasAttachments={composer.uploadingFiles || composer.stagedAttachments.length > 0}
	onSend={onSend}
	onKeyDown={onKeyDown}
	onInput={() => composer.handleInput()}
	onFiles={(files) => composer.stageFiles(files, streamId)}
	replyMessages={replyMessages}
	onMentionInserted={onMentionInserted}
	error={composer.uploadError ?? voiceRecorder.error ?? ""}
	// voice capture: the pill body becomes the recording bar and the send
	// button finishes + sends the note (Enter is paused meanwhile)
	replaceInput={voiceRecorder.capturing ? voiceCaptureBar : undefined}
	sendOverride={voiceRecorder.capturing ? sendVoiceNote : null}
	sending={sendingVoice}
	leading={composerLeading}
	hints={composerHints}
	above={composerAbove}
	below={composerBelow}
/>

<svelte:window onkeydown={windowKeydown} />

	{#if composer.pendingCrop}
	<ImageCropModal
		file={composer.pendingCrop}
		title="Edit image before sending"
		shape="rect"
		maxSize={2048}
		confirmLabel="Crop & attach"
		secondaryLabel="Attach original"
		convertLabel={composer.pendingCrop.type === "image/gif" ? "Convert to WebP" : ""}
		onconvert={convertPendingGif}
		busy={composer.uploadingFiles || convertingGif}
		onconfirm={(cropped) => composer.acceptCrop(cropped, streamId)}
		onuseoriginal={(original) => composer.useOriginal(original, streamId)}
		oncancel={() => composer.cancelCrop()}
	/>
{/if}

{#if composer.files.pendingAnnotate}
	<!-- ANNOTATE A STAGED IMAGE (2026-10-31): the tray's ✎ opens the
	     whiteboard over the uploaded bytes; the export swaps the row. -->
	<DoodleModal
		title="Annotate image"
		annotateFile={composer.files.pendingAnnotate}
		onsave={(file) => void composer.files.acceptAnnotation(file)}
		oncancel={() => composer.files.cancelAnnotation()}
	/>
{/if}

<style>
	/* Reply banner above the composer */
	/* banners render INSIDE the composer pill (SharedComposer above slot) —
	   full-bleed across the pill so they read as its top segment. The
	   staged-attachment tray lives in StagedAttachments.svelte now, so its
	   root is matched globally. */
	:global(.input-container) .reply-banner,
	:global(.input-container) .bot-typing,
	:global(.input-container) .dm-locked,
	:global(.input-container) .schedule-notice,
	:global(.input-container) :global(.pending-attachments) {
		margin: -4px -4px 6px;
	}

	/* DM policy refusal — one quiet line above the (disabled) input. Same
	   pill-banner language as .reply-banner, muted tint + lock icon. */
	.dm-locked {
		display: flex;
		align-items: center;
		gap: 6px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-left: 2px solid var(--status-blocked);
		border-radius: 8px 8px 0 0;
		padding: 5px 10px;
		font-size: 11px;
		color: var(--text-secondary);
	}

	.dm-locked .ph {
		color: var(--text-tertiary);
		font-size: 12px;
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

	@media (max-width: 767px) {
		.reply-banner-text { flex: 1; min-width: 0; overflow-wrap: anywhere; }
		.reply-banner-refs { flex-wrap: nowrap; overflow-x: auto; overscroll-behavior-x: contain; scrollbar-width: thin; }
		.reply-banner-ref { flex-shrink: 0; }
		.reply-banner-remove { justify-content: center; min-width: 32px; min-height: 32px; }
		.reply-banner-cancel { flex-shrink: 0; width: var(--tap-min, 40px); height: var(--tap-min, 40px); }
		.dm-locked span, .bot-typing-label { min-width: 0; overflow-wrap: anywhere; }
		.dm-locked .ph, .typing-dots { flex-shrink: 0; }
		.bot-typing { max-width: 100%; }
	}

	.hint-sep {
		width: 1px;
		height: 10px;
		background: var(--border-default);
		margin: 0 2px;
	}

	.attach-button {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		padding: 5px;
		border-radius: 50%;
		display: flex;
		align-items: center;
		justify-content: center;
		transition: all 0.15s;
		flex-shrink: 0;
	}

	.attach-button:hover:not(:disabled) {
		color: var(--accent);
		background: var(--bg-highlight);
	}

	.attach-button:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	/* Voice capture (2026-11): the mic rides the attach-button affordance
	   (phosphor glyph); the discard state goes recording-dot red. */
	.mic-button {
		font-size: 15px;
		line-height: 1;
	}

	/* Meeting link (2026-11-12): same pill-affordance glyph sizing. */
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

	/* Schedule-send clock button — same affordance language as the attach
	   button, phosphor glyph instead of the inline SVG. */
	.schedule-button {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		padding: 5px;
		border-radius: 50%;
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 15px;
		line-height: 1;
		transition: all 0.15s;
		flex-shrink: 0;
	}

	.schedule-button:hover:not(:disabled) {
		color: var(--accent);
		background: var(--bg-highlight);
	}

	.schedule-button:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	/* Tiny "⏰ N" pending badge — only rendered while the topic has
	   scheduled sends; opens the popover on its Scheduled tab. */
	.schedule-badge {
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		color: var(--text-secondary);
		cursor: pointer;
		font-size: 10px;
		line-height: 1;
		padding: 3px 7px;
		border-radius: 999px;
		white-space: nowrap;
		transition: all 0.15s;
		flex-shrink: 0;
	}

	.schedule-badge:hover:not(:disabled) {
		color: var(--accent);
		border-color: var(--accent);
	}

	.schedule-badge:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	/* Transient schedule receipt — same pill-banner language as
	   .reply-banner (accent edge), fades out during the last 0.5s of the
	   4s window the JS timer enforces. */
	.schedule-notice {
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
		animation: schedule-notice-fade 0.5s ease-in 3.5s forwards;
	}

	@keyframes schedule-notice-fade {
		to { opacity: 0; }
	}

	/* staged attachment chips live in StagedAttachments.svelte (shared with
	   the description composers) */

	/* Input hint for keyboard shortcuts — lives in the composer toolbar row
	   (same row as the attach button) so show/hide never resizes the pill */
	.input-hint {
		display: inline-flex;
		align-items: center;
		gap: 10px;
		min-width: 0;
	}
	@media (max-width: 860px) {
		.input-hint { display: none; }
	}

	.input-hint kbd {
		background: var(--bg-highlight);
		padding: 2px 6px;
		border-radius: 3px;
		font-size: 8.5px;
		border: 1px solid var(--border-default);
	}

	/* ── Typing acknowledgement (users + Sprinty paw) ──
	   POP OUT of the pill (2026-12 user spec): absolutely positioned so its
	   base SNAPS to the composer pill's TOP edge — outside the box, never
	   inside it. .input-container is position:relative, so bottom:100% pins
	   to its top. The feed's bottom reserve (--sf-composer-h) tracks the
	   composer's real height; the pill is pointer-transparent so it can
	   never eat a click aimed at anything. */
	.bot-typing {
		position: absolute;
		bottom: 100%;
		left: 10px;
		margin: 0 0 6px 0;
		display: inline-flex;
		align-items: center;
		gap: 7px;
		padding: 4px 10px;
		border-radius: 999px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		width: fit-content;
		pointer-events: none;
		animation: bot-typing-in 0.18s ease-out;
	}
	@keyframes bot-typing-in {
		from { opacity: 0; transform: translateY(4px); }
		to { opacity: 1; transform: translateY(0); }
	}
	.bot-typing-paw { font-size: 12px; }
	.bot-typing-label {
		font-size: 10.5px;
		color: var(--text-secondary);
		font-style: italic;
	}
	.typing-dots {
		display: inline-flex;
		gap: 3px;
		align-items: flex-end;
	}
	.typing-dots i {
		width: 4px;
		height: 4px;
		border-radius: 50%;
		background: var(--accent);
		opacity: 0.4;
		animation: typing-bounce 1.1s infinite ease-in-out;
	}
	.typing-dots i:nth-child(2) { animation-delay: 0.18s; }
	.typing-dots i:nth-child(3) { animation-delay: 0.36s; }
	@keyframes typing-bounce {
		0%, 60%, 100% { transform: translateY(0); opacity: 0.4; }
		30% { transform: translateY(-3px); opacity: 1; }
	}

	/* ── Sprinty flow control (2026-12) ──
	   The pill itself stays pointer-transparent (it overlays the composer's
	   reserve); the Stop button re-enables hits on itself. The Resend row
	   mirrors the pill's shape and rides under it. */
	.sprinty-stop {
		pointer-events: auto;
		display: inline-flex;
		align-items: center;
		gap: 3px;
		margin-left: 2px;
		padding: 2px 8px;
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		background: transparent;
		color: var(--text-secondary);
		font-size: 10px;
		line-height: 1.4;
		cursor: pointer;
		transition: background 0.12s ease, color 0.12s ease;
	}
	.sprinty-stop i { font-size: 11px; }
	.sprinty-stop:hover:not(:disabled) {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}
	.sprinty-stop:disabled { opacity: 0.5; cursor: default; }

	.sprinty-resend {
		display: inline-flex;
		align-items: center;
		gap: 7px;
		margin: 0 0 6px 4px;
		padding: 4px 6px 4px 10px;
		border-radius: 999px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		width: fit-content;
		animation: bot-typing-in 0.18s ease-out;
	}
	.sprinty-resend-label {
		font-size: 10.5px;
		color: var(--text-secondary);
	}
	.sprinty-resend-btn {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		padding: 2px 9px;
		border: none;
		border-radius: 999px;
		background: var(--accent);
		color: var(--text-on-accent, #fff);
		font-size: 10px;
		cursor: pointer;
	}
	.sprinty-resend-btn i { font-size: 11px; }
	.sprinty-resend-btn:hover { filter: brightness(1.08); }

	/* ── MOBILE (≤767px) — paperclip + "+" + send only; everything else
	   lives in the "+" sheet. Desktop keeps the toolbar untouched. ── */
	@media (max-width: 767px) {
		.attach-button {
			width: var(--tap-min);
			height: var(--tap-min);
			padding: 0;
		}

		/* The clock button VACATES the row but stays in the DOM under
		   `visibility` (never display:none) so ScheduleSendPopover keeps a
		   real anchor rect next to the paperclip; the "+" sheet opens it.
		   The ⏰ count rides the "+" dot + the sheet row instead. */
		.schedule-button {
			visibility: hidden;
			pointer-events: none;
			padding: 0;
			font-size: 0;
			width: 10px;
			min-width: 10px;
			height: 100%;
		}
		.schedule-badge { display: none; }

		.more-button {
			position: relative;
			display: flex;
			align-items: center;
			justify-content: center;
			width: var(--tap-min);
			height: var(--tap-min);
			background: transparent;
			border: none;
			color: var(--text-tertiary);
			font-size: 17px;
			line-height: 1;
			cursor: pointer;
			border-radius: 50%;
			flex-shrink: 0;
			transition: color 0.15s, background 0.15s;
		}
		.more-button:hover { color: var(--accent); background: var(--bg-highlight); }
		.more-dot {
			position: absolute;
			top: 7px;
			right: 7px;
			width: 7px;
			height: 7px;
			border-radius: 50%;
			background: var(--accent);
			pointer-events: none;
		}
		.more-sheet { width: min(260px, calc(100vw - 32px)); }
		.more-row {
			display: flex;
			align-items: center;
			gap: 8px;
			width: 100%;
			min-height: var(--tap-min);
			padding: 4px 12px;
			background: transparent;
			border: none;
			border-radius: 5px;
			color: var(--text-secondary);
			font-size: 13px;
			font-family: inherit;
			text-align: left;
			cursor: pointer;
		}
		.more-row .ph { font-size: 14px; color: var(--text-tertiary); }
		.more-row:hover { background: var(--bg-highlight); color: var(--text-primary); }
		.more-count {
			margin-left: auto;
			font-size: 10.5px;
			color: var(--text-tertiary);
			background: var(--bg-highlight);
			border-radius: 999px;
			padding: 1px 7px;
		}
	}
</style>
