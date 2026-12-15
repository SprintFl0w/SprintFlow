<script lang="ts">
	/**
	 * One participant tile in the call dock.
	 *
	 * Audio-only participants render as compact pills (avatar + name).
	 * Participants with a live camera render as a real 16:9 video card:
	 * `object-fit: contain` inside an aspect-ratio box so the FULL camera
	 * view is always visible — the old cover-cropped strip cut everything
	 * but a thin "top of the head" band out of the frame.
	 */
	import { callStore } from "$lib/services/calls.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import type { RemoteTrack } from "livekit-client";

	type Props = {
		identity: string;
		name: string;
		/** Uploaded avatar (from the join token's metadata). */
		avatarUrl?: string | null;
		isLocal?: boolean;
		isSpeaking?: boolean;
		micMuted?: boolean;
		sharingScreen?: boolean;
		/** `roster` = one row of the maximized dock's right-side participant
		 * list (small camera thumb or avatar + name), instead of a tile.
		 * `stage` = a proper 16:9 MEETING-STAGE card (video or a centered
		 * avatar card for audio-only) — never the dock's audio pill. */
		variant?: "tile" | "roster" | "stage";
	};

	let {
		identity,
		name,
		avatarUrl = null,
		isLocal = false,
		isSpeaking = false,
		micMuted = false,
		sharingScreen = false,
		variant = "tile",
	}: Props = $props();

	let videoEl = $state<HTMLVideoElement | null>(null);
	const track = $derived<RemoteTrack | undefined>(callStore.cameraTracks[identity]);
	/* LiveKit identities are minted as `user-<uuid>` (backend join tokens) —
	   unwrap for the per-user avatar hue; non-user identities degrade to a
	   name-derived deterministic color inside UserAvatar. */
	const userColorKey = $derived(identity.startsWith("user-") ? identity.slice("user-".length) : null);

	$effect(() => {
		if (track && videoEl) {
			callStore.attachTrack(track, videoEl);
		}
	});
</script>

