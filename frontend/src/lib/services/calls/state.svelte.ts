/**
 * LiveKit call store — voice calls and meetings.
 *
 * One active call per tab, anchored to a room (`sf-topic-{id}` /
 * `sf-stream-{id}`). Voice mode publishes microphone only; meeting mode
 * adds camera and screen share (the backend token grants enforce this
 * server-side too).
 */
import {
	Room,
	RoomEvent,
	Track,
	type LocalAudioTrack,
	type RemoteParticipant,
	type RemoteTrack,
	type RemoteTrackPublication,
	type ScreenShareCaptureOptions,
	type TrackPublishOptions,
} from "livekit-client";
import { getSessionUserId } from "$lib/services/session";
import { showDesktopNotification } from "$lib/services/desktop-notifications";
import {
	startRaidRingtone,
	stopRaidRingtone,
	startOutgoingRingtone,
	stopOutgoingRingtone,
	startIncomingCallRingtone,
	stopIncomingCallRingtone,
	playConnectedBlip,
} from "$lib/utils/sound";
import { subscribedStreamIds } from "$lib/services/subscribed-streams";
import { get } from "svelte/store";

// ── screen share quality ──────────────────────────────────────────────
// LiveKit's defaults are tuned for low bandwidth: capture capped at
// 1080p, encoded at 2.5 Mbps / 15 fps (h1080fps15) — shared code and
// UIs turn visibly muddy and laggy. Publish at a much higher ceiling;
// the SDK already prefers 'maintain-resolution' for screen share, so
import { persistedNoiseSuppression } from "./media";
import {
	join,
	leave,
	toggleMic,
	toggleCamera,
	toggleScreenShare,
	toggleNoiseSuppression,
	applyNoiseSuppressionForCall,
	syncNoiseSuppression,
	attachTrack,
	detachTrack,
	wireEvents,
	syncParticipants,
	syncParticipantsInner,
	maybeClearStage,
	teardown,
} from "./media";
import {
	handleCallActive,
	handleRaidEvent,
	dismissRaid,
	alertReturningUser,
	handleTranscriptAppended,
	handleTranscriptionToggled,
	handleTranscriptionLanguageChanged,
	openTranscriptPanel,
	closeTranscriptPanel,
} from "./events";
import {
	startRecording as startRecordingImpl,
	stopRecording as stopRecordingImpl,
	recordingElapsed as recordingElapsedImpl,
	type RecordingFormat,
} from "./recording";

export type CallMode = "voice" | "meeting";

/** One live call as surfaced by the bell / sidebar lists. */
export interface LiveCall {
	room: string;
	count: number;
	mode: string;
	topicId?: string;
	streamId?: string;
	label?: string;
	/** Owning stream's display name — groups several calls by stream. */
	streamName?: string;
	/** DM calls group separately (the host stream is hidden). */
	isDm?: boolean;
}

export interface CallParticipant {
	identity: string;
	name: string;
	isSpeaking: boolean;
	micMuted: boolean;
	cameraOn: boolean;
	sharingScreen: boolean;
	isLocal: boolean;
	/** Epoch ms when this participant joined the room — identifies the
	 * meeting caller (earliest join) for the END MEETING button. */
	joinedAt: number;
	/** Uploaded avatar URL — the join token's metadata carries it so REMOTE
	 * tiles can show the real picture (LiveKit exposes token metadata to
	 * every participant in the room). Empty for tokens minted pre-avatar. */
	avatarUrl?: string | null;
}

/** Parse the join-token metadata JSON ({user_id, mode, avatar_url}). */
export function metadataAvatar(metadata: string | undefined): string | null {
	if (!metadata) return null;
	try {
		const parsed = JSON.parse(metadata) as { avatar_url?: string };
		return parsed.avatar_url || null;
	} catch {
		return null;
	}
}

/** Shape of one entry in the live-call maps (`liveCalls` / `allCalls`). */
export interface LiveCallEntry {
	count: number;
	mode: string;
	topicId?: string;
	streamId?: string;
	label?: string;
	streamName?: string;
	isDm?: boolean;
	/** Epoch ms when this room was first marked live on THIS client.
	 * Guards the REST reconcile against the media server's startup lag
	 * (LiveKit reports num_participants 0 for the first seconds of a call,
	 * which used to wipe a just-rung incoming row mid-ring). */
	firstSeen?: number;
}

export interface IncomingRaid {
	/** The raided stream — EMPTY for a direct nudge (profile-card ring). */
	streamId: string;
	actorId: string;
	actorName: string;
	mode: CallMode;
	/** Whether recipients can join a real LiveKit room (media configured). */
	callsEnabled: boolean;
	receivedAt: number;
	/** DIRECT NUDGE (2026-12 user profile cards): the ring targets ONE
	 * user on their personal channel — no stream context required. */
	direct?: boolean;
	/** Room to offer Join against (null nudges carry none). */
	room?: string | null;
}

/** One line of the live meeting transcript (from `transcript.appended`). */
export interface TranscriptLine {
	key: string;
	speaker: string;
	text: string;
	/** HH:MM wall-clock stamp from the ingestion endpoint. */
	at: string;
}

/** Ring banner auto-dismisses after this long without an answer. */
export const RAID_TIMEOUT_MS = 30_000;

/**
 * How long a room first seen via a realtime `call.active` event survives a
 * REST reconcile that does not report it. LiveKit's ListRooms lags a few
 * seconds behind a fresh join (num_participants 0 → the REST list omits the
 * room), and the reconcile REPLACES the map — without this grace an
 * incoming-call row could vanish mid-ring. Verified against the dev twirp
 * API: the count flips to 1 within ~5s of the join.
 */
