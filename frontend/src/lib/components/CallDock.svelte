<script lang="ts">
	/**
	 * CallDock — docked RIGHT SIDEBAR for voice/meeting calls (Discord-style
	 * panel instead of a floating bottom popup). Lives as a flex sibling of
	 * `.content-area` in the stream layout, so the chat shrinks while the
	 * call is active.
	 *
	 * Voice mode: participant tiles with speaking rings, mic control.
	 * Meeting mode: adds camera toggle + a screen-share stage.
	 *
	 * MAXIMIZE: when a screen share is on stage (local or remote) the
	 * sidebar automatically maximizes into a theater overlay over the
	 * content area so the shared screen is front and center; it restores
	 * automatically when the share ends. The ⤢ button toggles manually too.
	 *
	 * Modularized (see `calls/`):
	 * - `dock-state.svelte.ts` — maximize / fullstage machine (autoMaximized
	 *   separation, TwoStageArm), instantiated once below
	 * - `dock-helpers.ts` — pure row-name / invite / NS-tooltip helpers
	 * - `OtherCallsList.svelte` — multi-call list (👑 all-scope, per-row End)
	 * - `DockControls.svelte` — icon control row (CC opt-in, End-for-all)
	 * - `CallTranscriptPanel.svelte` — live transcript panel + autoscroll
	 * - `CallParticipantRoster.svelte` — maximized roster ⇄ slim rail
	 */
	import CallCameraTile from "$lib/components/CallCameraTile.svelte";
	import { callStore } from "$lib/services/calls.svelte";
	import { wsService } from "$lib/services/websocket";
	import OtherCallsList from "./calls/OtherCallsList.svelte";
	import DockControls from "./calls/DockControls.svelte";
	import CallRailSection from "./calls/CallRailSection.svelte";
	import CallTranscriptPanel from "./calls/CallTranscriptPanel.svelte";
	import CallParticipantRoster from "./calls/CallParticipantRoster.svelte";
	import CallMaximizedView from "./calls/CallMaximizedView.svelte";
	import CallThreadDrawer from "./calls/CallThreadDrawer.svelte";
	import { doodleStore } from "$lib/services/calls/doodles.svelte";
	import { inCallStore } from "$lib/services/calls/in-call.svelte";
	import DoodleOverlay from "./calls/doodles/DoodleOverlay.svelte";
	import DoodleBoard from "./calls/doodles/DoodleBoard.svelte";
	import { mediaShareStore } from "$lib/services/calls/media-share.svelte";
	import { desktopUiMode } from "$lib/utils/ui-mode.svelte";
	import MediaSharePanel from "./calls/mediashare/MediaSharePanel.svelte";
	import MediaShareStatus from "./calls/mediashare/MediaShareStatus.svelte";
	import { dock, dockBus } from "./calls/dock-state.svelte";
	import { awayFromMeetingPlace, meetingPlaceUrl } from "$lib/services/calls/place.svelte";
	import { meetingThread } from "$lib/services/calls/meeting-thread.svelte";

	// Probe/e2e handle (the __callStoreDebug pattern) — the stage system
	// is state-machine-driven; tests drive it through here. The thread
	// store rides along so probes can introspect its load state.
	if (typeof window !== "undefined") {
		(window as unknown as { __dockDebug?: typeof dock }).__dockDebug = dock;
		(window as unknown as { __meetingThreadDebug?: typeof meetingThread }).__meetingThreadDebug =
			meetingThread;
	}
	import { copyInviteUrl } from "./calls/dock-helpers";

	interface DockProps {
		/**
		 * Consolidation mode: render INSIDE the user sidebar's bottom 40%
		 * instead of as a separate 264px column (the layout passes this while
		 * the right user list panel is open). Pure CSS — the dock element is
		 * never remounted, so media tracks, tiles and state survive the
		 * switch. Maximizing still wins (fixed theater overlay).
		 */
		docked?: boolean;
	}

	let { docked = false }: DockProps = $props();

	/** The right rail (compact/minimal densities) sits between this dock's
	 *  absolute right:0 anchor and the panel docked mode must overlay —
	 *  offset by the rail's 52px so consolidation stays on the panel's
	 *  bottom 40% instead of covering the rail. */
	const railVisible = $derived($desktopUiMode !== "expert");

	let stageVideo: HTMLVideoElement | null = $state(null);
	let fullstageVideo: HTMLVideoElement | null = $state(null);

	// maximize / fullstage machine — see dock-state.svelte.ts contracts


	// TODO(debug): temporary — remove after the end-call smoke stabilizes
	if (typeof window !== "undefined") (window as any).__callStoreDebug = callStore;
	// debug/e2e handle: lets harnesses read viewStage/maximized and drive
	// the stage ladder (the dock classes only expose chat/maximized)
	if (typeof window !== "undefined") (window as any).__dockState = dock;

	// live transcription: route `transcript.appended` events (published on
	// the meeting's topic/stream channels) into the call store, and honor
	// `transcription.toggled` + `transcription.language_changed` flips from
	// other tabs/clients
	$effect(() => {
		const handler = (data: unknown) => callStore.handleTranscriptAppended(data as Parameters<typeof callStore.handleTranscriptAppended>[0]);
		wsService.on("transcript.appended", handler);
		const toggleHandler = (data: unknown) => callStore.handleTranscriptionToggled(data as Parameters<typeof callStore.handleTranscriptionToggled>[0]);
		wsService.on("transcription.toggled", toggleHandler);
		const languageHandler = (data: unknown) => callStore.handleTranscriptionLanguageChanged(data as Parameters<typeof callStore.handleTranscriptionLanguageChanged>[0]);
		wsService.on("transcription.language_changed", languageHandler);
		return () => {
			wsService.off("transcript.appended", handler);
			wsService.off("transcription.toggled", toggleHandler);
			wsService.off("transcription.language_changed", languageHandler);
		};
	});

	// attach the on-stage screen-share track whenever it changes — to the
	// FULLSTAGE video when zoomed, else the dock's stage video (one
	// element per track: the store's attach helper swaps them)
	$effect(() => {
		const track = callStore.screenTrack;
		const el = dock.fullstage ? fullstageVideo : stageVideo;
		if (!el) return;
		if (track) {
			callStore.attachTrack(track, el);
		} else {
			el.srcObject = null;
		}
		return () => {
			if (track) callStore.detachTrack(track);
		};
	});

	// Deep children (thread share pills, ✏️ while a peer runs the board)
	// request the theater through the bus.
	$effect(() => {
		dockBus.maximize = () => {
			dock.maximized = true;
		};
	});

	/** DATA-ONLY board: no screenTrack rides it anymore — the rising
	 * edge of boardLive (mine OR remote) maximizes the theater ONCE
	 * (falling edge restores, matching the share machine). */
	let prevBoardLive = false;
	$effect(() => {
		const live = doodleStore.boardLive && callStore.active;
		if (live && !prevBoardLive) dock.maximized = true;
		else if (!live && prevBoardLive) dock.maximized = false;
		prevBoardLive = live;
	});

	// ── MEETING THREAD (2026-11-06): ONE coalesced load per live meeting
	// (guarded by `loaded` — never per render) so the stage's LAST-
	// MESSAGE floating bar previews replies while the drawer is closed.
	// Reads ONLY callStore primitives (no gate getters) — the async
	// continuation writes meetingThread state, which this effect never
	// reads (no flood loop). Live updates ride the omni socket; the
	// store's `connected` handler heals reconnect gaps.
	$effect(() => {
		const tid = callStore.topicId;
		const on = callStore.active || callStore.connecting;
		if (tid && on && callStore.meetingMessageId && !meetingThread.loaded) {
			void meetingThread.load(tid);
		}
	});

	/** PDF VIEWPORT INPUT (2026-10-27): while THIS tab presents a PDF,
	 * wheel = scroll/flip and drag = pan — the composed video follows for
	 * everyone. Doodles win when the annotate tool is armed. */
	let pdfDrag: { x: number; y: number } | null = null;

	// CONCURRENT SHARE: the ask dialog is a native <dialog> — showModal()
	// puts it top-layer; it opens/closes with doodleStore.stageRequest.
	let stageAskEl: HTMLDialogElement | null = $state(null);
	$effect(() => {
		if (doodleStore.stageRequest && stageAskEl && !stageAskEl.open) stageAskEl.showModal();
	});
	const presentingPdf = $derived(
		mediaShareStore.isPresenter && mediaShareStore.currentItem?.kind === "pdf",
	);

	function stageWheel(e: WheelEvent): void {
		if (!presentingPdf || doodleStore.overlayEnabled) return;
		e.preventDefault();
		void mediaShareStore.scrollPdf(e.deltaY);
	}

	function stagePointerDown(e: PointerEvent): void {
		if (!presentingPdf || doodleStore.overlayEnabled || mediaShareStore.pdfZoom <= 1) return;
		pdfDrag = { x: e.clientX, y: e.clientY };
	}

	function stagePointerMove(e: PointerEvent): void {
		if (!pdfDrag) return;
		const dx = e.clientX - pdfDrag.x;
		const dy = e.clientY - pdfDrag.y;
		pdfDrag = { x: e.clientX, y: e.clientY };
		mediaShareStore.panPdf(dx, dy);
	}

	/** END THE ACTIVE SHARE (2026-10-27): doodle board / screen / media —
	 * only what THIS tab controls (the board opener, the local sharer). */
	async function endActiveShare(): Promise<void> {
		if (doodleStore.boardOpen && doodleStore.canControlBoard) {
			await doodleStore.closeBoard();
			return;
		}
		if (callStore.screenSharing) {
			await callStore.toggleScreenShare();
			return;
		}
		if (mediaShareStore.isPresenter) {
			await mediaShareStore.stop();
		}
	}

	// ── RAIL DRAWERS (2026-11): one at a time, each keeping its backing
	// flag in sync so the sidebar's own copies stay consistent.
	function toggleParticipantsDrawer(): void {
		dock.showRailPanel("participants");
		dock.rosterOpen = dock.railPanel === "participants";
	}

	function toggleTranscriptDrawer(): void {
		dock.showRailPanel("transcript");
		if (dock.railPanel === "transcript") callStore.openTranscriptPanel();
		else callStore.closeTranscriptPanel();
	}

	function toggleMediaDrawer(): void {
		dock.showRailPanel("media");
		mediaShareStore.panelOpen = dock.railPanel === "media";
	}

	/** Close the open rail panel AND drop its backing flag — the
	 *  auto-route effect would otherwise instantly re-select it. */
	function closeRailPanel(): void {
		if (dock.railPanel === "none") return;
		if (dock.railPanel === "transcript") callStore.closeTranscriptPanel();
		if (dock.railPanel === "media") mediaShareStore.panelOpen = false;
		if (dock.railPanel === "participants") dock.rosterOpen = false;
		if (dock.railPanel === "thread") dock.threadOpen = false;
		dock.railPanel = "none";
	}

	// The roster's own » collapse closes its drawer.
	$effect(() => {
		if (dock.railPanel === "participants" && !dock.rosterOpen) dock.railPanel = "none";
	});

	// The transcript panel closes ITSELF — its ✕ and the "Open doc" link
	// ride the call store only (`closeTranscriptPanel`). Without this sync
	// the drawer flag stays selected while the panel is gone, and the
	// `.rail-panel-float` shell keeps rendering as an EMPTY absolute
	// inset-0 overlay that swallows every dock click (2026-11-12 user
	// report: "after closing the transcript the dock buttons are no longer
	// clickable"). Every close path — the panel's own ✕, the "Open doc"
	// navigation, another client's `transcription.toggled` off, the call
	// ending — funnels through `transcriptPanelOpen`, so one effect
	// covers them all (same contract as the roster effect above).
	$effect(() => {
		if (dock.railPanel === "transcript" && !callStore.transcriptPanelOpen) dock.railPanel = "none";
	});

	// AUTO-ROUTE (rail mode only): a panel flagged open with no drawer
	// selected lands in the rail — live transcript lines auto-open the
	// transcript drawer; a presenting peer routes viewers to the media
	// status. Never fires while the user has a drawer chosen.
	$effect(() => {
		if (!dock.sideRail || !dock.maximized) return;
		if (dock.railPanel !== "none") return;
		if (callStore.transcriptionEnabled && callStore.transcriptPanelOpen) {
			dock.railPanel = "transcript";
		} else if (mediaShareStore.panelOpen || mediaShareStore.isPresenter || mediaShareStore.viewerState) {
			dock.railPanel = "media";
		}
	});

	function copyInvite(): void {
		const mode = callStore.mode;
		copyInviteUrl(mode);
		dock.showCallToast("Invite link copied");
	}
