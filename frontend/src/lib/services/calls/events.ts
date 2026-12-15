/**
 * Realtime event handlers for the call store — `call.active`, `call.raid`,
 * `transcript.appended`, `transcription.toggled` and the ring/banner UX
 * around them. Handlers take the `CallStore` instance (type-only import);
 * the `$state` fields live in ./state.svelte.ts.
 */
import {
	startRaidRingtone,
	stopRaidRingtone,
	startIncomingCallRingtone,
	stopIncomingCallRingtone,
} from "$lib/utils/sound";
import { getSessionUserId } from "$lib/services/session";
import { subscribedStreamIds } from "$lib/services/subscribed-streams";
import { get } from "svelte/store";
import { RAID_TIMEOUT_MS } from "./state.svelte";
import type {
	CallMode,
	LiveCall,
	IncomingRaid,
	TranscriptLine,
	CallStore,
} from "./state.svelte";

export function handleCallActive(store: CallStore, data: {
		room?: string;
		mode?: string;
		actor_id?: string;
		actor_name?: string;
		direct?: boolean;
		label?: string;
		topic_id?: string;
		stream_id?: string;
		stream_name?: string;
		is_dm?: boolean;
		/** "Meeting started" message id in the place's channel (2026-11
		 * meeting overhaul) — both wire casings accepted; the join
		 * response stays authoritative for the joining user. */
		meeting_message_id?: string;
		meetingMessageId?: string;
	}): void {
		if (!data.room) return;
		// a fresh call.active is authoritative — the room is live again
		// (re-call after an end), so lift any end tombstone
		store.endedAt.delete(data.room);
		// Meeting thread anchor: seed the maximized compose's default
		// `>>ref` target when the event is for the room this tab is on.
		// Both wire casings — the DTO has flipped before (see call-join.ts).
		const meetingId = data.meeting_message_id ?? data.meetingMessageId;
		if (meetingId && data.room === store.room) {
			store.meetingMessageId = String(meetingId);
		}
		// Ring only for a call we are SEEING for the first time: a room
		// already in the live map means someone JOINED an ongoing call —
		// badge state only (markLive below), never another ring.
		const wasLive = data.room in store.liveCalls;
		store.markLive(
			data.room,
			1,
			data.mode ?? "voice",
			data.topic_id ?? undefined,
			data.stream_id ?? undefined,
			data.label ?? undefined,
			data.stream_name ?? undefined,
			data.is_dm === true,
		);
		if (data.actor_id && data.actor_id === getSessionUserId()) return; // own call
		// The user LEFT this room deliberately (Leave button / call switch):
		// they opted out of the call — the glow above stays as the rejoin
		// affordance, but no ring for them while it runs on. Cleared on
		// rejoin and when the room ends (a later call rings like new).
		if (store.hasLeftRoom(data.room)) return;
		if (store.cuesMuted()) return; // already on a call / mid-switch
		if (wasLive) return; // ongoing call — someone joined, not a new ring
		const lastRung = store.rungAt.get(data.room) ?? 0;
		if (Date.now() - lastRung < 30_000) return; // already rung for this room
		// every member rings — same rule for DMs, topics and lobbies
		store.rungAt.set(data.room, Date.now());
		store.clearIncomingRing();
		startIncomingCallRingtone();
		store.incomingStopTimer = setTimeout(() => {
			store.incomingStopTimer = null;
			stopIncomingCallRingtone();
		}, 15_000);
		// The desktop popup for this ring is raised by call-join.ts
		// (showIncomingCallDesktopAlert — deduped, family-gated, forced).
		// Do NOT pop here too: call-join listens to the same event and a
		// second popup would double-show with a different OS tag.
	}

	// ── raid call ─────────────────────────────────────────────────────────

	/**
	 * React to a `call.raid` realtime event: ring, banner, desktop popup.
	 * The initiator's own tabs ignore the event (actor match); raids are
	 * stream-scoped so they arrive on the subscribed `stream:{id}` channels
	 * wherever the user is in the app.
	 */
export function handleRaidEvent(store: CallStore, data: {
		stream_id?: string;
		actor_id?: string;
		actor_name?: string;
		mode?: string;
		calls_enabled?: boolean;
		/** DIRECT NUDGE (2026-12 profile cards): arrives on the TARGET's
		 * personal `user:{id}` channel with `direct: true` + `target_id`. */
		direct?: boolean;
		target_id?: string;
		room?: string | null;
	}): void {
		if (data.direct) {
			// A direct nudge: only the target reacts, stream_id is optional.
			if (!data.target_id || data.target_id !== getSessionUserId()) return;
			if (!data.actor_id) return;
		} else if (!data.stream_id) {
			return;
		}
		if (data.actor_id && data.actor_id === getSessionUserId()) return; // own raid
		stopRaidRingtone();
		store.raid = {
			streamId: data.stream_id ?? "",
			actorId: data.actor_id ?? "",
			actorName: data.actor_name || "Someone",
			mode: data.mode === "meeting" ? "meeting" : "voice",
			callsEnabled: data.calls_enabled === true,
			receivedAt: Date.now(),
			direct: data.direct === true,
			room: data.room ?? null,
		};
		// A user who joined a call gets the banner (they may still want to
		// switch) but NOT another ringtone — and no desktop notification
		// either ("notifications stop once you answered"). The raid desktop
		// popup is raised by call-join.ts (showIncomingCallDesktopAlert,
		// deduped + family-gated + forced) — exactly one popup per raid.
		const cuesMuted = store.cuesMuted();
		if (!cuesMuted) startRaidRingtone();
		if (store.raidTimer) clearTimeout(store.raidTimer);
		store.raidTimer = setTimeout(() => store.dismissRaid(), RAID_TIMEOUT_MS);
	}

	/** Stop ringing and clear the banner. */