const RECONCILE_GRACE_MS = 8_000;

/**
 * How long incoming-call cues stay suppressed after a join attempt. The
 * user has answered (or is switching between meetings) — rings, ringtones
 * and call desktop pings must not fire through the teardown/connecting
 * churn, where `active` and `connecting` are briefly BOTH false.
 */
const JOIN_CUE_SUPPRESS_MS = 5_000;

// ── deliberately-left rooms (2026-10) ─────────────────────────────────
// A user who LEFT an ongoing call via the Leave button opted out of THAT
// call: no more rings, ringtones or desktop popups for the room while it
// keeps running elsewhere (the live glow stays so they can rejoin from the
// call icon). The marker survives reloads — a refresh mid-call used to
// re-ring the leaver through the boot hydration's returning-user ring —
// and clears when the room ends (a later call in the same place rings
// like new) or when they rejoin. Pruned after an hour so a stale marker
// can never permanently silence a room.

const LEFT_ROOMS_KEY = "sprintflow.ui.callLeftRooms";
const LEFT_ROOM_TTL_MS = 60 * 60_000;

function loadLeftRooms(): Map<string, number> {
	const map = new Map<string, number>();
	if (typeof localStorage === "undefined") return map;
	try {
		const raw = localStorage.getItem(LEFT_ROOMS_KEY);
		if (!raw) return map;
		const parsed = JSON.parse(raw) as Record<string, unknown>;
		const now = Date.now();
		for (const [room, at] of Object.entries(parsed ?? {})) {
			if (typeof at === "number" && Number.isFinite(at) && now - at < LEFT_ROOM_TTL_MS) {
				map.set(room, at);
			}
		}
	} catch {
		/* corrupted — start empty */
	}
	return map;
}

function persistLeftRooms(map: Map<string, number>): void {
	if (typeof localStorage === "undefined") return;
	try {
		const now = Date.now();
		const out: Record<string, number> = {};
		for (const [room, at] of map) {
			if (now - at < LEFT_ROOM_TTL_MS) out[room] = at;
		}
		localStorage.setItem(LEFT_ROOMS_KEY, JSON.stringify(out));
	} catch {
		/* private mode — session-only preference */
	}
}

export function nameOf(participant: { name?: string; identity: string }): string {
	return participant.name || participant.identity.replace(/^user-/, "User ");
}

/** Hard cap for calling-place names on one-line surfaces (the bell's
 * "Ongoing calls" rows, the bell tooltip): 50 chars, then an ellipsis. */
export const CALL_LABEL_MAX_CHARS = 50;

export function truncateCallLabel(label: string | null | undefined, max = CALL_LABEL_MAX_CHARS): string {
	const cleaned = (label ?? "").trim();
	if (cleaned.length <= max) return cleaned;
	return cleaned.slice(0, max - 1).replace(/\s+$/, "") + "…";
}

export class CallStore {
	active = $state(false);
	connecting = $state(false);
	mode = $state<CallMode>("voice");
	room = $state("");
	topicId = $state<string | null>(null);
	streamId = $state<string | null>(null);
	/**
	 * The "meeting started" message id in this meeting place's channel —
	 * the default `>>ref` target for the maximized view's reply compose
	 * (2026-11 meeting overhaul). Seeded from the join response (and
	 * `call.active` for the room this tab is on); null for calls started
	 * before the feature — the compose then sends plain messages.
	 */
	meetingMessageId = $state<string | null>(null);
	participants = $state<CallParticipant[]>([]);
	/**
	 * LiveKit identity of the CURRENT speaker for the maximized stage.
	 * Tracked from `RoomEvent.ActiveSpeakersChanged`: LiveKit orders the
	 * array loudest-first, so the first entry wins; an empty array (a
	 * lull) KEEPS the last speaker on stage. The stage component falls
	 * back to any `isSpeaking` participant, then to the first participant
	 * (call just joined / nobody ever spoke).
	 */
	activeSpeakerIdentity = $state<string | null>(null);
	/** Live camera tracks per participant identity (tile previews). */
	cameraTracks = $state<Record<string, RemoteTrack>>({});
	micMuted = $state(false);
	cameraOn = $state(false);
	screenSharing = $state(false);
	error = $state("");

	// ── AI noise suppression (DeepFilterNet3) ────────────────────────────
	/** Persisted user preference — applied to every call's mic track. */
	noiseSuppression = $state(persistedNoiseSuppression());
	/** Processor is mounted on the LIVE mic track and filtering. */
	noiseSuppressionActive = $state(false);
	/** WASM/model download + worklet mount in flight (button disabled). */
	noiseSuppressionLoading = $state(false);
	/** Last mount failure — surfaced on the dock toggle's tooltip. */
	noiseSuppressionError = $state("");
	/** Browser capability (no WebAssembly/AudioContext → hide the toggle). */
	noiseSuppressionSupported = $state(
		typeof window !== "undefined" &&
			typeof WebAssembly !== "undefined" &&
			typeof window.AudioContext === "function",
	);
	/** DeepFilterNoiseFilterProcessor instance for the CURRENT mic track.
	 * Loosely typed: the package is imported dynamically so its ~24MB of
	 * lazy-loaded assets never touch the main bundle. */
	nsProcessor: {
		audioContext: AudioContext | null;
		destroy: () => Promise<void>;
	} | null = null;
	/** The mic track the processor is currently mounted on — identity
	 * check so a republished track always gets a fresh mount. */
	nsMountedTrack: LocalAudioTrack | null = null;
	/** Collapses concurrent syncs — only the newest run may mutate state. */
	nsSeq = 0;

