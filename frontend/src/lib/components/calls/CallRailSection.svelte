<script lang="ts">
	/**
	 * CallRailSection — the call's icon column, extracted so it can live in
	 * EITHER the CallDock's own dock-side OR the app's right sidebar rail
	 * (RightRail) when merged (2026-10-29 user spec: ONE sidebar, the call
	 * icons grouped in it). Renders the button column ONLY — the drawers
	 * (thread · participants · transcript · media · calls) stay in the
	 * CallDock so their geometry is owned in one place.
	 */
	import { dock } from "./dock-state.svelte";
	import { callStore } from "$lib/services/calls.svelte";
	import { awayFromMeetingPlace, meetingPlaceUrl } from "$lib/services/calls/place.svelte";
	import { mediaShareStore } from "$lib/services/calls/media-share.svelte";
	import { copyInviteUrl } from "./dock-helpers";
	import DockControls from "./DockControls.svelte";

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

	/** The meeting thread drawer (2026-11: a SIDE panel — never an
	 *  overlay over the stage) — toggled with its backing flag. */
	function toggleThreadDrawer(): void {
		dock.showRailPanel("thread");
		dock.threadOpen = dock.railPanel === "thread";
	}

	/** PUT BACK (2026-10-29): the maximized theater covers the app's right
	 * rail, so the restore + copy-link affordances live HERE — copy fires
	 * the shared helper and toasts so the click is never silent. */
	function copyInvite(): void {
		copyInviteUrl(callStore.mode);
		dock.showCallToast("Invite link copied");
	}
</script>

<button
	class="rail-btn restore"
	title="Back to the topic chat"
	aria-label="Back to the topic chat"
	onclick={() => dock.restoreNormalView()}
>
	<span class="ph ph-arrow-u-down-left"></span>