{#if variant === "roster"}
	<!-- ── maximized roster row: thumb/avatar + name + state flags ── -->
	<div class="roster-row" class:speaking={isSpeaking}>
		{#if track}
			<span class="roster-thumb">
				<span class="roster-initial backdrop">{name.slice(0, 1).toUpperCase()}</span>
				<video bind:this={videoEl} autoplay playsinline muted={isLocal} class="roster-video"></video>
			</span>
		{:else}
			<UserAvatar name={name} avatarUrl={avatarUrl} size={26} colorKey={userColorKey} />
		{/if}
		<span class="roster-name" title={name}>{name}</span>
		<span class="roster-flags">
			{#if sharingScreen}<span class="ph ph-monitor" title="Sharing screen"></span>{/if}
			{#if micMuted}<span class="ph ph-microphone-slash muted" title="Muted"></span>{/if}
		</span>
	</div>
{:else if variant === "stage"}
	<!-- ── MEETING-STAGE card (2026-10-29): a real 16:9 tile for EVERYONE —
	     camera video or a centered avatar card. The dock's audio pill
	     looked absurd in a grid. -->
	<div class="stage-tile" class:speaking={isSpeaking}>
		<div class="stage-media">
			{#if track}
				<span class="stage-avatar backdrop">{name.slice(0, 1).toUpperCase()}</span>
				<video bind:this={videoEl} autoplay playsinline muted={isLocal} class="stage-video"></video>
			{:else}
				<div class="stage-audio">
					<UserAvatar name={name} avatarUrl={avatarUrl} size={56} colorKey={userColorKey} />
				</div>
			{/if}
			<span class="stage-flags">
				{#if sharingScreen}<span class="ph ph-monitor" title="Sharing screen"></span>{/if}
				{#if micMuted}<span class="ph ph-microphone-slash stage-muted" title="Muted"></span>{/if}
			</span>
		</div>
		<span class="stage-name">{name}{#if isLocal}{" "}(you){/if}</span>
	</div>
{:else}
	<div class="tile" class:speaking={isSpeaking}>
		<UserAvatar name={name} avatarUrl={avatarUrl} size={22} colorKey={userColorKey} />
		<span class="tile-name">{name}</span>
		{#if micMuted}<span class="tile-flag muted">🔇</span>{/if}
		{#if sharingScreen}<span class="tile-flag">🖥</span>{/if}
	</div>
{/if}

<style>
	/* ── maximized roster row ─────────────────────────────────────────── */
	.roster-row {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 5px 7px;
		border-radius: 9px;
		background: var(--bg-highlight);
		border: 1px solid transparent;
		min-width: 0;
	}

	.roster-row.speaking {
		border-color: #22c55e;
	}

	.roster-initial {
		width: 26px;
		height: 26px;
		border-radius: 50%;
		background: var(--accent);
		color: #fff;
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 12px;
		font-weight: 600;
		flex-shrink: 0;
	}

	.roster-initial.backdrop {
		position: absolute;
		left: 50%;
		top: 50%;
		transform: translate(-50%, -50%);
		opacity: 0.35;
		z-index: 0;
	}

	.roster-thumb {
		position: relative;
		width: 58px;
		aspect-ratio: 16 / 9;
		border-radius: 7px;
		background: #000;
		overflow: hidden;
		flex-shrink: 0;
	}

	.roster-video {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		object-fit: contain;
		z-index: 1;
	}

	.roster-name {
		flex: 1;
		min-width: 0;
		font-size: 11.5px;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.roster-flags {
		display: flex;
		align-items: center;
		gap: 3px;
		font-size: 12px;
		flex-shrink: 0;
	}

	.roster-flags .muted {
		color: #f43f5e;
	}

	/* ── audio-only pill ────────────────────────────────────────────── */
	.tile {
		position: relative;
		display: flex;
		align-items: center;
		gap: 6px;
		background: var(--bg-highlight);
		border: 1px solid transparent;
		border-radius: 999px;
		padding: 3px 10px 3px 4px;
		font-size: 12px;
		color: var(--text-secondary);
		flex-shrink: 0;
		overflow: hidden;
	}

	/* ── MEETING-STAGE card (16:9, uniform, bordered) ────────────────── */
	.stage-tile {
		position: relative;
		width: 100%;
		aspect-ratio: 16 / 9;
		background: #0d1017;
		border: 1px solid var(--border-subtle);
		border-radius: 12px;
		overflow: hidden;
	}

	.stage-tile.speaking {
		border-color: #22c55e;
		box-shadow: 0 0 0 1px #22c55e;
	}
	.stage-media { display: contents; }

	.stage-video {
		position: absolute;
		inset: 0;
		width: 100%;
		height: 100%;
		object-fit: cover;
		z-index: 1;
	}

	.stage-avatar.backdrop {
		position: absolute;
		left: 50%;
		top: 50%;
		transform: translate(-50%, -50%);
		z-index: 0;
		width: 56px;
		height: 56px;
		border-radius: 50%;
		background: var(--accent);
		color: #fff;
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 20px;
		font-weight: 600;
	}

	.stage-audio {
		position: absolute;
		inset: 0;
		display: flex;
		align-items: center;
		justify-content: center;
	}

	.stage-name {
		position: absolute;
		left: 10px;
		bottom: 8px;
		z-index: 2;
		font-size: 11px;
		font-weight: 600;
		color: #fff;
		background: rgba(0, 0, 0, 0.45);
		padding: 2px 8px;
		border-radius: 6px;
		max-width: calc(100% - 20px);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.stage-flags {
		position: absolute;
		right: 8px;
		top: 8px;
		z-index: 2;
		display: flex;
		gap: 6px;
		font-size: 13px;
		color: #fff;
	}

	.stage-flags .stage-muted {
		color: #f43f5e;
	}


	.tile.speaking {
		border-color: #22c55e;
	}




	.tile-name {
		max-width: 150px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	/* overlay name on camera cards */

	.tile-flag {
		font-size: 11px;
	}

	/* overlay flags on camera cards */

	.tile-flag.muted {
		opacity: 0.85;
	}

	@media (max-width: 767px) {
		.stage-tile { aspect-ratio: auto; }
		.stage-media { display: block; position: relative; width: 100%; aspect-ratio: 16 / 9; }
		.stage-name { position: static; display: block; max-width: none; border-radius: 0; }
		.roster-name, .tile-name, .stage-name {
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}
	}
</style>