	// ── live transcription (voice→task pipeline) ──────────────────────────
	/** Lines streamed from `transcript.appended` events for THIS room. */
	transcriptLines = $state<TranscriptLine[]>([]);
	/** Doc topic holding the full transcript (deep-link target). */
	transcriptTopicId = $state<string | null>(null);
	/** True once the transcriber posted `final=true` (meeting ended). */
	transcriptFinal = $state(false);
	/** Whether the dock's transcript panel is visible. */
	transcriptPanelOpen = $state(false);
	/**
	 * Whether THIS meeting place opted into transcription (OPT-IN since
	 * 2026-09 — default OFF). Seeded from the join response, flipped by the
	 * dock's CC button (persisted via POST /api/transcripts/toggle) and by
	 * `transcription.toggled` realtime events from other tabs/clients.
	 */
	transcriptionEnabled = $state(false);
	/**
	 * Whisper language code this meeting place transcribes in ('' =
	 * default: whisper-large-v3, English). Seeded from the join response,
	 * flipped by the dock's language dialog (persisted via
	 * POST /api/transcripts/language) and by `transcription.language_changed`
	 * realtime events from other tabs/clients. The dock's record button
	 * snapshots it onto the upload so the recorded meeting transcribes in
	 * the SAME language the live pipeline uses.
	 */
	transcriptionLanguage = $state("");
	transcriptSeq = 0;
	transcriptUserClosed = false;

	// ── meeting recording (dock record button → SAQ transcribe) ──────────
	/** idle → recording → (stop) uploading → queued | failed. */
	recordingStatus = $state<"idle" | "recording" | "uploading" | "queued" | "failed">("idle");
	/** Last recorder error — surfaced on the record button's tooltip. */
	recordingError = $state("");
	/** Epoch ms the current capture started (dock REC timer). */
	recordingStartedAt = $state(0);
	/** Container the browser chose — mp4 preferred, webm fallback. */
	recordingFormat = $state<RecordingFormat>("webm");
	/** Server-side egress recording is configured on this deployment
	 *  (2026-12 Education Edition — from /api/calls/config). When true the
	 *  record button rides the Egress API instead of the in-browser
	 *  compositor (iOS-safe: the file is written server-side). */
	recordingSupported = $state(false);
	/** THIS room currently has a live egress (start/stop results +
	 *  `call.recording` events from other clients). */
	serverRecording = $state(false);

	/**
	 * Ongoing calls seen via realtime events + /api/calls/active refresh,
	 * keyed by room name → participant count. Surfaces badge their own
	 * room (`sf-topic-{id}` / `sf-stream-{id}`). `label` names the calling
	 * place for the notification bell (topic subject / stream name / DM
	 * peer), capped to 50 chars at display time via `truncateCallLabel`.
	 * `streamName`/`isDm` group several concurrent calls by stream.
	 */
	liveCalls = $state<Record<string, LiveCallEntry>>({});

	/**
	 * Platform-wide live rooms for the SUPERUSER "All calls" dock toggle
	 * (`GET /api/calls/active?view=all`): every live room on the server,
	 * DMs included but labeled generically ("Direct message" — peer names
	 * stay private). Unlike `liveCalls` this map KEEPS the room this tab
	 * is joined to, so the dock can flag it "you're here".
	 */
	allCalls = $state<Record<string, LiveCallEntry>>({});

	/** Whether the dock's call list shows ALL rooms (superuser toggle).
	    Restored from localStorage (persisted by `setAllCallsScope`). */
	allScope = $state(
		typeof localStorage !== "undefined" &&
			localStorage.getItem("sprintflow.ui.callsAllScope") === "1",
	);

	/** Calls are optional — null until /api/calls/config answers. */
	available = $state<boolean | null>(null);
	/** Shared in-flight for concurrent first `checkAvailable` callers. */
	private checkAvailableInflight: Promise<boolean> | null = null;

	/** Incoming raid call (rings until joined/dismissed/timeout). */
	raid = $state<IncomingRaid | null>(null);
	raidTimer: ReturnType<typeof setTimeout> | null = null;

	/**
	 * Host-only call start (2026-12 Education Edition, Phase 2) — the
	 * waiting room. Set by `joinTopicCall`/`joinStreamCall` when the backend
	 * answers {waiting: true} (policy 'hosts', caller is not owner/
	 * superuser, room not ongoing, DMs exempt): the surface whose call was
	 * refused renders the waiting pill, and flips to a Join affordance when
	 * `call.active` lands for the same room (the liveCalls map updates
	 * reactively — no extra bookkeeping). Cleared on a real join, on
	 * `call.ended` for the room, and when the surface unmounts.
	 */
	waitingFor = $state<{ scope: "topic" | "stream"; id: string; label: string } | null>(null);

	/** Drop the waiting marker if it belongs to the given room
	 * (`sf-topic-{id}` / `sf-stream-{id}`) — used by the `call.ended` relay. */
	clearWaitingForRoom(room: string): void {
		const w = this.waitingFor;
		if (!w) return;
		const prefix = w.scope === "topic" ? "sf-topic-" : "sf-stream-";
		if (room === `${prefix}${w.id}`) this.waitingFor = null;
	}

	/**
	 * What the user is currently LOOKING at (set by the layouts). Decides
	 * which regular `call.active` events are worth ringing for: the open
	 * topic, the open stream's lobby, or any subscribed stream's lobby.
	 * DM calls arrive flagged `direct` and always ring.
	 */
	viewTopicId = $state<string | null>(null);
	viewStreamId = $state<string | null>(null);

	setViewContext(topicId: string | null, streamId: string | null): void {
		this.viewTopicId = topicId;
		this.viewStreamId = streamId;
	}

