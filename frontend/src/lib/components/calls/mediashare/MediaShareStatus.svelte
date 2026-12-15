<!--
	MediaShareStatus — viewer-facing strip for in-call media share:
	"🎬 {presenter} is streaming {name} · 01:23". Renders NOTHING when
	there is no live state; clears on the presenter's `stopped` packet or
	call teardown (engine reset).

	════════ MOUNT — for the lead (they own the wiring files) ════════

	CallDock.svelte — inside `.dock-main`, directly AFTER
	`<OtherCallsList />` (next to the MediaSharePanel mount) and BEFORE
	`<DockControls />`:

	  {#if !mediaShareStore.isPresenter && mediaShareStore.viewerState}
	    <MediaShareStatus />
	  {/if}

	(import { mediaShareStore } from "$lib/services/calls/media-share.svelte")
	Reception itself needs NO wiring — the engine's module-level
	$effect.root attaches the DataReceived listener on every call join.
-->
<script lang="ts">
	/**
	 * MediaShareStatus — one-line strip telling non-presenters what is
	 * being streamed right now (presenter, file name, clock, paused flag).
	 * Phosphor `ph-broadcast` + the 🎬 vocabulary from the spec text.
	 */
	import { mediaShareStore } from "$lib/services/calls/media-share.svelte";
	import { formatMediaTime } from "$lib/services/calls/media-share-protocol";
	import { nameOf } from "$lib/services/calls/state.svelte";
</script>

{#if mediaShareStore.viewerState}
	<div class="ms-strip" role="status">
		<span class="ph ph-broadcast" aria-hidden="true"></span>
		<span class="ms-strip-text">
			🎬 {nameOf({ identity: mediaShareStore.viewerState.presenterIdentity })} is streaming
			<span class="ms-strip-name">{mediaShareStore.viewerState.name}</span>
			· {mediaShareStore.viewerState.mediaKind === "pdf" && mediaShareStore.viewerState.page
				? `page ${mediaShareStore.viewerState.page}/${mediaShareStore.viewerState.numPages ?? "?"}${mediaShareStore.viewerState.zoom && mediaShareStore.viewerState.zoom > 1 ? ` · ${Math.round(mediaShareStore.viewerState.zoom * 100)}%` : ""}`
				: formatMediaTime(mediaShareStore.viewerState.t)}{mediaShareStore.viewerState.playing
				? ""
				: " (paused)"}
		</span>
	</div>
{/if}

<style>
	/* Dock surface → OPAQUE (same contract as the panel). 11–13px type. */
	.ms-strip {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 6px 10px;
		border: 1px solid color-mix(in srgb, var(--accent) 35%, var(--border-subtle));
		border-radius: 10px;
		background: rgb(from var(--bg-surface) r g b / 1);
		color: var(--text-primary);
		font-size: 11px;
		min-width: 0;
	}
	.ms-strip .ph {
		flex-shrink: 0;
		font-size: 13px;
		color: var(--accent);
		animation: ms-pulse 1.6s ease-in-out infinite;
	}
	.ms-strip-text {
		min-width: 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.ms-strip-name {
		font-weight: 700;
	}
	@media (max-width: 767px) {
		.ms-strip-text { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
	}

	@keyframes ms-pulse {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.45;
		}
	}
</style>
