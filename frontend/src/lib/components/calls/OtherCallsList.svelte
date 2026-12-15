<script lang="ts">
	/**
	 * The dock's multi-call list (`.other-calls`): EVERY live call, nested
	 * stream → topic rows (lobby row under its stream, DMs under "Direct
	 * messages") with mode · participant meta, a Join button per row, and
	 * the call timer beside "ACTIVE CALLS (n)".
	 *
	 * Superusers may widen the list to EVERY live room on the server
	 * (`GET /api/calls/active?view=all` — the 👑 All toggle; non-superusers
	 * are silently clamped to their own scoped list). Per-row End carries
	 * the same TWO-STAGE confirm as the dock's End-for-all button.
	 */
	import { callStore, type LiveCall } from "$lib/services/calls.svelte";
	import { endCall, joinLiveCall, setAllCallsScope } from "$lib/services/call-join";
	import { getSessionUser } from "$lib/services/session";
	import { dockRowName } from "./dock-helpers";
	import { TwoStageArm } from "./dock-state.svelte";

	const isSuperuser = getSessionUser()?.isSuperuser === true;

	// all-view: the oversight list must ALWAYS show the room this tab
	// is on, flagged "You're here" — synthesized from first-hand state
	// so no media-list lag or missed reconcile can drop it. (my-view
	// skips it: the dock itself IS the current call.)
	const dockCalls = $derived.by(() => {
		const base = callStore.allScope ? callStore.unionCallList() : callStore.liveCallList();
		const cur = callStore.room;
		if (
			callStore.allScope &&
			(callStore.active || callStore.connecting) &&
			cur &&
			!base.some((c) => c.room === cur)
		) {
			return [...base, callStore.currentCallRow()];
		}
		return base;
	});
	const dockGroups = $derived(callStore.groupedLiveCalls(dockCalls));

	function switchToCall(call: LiveCall): void {
		// joining another room hangs up the current one first (one media
		// session per tab) — this is a SWITCH, not a second audio channel
		void joinLiveCall(call);
	}

	// oversight-row end (superuser) — two-stage confirm, per room
	let armedEndRoom = $state<string | null>(null);
	const endRoomArm = new TwoStageArm(3_000, () => (armedEndRoom = null));
	function onRowEndClick(call: LiveCall): void {
		if (armedEndRoom !== call.room) {
			armedEndRoom = call.room;
			endRoomArm.arm();
			return;
		}
		endRoomArm.disarm();
		armedEndRoom = null;
		void endCall({ topicId: call.topicId, streamId: call.streamId });
	}
</script>