	/** Rooms already rung recently — every join re-broadcasts call.active. */
	rungAt = new Map<string, number>();
	/** Rooms recently ENDED — teardown noise (`call.participants` relays
	 * while LiveKit evicts everyone) must not resurrect them. Cleared by
	 * a fresh authoritative `call.active`. */
	endedAt = new Map<string, number>();
	/**
	 * Rooms the user LEFT via the Leave button (or walked away from by
	 * switching calls), room name → epoch ms. Rings and desktop popups for
	 * these stay silent while the call runs on — the live glow remains as
	 * the rejoin affordance. Cleared on rejoin and when the room ends;
	 * persisted (TTL 1h) so a refresh mid-call doesn't re-ring the leaver.
	 */
	leftRooms = new Map<string, number>(loadLeftRooms());
	incomingStopTimer: ReturnType<typeof setTimeout> | null = null;
	/** Epoch ms of the last join attempt (answer or switch). Incoming-call
	 * cues stay suppressed through the switch churn — see cuesMuted. */
	lastJoinAt = 0;

	/** Stop the incoming ring and its auto-stop timer. */
	clearIncomingRing(): void {
		stopIncomingCallRingtone();
		if (this.incomingStopTimer) {
			clearTimeout(this.incomingStopTimer);
			this.incomingStopTimer = null;
		}
	}

	/**
	 * Record a DELIBERATE leave of `room` (Leave button / call switch):
	 * incoming-call cues for it go silent while the call runs on.
	 */
	markLeftRoom(room: string): void {
		if (!room) return;
		this.leftRooms.set(room, Date.now());
		persistLeftRooms(this.leftRooms);
	}

	/** Whether the user deliberately left this room (and it hasn't ended
	 * or been pruned since). Expired entries clean themselves up. */
	hasLeftRoom(room: string): boolean {
		const at = this.leftRooms.get(room);
		if (at === undefined) return false;
		if (Date.now() - at >= LEFT_ROOM_TTL_MS) {
			this.leftRooms.delete(room);
			persistLeftRooms(this.leftRooms);
			return false;
		}
		return true;
	}

	/** Forget the left marker — the user rejoined, or the room ended (a
	 * later call in the same place must ring like a new one). */
	clearLeftRoom(room: string): void {
		if (room && this.leftRooms.delete(room)) {
			persistLeftRooms(this.leftRooms);
		}
	}

	/** Whether incoming-call cues (rings, ringtones, call desktop pings)
	 * are muted right now: on a call, connecting, or within the switch
	 * window after a join attempt. Switching calls tears the old room
	 * down (active AND connecting both false for a beat while the old
	 * room disconnects) — a `call.active` landing in that gap used to
	 * ring a user who was literally mid-switch between meetings, and a
	 * fresh ring could also slip in right after answering before the
	 * participant list settled. */
	cuesMuted(): boolean {
		return (
			this.active ||
			this.connecting ||
			Date.now() - this.lastJoinAt < JOIN_CUE_SUPPRESS_MS
		);
	}

	async checkAvailable(): Promise<boolean> {
		if (this.available !== null) return this.available;
		// perf(2026-10-25 boot-burst): several surfaces call this in the same
		// boot (UserListPanel + call controls + dock) — share ONE request.
		if (!this.checkAvailableInflight) {
			this.checkAvailableInflight = this.doCheckAvailable().finally(() => {
				this.checkAvailableInflight = null;
			});
		}
		return this.checkAvailableInflight;
	}

	private async doCheckAvailable(): Promise<boolean> {
		if (this.available !== null) return this.available;
		try {
			// Authenticated fetch (Bearer header) — a bare fetch depends on
			// the short-lived auth cookie and 401s for long sessions even
			// while every other API call works, hiding all call buttons.
			const { fetchWithAuth } = await import("$lib/services/api");
			const res = await fetchWithAuth("/api/calls/config");
			if (!res.ok) {
				if (res.status === 401) {
					// auth not ready yet (session refresh may be in flight) —
					// stay null so the next mount retries instead of caching
					// a permanent "no buttons"
					return false;
				}
				this.available = false;
				return false;
			}
			const data = await res.json().catch(() => ({}));
			this.available = data.enabled === true;
			this.recordingSupported = data.recordingEnabled === true;
		} catch {
			return false; // transient network error — allow retry
		}
		return this.available;
	}

	// ── call rings ────────────────────────────────────────────────────────

	/**
	 * React to a `call.active` realtime event: update the live badge and
	 * ring ONCE per call — when the room is first seen here. The backend
	 * only broadcasts on the join that STARTS the call (a join to an
	 * ongoing room stays silent), and this guard is the second line of
	 * defense: a repeat `call.active` for a room already in the live map
	 * is badge state only, never another ring. Call events only reach a
	 * stream's audience (subscribers + team members via stream channels
	 * and personal badge copies), so arrival itself means the call
	 * concerns this user. The initiator's own broadcast never rings back
	 * at them, each room rings at most once per window, and being already
	 * in a call mutes further ringing.
	 */
	get isLobbyCall(): boolean {
		return this.room.startsWith("sf-stream-");
	}

	/**
	 * React to a `transcript.appended` realtime event (published on the
	 * meeting's `topic:{id}` + `stream:{id}` channels by the ingestion
	 * endpoint). Only events for the room THIS tab is joined to are
	 * rendered — the same stream channel also carries transcripts of other
	 * concurrent calls. The event carries the segments themselves (regular
	 * `message.created` is NOT broadcast for ingested transcripts).
	 */
	resetTranscript(): void {
		this.transcriptLines = [];
		this.transcriptTopicId = null;
		this.transcriptFinal = false;
		this.transcriptPanelOpen = false;
		this.transcriptSeq = 0;
		this.transcriptUserClosed = false;
		this.recordingStatus = "idle";
		this.recordingError = "";
		this.recordingStartedAt = 0;
		this.serverRecording = false;
		this.transcriptionLanguage = "";
	}

