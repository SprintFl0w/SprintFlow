<script lang="ts">
/**
 * Incoming raid call banner — fixed top-center alert shown while a raid
 * ring is active. The ring (sound + banner + desktop popup) works with or
 * without LiveKit: `callsEnabled` decides whether Join connects media or
 * simply opens the stream lobby.
 */
import { callStore } from "$lib/services/calls.svelte";
import { goto } from "$app/navigation";

const raid = $derived(callStore.raid);
let joining = $state(false);

async function join() {
	const current = callStore.raid;
	if (!current || joining) return;
	joining = true;
	callStore.dismissRaid();
	joining = false;
	if (!current.streamId) {
		// DIRECT NUDGE without stream context — nothing to join into;
		// the ring itself was the message (the nudge's own Join offer
		// arrives with a streamId when the card had one).
		return;
	}
	if (!current.callsEnabled) {
		// No LiveKit — the raid was a ring only; take the user to the lobby.
		void goto(`/streams/${current.streamId}`);
		return;
	}
	// Land on the stream layout: its `?call=` invite flow performs the join
	// and the CallDock (mounted there) shows the connected call.
	void goto(`/streams/${current.streamId}?call=${current.mode}`);
}
</script>

{#if raid}
	<div class="raid-banner" role="alert">
		<span class="raid-icon">📢</span>
		<span class="raid-text">
			{#if raid.direct}
				<!-- DIRECT NUDGE (2026-12 profile cards): a ring aimed at YOU
				     alone — "get your attention", no stream wording. -->
				<b>{raid.actorName}</b> is nudging you
				{#if raid.callsEnabled && raid.streamId}— {raid.mode === "voice" ? "a voice call" : "a meeting"} is waiting{/if}
			{:else}
				<b>{raid.actorName}</b> is raid-calling
				{raid.callsEnabled ? `a ${raid.mode === "voice" ? "voice call" : "meeting"}` : "the lobby"}
			{/if}
		</span>
		{#if raid.direct && !raid.streamId}
			<!-- No Join target: acknowledge only. -->
		{:else}
			<button class="raid-join" onclick={join} disabled={joining}>
				{raid.callsEnabled ? (raid.mode === "voice" ? "Join call" : "Join meeting") : "Open lobby"}
			</button>
		{/if}
		<button class="raid-dismiss" onclick={() => callStore.dismissRaid()} title="Dismiss" aria-label="Dismiss raid call">✕</button>
	</div>
{/if}

<style>
	.raid-banner {
		position: fixed;
		top: 14px;
		left: 50%;
		transform: translateX(-50%);
		/* above the TopBar/omni-bar overlays (z-index 400) so the Join
		   button stays clickable while the ring is active */
		z-index: 500;
		box-sizing: border-box;
		width: max-content;
		max-width: calc(100% - 24px);
		display: flex;
		align-items: center;
		gap: 10px;
		padding: 10px 14px;
		border-radius: 10px;
		background: var(--bg-surface);
		border: 1px solid var(--accent);
		box-shadow: 0 8px 30px rgb(0 0 0 / 0.35);
		animation: raid-pulse 1.2s ease-in-out infinite;
	}
	.raid-icon {
		flex-shrink: 0;
		font-size: 18px;
		animation: raid-shake 0.9s ease-in-out infinite;
	}
	.raid-text {
		min-width: 0;
		font-size: 13px;
		color: var(--text-primary);
		overflow-wrap: anywhere;
	}
	.raid-join {
		flex-shrink: 0;
		background: var(--accent);
		color: #fff;
		border: none;
		border-radius: 8px;
		padding: 6px 14px;
		font-size: 13px;
		font-weight: 600;
		cursor: pointer;
		white-space: nowrap;
	}
	.raid-join:hover:not(:disabled) {
		filter: brightness(1.1);
	}
	.raid-join:disabled {
		opacity: 0.6;
		cursor: wait;
	}
	.raid-dismiss {
		flex-shrink: 0;
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 12px;
		padding: 4px;
	}
	.raid-dismiss:hover {
		color: var(--text-primary);
	}
	@keyframes raid-pulse {
		0%,
		100% {
			box-shadow: 0 8px 30px rgb(0 0 0 / 0.35), 0 0 0 0 var(--accent);
		}
		50% {
			box-shadow: 0 8px 30px rgb(0 0 0 / 0.35), 0 0 0 4px color-mix(in srgb, var(--accent) 35%, transparent);
		}
	}
	@keyframes raid-shake {
		0%,
		100% {
			transform: rotate(-8deg);
		}
		50% {
			transform: rotate(8deg);
		}
	}
</style>