</script>

<svelte:window onkeydown={(e) => dock.onKeydown(e)} />

{#snippet stageInner()}
	<video bind:this={stageVideo} autoplay playsinline muted class="stage-video"></video>
	<!-- multiplayer doodle annotation layer (pointer-transparent
	     unless "Annotate" is armed; see calls/doodles) -->
	<DoodleOverlay />
	<span class="stage-label">🖥 {callStore.screenSharerName}'s screen</span>
	<button
		class="stage-zoom"
		title="Zoom — fullscreen, screen share only (hides all UI)"
		onclick={(e) => {
			e.stopPropagation();
			dock.enterFullstage();
		}}
	>
		<span class="ph ph-arrows-out"></span>
	</button>
{/snippet}

{#snippet dockHeader(withButtons = true)}
	<div class="call-header">
		<span class="call-badge">●</span>
		<span class="call-title">
			{callStore.connecting ? "Connecting…" : callStore.mode === "voice" ? "Voice call" : "Meeting"}
		</span>
		{#if withButtons}
		<!-- BACK TO THE MEETING PLACE (2026-11-06 user ask): the dock
		     follows every route — a user who navigated away (another
		     topic, a DM, /dashboard) gets ONE affordance home. A plain
		     anchor (SvelteKit routes it client-side; middle-click opens
		     a new tab). Hidden AT the place; a lobby meeting anchors to
		     `?view=lobby`. -->
		{#if awayFromMeetingPlace()}
			<a
				class="mini-btn back-place"
				href={meetingPlaceUrl() ?? "#"}
				title="Back to the meeting place (Topic / DM)"
				aria-label="Back to the meeting place"
			>
				<span class="ph ph-navigation-arrow"></span>
			</a>
		{/if}
		<!-- RAIL-DRAWER MINIS (2026-11 user ask): the chat-stage header
		     carries the rail buttons the panel has no other home for —
		     the four drawers (participants · transcript · media ·
		     calls) — as mini buttons. The count badge rides the 👥
		     button like the rail's, and the old transcript pill (whose
		     open action rendered nothing in this stage) is the working
		     transcript drawer. The MEETING THREAD has NO mini here
		     (2026-11-06 user ask: not needed in the dock sidebar mode) —
		     it opens from the stage rail's 💬 and the stage's floating
		     last-message bar. -->
		<button
			class="mini-btn"
			class:active={dock.railPanel === "participants" && dock.rosterOpen}
			title="Participants"
			aria-label="Participants"
			onclick={toggleParticipantsDrawer}
		>
			<span class="ph ph-users-three"></span>
			<span class="mini-count">{callStore.participants.length}</span>
		</button>
		{#if callStore.transcriptionEnabled}
			<button
				class="mini-btn"
				class:active={dock.railPanel === "transcript" && callStore.transcriptPanelOpen}
				class:live={callStore.transcriptLines.length > 0 && !callStore.transcriptFinal}
				title={callStore.transcriptFinal ? "Transcript ready — show" : "Live transcript"}
				aria-label="Live transcript"
				onclick={toggleTranscriptDrawer}
			>
				<!-- text-lines = the transcript DRAWER; the cc glyph stays
				     unique to the transcription toggle in DockControls -->
				<span class="ph ph-text-align-left"></span>
			</button>
		{/if}
		<button
			class="mini-btn"
			class:active={dock.railPanel === "media"}
			class:live={mediaShareStore.isPresenter || !!mediaShareStore.viewerState}
			title="Media share"
			aria-label="Media share"
			onclick={toggleMediaDrawer}
		>
			<span class="ph ph-film-strip"></span>
		</button>
		<button
			class="mini-btn"
			class:active={dock.railPanel === "calls"}
			title="All live calls"
			aria-label="All live calls"
			onclick={() => dock.showRailPanel("calls")}
		>
			<span class="ph ph-phone-call"></span>
		</button>
		<!-- MAXIMIZE / RESTORE live here (2026-10-29 user ask): the panel
		     header carries the stage toggle — ⤢ up the ladder from the
		     docked panel, ⤡ restore when a stage is up. Leave stays in
		     DockControls (the rail owns its own). -->
		<button
			class="mini-btn"
			title={dock.viewStage === "chat"
				? "Maximize — stages: inline → rail → theater"
				: "Restore — back to the topic chat"}
			aria-label={dock.viewStage === "chat" ? "Maximize" : "Restore"}
			onclick={() => (dock.viewStage === "chat" ? dock.stageUp() : dock.restoreNormalView())}
		>{dock.viewStage === "chat" ? "⤢" : "⤡"}</button>
		<button class="mini-btn" title="Copy invite link" aria-label="Copy invite link" onclick={copyInvite}>
			<span class="ph ph-copy"></span>
		</button>
		{/if}
	</div>
{/snippet}

{#snippet dockExtras()}
	<!-- ── multi-call list: every live call, nested stream → topic ── -->
	<OtherCallsList />

	<!-- ── SHARE MEDIA: presenter card + viewer status strip ── -->
	{#if mediaShareStore.panelOpen && callStore.active}
		<MediaSharePanel />
	{/if}
	{#if !mediaShareStore.isPresenter && mediaShareStore.viewerState}
		<MediaShareStatus />
	{/if}

	{#if callStore.transcriptionEnabled && callStore.transcriptPanelOpen && !dock.maximized}
		<CallTranscriptPanel />
	{/if}
{/snippet}

{#if callStore.active || callStore.connecting || callStore.error}

{#snippet dockSide()}
	<div class="dock-side">
		<div class="side-rail">
			<CallRailSection />
		</div>
	</div>
{/snippet}

	<aside
		class="call-dock"
		class:maximized={dock.maximized}
		class:chat-stage={dock.viewStage === "chat" && !dock.maximized}
		class:docked
		class:rail-docked={docked && railVisible}
		class:connecting={callStore.connecting}
		data-mode={callStore.mode}
	>
		{#if dock.maximized}
			<!-- ── MAXIMIZED THEATER (RAIL-FIRST 2026-11): the stage fills
			     the content area; the dock is a SLIM RAIL on the right and
			     EVERY panel (thread · participants · transcript · media ·
			     calls) opens FROM it — appended INTO the right sidebar on
			     desktop, FULL-SCREEN on mobile. The meeting thread is a
			     side DRAWER (2026-11 user ask) — it squeezes the stage,
			     never floats over it. Expanding the rail gives the full
			     sidebar (header + DockControls). ── -->
			<div class="theater-main">
				{#if doodleStore.boardLive && callStore.active}
					<!-- ── the whiteboard IS the stage while live — DATA-ONLY
					     (2026-10-27): every client renders the stroke objects
					     locally; MINE or a PEER's board mounts the same way ── -->
					<DoodleBoard ownerName={doodleStore.boardOwnerName} />
				{:else if callStore.screenTrack}
					<!-- NOT a modal: stage clicks never toggle the dock — only
					     the dedicated ⤡ icon (or Esc) restores the sidebar -->
					<!-- svelte-ignore a11y_no_static_element_interactions -->
					<div
						class="call-stage stage-fill"
						onwheel={stageWheel}
						onpointerdown={stagePointerDown}
						onpointermove={stagePointerMove}
						onpointerup={() => (pdfDrag = null)}
						onpointercancel={() => (pdfDrag = null)}
					>
						{@render stageInner()}
					</div>
				{/if}
				{#if !doodleStore.boardLive && !doodleStore.overlayEnabled && (callStore.screenSharing || mediaShareStore.isPresenter)}
					<button class="stage-end" onclick={() => void endActiveShare()} title="End this share">
						<span class="ph ph-stop-circle"></span>
						End share
					</button>
				{/if}
				<CallMaximizedView />
			</div>
		{:else}
			<div class="dock-main">
				{@render dockHeader(true)}
				{#if doodleStore.boardError}
					<div class="call-error">{doodleStore.boardError}</div>
				{/if}
				{#if callStore.error}
					<div class="call-error">{callStore.error}</div>
				{/if}
				{#if callStore.screenTrack}
					<!-- NOT a modal: stage clicks never toggle the dock -->
					<!-- svelte-ignore a11y_no_static_element_interactions -->
					<div
						class="call-stage"
						onwheel={stageWheel}
						onpointerdown={stagePointerDown}
						onpointermove={stagePointerMove}
						onpointerup={() => (pdfDrag = null)}
						onpointercancel={() => (pdfDrag = null)}
					>
						{@render stageInner()}
					</div>
				{/if}
				<div class="call-tiles">
					<!-- STAGE 1 · INLINE: the meeting lives in the chatbox space —
					     the dock column keeps only its chrome (no duplicate tiles) -->
					{#each callStore.participants as p (p.identity)}
						<CallCameraTile
							identity={p.identity}
							name={p.name}
							avatarUrl={p.avatarUrl}
							isLocal={p.isLocal}
							isSpeaking={p.isSpeaking}
							micMuted={p.micMuted}
							sharingScreen={p.sharingScreen}
						/>
					{/each}
				</div>
				{#if dock.viewStage === "chat"}
					<!-- DEFAULT VIEW (2026-10-29 user spec): the call dock stays
					     AS USUAL — its own control rows inside the panel, docked
					     into the user list sidebar. The rail owns the icons only
					     in the stage views. -->
					<DockControls />
				{/if}
			</div>
			{#if dock.viewStage !== "chat" && dock.viewStage !== "inline"}
				<!-- Non-chat stage WITHOUT the theater (rare: e.g. the doodle
				     board's falling edge un-maximizes mid-stage). The rail owns
				     the icons here — the panel shows no control rows unless the
				     view is `chat`. `inline` is excluded: the layout renders the
				     full controls in .inline-meeting and a rail would duplicate
				     them (2026-11 user report). -->
				{@render dockSide()}
			{/if}
		{/if}
		<!-- RAIL DRAWERS: at the aside level — they open no matter who owns
		     the button column (the dock's rail OR the merged app sidebar). -->
		{#if dock.railPanel !== "none"}
			<div class="rail-panel-float">
				{#if dock.railPanel === "thread"}
					<!-- ── RAIL PANEL: the meeting thread (2026-11 user ask:
					     a SIDE drawer that squeezes the stage — never an
					     overlay over the video). Desktop: a column beside the
					     rail; mobile: full-screen; chat stage: a sheet over
					     the dock. ── -->
					<div class="rail-panel rail-panel-thread">
						<button class="panel-close" title="Close panel" aria-label="Close panel" onclick={closeRailPanel}>
							<span class="ph ph-x"></span>
						</button>
						<CallThreadDrawer onShareClick={() => (dock.maximized = true)} onCollapse={closeRailPanel} />
					</div>
				{/if}
				{#if dock.railPanel === "participants" && dock.rosterOpen}
					<!-- ── RAIL PANEL: participants ── -->
					<div class="rail-panel">
						<button class="panel-close" title="Close panel" aria-label="Close panel" onclick={closeRailPanel}>
							<span class="ph ph-x"></span>
						</button>
						<CallParticipantRoster participants={callStore.participants} bind:open={dock.rosterOpen} />
					</div>
				{/if}
				{#if dock.railPanel === "transcript" && callStore.transcriptionEnabled && callStore.transcriptPanelOpen}
					<!-- ── RAIL PANEL: live transcript ── -->
					<div class="rail-panel">
						<button class="panel-close" title="Close panel" aria-label="Close panel" onclick={closeRailPanel}>
							<span class="ph ph-x"></span>
						</button>
						<CallTranscriptPanel />
					</div>
				{/if}
				{#if dock.railPanel === "media" && callStore.active && (mediaShareStore.panelOpen || mediaShareStore.isPresenter || mediaShareStore.viewerState)}
					<!-- ── RAIL PANEL: media share (presenter card / viewer status) ── -->
					<div class="rail-panel">
						<button class="panel-close" title="Close panel" aria-label="Close panel" onclick={closeRailPanel}>
							<span class="ph ph-x"></span>
						</button>
						{#if mediaShareStore.panelOpen}<MediaSharePanel />{/if}
						{#if !mediaShareStore.isPresenter && mediaShareStore.viewerState}<MediaShareStatus />{/if}
					</div>
				{/if}
				{#if dock.railPanel === "calls"}
					<!-- ── RAIL PANEL: every live call ── -->
					<div class="rail-panel">
						<button class="panel-close" title="Close panel" aria-label="Close panel" onclick={closeRailPanel}>
							<span class="ph ph-x"></span>
						</button>
						<OtherCallsList />
					</div>
				{/if}
				
			</div>
		{/if}
		{#if dock.maximized}
			<!-- THE DOCK RAIL IS A STAGE-VIEW AFFORDANCE (2026-11 user
			     report — "duplicated controls in the rail bar in expert
			     mode"): it renders ONLY while a stage owns the screen. The
			     CHAT stage is the PANEL ONLY (`.call-dock.chat-stage`
			     264px) — its header (⤢ ⧉) and DockControls rows live inside
			     it, so an always-on rail repeated every single control next
			     to them. While maximized the theater IS a fixed inset-0
			     overlay (z 450) that covers the app's RightRail on
			     compact/minimal densities, so the dock owns its rail INSIDE
			     the overlay — restore · stage-up · copy-link · controls ·
			     leave must never be buried under it. -->
			{@render dockSide()}
		{/if}
		{#if dock.callToast}
			<!-- ONE-PRESENTER refusals + stage events the user must SEE
			     (2026-10-29): a transient toast over the dock chrome. -->
			<div class="call-toast" role="status">{dock.callToast}</div>
		{/if}
		{#if doodleStore.stageRequest}
			<!-- CONCURRENT SHARE (2026-10-29): the live presenter decides —
			     a native dialog (top-layer; nothing can bury it). -->
			<dialog
				class="stage-ask"
				bind:this={stageAskEl}
				onclick={(e) => {
					if (e.target === stageAskEl) stageAskEl?.close();
				}}
			>
				<div class="ask-body">
					<span class="ph ph-monitor-arrow-up"></span>
					<strong>{doodleStore.stageRequest.name}</strong>
					<span> wants to share their screen — allow?</span>
					<div class="ask-actions">
						<button
							class="ask-btn deny"
							onclick={() => {
								doodleStore.answerStageRequest(false, doodleStore.stageRequest?.from ?? "");
								stageAskEl?.close();
							}}>Deny</button>
						<button
							class="ask-btn allow"
							onclick={() => {
								doodleStore.answerStageRequest(true, doodleStore.stageRequest?.from ?? "");
								stageAskEl?.close();
							}}>Allow</button>
					</div>
				</div>
			</dialog>
		{/if}
		<!-- REACTION BURSTS (Education Edition): fire-and-forget floats from
		     the sf-incall data channel — rise + fade over the dock, then the
		     store sweeps them. pointer-events:none keeps the dock clickable. -->
		<div class="reaction-layer" aria-live="polite">
			{#each inCallStore.bursts as b (b.id)}
				<span
					class="reaction-burst"
					data-reaction-burst
					style:left={b.lane + "%"}
					title={b.name + " reacted " + b.emoji}
				>
					{b.emoji}
				</span>
			{/each}
		</div>
	</aside>
	{/if}


	{#if dock.fullstage && callStore.screenTrack}
		<!-- ── ZOOM: fullscreen screen-share-only stage ──
		     Fixed opaque overlay above every app surface (TopBar 400, dock
		     450, raid banner 500): the ONLY visible thing is the shared
		     screen. HUD fades in on hover; Esc always exits. -->
		<div class="share-fullstage" role="dialog" aria-label="Fullscreen screen share">
			<video bind:this={fullstageVideo} autoplay playsinline muted class="fs-video"></video>
			<!-- annotation layer rides the zoom too — draw fullscreen -->
			<DoodleOverlay />
			<div class="fs-hud">
				<span class="fs-label">🖥 {callStore.screenSharerName}'s screen</span>
				<button class="fs-exit" onclick={() => dock.exitFullstage()} title="Exit fullscreen (Esc)">
					<span class="ph ph-arrows-in"></span>
					Exit
				</button>
			</div>
		</div>
	{/if}

<style>
	/* ── docked right sidebar (default) ─────────────────────────────── */
	.call-dock {
		width: 316px; /* the 264px panel + the 52px rail */
	}
	.call-dock.chat-stage {
		width: 264px;
	}
	.call-dock {
		flex-shrink: 0;
		display: flex;
		flex-direction: row;
		align-items: stretch;
		/* anchors the chat-stage drawer sheet (absolute inset-0) */
		position: relative;
		/* CLIP-PROOF the bottom controls: the dock is a stretched flex item
		   of the stream layout's row — cap it to the row so it can never
		   grow past the visible shell and push the controls below the fold
		   (overflow: hidden alone clips them silently instead) */
		max-height: 100%;
		min-height: 0;
		/* OPAQUE: glass themes make --bg-surface/--bg-deep translucent —
		   stack them over the opaque --bg-deepest so the dialog never
		   shows the page through it */
		background:
			linear-gradient(var(--bg-surface), var(--bg-surface)) no-repeat,
			linear-gradient(var(--bg-deep, #0d1117), var(--bg-deep, #0d1117)) no-repeat,
			var(--bg-deepest, #0d1117);
		border-left: 1px solid var(--border-default);
		/* the RAIL docks to the rightmost edge — the inset lives on the
		   dock-main only (the aside's padding would push the rail off) */
		padding: 0;
		overflow: hidden;
	}

	.call-dock .dock-main {
		padding: 8px 10px 8px 8px;
	}

	/* ── reaction bursts (Education Edition) ── floats over the whole dock
	   (docked panel AND maximized theater — the layer lives on the aside,
	   which anchors it); click-through, swept by the store after ~2s */
	.reaction-layer {
		position: absolute;
		inset: 0;
		pointer-events: none;
		overflow: hidden;
		z-index: 60;
	}

	.reaction-burst {
		position: absolute;
		bottom: 26px;
		font-size: 26px;
		line-height: 1;
		animation: reaction-rise 2s ease-out forwards;
		filter: drop-shadow(0 2px 4px rgba(0, 0, 0, 0.45));
	}

	@keyframes reaction-rise {
		0% {
			transform: translateY(0) scale(0.6);
			opacity: 0;
		}
		12% {
			transform: translateY(-12%) scale(1.15);
			opacity: 1;
		}
		70% {
			opacity: 0.9;
		}
		100% {
			transform: translateY(-130px) scale(1);
			opacity: 0;
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.reaction-burst {
			animation: none;
			opacity: 0.85;
		}
	}

	/* RAIL EVERYWHERE: the dock-side IS the rail — 52px, rightmost. */
	.dock-side {
		width: 52px;
		flex: 0 0 52px;
		min-height: 0;
		display: flex;
		flex-direction: row;
		align-items: stretch;
		border-left: 1px solid var(--border-default);
		overflow: hidden;
	}

	/* ── CONSOLIDATION: docked INSIDE the user list's bottom 40% ─────────
	   When the right user-list panel is open the layout marks the dock
	   `docked`: it stops being a 264px flex column and overlays the
	   sidebar's bottom 40% (the panel reserves that space). CSS-only —
	   no remount, so tracks/tiles/state survive toggling the panel.
	   The dock is EXACTLY the panel's 240px column — it must never jut
	   out of the user list it lives in. */
	.call-dock.docked:not(.maximized) {
		position: absolute;
		right: 0;
		bottom: 0;
		width: 240px;
		/* the PANEL's own surface (kept opaque over --bg-deepest) — the
		   dock reads as the list's bottom section, not a foreign card */
		background:
			linear-gradient(var(--bg-deep, #0d1117), var(--bg-deep, #0d1117)) no-repeat,
			var(--bg-deepest, #0d1117);
	}
	/* the CHAT stage: the panel only — its controls live inside it */
	.call-dock.chat-stage:not(.maximized) {
		width: 264px;
	}
	.call-dock.docked.chat-stage:not(.maximized) {
		width: 240px; /* the chat stage's 264 column narrows to the panel's own width when docked */
		height: 40%;
		max-height: 40%;
		display: flex;
		flex-direction: row;
		align-items: stretch;
		border-left: 1px solid var(--border-default);
		border-top: 1px solid var(--border-default);
		border-radius: 0; /* flush — a section of the list, not a card */
		z-index: 30;
	}

	.call-dock .dock-main {
		flex: 1 1 auto;
		min-width: 0;
	}

	/* The right rail (compact/minimal densities) occupies the wrapper's
	   right 52px — docked consolidation slides left with it so it keeps
	   overlaying the PANEL's column, never the rail strip. */
	.call-dock.docked.rail-docked:not(.maximized) {
		right: 52px;
	}

	/* ── maximized: the stage fills the content area; the rail docks to
	   the RIGHTMOST edge (the user: both mobile and desktop) ── */
	.call-dock.maximized {
		position: fixed;
		inset: 0;
		width: auto;
		max-height: none; /* inset:0 is already exactly the viewport */
		z-index: 450; /* above TopBar/omni (400), below the raid banner (500) */
		border: none;
		border-radius: 0;
		box-shadow: none;
		flex-direction: row; /* theater-main stage column + dock sidebar */
		padding: 0;
	}

	.dock-main {
		display: flex;
		flex-direction: column;
		flex: 1;
		min-width: 0;
		min-height: 0;
	}

	/* END-SHARE pill — floats top-center of the stage while THIS tab
	   controls a share (one click ends it, no digging through menus). */
	.stage-end {
		position: absolute;
		top: 8px;
		left: 50%;
		transform: translateX(-50%);
		z-index: 8;
		display: inline-flex;
		align-items: center;
		gap: 6px;
		padding: 5px 12px;
		border-radius: 999px;
		border: 1px solid color-mix(in srgb, var(--danger, #e5484d) 55%, var(--border-subtle));
		background: var(--popover-tint, var(--bg-surface));
		color: var(--danger, #e5484d);
		font-size: 12px;
		font-weight: 700;
		cursor: pointer;
		box-shadow: 0 6px 18px rgba(0, 0, 0, 0.3);
	}

	.stage-end:hover {
		background: color-mix(in srgb, var(--danger, #e5484d) 16%, var(--bg-surface));
	}

	/* The maximized stage area — everything left of the dock sidebar. */
	.theater-main {
		flex: 1 1 0;
		min-width: 0;
		min-height: 0;
		position: relative; /* anchors CallMaximizedView's overlay layer */
		display: flex;
		flex-direction: column;
	}

	/* ── RAIL PANELS (2026-11 user ask) ────────────────────────────────
	   Every theater panel opens FROM the rail. DESKTOP: appended INTO
	   the right sidebar — a column beside the rail inside .dock-side
	   (the stage shrinks, Discord-style). MOBILE: full-screen. One at
	   a time. Opaque per the maximized-surface mandate; the inner
	   components fill it edge to edge. */
	.rail-panel {
		position: relative;
		display: flex;
		flex-direction: column;
		min-width: 0;
		min-height: 0;
		width: 280px;
		flex-shrink: 0;
		/* the panel sits BETWEEN the stage and the rail — the rail is
		   always the rightmost edge (2026-11) */
		border-left: 1px solid var(--border-default);
		border-right: 1px solid var(--border-default);
		overflow: hidden;
		background:
			linear-gradient(var(--bg-surface), var(--bg-surface)) no-repeat,
			linear-gradient(var(--bg-deep, #0d1117), var(--bg-deep, #0d1117)) no-repeat,
			var(--bg-deepest, #0d1117);
	}

	/* the THREAD drawer reads a little wider — chat rows + the full
	   composer need the room (the old overlay was min(340px, 46%)); the
	   chat-stage sheet + mobile fullscreen rules override the width. */
	.rail-panel.rail-panel-thread {
		width: 340px;
	}

	/* The thread drawer fills the theater column TOP-TO-BOTTOM (a side
	   panel with the same footprint the old overlay had — not a floating
	   card). Scoped with :has() so the other drawers keep their shape. */
	.call-dock.maximized .rail-panel-float:has(.rail-panel-thread) {
		display: flex;
	}

	/* mobile-only floating close — the fullscreen panel has no rail */
	.panel-close {
		display: none;
	}

	/* ── CHAT-STAGE DRAWER SHEET (2026-11 user ask): the header minis
	   open the rail drawers from the PANEL too. Outside the maximized
	   theater there is no rail column to host a 280px drawer — the
	   unstyled in-flow float crushed the 240/264px dock — so here the
	   drawer is an absolute SHEET over the dock (the mobile pattern),
	   with its ✕ visible. */
	.call-dock:not(.maximized) .rail-panel-float {
		position: absolute;
		inset: 0;
		z-index: 40;
		display: flex;
	}

	/* An EMPTY float (every inner panel condition false — e.g. the
	   transcript closed through its own ✕) must never sit over the dock
	   intercepting clicks. The sync effect unmounts it; this keeps any
	   future condition mismatch from silently bricking the dock again. */
	.call-dock:not(.maximized) .rail-panel-float:not(:has(.rail-panel)) {
		pointer-events: none;
	}

	.call-dock:not(.maximized) .rail-panel {
		flex: 1;
		width: auto;
		border: none;
	}

	.call-dock:not(.maximized) .rail-panel .panel-close {
		display: grid;
		place-items: center;
		position: absolute;
		right: 8px;
		bottom: 8px;
		width: 28px;
		height: 28px;
		border: 1px solid var(--border-default);
		border-radius: 50%;
		background: rgb(from var(--bg-surface) r g b / 1);
		color: var(--text-secondary);
		font-size: 13px;
		cursor: pointer;
		box-shadow: 0 4px 14px rgba(0, 0, 0, 0.35);
		z-index: 5;
	}

	.call-dock:not(.maximized) .rail-panel .panel-close:hover {
		color: var(--text-primary);
	}

	/* the inner components fill the panel edge to edge */
	.rail-panel :global(.dock-roster) {
		flex: 1;
		width: auto;
		border-left: none;
		max-height: none;
	}

	.rail-panel :global(.call-transcript) {
		flex: 1;
		max-height: none;
		margin-bottom: 0;
		border: none;
		border-radius: 0;
	}

	.rail-panel :global(.ms-panel) {
		flex: 1;
		border: none;
		border-radius: 0;
		overflow-y: auto;
	}

	.rail-panel :global(.other-calls) {
		flex: 1;
		max-height: none;
		border: none;
	}

	/* RAIL EVERYWHERE (2026-10-29): the dock-side IS the rail now —
	   52px, panels open as drawers over the stage. */

	.side-rail {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 6px;
		width: 52px;
		flex: 0 0 52px;
		padding: 6px 4px;
		min-height: 0;
		overflow: hidden auto;
	}










	/* an OPEN drawer / active quick control (mirrors .ctl.active) */





	/* pushes the quick-control group + leave to the rail's bottom */






	/* The stage fills the theater when a share (or media track) is live. */
	.call-dock.maximized .call-stage {
		flex: 1 1 0;
		min-height: 0;
		max-height: none;
		margin-bottom: 0;
	}

	.call-dock.maximized .stage-video {
		max-height: none;
		height: 100%;
	}

	.call-header {
		display: flex;
		align-items: center;
		gap: 4px;
		margin-bottom: 6px;
		flex-shrink: 0;
	}

	/* the decorative pulse dot yields its 15px to the title in the
	   docked 240px dock — six header minis + a readable title */
	.call-dock.docked .call-badge {
		display: none;
	}

	.call-badge {
		color: #22c55e;
		font-size: 10px;
		animation: call-pulse 1.6s ease-in-out infinite;
	}

	@keyframes call-pulse {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.35;
		}
	}

	.call-title {
		font-size: 12px;
		font-weight: 600;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		min-width: 0;
		flex: 1 1 auto;
	}

	/* ── RAIL-DRAWER MINIS (2026-11 user ask): the header's compact
	   button column — the rail's drawer group at header size. */
	.mini-btn {
		flex-shrink: 0;
		position: relative;
		display: inline-flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 0;
		width: 24px;
		height: 24px;
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		background: var(--bg-highlight);
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 13px;
		line-height: 1;
		padding: 0;
	}

	.mini-btn:hover {
		color: var(--text-primary);
		border-color: var(--border-default);
	}

	.mini-btn.active {
		border-color: var(--accent);
		color: var(--accent);
		background: color-mix(in srgb, var(--accent) 12%, var(--bg-highlight));
	}

	/* BACK TO THE MEETING PLACE — accent-edged so the "get me home"
	   affordance reads at a glance (it only renders when away). The
	   anchor resets the underline; the mini-btn box styles apply. */
	a.mini-btn.back-place {
		text-decoration: none;
		color: var(--accent);
		border-color: color-mix(in srgb, var(--accent) 45%, var(--border-subtle));
	}

	a.mini-btn.back-place:hover {
		background: color-mix(in srgb, var(--accent) 14%, var(--bg-highlight));
		color: var(--accent);
	}

	/* LIVE share/recording state — same glow contract as .ctl.live */
	.mini-btn.live {
		animation: mini-glow 1.6s ease-in-out infinite;
		border-color: var(--accent);
		color: var(--accent);
	}

	@keyframes mini-glow {
		0%,
		100% {
			box-shadow: 0 0 0 0 color-mix(in srgb, var(--accent) 55%, transparent);
		}
		50% {
			box-shadow: 0 0 10px 2px color-mix(in srgb, var(--accent) 45%, transparent);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.mini-btn.live {
			animation: none;
		}
	}

	.mini-count {
		font-size: 8px;
		font-weight: 700;
		line-height: 1;
	}

	.call-toast {
		position: fixed;
		left: 50%;
		bottom: 88px;
		transform: translateX(-50%);
		z-index: 640;
		background: rgb(from var(--bg-surface) r g b / 1);
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		padding: 10px 16px;
		font-size: 13px;
		color: var(--text-primary);
		box-shadow: var(--shadow-2, 0 8px 30px rgb(0 0 0 / 0.35));
		max-width: min(420px, 80vw);
	}

	.stage-ask {
		margin: auto;
		border: 1px solid var(--border-subtle);
		border-radius: 14px;
		background: rgb(from var(--bg-surface) r g b / 1);
		color: var(--text-primary);
		padding: 0;
	}

	.stage-ask::backdrop {
		background: rgb(0 0 0 / 0.45);
	}

	.ask-body {
		display: flex;
		flex-direction: column;
		gap: 10px;
		padding: 20px 22px;
		font-size: 14px;
		align-items: flex-start;
	}

	.ask-body .ph {
		font-size: 22px;
		color: var(--accent);
	}

	.ask-actions {
		display: flex;
		gap: 8px;
		justify-content: flex-end;
		width: 100%;
		margin-top: 4px;
	}

	.ask-btn {
		border: 1px solid var(--border-subtle);
		background: var(--bg-highlight);
		color: var(--text-primary);
		border-radius: 8px;
		padding: 7px 16px;
		font-size: 13px;
		font-weight: 600;
		cursor: pointer;
	}

	.ask-btn.allow {
		background: var(--accent);
		border-color: var(--accent);
		color: #fff;
	}

	.call-error {
		flex-shrink: 0;
		font-size: 11px;
		color: #f43f5e;
		background: rgba(244, 63, 94, 0.08);
		border: 1px solid rgba(244, 63, 94, 0.25);
		border-radius: 8px;
		padding: 6px 10px;
		margin-bottom: 8px;
		flex-shrink: 0;
	}

	.call-stage {
		position: relative;
		background: #000;
		border-radius: 10px;
		overflow: hidden;
		margin-bottom: 8px;
		cursor: pointer;
		flex-shrink: 1;
		min-height: 0;
	}

	.stage-video {
		width: 100%;
		/* 240px (was 160): with adaptiveStream the viewer only receives
		   the simulcast layer matching the element size — a taller stage
		   requests a sharper layer for readable shared text */
		max-height: 240px;
		display: block;
		object-fit: contain;
	}

	.stage-label {
		position: absolute;
		left: 8px;
		bottom: 6px;
		font-size: 11px;
		color: #fff;
		background: rgba(0, 0, 0, 0.55);
		border-radius: 6px;
		padding: 2px 8px;
	}

	/* ZOOM trigger on the stage — fullscreen screen-share-only mode */
	.stage-zoom {
		position: absolute;
		top: 6px;
		right: 6px;
		width: 26px;
		height: 26px;
		display: flex;
		align-items: center;
		justify-content: center;
		border: none;
		border-radius: 6px;
		background: rgba(0, 0, 0, 0.55);
		color: #fff;
		font-size: 14px;
		cursor: pointer;
		opacity: 0;
		transition: opacity 0.15s, background 0.15s;
	}
	.call-stage:hover .stage-zoom {
		opacity: 1;
	}
	.stage-zoom:hover {
		background: var(--accent);
	}

	/* ── ZOOM (fullstage): screen share ONLY over an opaque fixed overlay ──
	   Covers sidebar, top bar, headers, chat — the entire app hides behind
	   it. Sits above TopBar (400), the dock itself (450) and the raid
	   banner (500); top-layer dialogs still win, but only while open. */
	.share-fullstage {
		position: fixed;
		inset: 0;
		z-index: 600;
		background: #000;
		display: flex;
		align-items: center;
		justify-content: center;
	}

	.share-fullstage .fs-video {
		width: 100%;
		height: 100%;
		object-fit: contain;
		display: block;
	}

	/* HUD: hidden at rest — pure screen share — fades in on hover */
	.fs-hud {
		position: absolute;
		top: 12px;
		right: 14px;
		display: flex;
		align-items: center;
		gap: 10px;
		opacity: 0;
		transition: opacity 0.15s;
	}
	.share-fullstage:hover .fs-hud,
	.fs-hud:hover {
		opacity: 1;
	}

	.fs-label {
		font-size: 12px;
		color: #fff;
		background: rgba(0, 0, 0, 0.55);
		border-radius: 6px;
		padding: 4px 10px;
	}

	.fs-exit {
		display: flex;
		align-items: center;
		gap: 6px;
		border: none;
		border-radius: 6px;
		background: rgba(0, 0, 0, 0.55);
		color: #fff;
		font-size: 12px;
		padding: 5px 10px;
		cursor: pointer;
	}
	.fs-exit:hover {
		background: var(--accent);
	}


	.call-tiles {
		display: flex;
		flex-direction: column;
		gap: 6px;
		margin-bottom: 8px;
		overflow-y: auto;
		min-height: 0;
		flex: 1;
		align-content: flex-start;
	}

	/* Tile appearance lives in CallCameraTile.svelte (Svelte scopes styles
	   per component — selectors here never reach child markup). */

  /* Off-canvas band (≤1024px): the dock overlays the content edge instead
     of eating a 264px column from the chat — same geometry as mobile. */
  @media (max-width: 1024px) {
    .call-dock:not(.maximized) { position: absolute; inset: 0 0 0 auto; z-index: 30; width: min(316px, 100%); height: 100%; flex-direction: row; }
    .call-dock.chat-stage:not(.maximized) { width: min(264px, 100%); }
    .call-dock.docked:not(.maximized) { top: auto; width: min(240px, 100%); height: 40%; max-height: 40%; }
    .call-dock.chat-stage.docked:not(.maximized) { width: min(240px, 100%); }
  }

  @media (max-width: 767px) {
    /* MOBILE STAGE-ONLY (2026-11): the theater keeps the DESKTOP shape —
       stage + the SAME vertical rail hugging the right edge. Each rail
       panel takes the WHOLE SCREEN (the rail docks over the stage;
       the expanded sidebar slides over it too). */
    .call-dock.maximized .rail-panel {
      position: fixed; /* FULL-SCREEN panels on their own layer */
      inset: 0;
      z-index: 12; /* above the stage + thread overlay layers */
      width: 100%;
      border: none;
    }
    .call-dock.maximized .dock-side .panel-close {
      display: grid;
      place-items: center;
      position: absolute;
      right: 14px;
      bottom: 18px;
      width: 44px;
      height: 44px;
      border-radius: 50%;
      border: 1px solid var(--border-default);
      background: rgb(from var(--bg-surface) r g b / 1);
      color: var(--text-secondary);
      font-size: 16px;
      cursor: pointer;
      box-shadow: 0 6px 18px rgba(0, 0, 0, 0.4);
      z-index: 5;
      -webkit-tap-highlight-color: transparent;
    }
    .call-dock.maximized .dock-side .panel-close:hover {
      color: var(--text-primary);
    }
  }
</style>