	markLive(
		room: string,
		count = 1,
		mode?: string,
		topicId?: string,
		streamId?: string,
		label?: string,
		streamName?: string,
		isDm?: boolean,
	): void {
		// tombstoned (recently ended): teardown noise from LiveKit evicting
		// the last participants must not resurrect the room on ANY surface
		const endedAt = this.endedAt.get(room);
		if (endedAt !== undefined && Date.now() - endedAt < 10_000) return;
		// Everyone left (or the room finished): the call is DONE — drop it
		// so every animation on the notification bar stops. The one
		// exception is the room this tab is currently joined to while
		// connected: its own count can never be 0 then, so a 0 there is a
		// stale/out-of-order event we must not react to.
		if (count <= 0) {
			if (!((this.active || this.connecting) && this.currentRoomName === room)) {
				this.markEnded(room);
			}
			return;
		}
		// Superuser all-rows stay fresh for ANY room — they never skip the
		// current room (the dock flags it "you're here"). `call.participants`
		// events carry no mode, so an undefined `mode` keeps the known one
		// (a blind merge used to flip Meeting rows back to Voice).
		const prevAll = this.allCalls[room];
		if (prevAll) {
			this.allCalls = {
				...this.allCalls,
				[room]: {
					...prevAll,
					count,
					mode: mode ? (mode === "meeting" ? "meeting" : "voice") : prevAll.mode,
				},
			};
		}
		// a call the user already joined (or is joining) stays unlisted —
		// participant updates about it must not re-light the indicators
		if ((this.active || this.connecting) && this.currentRoomName === room) return;
		// MERGE with what we already know: `call.participants` events carry
		// only the room + count, so a blind replace would wipe the topic/
		// stream ids and the calling-place label mid-call
		const prev = this.liveCalls[room];
		this.liveCalls = {
			...this.liveCalls,
			[room]: {
				count,
				mode: mode ? (mode === "meeting" ? "meeting" : "voice") : prev?.mode ?? "voice",
				topicId: topicId ?? prev?.topicId,
				streamId: streamId ?? prev?.streamId,
				label: label || prev?.label,
				streamName: streamName || prev?.streamName,
				isDm: isDm ?? prev?.isDm,
				firstSeen: prev?.firstSeen ?? Date.now(),
			},
		};
	}

	/**
	 * Authoritative reconciliation from `GET /api/calls/active` (boot
	 * hydration + periodic refresh): the map becomes EXACTLY what the
	 * media server reports — new rooms appear, and rooms that quietly
	 * vanished (missed webhook while offline) stop animating. The room
	 * this tab is joined to is skipped; the LiveKit list may lag a beat
	 * behind our own join.
	 *
	 * ⚠️ STARTUP LAG GRACE: LiveKit reports `num_participants: 0` for the
	 * first seconds of a brand-new call (verified against the twirp API),
	 * and the REST list filters 0-participant rooms — so a room that a
	 * `call.active` event JUST added (the incoming ring on the callee)
	 * could be missing here without being over. Rooms first seen on this
	 * client less than RECONCILE_GRACE_MS ago are kept through one
	 * reconcile; anything older that the media list no longer reports is
	 * genuinely gone and drops.
	 */
	syncLiveCalls(
		rows: Array<{
			room?: string;
			participants?: number;
			mode?: string;
			scope?: string;
			resourceId?: string;
			topicId?: string;
			streamId?: string;
			label?: string | null;
			streamName?: string | null;
			isDm?: boolean;
		}>,
	): void {
		const next: Record<string, LiveCallEntry> = {};
		const reported = new Set<string>();
		for (const row of rows) {
			if (!row?.room) continue;
			if ((this.active || this.connecting) && this.currentRoomName === row.room) continue;
			// 0 participants = everyone left (the room may linger until its
			// empty_timeout) — never re-light ended calls on reconciliation
			if (Number(row.participants ?? 1) <= 0) continue;
			// tombstoned: a call.ended just arrived but the media list lags —
			// the 60s reconcile must not resurrect it
			const endedAt = this.endedAt.get(row.room);
			if (endedAt !== undefined && Date.now() - endedAt < 10_000) continue;
			reported.add(row.room);
			next[row.room] = this.mapCallRow(row);
		}
		// startup-lag grace — see the docstring above
		for (const [room, entry] of Object.entries(this.liveCalls)) {
			if (room in next || reported.has(room)) continue;
			if (entry.firstSeen && Date.now() - entry.firstSeen < RECONCILE_GRACE_MS) {
				next[room] = entry;
			} else {
				// the room genuinely vanished (call over, webhook missed):
				// a deliberate leaver of THAT room is forgiven — a later
				// call in the same place must ring them again
				this.clearLeftRoom(room);
			}
		}
		this.liveCalls = next;
	}

