<!--
	CallMaximizedView — the maximized meeting's stage layer: the
	active-speaker fill (when nothing is on the video stage). The
	MEETING THREAD is NOT here anymore (2026-11 user ask): it is a SIDE
	RAIL DRAWER now (CallThreadDrawer inside CallDock's `.rail-panel`
	column) — it squeezes the stage instead of floating over it.
	Mounted inside CallDock's `.theater-main` (position:relative), which
	it anchors to.

	════════ MOUNT — for CallDock.svelte (the lead owns that file) ════════

	Inside `.theater-main`:

		<CallMaximizedView />

	The participant roster + dock chrome live in the dock's `.dock-side`
	(right sidebar) — this layer ONLY owns the stage fill.

	Behaviour:
	- Screen share / media track on stage → the video keeps 100% of the
	  theater (the stage-fill layer yields).
	- Nothing on stage → the stage system (grid / speaker) fills the
	  theater behind the rail.
-->
<script lang="ts">
	import { callStore } from "$lib/services/calls.svelte";
	import { doodleStore } from "$lib/services/calls/doodles.svelte";
	import { dock } from "./dock-state.svelte";
	import MeetingStage from "./MeetingStage.svelte";
	import CallThreadPeek from "./CallThreadPeek.svelte";

	interface Props {
		/** Show the active-speaker stage fill (auto-off under a video). */
		showStage?: boolean;
	}

	let { showStage = true }: Props = $props();

	/* A screen track (share OR shared media) owns the stage video. */
	const stageful = $derived(!!callStore.screenTrack);
</script>

<div class="mv-layer">
	{#if showStage && !stageful && !doodleStore.boardLive}
		<!-- DATA-ONLY BOARD (2026-10-28): the opaque speaker fill covered
		     the whiteboard at z-7 — never render it while a board owns
		     the stage. -->
		<div class="mv-stage-fill">
			<!-- STAGE SYSTEM (2026-10-29): grid (all users) / speaker
			     toggle lives inside MeetingStage -->
			<MeetingStage />
		</div>
	{/if}

	{#if !dock.threadOpen}
		<!-- ── LAST-MESSAGE FLOATING BAR (2026-11-06 user ask): while the
		     thread drawer is closed the stage previews the thread's last
		     message; one click opens the drawer. ── -->
		<CallThreadPeek dropped={stageful} />
	{/if}
</div>

<style>
	/* The stage layer — anchors to `.theater-main` (position:relative).
	   pointer-transparent; only the stage fill takes input. z 7 = above
	   the stage's doodle overlay (6). */
	.mv-layer {
		position: absolute;
		inset: 0;
		z-index: 7;
		pointer-events: none;
	}

	/* ── Speaker stage fill (nothing on the video stage) — opaque ── */
	.mv-stage-fill {
		position: absolute;
		inset: 0;
		pointer-events: auto;
		display: flex;
		align-items: stretch;
		justify-content: stretch;
		overflow: hidden;
		background: rgb(from var(--bg-surface) r g b / 1);
	}
</style>