<div class="other-calls">
	<div class="oc-head">
		<span class="oc-title">
			<span class="ph ph-phone-call"></span>
			Active calls ({dockCalls.length})
		</span>
		<!-- call timer lives HERE (beside Active calls) — the controls
		     row stays icon-only and short -->
		<span class="call-timer">{callStore.elapsedLabel}</span>
		{#if isSuperuser}
			<button
				class="oc-scope-toggle"
				class:on={callStore.allScope}
				onclick={() => setAllCallsScope(!callStore.allScope)}
				title={
					callStore.allScope
						? "Showing every live call on the server — click to show only calls you can join"
						: "Superuser: show every live call on the server (DM peers stay anonymous)"
				}
			>
				👑 All
			</button>
		{/if}
	</div>
	{#if dockGroups.length === 0}
		<div class="oc-empty">No other calls live right now</div>
	{:else}
		<div class="oc-groups">
			{#each dockGroups as group (group.key)}
				<div class="oc-group">
					<div
						class="oc-group-name"
						class:dm={group.isDm}
						title={group.isDm ? "Direct-message calls" : group.title}
					>
						{group.isDm ? "✉ Direct messages" : group.title}
					</div>
					{#each group.calls as call (call.room)}
						<div class="oc-row" class:current={call.room === callStore.room}>
							<span
								class="oc-row-icon ph {call.mode === 'meeting' ? 'ph-video-camera' : 'ph-phone-call'}"
							></span>
							<span class="oc-row-text">
								<span class="oc-row-name" title={call.label || undefined}>{dockRowName(call)}</span>
								<span class="oc-row-meta">
									{call.mode === "meeting" ? "Meeting" : "Voice"} ·
									{call.count} {call.count === 1 ? "person" : "people"}
								</span>
							</span>
							{#if call.room === callStore.room}
								<span class="oc-current-pill">You're here</span>
							{:else}
								<button
									class="oc-join"
									onclick={() => switchToCall(call)}
									title={
										callStore.active
											? `Leave this call and join ${dockRowName(call)}`
											: `Join ${dockRowName(call)}`
									}
								>
									Join →
								</button>
							{/if}
							{#if isSuperuser && !(callStore.active && call.room === callStore.room)}
								<button
									class="oc-end"
									class:armed={armedEndRoom === call.room}
									onclick={() => onRowEndClick(call)}
									title={
										armedEndRoom === call.room
											? "Click again to END this call for everyone"
											: "End this call for everyone (admin)"
									}
								>
									{armedEndRoom === call.room ? "Sure?" : "End"}
								</button>
							{/if}
						</div>
					{/each}
				</div>
			{/each}
		</div>
	{/if}
</div>

<style>
	.other-calls {
		/* shrinkable + internally scrollable: without min-height:0 the
		   automatic content minimum pushed .call-controls out of the fixed
		   dock (controls "snipped" off the bottom whenever several calls
		   were live / the transcript panel was open) */
		flex-shrink: 1;
		min-height: 0;
		max-height: 38%;
		overflow-y: auto;
		border-top: 1px solid var(--border-subtle);
		padding-top: 8px;
		margin-bottom: 8px;
	}

	.oc-head {
		display: flex;
		align-items: center;
		gap: 6px;
		margin-bottom: 6px;
	}

	.oc-title {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 10.5px;
		font-weight: 600;
		letter-spacing: 0.02em;
		color: var(--text-secondary);
		text-transform: uppercase;
		margin-right: auto;
		min-width: 0;
	}

	.oc-title .ph {
		font-size: 12px;
	}

	.oc-scope-toggle {
		flex-shrink: 0;
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		color: var(--text-tertiary);
		font-size: 10px;
		font-weight: 600;
		padding: 2px 8px;
		cursor: pointer;
	}

	.oc-scope-toggle:hover {
		color: var(--text-primary);
		border-color: var(--border-default);
	}

	.oc-scope-toggle.on {
		color: var(--accent);
		border-color: var(--accent);
		background: color-mix(in srgb, var(--accent) 12%, transparent);
	}

	.oc-empty {
		font-size: 11px;
		color: var(--text-tertiary);
		padding: 4px 2px 2px;
	}

	.oc-groups {
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	.oc-group-name {
		font-size: 10px;
		font-weight: 600;
		color: var(--text-tertiary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		margin-bottom: 3px;
	}

	.oc-group-name.dm {
		color: var(--accent);
	}

	.oc-row {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 4px 6px;
		border-radius: 8px;
	}

	.oc-row:hover {
		background: var(--bg-highlight);
	}

	.oc-row.current {
		background: color-mix(in srgb, var(--accent) 10%, transparent);
	}

	.oc-row-icon {
		flex-shrink: 0;
		font-size: 13px;
		color: var(--text-secondary);
	}

	.oc-row.current .oc-row-icon {
		color: var(--accent);
	}

	.oc-row-text {
		min-width: 0;
		flex: 1;
		display: flex;
		flex-direction: column;
		gap: 1px;
	}

	.oc-row-name {
		font-size: 11.5px;
		font-weight: 500;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.oc-row-meta {
		font-size: 10px;
		color: var(--text-tertiary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.oc-join {
		flex-shrink: 0;
		background: none;
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		color: var(--accent);
		font-size: 10.5px;
		font-weight: 600;
		padding: 3px 8px;
		cursor: pointer;
		white-space: nowrap;
	}

	.oc-join:hover {
		background: color-mix(in srgb, var(--accent) 14%, transparent);
		border-color: var(--accent);
	}

	.oc-current-pill {
		flex-shrink: 0;
		font-size: 9.5px;
		font-weight: 600;
		color: var(--accent);
		background: color-mix(in srgb, var(--accent) 14%, transparent);
		border-radius: 8px;
		padding: 2px 7px;
		white-space: nowrap;
	}

	.call-timer {
		/* sits in the .oc-head (beside "Active calls") — tabular numerals so
		   the ticking width doesn't wiggle the 👑 toggle next to it */
		flex-shrink: 0;
		font-size: 10.5px;
		color: var(--text-tertiary);
		font-variant-numeric: tabular-nums;
	}

	/* per-row End (superuser oversight list) */
	.oc-end {
		flex-shrink: 0;
		background: none;
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		color: var(--text-tertiary);
		font-size: 10px;
		font-weight: 600;
		padding: 3px 7px;
		cursor: pointer;
		white-space: nowrap;
	}

	.oc-end:hover {
		color: #f43f5e;
		border-color: rgba(244, 63, 94, 0.5);
	}

	.oc-end.armed {
		background: #f43f5e;
		border-color: #f43f5e;
		color: #fff;
	}
</style>