	/**
	 * Authoritative reconciliation for the SUPERUSER all-scope list
	 * (`GET /api/calls/active?view=all`). The room this tab is joined to
	 * is PINNED even when the media list lags (reports 0 / missing): the
	 * dock flags it "You're here" — our own membership is first-hand
	 * truth. Other empty rooms really are over and drop out.
	 */
	syncAllCalls(
		rows: Array<{
			room?: string;
			participants?: number;
			mode?: string;
			scope?: string;
			resourceId?: string;
			topicId?: string;
			streamId?: string;
			label?: string | null;
			streamName?: string | null;
			isDm?: boolean;
		}>,
	): void {
		const next: Record<string, LiveCallEntry> = {};
		const reported = new Set<string>();
		for (const row of rows) {
			if (!row?.room) continue;
			if (Number(row.participants ?? 1) <= 0 && row.room !== this.currentRoomName) continue;
			// tombstoned: a call.ended just arrived — the media list lags
			const endedAt = this.endedAt.get(row.room);
			if (endedAt !== undefined && Date.now() - endedAt < 10_000 && row.room !== this.currentRoomName) continue;
			reported.add(row.room);
			next[row.room] = this.mapCallRow(row);
		}
		// same startup-lag grace as syncLiveCalls — an all-view room a
		// call.active just delivered must survive the 0-participant window
		for (const [room, entry] of Object.entries(this.allCalls)) {
			if (room in next || reported.has(room)) continue;
			if (room === this.currentRoomName) continue;
			if (entry.firstSeen && Date.now() - entry.firstSeen < RECONCILE_GRACE_MS) {
				next[room] = entry;
			}
		}
		const cur = this.currentRoomName;
		if ((this.active || this.connecting) && cur && !(cur in next)) {
			next[cur] = this.allCalls[cur] ?? {
				count: Math.max(this.participants.length, 1),
				mode: this.mode,
				topicId: this.topicId ?? undefined,
				streamId: this.streamId ?? undefined,
				isDm: false,
			};
		}
		this.allCalls = next;
	}

	mapCallRow(row: {
		participants?: number;
		mode?: string;
		scope?: string;
		resourceId?: string;
		topicId?: string;
		streamId?: string;
		label?: string | null;
		streamName?: string | null;
		isDm?: boolean;
	}): LiveCallEntry {
		return {
			count: row.participants ?? 1,
			mode: row.mode === "meeting" ? "meeting" : "voice",
			topicId: row.topicId ?? (row.scope === "topic" ? row.resourceId : undefined),
			streamId: row.streamId ?? (row.scope === "stream" ? row.resourceId : undefined),
			label: row.label || undefined,
			streamName: row.streamName || undefined,
			isDm: row.isDm === true,
		};
	}

	markEnded(room: string): void {
		// tombstone: ignore resurrecting events for a short window, then
		// let the map forget (prune entries older than a minute)
		const now = Date.now();
		this.endedAt.set(room, now);
		for (const [r, at] of this.endedAt) {
			if (now - at > 60_000) this.endedAt.delete(r);
		}
		// the call is over — a deliberate leaver is forgiven: a NEW call in
		// the same place must ring them again
		this.clearLeftRoom(room);
		const next = { ...this.liveCalls };
		delete next[room];
		this.liveCalls = next;
		// the superuser all-scope list drops ended rooms too when the
		// event reaches this client (foreign rooms self-heal on refresh)
		if (room in this.allCalls) {
			const nextAll = { ...this.allCalls };
			delete nextAll[room];
			this.allCalls = nextAll;
		}
	}

	/**
	 * Every call the discoverability chrome (sidebar stream/topic/DM rows,
	 * collapsed rail, header pills) should be able to point at: the
	 * user-scoped live list PLUS the room this tab is currently on.
	 * `liveCalls` deliberately drops the joined room (my-view contract —
	 * own `call.participants` updates must not re-light rings), but "where
	 * are meetings happening" must keep showing the place YOU are calling
	 * from while you navigate around the app.
	 */
	allKnownCallList(): LiveCall[] {
		const rows = this.liveCallList();
		if (
			(this.active || this.connecting) &&
			this.room &&
			!rows.some((c) => c.room === this.room)
		) {
			rows.push(this.currentCallRow());
		}
		return rows;
	}

	/** Live row for ONE room name (topic/DM/lobby) — own room included. */
	roomLiveCall(room: string): LiveCall | null {
		const entry = this.liveCalls[room];
		if (entry) return { room, ...entry };
		// the public `room` state (join() sets it; leave() only flips
		// active/connecting off, which this gate checks) — same contract
		// the dock's all-view synthesis uses
		if ((this.active || this.connecting) && this.room === room) {
			return this.currentCallRow();
		}
		return null;
	}

	/**
	 * Whether THIS room is the call this tab is on. The answering user's
	 * own surfaces show a STEADY live glyph — the pulse reads as "someone
	 * is calling you", which is wrong for the meeting you are sitting in.
	 * Realtime cues for it are muted separately (cuesMuted).
	 */
	isOwnRoom(room: string): boolean {
		return (this.active || this.connecting) && this.currentRoomName === room;
	}

	/** `call.recording` realtime event: another client (or the host's own
	 *  second tab) started/stopped an egress on THIS room. */
	applyRecordingEvent(room: string, recording: boolean): void {
		if (this.isOwnRoom(room)) this.serverRecording = recording;
	}

	/** Whether a topic-level call (sprint topic or DM) is live right now —
	 * including the call THIS tab is on (its row keeps blinking while you
	 * navigate, instead of vanishing the moment you join). */
	isTopicCallLive(topicId: string): boolean {
		return this.topicLiveCall(topicId) !== null;
	}

	/** Live row for a topic/DM room (mode-aware icons need more than a
	 * count) — own room included. */
	topicLiveCall(topicId: string): LiveCall | null {
		return this.roomLiveCall(`sf-topic-${topicId}`);
	}

