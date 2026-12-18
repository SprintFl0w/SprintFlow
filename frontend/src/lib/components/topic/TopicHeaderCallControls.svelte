<!--
	TopicHeaderCallControls.svelte — the ONE camera button per surface.

	Two variants:
	- "bar" (default): the ACTIONS fragment of the bar cluster (rendered in
	  the bar AND inside the expanded accordion). With LiveKit configured it
	  shows the ongoing-call pill + the topic-meeting camera button; without
	  a media server it becomes the RAIDCALL megaphone (pure SprintFlow ring
	  to every stream participant) with the "N rung" feedback chip.
	- "dm": the DM header's whole right side (`topic-header-right
	  call-actions`) — pill + camera button only; DMs never raid (a raid
	  would ring the shared hidden host stream, not the DM peer).

	Call/live state comes from the shared `TopicHeaderCallState` (call
	starting/raid feedback transients); live-room presence is derived
	directly from `callStore` here.
-->
<script lang="ts">
	import { callStore } from "$lib/services/calls.svelte";
	import { joinTopicCall, startRaidCall } from "$lib/services/call-join";
	import { alertDialog } from "$lib/services/dialogs.svelte";
	import type { Topic } from "$lib/types";
	import type { TopicHeaderCallState } from "./topic-header-state.svelte";

	interface Props {
		topic: Topic;
		call: TopicHeaderCallState;
		variant?: "bar" | "dm";
	}

	let { topic, call, variant = "bar" }: Props = $props();

	// Calls are optional — buttons only render on configured deployments
	callStore.checkAvailable();
	const callsAvailable = $derived(callStore.available === true);

	const topicCallRoom = $derived(`sf-topic-${topic.id}`);
	// roomLiveCall (not liveCount): the pill must SURVIVE this tab joining
	// the call — the my-view liveCalls map drops the joined room, which
	// used to hide "Ongoing meeting" exactly on the topic it belongs to.
	const liveHere = $derived(callStore.roomLiveCall(topicCallRoom));
	const liveCountHere = $derived(liveHere?.count ?? 0);
	// The room THIS tab is on: the "Ongoing meeting" pill stays, but the
	// button's glow (an incoming-call pulse) is dropped — you answered.
	const ownCallHere = $derived(callStore.isOwnRoom(topicCallRoom));

	// ── Host-only call start (2026-12 Education Edition, Phase 2) ──
	// The waiting room: set when this viewer's join was refused (policy
	// 'hosts', not a host, room not live). `call.active` for this room
	// lands in the liveCalls map — the derived flips to the Join affordance
	// WITHOUT auto-joining: the user clicks.
	const waitingHere = $derived(callStore.waitingFor?.scope === "topic" && callStore.waitingFor?.id === topic.id);
	$effect(() => {
		const tid = topic.id;
		// unmount cleanup — a pill pinned to a topic the user left must not
		// survive navigation (also covers topic switches in one stream).
		return () => {
			if (callStore.waitingFor?.scope === "topic" && callStore.waitingFor?.id === tid) {
				callStore.waitingFor = null;
			}
		};
	});

	async function startCall(mode: "voice" | "meeting") {
		if (call.callStarting || callStore.active) return;
		call.callStarting = true;
		try {
			await joinTopicCall(topic.id, mode);
		} catch (e: any) {
			console.error("Call join failed:", e);
			void alertDialog({
				title: "Call failed",
				message: e?.message || "Could not start the call",
				tone: "error",
			});
		} finally {
			call.callStarting = false;
		}
	}

	// ── Raid call fallback (no LiveKit configured) ──
	// Without a media server the camera button becomes a raid: ring everyone
	// subscribed to the topic's stream lobby (pure SprintFlow realtime ring,
	// works with no media server at all). DMs never raid — the ring would
	// reach the whole shared host stream, not the DM peer.
	const raidStreamId = $derived(
		typeof topic.stream === "object" && topic.stream ? topic.stream.id : topic.stream_id,
	);

	async function startRaid() {
		if (call.raidStarting || !raidStreamId) return;
		call.raidStarting = true;
		try {
			const result = await startRaidCall(raidStreamId, "meeting");
			call.raidNotified = result.notified;
			if (call.raidFeedbackTimer) clearTimeout(call.raidFeedbackTimer);
			call.raidFeedbackTimer = setTimeout(() => (call.raidNotified = null), 4000);
		} catch (e: any) {
			console.error("Raid call failed:", e);
			void alertDialog({
				title: "Raid failed",
				message: e?.message || "Could not start the raid call",
				tone: "error",
			});
		} finally {
			call.raidStarting = false;
		}
	}
</script>

{#if variant === "dm"}
  <div class="topic-header-right call-actions" class:live={liveCountHere > 0 && !ownCallHere}>
    {#if liveCountHere > 0}
      <span class="call-live-pill" title="{liveCountHere} in call">● {liveCountHere}</span>
    {/if}
    <button
      class="call-btn meeting"
      title={ownCallHere ? "You're in this meeting" : "Start meeting (mic · camera · screen share)"}
      disabled={call.callStarting || ownCallHere}
      onclick={() => startCall('meeting')}
    ><span class="ph ph-video-camera"></span></button>
  </div>
{:else if callsAvailable}
  <div class="call-actions" class:live={liveCountHere > 0 && !ownCallHere}>
    {#if waitingHere && liveCountHere > 0}
      <!-- the host started the call: flip the pill to a Join affordance
           (deliberately NOT an auto-join — the user clicks) -->
      <span class="waiting-pill can-join" data-testid="waiting-pill-join">
        <span class="waiting-text">The call is live</span>
        <button class="join-btn" disabled={call.callStarting || ownCallHere} onclick={() => startCall('meeting')}>Join</button>
      </span>
    {:else if waitingHere}
      <span class="waiting-pill" data-testid="waiting-pill">
        <i class="ph ph-hourglass-medium"></i>
        <span class="waiting-text">Waiting for the host to start the call…</span>
      </span>
    {:else if liveCountHere > 0}
      <span class="call-live-pill" title="{liveCountHere} in call">
        {liveHere?.mode === 'meeting' ? 'Ongoing meeting' : 'Ongoing call'} · {liveCountHere}
      </span>
    {/if}
    <button
      class="call-btn meeting"
      title={ownCallHere ? "You're in this meeting" : "Start topic meeting (mic · camera · screen share)"}
      disabled={call.callStarting || ownCallHere}
      onclick={() => startCall('meeting')}
    ><span class="ph ph-video-camera"></span></button>
  </div>
{:else if raidStreamId}
  <div class="call-actions">
    {#if call.raidNotified !== null}
      <span class="raid-rung" title="Raid ring sent">🔊 {call.raidNotified} rung</span>
    {/if}
    <button
      class="call-btn raid"
      title="Raid call — ring everyone subscribed to this stream's lobby"
      disabled={call.raidStarting}
      onclick={() => startRaid()}
    ><span class="ph ph-megaphone"></span></button>
  </div>
{/if}

<style>
  /* Same layout contract as TopicHeader's .topic-header-right — the DM
     surface mounts this component AS the header's right side (scoped CSS
     does not cross components, so the rule is duplicated here). */
  .topic-header-right {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-shrink: 1;
    min-width: 0;
    flex-wrap: wrap;
    justify-content: flex-end;
  }

  .call-actions {
    display: flex;
    align-items: center;
    gap: 6px;
  }

  /* Call buttons stay QUIET — same visual weight as the other header
     icons. A call button is not "active" just because calling exists;
     the ongoing-call pill (rendered only while a call is live) is the
     signal. Accent appears on hover, when the user is about to call. */
  .call-btn {
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 8px;
    cursor: pointer;
    color: var(--text-secondary);
    font-size: 14px;
    line-height: 1;
    padding: 4px 8px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    transition: border-color 0.15s, background 0.15s, box-shadow 0.15s;
  }

  .call-btn:hover:not(:disabled) {
    color: var(--accent);
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 10%, transparent);
  }

  .call-btn:disabled {
    opacity: 0.5;
    cursor: wait;
  }

  /* CALL-LIVE case (needed): while a call is actually live in this room,
     the button glows — state signal, not idle decoration. Idle stays quiet. */
  .call-actions.live .call-btn {
    border-color: var(--accent);
    background: color-mix(in srgb, var(--accent) 18%, transparent);
    animation: call-btn-glow 2s ease-in-out infinite;
  }

  @keyframes call-btn-glow {
    0%,
    100% {
      box-shadow: 0 0 6px color-mix(in srgb, var(--accent) 25%, transparent);
    }
    50% {
      box-shadow: 0 0 12px color-mix(in srgb, var(--accent) 55%, transparent);
    }
  }

  .raid-rung {
    font-size: 11px;
    color: var(--text-secondary);
    background: var(--bg-highlight);
    border: 1px solid var(--border-subtle);
    border-radius: 999px;
    padding: 2px 8px;
    white-space: nowrap;
  }

  .call-live-pill {
    color: var(--accent);
    font-size: 11px;
    font-weight: 600;
    background: color-mix(in srgb, var(--accent) 14%, transparent);
    border-radius: 999px;
    padding: 2px 8px;
  }

  /* Host-only call start (2026-12 Phase 2) — the waiting pill. Same
     visual weight as the live pill; the Join affordance is a real button. */
  .waiting-pill {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 11px;
    font-weight: 600;
    color: var(--text-secondary);
    background: var(--bg-highlight);
    border: 1px solid var(--border-subtle);
    border-radius: 999px;
    padding: 2px 8px;
    white-space: nowrap;
  }

  .waiting-pill .ph {
    font-size: 12px;
  }

  .waiting-pill.can-join {
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 14%, transparent);
    border-color: color-mix(in srgb, var(--accent) 40%, transparent);
  }

  .waiting-pill .join-btn {
    background: var(--accent);
    color: #fff;
    border: none;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    padding: 2px 10px;
    cursor: pointer;
  }

  .waiting-pill .join-btn:hover:not(:disabled) {
    filter: brightness(1.08);
  }

  .waiting-pill .join-btn:disabled {
    opacity: 0.5;
    cursor: wait;
  }
</style>