</button>
{#if awayFromMeetingPlace()}
	<!-- BACK TO THE MEETING PLACE (2026-11-06 user ask): the dock follows
	     every route — one accent affordance home when the user navigated
	     away mid-meeting (another topic, a DM, /dashboard). A plain
	     anchor: SvelteKit routes it client-side; middle-click = new tab. -->
	<a
		class="rail-btn back-place"
		href={meetingPlaceUrl() ?? "#"}
		title="Back to the meeting place (Topic / DM)"
		aria-label="Back to the meeting place"
	>
		<span class="ph ph-navigation-arrow"></span>
	</a>
{/if}
<button
	class="rail-btn"
	title="Maximize — next stage"
	aria-label="Maximize — next stage"
	onclick={() => dock.stageUp()}
>
	<span class="ph ph-arrows-out"></span>
</button>
<button
	class="rail-btn"
	title="Copy invite link"
	aria-label="Copy invite link"
	onclick={copyInvite}
>
	<span class="ph ph-copy"></span>
</button>
<button
	class="rail-btn"
	class:active={dock.railPanel === "thread" && dock.threadOpen}
	title={dock.railPanel === "thread" && dock.threadOpen
		? "Hide the meeting thread"
		: "Show the meeting thread"}
	onclick={toggleThreadDrawer}
>
	<span class="ph ph-chat-centered-dots"></span>
</button>
<button
	class="rail-btn"
	class:active={dock.railPanel === "participants" && dock.rosterOpen}
	title="Participants"
	onclick={toggleParticipantsDrawer}
>
	<span class="ph ph-users-three"></span>
	<span class="rail-count">{callStore.participants.length}</span>
</button>
{#if callStore.transcriptionEnabled}
	<button
		class="rail-btn"
		class:active={dock.railPanel === "transcript" && callStore.transcriptPanelOpen}
		class:live={callStore.transcriptLines.length > 0 && !callStore.transcriptFinal}
		title="Live transcript"
		onclick={toggleTranscriptDrawer}
	>
		<!-- text-lines = the transcript DRAWER; the cc glyph stays unique to
		     the transcription opt-in toggle in DockControls (2026-11 dedup) -->
		<span class="ph ph-text-align-left"></span>
	</button>
{/if}
<button
	class="rail-btn"
	class:active={dock.railPanel === "media"}
	class:live={mediaShareStore.isPresenter || !!mediaShareStore.viewerState}
	title="Media share"
	onclick={toggleMediaDrawer}
>
	<span class="ph ph-film-strip"></span>
</button>
<button
	class="rail-btn"
	class:active={dock.railPanel === "calls"}
	title="All live calls"
	onclick={() => dock.showRailPanel("calls")}
>
	<span class="ph ph-phone-call"></span>
</button>
<!-- DOODLES button removed (2026-11 dedup): DockControls' pencil below is
     the same action — a second ✏️ here stacked the identical glyph twice
     in one 52px column. -->
<span class="rail-spacer" aria-hidden="true"></span>
<!-- GROUP DIVIDER: panel drawers above, call controls below -->
<div class="rail-divider" role="separator"></div>
<div class="rail-ctl">
	<DockControls variant="rail" />
</div>
<button
	class="rail-btn rail-leave"
	title="Leave call"
	aria-label="Leave call"
	onclick={() => callStore.leave()}
>
	<span class="ph ph-phone-disconnect"></span>
</button>

<style>
	/* SELF-CONTAINED: the section renders identically inside the CallDock's
	   dock-side OR the app's RightRail — every style it needs is here. */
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

	.rail-btn {
		position: relative;
		display: inline-flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 1px;
		width: 40px;
		height: 40px;
		flex-shrink: 0;
		border-radius: 8px;
		border: 1px solid var(--border-subtle);
		background: var(--bg-highlight);
		color: var(--text-secondary);
		cursor: pointer;
		font-size: 16px;
		padding: 0;
	}

	.rail-btn:hover {
		color: var(--text-primary);
		border-color: var(--border-default);
	}

	.rail-btn.active {
		border-color: var(--accent);
		color: var(--accent);
		background: color-mix(in srgb, var(--accent) 12%, var(--bg-highlight));
	}

	.rail-btn.live {
		animation: crs-glow 1.6s ease-in-out infinite;
		border-color: var(--accent);
		color: var(--accent);
	}

	@keyframes crs-glow {
		0%,
		100% {
			box-shadow: 0 0 0 0 color-mix(in srgb, var(--accent) 55%, transparent);
		}
		50% {
			box-shadow: 0 0 10px 2px color-mix(in srgb, var(--accent) 45%, transparent);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.rail-btn.live {
			animation: none;
		}
	}

	.rail-btn.restore {
		color: #e5484d;
	}

	/* BACK TO THE MEETING PLACE — accent-edged "get me home" affordance
	   (only rendered when the user is away from the meeting place). */
	a.rail-btn.back-place {
		text-decoration: none;
		color: var(--accent);
		border-color: color-mix(in srgb, var(--accent) 45%, var(--border-subtle));
	}

	a.rail-btn.back-place:hover {
		background: color-mix(in srgb, var(--accent) 14%, var(--bg-highlight));
		color: var(--accent);
	}

	.rail-spacer {
		flex: 1 1 auto;
		min-height: 6px;
	}

	.rail-count {
		font-size: 9px;
		font-weight: 700;
		line-height: 1;
	}

	.rail-divider {
		width: 28px;
		height: 1px;
		flex-shrink: 0;
		background: var(--border-default);
		margin: 4px 0;
	}

	.rail-ctl {
		display: flex;
		flex-direction: column;
		align-items: stretch;
	}

	.rail-ctl :global(.call-controls) {
		display: flex;
		flex-direction: column;
		gap: 6px;
	}

	.rail-ctl :global(.ctl-row) {
		flex-direction: column;
		gap: 6px;
	}

	.rail-ctl :global(.leave-ctl) {
		display: none; /* the rail's own leave is canonical */
	}

	.rail-ctl :global(.ctl) {
		flex: 0 0 40px;
		width: 40px;
		height: 40px;
		max-width: 40px;
		font-size: 16px;
		border-radius: 8px;
	}

	.rail-leave {
		margin-top: auto;
		color: var(--danger, #e5484d);
		border-color: color-mix(in srgb, var(--danger, #e5484d) 45%, var(--border-subtle));
	}
</style>