	/** Phosphor glyph for a live room call — camera for meetings, phone
	 * for voice, "" when none. Room-based so lobbies can use it too;
	 * `topicCallIcon` wraps the `sf-topic-{id}` form. */
	roomCallIcon(room: string): string {
		const call = this.roomLiveCall(room);
		if (!call) return "";
		return call.mode === "meeting" ? "ph-video-camera" : "ph-phone-call";
	}

	/** Tooltip for the live glyph: "Ongoing meeting · 3 people in call". */
	roomCallTitle(room: string): string {
		const call = this.roomLiveCall(room);
		if (!call) return "";
		const kind = call.mode === "meeting" ? "Ongoing meeting" : "Ongoing call";
		return `${kind} · ${call.count} ${call.count === 1 ? "person" : "people"} in call`;
	}

	/** Phosphor glyph for a live topic/DM call — camera for meetings,
	 * phone for voice, "" when none. For sidebar/topic-row/task badges. */
	topicCallIcon(topicId: string): string {
		return this.roomCallIcon(`sf-topic-${topicId}`);
	}

	/** Tooltip for the live glyph: "Ongoing meeting · 3 people in call". */
	topicCallTitle(topicId: string): string {
		return this.roomCallTitle(`sf-topic-${topicId}`);
	}

	/**
	 * Live calls bound to ONE stream: its lobby room plus every topic call
	 * carrying that stream context (DMs excluded — their host container is
	 * hidden). Topics first, lobby last (same order the dock groups use).
	 * Drives the sidebar stream-row badge + collapsed-rail live dot.
	 */
	streamLiveCalls(streamId: string): LiveCall[] {
		return this.allKnownCallList()
			.filter(
				(c) =>
					c.isDm !== true &&
					(c.room === `sf-stream-${streamId}` ||
						(c.streamId === streamId && !!c.topicId)),
			)
			.sort((a, b) => {
				if (a.topicId !== b.topicId) return a.topicId ? -1 : 1;
				return (a.label || a.room).localeCompare(b.label || b.room);
			});
	}

	/** Whether ANY call (lobby or topic) is live in this stream. */
	isStreamCallLive(streamId: string): boolean {
		return this.streamLiveCalls(streamId).length > 0;
	}

	/** Live calls the client knows about, most useful first: topics/DMs
	 * before stream lobbies. Drives the top-bar blinking call button and
	 * the bell's "Ongoing calls" list (with the calling-place label). */
	liveCallList(): LiveCall[] {
		return this.callListFrom(this.liveCalls);
	}

	/** Platform-wide call list (superuser dock toggle). */
	allCallList(): LiveCall[] {
		return this.callListFrom(this.allCalls);
	}

	/**
	 * Union of both maps for the dock's all-view — my-view rows win (they
	 * arrive over realtime channels and are fresher than the reconciled
	 * oversight list; a call that just went live can still report 0
	 * participants on the media-server room list for a few seconds).
	 */
	unionCallList(): LiveCall[] {
		const mine = this.liveCallList();
		const seen = new Set(mine.map((c) => c.room));
		return [...mine, ...this.allCallList().filter((c) => !seen.has(c.room))];
	}

	/**
	 * Live row for the room THIS tab is joined to, built from first-hand
	 * session state (no server round-trip). The dock's all-view uses it to
	 * always show the current call flagged "You're here" — even while the
	 * media-server room list lags or a reconcile missed the room.
	 */
	currentCallRow(): LiveCall {
		return {
			room: this.room,
			count: Math.max(this.participants.length, 1),
			mode: this.mode,
			topicId: this.topicId ?? undefined,
			streamId: this.streamId ?? undefined,
			isDm: false,
		};
	}

	callListFrom(map: Record<string, LiveCallEntry>): LiveCall[] {
		return Object.entries(map)
			.map(([room, v]) => ({ room, ...v }))
			.sort((a, b) => (b.topicId ? 1 : 0) - (a.topicId ? 1 : 0));
	}

	/**
	 * Live calls GROUPED by their stream — the "where do I join?" view for
	 * the right sidebar, the phone button and the dock's multi-call list.
	 * Every group is one stream (topic calls + the lobby call nested under
	 * it); DMs group together under "Direct messages"; anything without
	 * stream context falls into "Calls". Within a group topic calls come
	 * first, then the lobby. Pass a source list to group something other
	 * than the user-scoped map (e.g. the superuser all-rooms list).
	 */
	groupedLiveCalls(source?: LiveCall[]): Array<{ key: string; title: string; isDm: boolean; calls: LiveCall[] }> {
		const groups = new Map<string, { key: string; title: string; isDm: boolean; calls: LiveCall[] }>();
		for (const call of source ?? this.liveCallList()) {
			const isDm = call.isDm === true;
			const key = isDm ? "dm" : call.streamId || call.room;
			const title = isDm
				? "Direct messages"
				: call.streamName || (call.streamId && !call.topicId ? call.label || "Lobby" : "") || "Calls";
			let group = groups.get(key);
			if (!group) {
				group = { key, title, isDm, calls: [] };
				groups.set(key, group);
			}
			group.calls.push(call);
		}
		const list = [...groups.values()];
		// Streams first (topic calls lead each group), DMs last — the
		// common "which of my streams is calling" scan stays on top.
		list.sort((a, b) => Number(a.isDm) - Number(b.isDm));
		for (const group of list) {
			group.calls.sort((a, b) => {
				if (a.topicId !== b.topicId) return a.topicId ? -1 : 1; // topics before lobby
				return (a.label || a.room).localeCompare(b.label || b.room);
			});
		}
		return list;
	}

	/** True while OTHER calls are live somewhere — drives the notification
	 * bar's call animation. Suppressed while THIS tab is on a call (or
	 * mid-switch): a joined user has answered; the dock takes over. */
	get hasIncomingCallAlert(): boolean {
		return this.liveCallList().length > 0 && !this.cuesMuted();
	}

