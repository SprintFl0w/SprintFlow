/**
 * Lobby calls — LiveKit lobby meeting + raid-call state machine extracted
 * from StreamLobby.svelte.
 *
 * A class (NOT exported `let` bindings) so reassignment stays reactive
 * across the module boundary — same pattern as LobbyState. Owns: the
 * click-to-join lobby meeting, the ≥600ms long-press RAID, the "rung"
 * feedback pill and the live-call indicators derived from callStore.
 */
import { alertDialog } from "$lib/services/dialogs.svelte";
import { joinStreamCall, startRaidCall } from "$lib/services/call-join";
import { callStore } from "$lib/services/calls.svelte";

export class LobbyCalls {
	/** Kept live via `$effect(() => (calls.streamId = streamId))` in the
	 *  component — the original handlers closed over the reactive prop. */
	streamId = $state("");
	callStarting = $state(false);
	raidStarting = $state(false);
	raidNotified = $state<number | null>(null);
	raidFeedbackTimer: ReturnType<typeof setTimeout> | null = null;
	holdPending = $state<"voice" | "meeting" | null>(null);
	holdTimer: ReturnType<typeof setTimeout> | null = null;
	raidFired = false;

	constructor(streamId = "") {
		this.streamId = streamId;
		// Calls are optional — buttons only render on configured deployments
		callStore.checkAvailable();
	}

	available = $derived(callStore.available === true);

	room = $derived(`sf-stream-${this.streamId}`);
	// roomLiveCall (not liveCount): the "Ongoing meeting" pill must SURVIVE
	// this tab joining the lobby call — the my-view liveCalls map drops the
	// joined room, which used to hide the indicator exactly while you are
	// in the meeting it describes.
	live = $derived(callStore.roomLiveCall(this.room));
	liveCount = $derived(this.live?.count ?? 0);
	// The room THIS tab is on: the "Ongoing meeting" pill stays, but the
	// button's incoming-call glow is dropped — you answered already.
	own = $derived(callStore.isOwnRoom(this.room));

	async startLobbyCall(mode: "voice" | "meeting") {
		if (this.callStarting || callStore.active) return;
		this.callStarting = true;
		try {
			await joinStreamCall(this.streamId, mode);
		} catch (e: any) {
			console.error("Call join failed:", e);
			void alertDialog({
				title: "Call failed",
				message: e?.message || "Could not start the call",
				tone: "error",
			});
		} finally {
			this.callStarting = false;
		}
	}

	// ── Raid call: ring everyone subscribed to this lobby ──
	// With LiveKit configured the call button behaves normally on click and
	// becomes a raid on LONG PRESS (≥600ms). Without LiveKit the raid button
	// replaces the call button — the ring works with no media server at all.
	async startRaid(mode: "voice" | "meeting") {
		if (this.raidStarting) return;
		this.raidStarting = true;
		try {
			const result = await startRaidCall(this.streamId, mode);
			this.raidNotified = result.notified;
			if (this.raidFeedbackTimer) clearTimeout(this.raidFeedbackTimer);
			this.raidFeedbackTimer = setTimeout(() => (this.raidNotified = null), 4000);
		} catch (e: any) {
			console.error("Raid call failed:", e);
			void alertDialog({
				title: "Raid failed",
				message: e?.message || "Could not start the raid call",
				tone: "error",
			});
		} finally {
			this.raidStarting = false;
		}
	}

	holdStart(mode: "voice" | "meeting") {
		if (this.callStarting || this.raidStarting || callStore.active) return;
		this.raidFired = false;
		this.holdPending = mode;
		this.holdTimer = setTimeout(() => {
			this.holdTimer = null;
			this.holdPending = null;
			this.raidFired = true;
			void this.startRaid(mode);
		}, 600);
	}

	holdEnd() {
		if (this.holdTimer) {
			clearTimeout(this.holdTimer);
			this.holdTimer = null;
			this.holdPending = null;
		}
		// when the hold already fired, the follow-up click is swallowed by raidFired
	}

	callClick(mode: "voice" | "meeting") {
		if (this.raidFired) {
			this.raidFired = false;
			return;
		}
		void this.startLobbyCall(mode);
	}
}