export function dismissRaid(store: CallStore): void {
		stopRaidRingtone();
		if (store.raidTimer) {
			clearTimeout(store.raidTimer);
			store.raidTimer = null;
		}
		store.raid = null;
	}

	/**
	 * Ring for ongoing calls found by the BOOT hydration — the tab was
	 * closed (or refreshed) while a call was running, so no `call.active`
	 * event will ever arrive; the returning user still needs the cue.
	 * Same 15s auto-stop as a fresh ring, and the rooms are marked rung so
	 * a late `call.active` replay cannot double-ring. Only calls that
	 * concern this user ring: their subscribed streams, the topic/stream
	 * they have open, or one of their DMs (the active list only carries
	 * DM rooms the viewer participates in — enforced server-side).
	 */
export function alertReturningUser(store: CallStore): void {
		if (store.cuesMuted()) return; // answering already / just joined
		const subscribed = get(subscribedStreamIds) ?? new Set<string>();
		const mine = store.liveCallList().filter(
			(call) =>
				// a call the user LEFT via the Leave button stays silent on
				// return too — they opted out; the glow alone invites rejoin
				!store.hasLeftRoom(call.room) &&
				(call.isDm === true ||
					(call.streamId && subscribed.has(call.streamId)) ||
					(call.topicId && call.topicId === store.viewTopicId) ||
					(call.streamId && call.streamId === store.viewStreamId)),
		);
		if (mine.length === 0) return;
		for (const call of mine) store.rungAt.set(call.room, Date.now());
		store.clearIncomingRing();
		startIncomingCallRingtone();
		store.incomingStopTimer = setTimeout(() => {
			store.incomingStopTimer = null;
			stopIncomingCallRingtone();
		}, 15_000);
	}

	// ── live transcription ────────────────────────────────────────────────

	/**
	 * LOBBY CALLS ARE NOT TRANSCRIBED (product decision): stream-lobby rooms
	 * (`sf-stream-*`) are casual hangouts — no transcript doc in the stream
	 * feed, no REC pill, no live panel. The backend ingestion drops lobby
	 * batches and the worker never joins lobby rooms; this getter gates the
	 * dock UI and is a second line of defense for stray events.
	 */
export function handleTranscriptAppended(store: CallStore, data: {
		room?: string;
		topic_id?: string;
		at?: string;
		segments?: Array<{ speaker?: string; text?: string }>;
		final?: boolean;
	}): void {
		if (!data.room || data.room !== store.room) return; // another call's transcript
		// Lobbies included (2026-10 user ask) — the opt-in flag is the only gate.
		if (!store.transcriptionEnabled) return; // opt-in only
		if (data.topic_id) store.transcriptTopicId = data.topic_id;
		for (const seg of data.segments ?? []) {
			const text = (seg?.text ?? "").trim();
			if (!text) continue;
			store.transcriptSeq += 1;
			store.transcriptLines.push({
				key: `tl-${store.transcriptSeq}`,
				speaker: (seg?.speaker || "Unknown").trim() || "Unknown",
				text,
				at: data.at ?? "",
			});
		}
		if (store.transcriptLines.length > 200) {
			store.transcriptLines.splice(0, store.transcriptLines.length - 200);
		}
		// auto-open on transcription activity unless the user closed it
		if (!store.transcriptUserClosed) store.transcriptPanelOpen = true;
		if (data.final) store.transcriptFinal = true;
	}

	/**
	 * React to `transcription.toggled` (published by POST
	 * /api/transcripts/toggle) — another tab/client flipped the flag for
	 * the room this tab is in. Ignore our own optimistic flips by room
	 * matching only.
	 */
export function handleTranscriptionToggled(store: CallStore, data: {
		room?: string;
		topic_id?: string;
		enabled?: boolean;
	}): void {
		// Lobbies included (2026-10 user ask) — room match is the only gate.
		const matchesRoom =
			(data.room && data.room === store.room) ||
			(data.topic_id && data.topic_id === store.topicId);
		if (!matchesRoom) return;
		store.transcriptionEnabled = data.enabled === true;
		if (!store.transcriptionEnabled) {
			store.transcriptPanelOpen = false;
		} else if (!store.transcriptUserClosed) {
			// another client turned transcription ON — the live transcript
			// shows below the stage here too (2026-11 user ask), unless the
			// user explicitly closed the panel
			store.transcriptPanelOpen = true;
		}
	}

export function openTranscriptPanel(store: CallStore): void {
		store.transcriptUserClosed = false;
		store.transcriptPanelOpen = true;
	}

/**
 * React to `transcription.language_changed` (published by POST
 * /api/transcripts/language) — the meeting place's transcription language
 * changed (the dock's language dialog on another tab/client). Drives both
 * the live pipeline (the worker's next state check) and the recording
 * upload's language snapshot.
 */
export function handleTranscriptionLanguageChanged(store: CallStore, data: {
		room?: string;
		topic_id?: string;
		language?: string;
	}): void {
		// Lobbies included (2026-10 user ask) — room match is the only gate.
		const matchesRoom =
			(data.room && data.room === store.room) ||
			(data.topic_id && data.topic_id === store.topicId);
		if (!matchesRoom) return;
		store.transcriptionLanguage = String(data.language ?? "");
	}

export function closeTranscriptPanel(store: CallStore): void {
		store.transcriptUserClosed = true;
		store.transcriptPanelOpen = false;
	}