	liveCount(room: string): number {
		return this.liveCalls[room]?.count ?? 0;
	}

	/** Remote (or local) screen-share track currently on stage. */
	screenTrack = $state<RemoteTrack | null>(null);
	screenSharerName = $state("");

	_room: Room | null = null;
	startedAt = 0;
	currentRoomName: string | null = null;
	attachedElements = new Map<string, HTMLMediaElement>();

	get elapsedLabel(): string {
		if (!this.startedAt) return "";
		const s = Math.floor((Date.now() - this.startedAt) / 1000);
		const m = Math.floor(s / 60);
		return `${String(m).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
	}

	/** Test hook: the LiveKit Room behind the current call (browser-e2e
	 * media-pipeline assertions). Null off-call; UI code never reads it. */
	get debugRoom(): Room | null {
		return this._room;
	}

	/**
	 * The LiveKit Room behind the current call — feature modules (doodles,
	 * media share) publish tracks / data packets through it. Null off-call.
	 * Contract for the 2026-10 meeting overhaul: doodles + media share
	 * code against THIS getter; never reach into the private `_room`.
	 */
	get lkRoom(): Room | null {
		return this._room;
	}

	/** Join a LiveKit room with a backend-minted token. */
	amMeetingCaller(): boolean {
		const list = this.participants;
		if (list.length === 0) return false;
		let earliest = list[0];
		for (const p of list) {
			if (p.joinedAt < earliest.joinedAt || (p.joinedAt === earliest.joinedAt && p.identity < earliest.identity)) {
				earliest = p;
			}
		}
		return earliest.isLocal;
	}

	// ── LiveKit media wiring (bodies in ./calls/media.ts) ──────────────
	async join(session: { wsUrl: string; token: string; room: string; mode: CallMode; topicId?: string | null; streamId?: string | null; transcriptionEnabled?: boolean; transcriptionLanguage?: string; meetingMessageId?: string | null }): Promise<void> {
		// (Re)joining a room forgives a previous deliberate leave of it.
		if (session?.room) this.clearLeftRoom(session.room);
		return join(this, session);
	}
	async leave(): Promise<void> {
		// A deliberate leave (dock ✕ / controls) or a call switch: THIS
		// user walked away from the room — suppress further rings and
		// desktop popups for it while the call runs on elsewhere (the
		// glowing call icon stays as the rejoin affordance). Force
		// disconnects (END MEETING, network drops) tear down WITHOUT this
		// marker, so they keep ringing like an unanswered call.
		if (this.currentRoomName) this.markLeftRoom(this.currentRoomName);
		return leave(this);
	}
	async toggleMic(): Promise<void> { return toggleMic(this); }
	async toggleCamera(): Promise<void> { return toggleCamera(this); }
	async toggleScreenShare(): Promise<void> { return toggleScreenShare(this); }
	async toggleNoiseSuppression(): Promise<void> { return toggleNoiseSuppression(this); }
	// ── Meeting recording (bodies in ./calls/recording.ts) ─────────────
	async startRecording(): Promise<void> { return startRecordingImpl(this); }
	stopRecording(silent = false): void { stopRecordingImpl(this, silent); }
	recordingElapsed(): string { return recordingElapsedImpl(this); }
	applyNoiseSuppressionForCall(): void { applyNoiseSuppressionForCall(this); }
	attachTrack(track: RemoteTrack, element: HTMLMediaElement): void { attachTrack(this, track, element); }
	detachTrack(track: RemoteTrack): void { detachTrack(this, track); }
	syncNoiseSuppression(): Promise<void> { return syncNoiseSuppression(this); }
	wireEvents(room: Room): void { wireEvents(this, room); }
	syncParticipants(): void { syncParticipants(this); }
	syncParticipantsInner(room: Room): void { syncParticipantsInner(this, room); }
	maybeClearStage(): void { maybeClearStage(this); }
	teardown(): void { teardown(this); }
	// ── Realtime event handlers (bodies in ./calls/events.ts) ──────────
	handleCallActive(data: {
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
		/** "Meeting started" message id in the place's channel — both wire
		 * casings accepted (see call-join.ts). */
		meeting_message_id?: string;
		meetingMessageId?: string;
	}): void { handleCallActive(this, data); }
	handleRaidEvent(data: {
		stream_id?: string;
		actor_id?: string;
		actor_name?: string;
		mode?: string;
		calls_enabled?: boolean;
		/** DIRECT NUDGE (2026-12 profile cards) — target's own channel. */
		direct?: boolean;
		target_id?: string;
		room?: string | null;
	}): void { handleRaidEvent(this, data); }
	dismissRaid(): void { dismissRaid(this); }
	alertReturningUser(): void { alertReturningUser(this); }
	handleTranscriptAppended(data: {
		room?: string;
		topic_id?: string;
		at?: string;
		segments?: Array<{ speaker?: string; text?: string }>;
		final?: boolean;
	}): void { handleTranscriptAppended(this, data); }
	handleTranscriptionToggled(data: {
		room?: string;
		topic_id?: string;
		enabled?: boolean;
	}): void { handleTranscriptionToggled(this, data); }
	handleTranscriptionLanguageChanged(data: {
		room?: string;
		topic_id?: string;
		language?: string;
	}): void { handleTranscriptionLanguageChanged(this, data); }
	openTranscriptPanel(): void { openTranscriptPanel(this); }
	closeTranscriptPanel(): void { closeTranscriptPanel(this); }
}
export const callStore = new CallStore();
