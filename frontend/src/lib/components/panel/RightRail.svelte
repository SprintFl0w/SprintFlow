<!--
	RightRail — the right sidebars' docked rail (Settings → Appearance:
	compact / minimal). In those densities the right panel columns collapse
	into this slim strip so the chat keeps its width; the buttons toggle
	the panels in place (they open next to the rail, rail stays as the
	switch strip). Expert never renders it — today's chrome is untouched.

	Desktop-only: phones (≤767px) ignore the density modes entirely and
	keep their own drawer layout (matches ui-modes.css's contract).
-->
<script lang="ts">
	import { desktopUiMode } from "$lib/utils/ui-mode.svelte";
	import { callStore } from "$lib/services/calls.svelte";
	import CallRailSection from "$lib/components/calls/CallRailSection.svelte";
	import { dock } from "$lib/components/calls/dock-state.svelte";

	interface Props {
		/** TopicDetailsPanel visibility (drives the active state). */
		detailOpen: boolean;
		onToggleDetails: () => void;
		/** The tabbed right dock (Topic | Users | Activities) visibility. */
		dockOpen: boolean;
		onToggleDock: () => void;
	}

	let { detailOpen, onToggleDetails, dockOpen, onToggleDock }: Props = $props();

	const railVisible = $derived($desktopUiMode !== "expert");
	/** ONE SIDEBAR (2026-10-29 user spec): while a call is live the call's
	 * icon column renders HERE (grouped below the panel buttons) and the
	 * CallDock's own rail stands down. */
	const callLive = $derived(callStore.active || callStore.connecting);
	/** The DEFAULT view keeps the call dock AS USUAL (its own control rows
	 * inside the panel, docked into the user sidebar) — the rail section
	 * stands down there and serves the stage views only. */
	const callSectionVisible = $derived(callLive && dock.viewStage !== "chat");
</script>

{#if railVisible}
	<aside class="right-rail" data-testid="right-rail">
		<button
			class="rail-btn"
			class:active={detailOpen}
			onclick={onToggleDetails}
			title="Topic details"
			aria-label="Toggle topic details"
			aria-pressed={detailOpen}
		>
			<i class="ph ph-info"></i>
		</button>
		<button
			class="rail-btn"
			class:active={dockOpen}
			onclick={onToggleDock}
			title="Panel dock — topic, members, activity"
			aria-label="Toggle panel dock"
			aria-pressed={dockOpen}
		>
			<i class="ph ph-users-three"></i>
		</button>
		{#if callSectionVisible}
			<div class="rail-divider" role="separator"></div>
			<!-- THE CALL GROUP: restore · stage-up · copy-link · thread ·
			     participants · transcript · media · calls · doodles |
			     controls | leave (the maximized theater covers this rail,
			     so CallDock renders its own copy of the group inside the
			     overlay) -->
			<CallRailSection />
		{/if}
	</aside>
{/if}

<style>
	.rail-divider {
		width: 28px;
		height: 1px;
		flex-shrink: 0;
		background: var(--border-default);
		margin: 4px 0;
	}

	.right-rail {
		width: 52px;
		flex-shrink: 0;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 6px;
		padding: 10px 0;
		background: var(--bg-elevated);
		border-left: 1px solid var(--border-subtle);
	}

	.rail-btn {
		width: 32px;
		height: 32px;
		display: grid;
		place-items: center;
		background: transparent;
		border: 1px solid transparent;
		border-radius: 8px;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 16px;
		line-height: 1;
		transition: color 0.15s, background 0.15s, border-color 0.15s;
	}

	.rail-btn:hover {
		color: var(--text-primary);
		background: var(--bg-highlight);
	}

	.rail-btn.active {
		color: var(--accent);
		border-color: var(--border-subtle);
		background: var(--bg-highlight);
	}

	@media (max-width: 767px) {
		.right-rail {
			display: none;
		}
	}
</style>
