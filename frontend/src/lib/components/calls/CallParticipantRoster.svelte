<script lang="ts">
	/**
	 * Maximized-roster participant list for CallDock — ONE single-column
	 * list pinned to the RIGHT side of the maximized theater (small 16:9
	 * camera thumb or avatar per row, mic/screen flags via
	 * `CallCameraTile variant="roster"`), collapsible to a slim rail
	 * (» / 👥 N). The old maximized tile grid is gone.
	 *
	 * `open` is bindable so the open/collapsed choice survives
	 * un-maximize → re-maximize within the dock's lifetime.
	 */
	import CallCameraTile from "$lib/components/CallCameraTile.svelte";
	import type { CallParticipant } from "$lib/services/calls.svelte";

	interface Props {
		participants: CallParticipant[];
		/** `true` = full list, `false` = collapsed slim rail. */
		open?: boolean;
	}

	let { participants, open = $bindable(true) }: Props = $props();
</script>

{#if open}
	<div class="dock-roster">
		<div class="roster-head">
			<span class="roster-title">
				<span class="ph ph-users-three"></span>
				Participants ({participants.length})
			</span>
			<button
				class="roster-collapse"
				title="Hide participant list"
				aria-label="Hide participant list"
				onclick={() => (open = false)}
			>»</button>
		</div>
		<div class="roster-list">
			{#each participants as p (p.identity)}
				<CallCameraTile
					variant="roster"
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
	</div>
{:else}
	<button
		class="roster-expand"
		title="Show participant list"
		aria-label="Show participant list"
		onclick={() => (open = true)}
	>
		<span class="ph ph-users-three"></span>
		<span class="roster-expand-count">{participants.length}</span>
	</button>
{/if}

<style>
	/* ── maximized participant roster (single-column list, right) ────── */
	.dock-roster {
		width: 236px;
		flex-shrink: 0;
		display: flex;
		flex-direction: column;
		min-height: 0;
		border-left: 1px solid var(--border-default);
		background: var(--bg-deepest, #0d1117);
	}

	.roster-head {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 9px 10px;
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.roster-title {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 11px;
		font-weight: 600;
		letter-spacing: 0.02em;
		text-transform: uppercase;
		color: var(--text-secondary);
		margin-right: auto;
		min-width: 0;
	}

	.roster-collapse,
	.roster-expand {
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		color: var(--text-secondary);
		cursor: pointer;
		font-size: 13px;
		line-height: 1;
		padding: 4px 8px;
	}

	.roster-collapse:hover,
	.roster-expand:hover {
		color: var(--text-primary);
		border-color: var(--border-default);
	}

	.roster-list {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		display: flex;
		flex-direction: column;
		gap: 6px;
		padding: 8px 10px;
	}

	/* collapsed rail — brings the list back with one click */
	.roster-expand {
		align-self: center;
		margin: auto 10px;
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: 4px;
		padding: 10px 12px;
		font-size: 16px;
	}

	.roster-expand-count {
		font-size: 11px;
		font-weight: 600;
		color: var(--text-tertiary);
	}

  @media (max-width: 767px) {
    .dock-roster { width: 100%; max-height: 30%; }
  }
</style>
