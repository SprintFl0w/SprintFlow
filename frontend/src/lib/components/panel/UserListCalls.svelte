<script lang="ts">
	/**
	 * Active calls, grouped by stream/topic — the "where do I join?" list
	 * for the right sidebar. Topic calls sit under their stream's name,
	 * the lobby call under the same stream, and DMs together under "Direct
	 * messages". Reactive via callStore's runes state. Join fires from the
	 * click through the shared helper (navigates + retries once).
	 */
	import { callStore, truncateCallLabel } from "$lib/services/calls.svelte";
	import { joinLiveCall } from "$lib/services/call-join";

	const callGroups = $derived(callStore.groupedLiveCalls());
	const activeCallCount = $derived(callStore.liveCallList().length);
</script>

{#if activeCallCount > 0}
	<div class="calls-section">
		<div class="section-title calls-title">
			<span class="ph ph-phone-call calls-title-icon"></span>
			Active calls ({activeCallCount})
		</div>
		{#each callGroups as group (group.key)}
			<div class="call-group">
				<div class="call-group-name" class:dm={group.isDm} title={group.title}>
					{group.isDm ? "✉ Direct messages" : group.title}
				</div>
				{#each group.calls as call (call.room)}
					<button
						class="call-row"
						type="button"
						onclick={() => joinLiveCall(call)}
						title={call.label || undefined}
					>
						<span class="ph ph-phone-call call-row-icon"></span>
						<span class="call-row-text">
							<span class="call-row-name">
								{call.topicId ? (truncateCallLabel(call.label) || "Topic call") : "Lobby call"}
							</span>
							<span class="call-row-meta">
								{call.mode === "meeting" ? "Meeting" : "Voice"}
								· {call.count} {call.count === 1 ? "person" : "people"}
							</span>
						</span>
						<span class="call-row-join">Join →</span>
					</button>
				{/each}
			</div>
		{/each}
	</div>
{/if}

<style>
	.section-title {
		font-size: 9.5px;
		font-weight: 600;
		text-transform: uppercase;
		letter-spacing: 0.4px;
		color: var(--text-tertiary);
		margin: 8px 12px 3px;
	}

	.calls-section {
		padding: 0 12px 8px;
		margin-bottom: 6px;
		border-bottom: 1px solid var(--border-subtle);
	}

	.calls-section .section-title {
		display: flex;
		align-items: center;
		gap: 5px;
		color: var(--accent);
		margin: 6px 0 4px;
	}

	.calls-title-icon {
		font-size: 11px;
		animation: call-row-blink 1.3s ease-in-out infinite;
	}

	.call-group {
		margin-bottom: 5px;
	}

	.call-group-name {
		font-size: 10px;
		font-weight: 700;
		color: var(--text-secondary);
		padding: 2px 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.call-group-name.dm {
		color: var(--accent);
	}

	.call-row {
		display: flex;
		align-items: center;
		gap: 7px;
		width: 100%;
		padding: 5px 7px;
		margin: 2px 0;
		background: var(--bg-surface);
		border: 1px solid transparent;
		border-radius: 6px;
		cursor: pointer;
		text-align: left;
		font-family: inherit;
		transition:
			background 0.15s,
			border-color 0.15s;
	}

	.call-row:hover {
		background: var(--bg-elevated);
		border-color: var(--accent);
	}

	/* Keyboard-driven join: j/k in the right focus-zone focuses rows */
	.call-row:focus {
		background: var(--bg-elevated);
		border-color: var(--accent);
		outline: 1px solid var(--accent);
	}

	.call-row-icon {
		color: var(--accent);
		font-size: 13px;
		flex-shrink: 0;
		animation: call-row-blink 1.3s ease-in-out infinite;
	}

	.call-row-text {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 0;
	}

	.call-row-name {
		font-size: 11.5px;
		font-weight: 600;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.call-row-meta {
		font-size: 10px;
		color: var(--text-secondary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.call-row-join {
		font-size: 10px;
		font-weight: 600;
		color: var(--accent);
		flex-shrink: 0;
	}

	@keyframes call-row-blink {
		0%,
		100% {
			opacity: 1;
		}
		50% {
			opacity: 0.45;
		}
	}
</style>
