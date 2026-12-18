<script lang="ts">
	/**
	 * The dock's icon-only control row: mic · camera · screen share ·
	 * doodles · AI noise suppression · CC (transcription opt-in) ·
	 * language · RECORD MEETING · END MEETING (two-stage confirm) · leave.
	 *
	 * NO panel-openers here (2026-11 dedup): "show transcript" and the
	 * media panel live in the drawer buttons (CallDock's header minis and
	 * CallRailSection) — the old broadcast/text-align buttons rendered
	 * nothing in the chat stage and duplicated those drawers everywhere
	 * else.
	 *
	 * Compact by contract: the consolidated dock rail is only 240px wide
	 * (see the .ctl rules below).
	 */
	import { callStore } from "$lib/services/calls.svelte";
	import { doodleStore } from "$lib/services/calls/doodles.svelte";
	import { inCallStore } from "$lib/services/calls/in-call.svelte";
	import Popover from "$lib/components/Popover.svelte";
	import { dockBus } from "$lib/components/calls/dock-state.svelte";
	import { endCall, joinStreamCall, joinTopicCall } from "$lib/services/call-join";
	import { transcriptsApi } from "$lib/services/api";
	import { getSessionUser } from "$lib/services/session";
	import { languageLabel } from "$lib/services/calls/recording";
	import { noiseSuppressionTitle } from "./dock-helpers";
	import { TwoStageArm } from "./dock-state.svelte";

	interface Props {
		/** `rail` = a vertical icon column for the side rail; `rows` = the
		 * dock's classic two-row cluster. */
		variant?: "rows" | "rail";
	}
	let { variant = "rows" }: Props = $props();
	import TranscriptionLanguageDialog from "./TranscriptionLanguageDialog.svelte";

	const isSuperuser = getSessionUser()?.isSuperuser === true;

	// ── END MEETING (meeting caller / superuser) ─────────────────────────
	// Two-stage confirm: the first click arms the button ("End for all?"),
	// the second within 3s fires it — a misclick must not hang up on
	// everyone else.
	const canEndCall = $derived(callStore.active && (isSuperuser || callStore.amMeetingCaller()));
	const endArm = new TwoStageArm();
	function onEndClick(): void {
		if (!endArm.armed) {
			endArm.arm();
			return;
		}
		endArm.disarm();
		void endCall({
			topicId: callStore.topicId ?? undefined,
			streamId: callStore.streamId ?? undefined,
		});
	}

	// ── transcription OPT-IN toggle (dock CC button) ─────────────────────
	// Transcription is OFF by default: the CC button flips the meeting
	// place's flag (persisted via POST /api/transcripts/toggle). Turning it
	// ON mid-call rejoins the room so the fresh token carries the
	// sf-transcriber agent dispatch (the token is minted at join time).
	let togglingTranscription = $state(false);
	async function toggleTranscription(): Promise<void> {
		const topicId = callStore.topicId;
		if (!topicId || togglingTranscription) return;
		const next = !callStore.transcriptionEnabled;
		togglingTranscription = true;
		callStore.transcriptionEnabled = next; // optimistic
		try {
			await transcriptsApi.toggle(topicId, next);
		} catch (e: any) {
			callStore.transcriptionEnabled = !next; // revert
			callStore.error = e?.message || "Could not change transcription";
			return;
		} finally {
			togglingTranscription = false;
		}
		if (next && callStore.active) {
			// rejoin so the new token dispatches the transcriber agent —
			// through the SAME place (lobby calls rejoin the stream room).
			// PER-JOIN OPT-IN (2026-11-12): the dispatch only rides a join
			// that explicitly asks for it — normal call starts never
			// auto-transcribe, even when this place's flag was left on.
			const mode = callStore.mode;
			const streamId = callStore.streamId;
			const lobby = callStore.isLobbyCall;
			await callStore.leave();
			try {
				if (lobby && streamId) await joinStreamCall(streamId, mode, { transcribe: true });
				else await joinTopicCall(topicId, mode, { transcribe: true });
			} catch (e: any) {
				callStore.error = e?.message || "Rejoin for transcription failed";
			}
			// the user just asked for transcription — the live transcript
			// shows BELOW THE STAGE immediately (2026-11 user ask)
			callStore.openTranscriptPanel();
		} else if (next) {
			// not on the call yet — the flag is stored; the user joins and
			// clicks CC once ON the call (the rejoin then carries the
			// per-join opt-in that dispatches the worker). No dispatch is
			// embedded into a future normal join: transcription never
			// starts by itself (2026-11-12).
			callStore.openTranscriptPanel();
		}
	}

	// ── transcription LANGUAGE (dock language button) ─────────────────────
	// The opaque dialog persists a Whisper code on the meeting place: live
	// captions route to the matching model (Burmese → BuzzASR fine-tune)
	// and the recording upload snapshots the same choice.
	let languageDialogOpen = $state(false);

	function languageTitle(): string {
		const lang = callStore.transcriptionLanguage;
		const chosen = lang ? languageLabel(lang) : "English (default)";
		return `Transcription language: ${chosen}`;
	}

	function savingLanguageDisabled(): boolean {
		// Lobbies included (2026-10 user ask): the lobby topic is the
		// meeting place, so only a missing binding disables the dialog.
		return !callStore.topicId;
	}

	// ── RECORD MEETING (dock record button) ───────────────────────────
	// SERVER-SIDE EGRESS (2026-12 Education Edition): on deployments with an
	// egress worker the button rides the Egress API — the file is written in
	// the SFU (teacher's device never matters) and lands on the meeting
	// place via the egress_ended webhook. Without egress, the canvas
	// compositor captures the meeting client-side (mp4/webm) and uploads on
	// stop; the SAQ job transcribes either way.
	let elapsed = $state("");
	let recordingTick: ReturnType<typeof setInterval> | null = null;
	const recordingActive = $derived(callStore.recordingStatus === "recording");
	const serverRecording = $derived(callStore.serverRecording);
	$effect(() => {
		if (recordingActive) {
			recordingTick = setInterval(() => {
				elapsed = callStore.recordingElapsed();
			}, 1000);
			return () => {
				if (recordingTick) clearInterval(recordingTick);
				recordingTick = null;
			};
		}
		elapsed = "";
	});

	async function toggleRecording(): Promise<void> {
		if (callStore.recordingStatus === "recording") {
			callStore.stopRecording();
			return;
		}
		await callStore.startRecording();
	}

	function recordTitle(): string {
		if (callStore.recordingStatus === "recording") {
			if (serverRecording) return `Recording (server-side, ${elapsed || "0:00"}) — click to stop & transcribe`;
			return `Recording (${elapsed || "0:00"}, ${callStore.recordingFormat.toUpperCase()}) — click to stop & transcribe`;
		}
		if (callStore.recordingStatus === "uploading") return "Uploading recording…";
		if (callStore.recordingStatus === "queued") return "Recording saved — transcribing + summarizing";
		if (callStore.recordingStatus === "failed") return callStore.recordingError || "Recording failed";
		return (
			callStore.recordingError ||
			"Record the meeting (server-side — safe to close this tab) — transcribed and summarized when it ends"
		);
	}

	// ── AI noise suppression (DeepFilterNet3) dock toggle ────────────────
	// Filters THIS user's microphone before it is published (self-hosted
	// WASM; see calls.svelte.ts). The preference persists across calls.
	function nsTitle(): string {
		return noiseSuppressionTitle({
			loading: callStore.noiseSuppressionLoading,
			error: callStore.noiseSuppressionError,
			enabled: callStore.noiseSuppression,
		});
	}

	function toggleNoiseSuppression(): void {
		void callStore.toggleNoiseSuppression();
	}

	// ── HAND RAISE + REACTIONS (Education Edition Phase 1) ────────────────
	// Both ride in-room LiveKit transports only (participant metadata /
	// sf-incall data channel — see in-call.svelte.ts): they live and die
	// with the call, like doodles. Available in voice AND meeting mode.
	const REACTIONS = ["👍", "❤️", "😂", "🎉", "👎"];
	let reactionTrigger = $state<HTMLElement | null>(null);
	let reactionOpen = $state(false);

	function pickReaction(emoji: string): void {
		inCallStore.sendReaction(emoji);
		reactionOpen = false;
	}
</script>

<div class="call-controls">
	<!-- ROW 1 — call & media: mic · camera · screen · doodles · media · NS.
	     Each row is a flex line; buttons stretch to fill it with no dead
	     space (the user asked for TWO tidy rows, not a wrapping soup). -->
	<div class="ctl-row">
	<button
		class="ctl"
		class:danger={callStore.micMuted}
		class:active={!callStore.micMuted}
		onclick={() => callStore.toggleMic()}
		title={callStore.micMuted ? "Unmute" : "Mute"}
	>
		<span class={callStore.micMuted ? "ph ph-microphone-slash" : "ph ph-microphone"}></span>
	</button>
	<!-- ✋ HAND RAISE (Education Edition): rides LiveKit participant
	     metadata — everyone in-room sees it in their roster; dies with the
	     call. ph-hand: this phosphor v1 set has no `ph-hand-raised` glyph. -->
	<button
		class="ctl"
		class:active={inCallStore.handRaised}
		onclick={() => void inCallStore.setHand(!inCallStore.handRaised)}
		title={inCallStore.handRaised ? "Lower hand" : "Raise hand"}
		aria-label={inCallStore.handRaised ? "Lower hand" : "Raise hand"}
		data-ctl="hand"
	>
		<span class="ph ph-hand"></span>
	</button>
	<!-- REACTION PICKER (Education Edition): a fire-and-forget emoji via
	     the sf-incall data channel — bursts in every dock, then gone. -->
	<button
		class="ctl"
		bind:this={reactionTrigger}
		class:active={reactionOpen}
		onclick={() => (reactionOpen = !reactionOpen)}
		title="Send a reaction"
		aria-label="Send a reaction"
		data-ctl="reaction"
	>
		<span class="ph ph-smiley"></span>
	</button>
	<Popover bind:open={reactionOpen} trigger={reactionTrigger}>
		<div class="reaction-menu">
			{#each REACTIONS as emoji}
				<button class="reaction-pick" onclick={() => pickReaction(emoji)} aria-label={"React " + emoji}>{emoji}</button>
			{/each}
		</div>
	</Popover>
	{#if callStore.mode === "meeting"}
		<button
			class="ctl"
			class:active={callStore.cameraOn}
			onclick={() => callStore.toggleCamera()}
			title={callStore.cameraOn ? "Stop camera" : "Start camera"}
		>
			<span class="ph ph-video-camera"></span>
		</button>
		<button
			class="ctl"
			class:active={callStore.screenSharing}
			class:live={callStore.screenSharing}
			onclick={() => callStore.toggleScreenShare()}
			title={callStore.screenSharing ? "Stop sharing" : "Share screen"}
		>
			<span class="ph ph-monitor"></span>
		</button>
		<!-- DOODLES (2026-11 meeting overhaul): the shared ephemeral
		     whiteboard (maximized opaque card) — annotating the shared
		     screen rides the stage overlay's own "Annotate" chip. -->
		<button
			class="ctl"
			class:active={doodleStore.boardOpen || doodleStore.boardRemoteOpen || (callStore.screenSharing && doodleStore.overlayEnabled)}
			class:live={doodleStore.boardOpen || doodleStore.boardRemoteOpen || (callStore.screenSharing && doodleStore.overlayEnabled)}
			onclick={() => {
				if (callStore.screenSharing) {
					// streaming: ✏️ annotates the CURRENT stream — it must not
					// try to open a board (that refused and trapped the user)
					doodleStore.overlayEnabled = !doodleStore.overlayEnabled;
					return;
				}
				if (doodleStore.boardRemoteOpen && !doodleStore.boardOpen) {
					dockBus.maximize(); // someone else runs it — go watch
					return;
				}
				void doodleStore.toggleBoard();
			}}
			title={callStore.screenSharing ? "Doodles — annotate the shared screen" : "Doodles — shared whiteboard: opens on EVERYONE's stage (draw together)"}
			aria-label="Doodles — shared whiteboard"
		>
			<span class="ph ph-pencil-simple"></span>
		</button>
		<!-- SHARE MEDIA lives in the drawer buttons (header minis / the
		     rail's film-strip) — a broadcast toggle here rendered nothing
		     in the chat stage and duplicated the media drawer elsewhere. -->
	{/if}
	<!-- AI noise suppression: works in voice AND meeting calls. Shows
	     a spinner while the WASM/model load on first enable. -->
	{#if callStore.noiseSuppressionSupported}
		<button
			class="ctl ns-ctl"
			class:active={callStore.noiseSuppression}
			class:danger={callStore.noiseSuppressionError !== ""}
			onclick={toggleNoiseSuppression}
			disabled={callStore.noiseSuppressionLoading}
			title={nsTitle()}
			aria-label={nsTitle()}
		>
			<span class={callStore.noiseSuppressionLoading ? "ph ph-spinner ns-spin" : "ph ph-waves"}></span>
		</button>
	{/if}
	</div><!-- /.ctl-row -->
	<!-- ROW 2 — session: CC · transcript · language · record · end · leave -->
	<div class="ctl-row">
	<!-- Transcription is OPT-IN (off by default): the CC button
	     enables/disables it for this meeting place — LOBBIES INCLUDED
	     (2026-10 user ask): the stream's lobby topic is the meeting place.
	     Enabling mid-call rejoins so the fresh token dispatches the
	     transcriber. -->
	<button
		class="ctl"
		class:active={callStore.transcriptionEnabled}
		onclick={toggleTranscription}
		disabled={togglingTranscription}
		title={callStore.transcriptionEnabled
			? "Transcription ON for this meeting — click to turn it off"
			: "Transcription OFF — click to transcribe this call (summary + action items when it ends)"}
	>
		<!-- ph-closed-captioning: this icon font has no `ph-subtitles`
		     glyph, which left this button rendering EMPTY -->
		<span class="ph ph-closed-captioning"></span>
	</button>
	<!-- SHOW TRANSCRIPT lives in the drawer buttons (header minis / the
	     rail's text-lines button) — this toggle rendered nothing in the
	     chat stage and duplicated the transcript drawer elsewhere. -->
	<!-- Transcription language: the opaque dialog persists a Whisper code
	     on the meeting place (live captions AND the recording use it). -->
	<button
		class="ctl"
		class:active={callStore.transcriptionLanguage !== ""}
		onclick={() => (languageDialogOpen = true)}
		disabled={savingLanguageDisabled()}
		title={languageTitle()}
		aria-label={languageTitle()}
	>
		<span class="ph ph-globe-hemisphere-west"></span>
	</button>
	<!-- RECORD MEETING: composites the call (stage + tiles + every
	     track) into one mp4/webm; on stop it uploads and the SAQ job
	     transcribes (whisper-large-v3 / burmese) then pipes the summary. -->
	<button
		class="ctl rec-ctl"
		class:active={recordingActive}
		class:busy={callStore.recordingStatus === "uploading" || callStore.recordingStatus === "queued"}
		class:failed={callStore.recordingStatus === "failed"}
		onclick={toggleRecording}
		title={recordTitle()}
		aria-label={recordTitle()}
	>
		<span class={recordingActive ? "ph ph-record rec-dot rec-live" : "ph ph-record"}></span>
	</button>
	<!-- END MEETING: caller/admin only, two-stage confirm (misclick
	     protection — this hangs up on EVERYONE, not just you) -->
	{#if canEndCall}
		<button
			class="ctl end-ctl"
			class:armed={endArm.armed}
			onclick={onEndClick}
			title={endArm.armed ? "Click again to END the meeting for everyone" : "End the meeting for everyone (caller/admin)"}
			aria-label={endArm.armed ? "Confirm: end meeting for everyone" : "End meeting for everyone"}
		>
			<span class="ph ph-phone-x"></span>
		</button>
	{/if}
	<!-- single-icon leave (hang up), consistent with the other ctl buttons -->
	<button
		class="ctl leave-ctl"
		onclick={() => callStore.leave()}
		title="Leave call"
		aria-label="Leave call"
	>
		<span class="ph ph-phone-disconnect"></span>
	</button>
	</div><!-- /.ctl-row -->
</div>

{#if languageDialogOpen}
	<TranscriptionLanguageDialog bind:open={languageDialogOpen} />
{/if}

<style>
	/* TWO tidy rows (user ask): row 1 = call & media, row 2 = session.
	   Buttons stretch to fill their row — no dead space, no wrap soup. */
	.call-controls {
		display: flex;
		flex-direction: column;
		gap: 4px;
		flex-shrink: 0;
	}

	.ctl-row {
		display: flex;
		align-items: stretch;
		justify-content: center;
		gap: 3px;
	}

	/* LIVE SHARE (2026-10-27): the button of an active share GLOWS and
	   BLINKS until the share ends — visible from across the room. */
	.ctl.live {
		animation: ctl-glow 1.6s ease-in-out infinite;
		border-color: var(--accent);
		color: var(--accent);
	}

	@keyframes ctl-glow {
		0%,
		100% {
			box-shadow: 0 0 0 0 color-mix(in srgb, var(--accent) 55%, transparent);
		}
		50% {
			box-shadow: 0 0 10px 2px color-mix(in srgb, var(--accent) 45%, transparent);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.ctl.live {
			animation: none;
		}
	}

	/* Compact control buttons — they STRETCH to fill the row up to a sane
	   cap (fewer buttons on voice calls stay finger-sized, centered). */
	.ctl {
		flex: 1 1 0;
		min-width: 0;
		max-width: 56px;
		margin-inline: auto;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		color: var(--text-secondary);
		cursor: pointer;
		font-size: 13px;
		padding: 5px 4px;
	}

	.ctl:hover {
		background: var(--bg-deep);
	}

	.ctl.active {
		border-color: var(--accent);
		color: var(--accent);
	}

	.ctl.danger {
		border-color: #f43f5e;
		color: #f43f5e;
	}

	/* shared disabled state (noise-suppression loading, CC toggle in flight) */
	.ctl:disabled {
		opacity: 0.55;
		cursor: default;
	}

	/* noise-suppression spinner while the WASM/model load */
	.ns-ctl .ns-spin {
		display: inline-block;
		animation: ns-rotate 0.9s linear infinite;
	}

	@keyframes ns-rotate {
		to {
			transform: rotate(360deg);
		}
	}

	/* ── RECORD MEETING ─────────────────────────────────────────────── */
	/* the record dot: neutral idle, pulsing red while live, amber while
	   uploading/queued, red-flat on failure. */
	.rec-ctl .rec-dot {
		font-size: 15px;
	}

	.rec-ctl.active {
		border-color: #f43f5e;
		color: #f43f5e;
	}

	.rec-ctl.busy {
		border-color: #f59e0b;
		color: #f59e0b;
	}

	.rec-ctl.failed {
		border-color: #f43f5e;
		color: #f43f5e;
		opacity: 0.8;
	}

	.rec-live {
		animation: rec-pulse 1.4s ease-in-out infinite;
	}

	@keyframes rec-pulse {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.35;
		}
	}

	.leave-ctl {
		color: #f43f5e;
		border-color: rgba(244, 63, 94, 0.4);
	}

	.leave-ctl:hover {
		background: rgba(244, 63, 94, 0.12);
		color: #f43f5e;
	}

	/* ── END MEETING (caller/admin) ─────────────────────────────────── */
	.end-ctl {
		color: #f97316;
		border-color: rgba(249, 115, 22, 0.45);
	}

	.end-ctl:hover {
		background: rgba(249, 115, 22, 0.12);
		color: #f97316;
	}

	.end-ctl.armed {
		background: #f43f5e;
		border-color: #f43f5e;
		color: #fff;
		animation: end-pulse 0.9s ease-in-out infinite;
	}

	@keyframes end-pulse {
		0%,
		100% {
			box-shadow: 0 0 0 0 rgba(244, 63, 94, 0.5);
		}
		50% {
			box-shadow: 0 0 0 5px rgba(244, 63, 94, 0);
		}
	}

	/* reaction picker menu (Popover child) — a compact emoji strip */
	.reaction-menu {
		display: flex;
		gap: 2px;
		padding: 4px;
	}

	.reaction-pick {
		border: none;
		background: transparent;
		font-size: 19px;
		line-height: 1;
		padding: 5px 7px;
		border-radius: 8px;
		cursor: pointer;
	}

	.reaction-pick:hover {
		background: var(--bg-highlight);
		transform: scale(1.15);
	}
</style>
