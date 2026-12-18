/**
 * Call join helpers — LiveKit meetings.

 *

 * MEETING-ONLY (2026-10 product decision): every call starts and is

 * answered as a MEETING (mic + camera + screen share) — there is no

 * voice-only join anymore. `joinEndpoint` upgrades whatever mode a

 * surface passes, and the backend coerces too.

 *

 * The backend mints an authorized join token per resource

 * (`/api/calls/topic/{id}/join`, `/api/calls/stream/{id}/join`).

 */
import { uiPrefSetEnum } from "$lib/utils/ui-prefs";

import { browser } from "$app/environment";

import { goto } from "$app/navigation";

import { fetchWithAuth } from "$lib/services/api";

import { callStore, type CallMode } from "$lib/services/calls.svelte";

import { uiPrefBool, uiPrefSetBool } from "$lib/utils/ui-prefs";
import { showDesktopNotification } from "$lib/services/desktop-notifications";



interface CallSessionDto {

    room: string;

    token: string;

    wsUrl: string;

    identity: string;

    mode: CallMode;

    topicId: string | null;

    streamId: string | null;

    /** Whether this meeting place opted into live transcription.

     * The DTO is a CamelizedBaseStruct → camelCase on the wire

     * (`transcriptionEnabled`); snake_case is accepted as a fallback so a

     * serializer flip can't silently disable the transcription UI. */

    transcription_enabled?: boolean;

    transcriptionEnabled?: boolean;

    /** Whisper language code this meeting place transcribes in ('' =
     * default: whisper-large-v3, English). Both wire casings accepted. */
    transcription_language?: string;

    transcriptionLanguage?: string;

    /** "Meeting started" message id in this meeting place's channel —
     * the maximized view's reply compose `>>ref`s it by default
     * (2026-11 meeting overhaul). The DTO is a CamelizedBaseStruct →
     * camelCase on the wire; snake_case is accepted as a fallback so a
     * serializer flip can't silently kill the thread (call started
     * before the feature → absent/null → plain messages). */
    meeting_message_id?: string | null;

    meetingMessageId?: string | null;

    /** Host-only call start (2026-12 Phase 2): true when the caller may
     * NOT start the room — the response carries NO token and the client
     * shows the waiting pill until `call.active` lands. */
    waiting?: boolean;

    /** Display name of the calling place on a waiting response (both wire
     * casings, like the other optional fields). */
    label?: string | null;

}



/** Transcription opt-in flag off the join response, both wire casings. */

function transcriptionFlag(session: CallSessionDto): boolean {

    return session.transcription_enabled === true || session.transcriptionEnabled === true;

}



/** Transcription language off the join response, both wire casings. */

function transcriptionLanguage(session: CallSessionDto): string {

    return session.transcriptionLanguage || session.transcription_language || "";

}



/** "Meeting started" message id off the join response, both casings. */
function meetingMessageIdOf(session: CallSessionDto): string | null {

    return session.meetingMessageId || session.meeting_message_id || null;

}



/**

 * Human error text off a failed call API response. ⚠️ Litestar puts the

 * human-readable refusal in `title` (`{"status":403,"title":"This

 * conversation is private.","detail":"Forbidden"}`) — reading only

 * `detail` showed EVERY refusal as the bare word "Forbidden", which is

 * how the DM-call 403s were reported as a mystery. Same rule the DM

 * policy toasts follow (`title || detail`).

 */

function callError(data: Record<string, unknown> | null | undefined, fallback: string): string {

    const title = typeof data?.title === "string" ? data.title.trim() : "";

    const detail = typeof data?.detail === "string" ? data.detail.trim() : "";

    const message = typeof data?.message === "string" ? data.message.trim() : "";

    return title || detail || message || fallback;

}



/** Per-join options. */
export interface JoinCallOptions {

    /** EXPLICIT transcription opt-in for THIS join (2026-11-12 user ask:
     * "disable automatic transcription on start"). Sent ONLY by the dock
     * CC toggle's rejoin — the backend embeds the sf-transcriber dispatch
     * into the token when this rides AND the meeting place still consents.
     * Normal call starts omit it, so a consent flag left on by a past
     * recording/toggle never auto-spawns the worker; the response's
     * `transcriptionEnabled` seeds the CC button off either way. */
    transcribe?: boolean;

}

async function joinEndpoint(path: string, mode: CallMode, opts?: JoinCallOptions): Promise<CallSessionDto> {

    // MEETING-ONLY: every join is a meeting join (mic + camera + screen

    // share). Whatever a surface passes — a legacy `?call=voice` invite

    // link, a stale "Voice" bell row, an old raid ring — upgrades here,

    // the one place every join request is built. The backend coerces too,

    // so even a non-updated client gets meeting tokens.

    mode = "meeting";

    const res = await fetchWithAuth(path, {

        method: "POST",

        headers: { "Content-Type": "application/json" },

        // `transcribeOptIn` (camelCase — the backend DTO is a
        // CamelizedBaseStruct); absent on normal starts by design.
        body: JSON.stringify({ mode, ...(opts?.transcribe ? { transcribeOptIn: true } : {}) }),

    });

    const data = await res.json().catch(() => ({}));

    if (!res.ok) {

        throw new Error(callError(data, "Could not join the call"));

    }

    return data as CallSessionDto;

}



export async function joinTopicCall(topicId: string, mode: CallMode, opts?: JoinCallOptions): Promise<void> {

    const session = await joinEndpoint(`/api/calls/topic/${topicId}/join`, mode, opts);

    // Host-only call start (2026-12 Phase 2): a waiting answer carries NO
    // token — surface the waiting pill and return without joining. The
    // pill flips to Join when `call.active` lands for this room.
    if (session.waiting === true) {
        callStore.waitingFor = { scope: "topic", id: topicId, label: session.label || "" };
        return;
    }

    callStore.waitingFor = null;

    await callStore.join({

        room: session.room,

        token: session.token,

        wsUrl: session.wsUrl,

        mode: session.mode,

        topicId: session.topicId,

        streamId: session.streamId,

        transcriptionEnabled: transcriptionFlag(session),

        transcriptionLanguage: transcriptionLanguage(session),

        meetingMessageId: meetingMessageIdOf(session),

    });

}



export async function joinStreamCall(streamId: string, mode: CallMode, opts?: JoinCallOptions): Promise<void> {

    const session = await joinEndpoint(`/api/calls/stream/${streamId}/join`, mode, opts);

    // Host-only call start, lobby flavor (2026-12 Phase 2) — same waiting
    // contract as the topic join.
    if (session.waiting === true) {
        callStore.waitingFor = { scope: "stream", id: streamId, label: session.label || "" };
        return;
    }

    callStore.waitingFor = null;

    await callStore.join({

        room: session.room,

        token: session.token,

        wsUrl: session.wsUrl,

        mode: session.mode,

        topicId: session.topicId,

        streamId: session.streamId,

        transcriptionEnabled: transcriptionFlag(session),

        transcriptionLanguage: transcriptionLanguage(session),

        meetingMessageId: meetingMessageIdOf(session),

    });

}



/** Shareable invite URL for the current page anchored call. */

export function callInviteUrl(mode: CallMode): string {

    return `${window.location.origin}${window.location.pathname}?call=${mode}`;

}



/** Read the `?call=voice|meeting` invite param, if any. */

export function callModeFromQuery(query: URLSearchParams): CallMode | null {

    const raw = query.get("call");

    if (raw === "voice" || raw === "meeting") return raw;

    return null;

}



export interface RaidResult {

    notified: number;

    callsEnabled: boolean;

}



/**

 * Join a live call from any surface (sidebar call list, phone button,

 * bell) — fires the join request from the click itself (works for every

 * user regardless of page state) and navigates to the topic/lobby — the

 * dock is global, so it appears on arrival. One automatic retry covers

 * transient races; a final failure is shown in the dock's error strip.

 *

 * MEETING-ONLY: the row's mode (possibly a stale "Voice") is ignored —

 * the join request is always a meeting.

 */

export async function joinLiveCall(call: {

    mode: string;

    topicId?: string;

    streamId?: string;

}): Promise<void> {

    const mode: CallMode = "meeting";

    const attempt = call.topicId

        ? () => joinTopicCall(call.topicId as string, mode)

        : call.streamId

        ? () => joinStreamCall(call.streamId as string, mode)

        : null;

    if (!attempt) return;

    if (browser) {

        if (call.topicId && call.streamId) {

            void goto(`/streams/${call.streamId}/topics/${call.topicId}`);

        } else if (call.streamId) {

            // the lobby call joins the LOBBY surface: write memory=lobby first — the
            // bare route opens the remembered view (no ?view=lobby exists)
            uiPrefSetEnum("streamView", "lobby");
            void goto(`/streams/${call.streamId}`);

        }

    }

    (async () => {

        try {

            await attempt();

        } catch (e: any) {

            // first failure: brief pause (auth refresh / blip), then retry

            await new Promise((r) => setTimeout(r, 1200));

            try {

                await attempt();

            } catch (e2: any) {

                console.error("Call join failed:", e2?.message || e2);

                callStore.error = e2?.message || "Could not join the call";

                callStore.connecting = false;

            }

        }

    })();

}



/**

 * END MEETING — hang the call up for EVERY participant (meeting caller

 * or superuser only; the backend enforces it). The LiveKit room is

 * deleted, so our own client disconnects via RoomEvent.Disconnected and

 * the dock tears down on its own; a safety leave covers a hung server.

 */

export async function endCall(call: { topicId?: string; streamId?: string }): Promise<void> {

    const path = call.topicId

        ? `/api/calls/topic/${call.topicId}/end`

        : call.streamId

        ? `/api/calls/stream/${call.streamId}/end`

        : null;

    if (!path) return;

    try {

        const res = await fetchWithAuth(path, { method: "POST" });

        if (!res.ok) {

            const body = await res.json().catch(() => ({}));

            throw new Error(callError(body, "Could not end the call"));

        }

    } catch (e: any) {

        console.error("End call failed:", e?.message || e);

        callStore.error = e?.message || "Could not end the call";

        return;

    }

    // DeleteRoom disconnects us — teardown usually already happened

    setTimeout(() => {

        if (callStore.active || callStore.connecting) void callStore.leave();

    }, 2_500);

}



/**

 * Raid call — ring EVERYONE subscribed to the stream lobby.

 *

 * Works with or without LiveKit configured: the ring (realtime event +

 * desktop notifications) is pure SprintFlow. `callsEnabled` tells the

 * caller whether recipients can join real media or only open the lobby.

 */

export async function startRaidCall(streamId: string, mode: CallMode): Promise<RaidResult> {

    const res = await fetchWithAuth(`/api/calls/stream/${streamId}/raid`, {

        method: "POST",

        headers: { "Content-Type": "application/json" },

        body: JSON.stringify({ mode }),

    });

    const data = await res.json().catch(() => ({}));

    if (!res.ok) {

        throw new Error(callError(data, "Could not start the raid call"));

    }

    return { notified: data.notified ?? 0, callsEnabled: data.calls_enabled === true };

}



/**

 * NUDGE — a DIRECT raid ring to ONE user (profile-card action).

 *

 * Publishes the urgent `call.raid` event on the target's personal

 * `user:{id}` channel (ring + banner wherever they are in the app) and

 * desktop-notifies them. Works with or without LiveKit exactly like a

 * stream raid. Throttled server-side (one ring per caller+target per 10s).

 */

export async function nudgeUser(userId: string, streamId?: string | null): Promise<{

    notified: number;

    callsEnabled: boolean;

    streamId: string | null;

}> {

    const res = await fetchWithAuth(`/api/calls/user/${userId}/nudge`, {

        method: "POST",

        headers: { "Content-Type": "application/json" },

        body: JSON.stringify({ stream_id: streamId ?? null }),

    });

    const data = await res.json().catch(() => ({}));

    if (!res.ok) {

        throw new Error(callError(data, "Could not nudge this user"));

    }

    return {

        notified: data.notified ?? 0,

        callsEnabled: data.calls_enabled === true,

        streamId: data.stream_id ?? null,

    };

}




const CALL_ALERT_DEDUPE_MS = 15_000;
const recentDesktopCallAlerts = new Map<string, number>();
const UUID_RE =
	/\b[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b/gi;

function cleanCallAlertText(value: unknown, fallback = ""): string {
	if (typeof value !== "string") return fallback;
	const cleaned = value
		.replace(UUID_RE, "")
		.replace(/\s{2,}/g, " ")
		.replace(/\s+([,.;:!?])/g, "$1")
		.replace(/(?:\s*[-–—:]\s*)+$/g, "")
		.trim();
	return cleaned || fallback;
}

function firstCallText(data: Record<string, unknown>, ...keys: string[]): string {
	for (const key of keys) {
		const value = cleanCallAlertText(data[key]);
		if (value) return value;
	}
	return "";
}

function currentUserId(): string {
	if (!browser) return "";
	try {
		const raw = localStorage.getItem("user");
		const user = raw ? JSON.parse(raw) : null;
		return typeof user?.id === "string" ? user.id : "";
	} catch {
		return "";
	}
}

function callEventIsMine(data: Record<string, unknown>): boolean {
	const me = currentUserId();
	if (!me) return false;

	const actorId =
		data.caller_id ??
		data.callerId ??
		data.actor_id ??
		data.actorId ??
		data.created_by_id ??
		data.createdById ??
		data.user_id ??
		data.userId;

	return actorId != null && String(actorId) === me;
}

function callAlertKey(data: Record<string, unknown>): string {
	// Direct nudges carry no room/topic/stream — key by WHO nudged WHOM so
	// two different nudgers never dedupe each other into one popup.
	if (data.direct === true) {
		return `nudge:${String(data.target_id ?? "me")}:${String(data.actor_id ?? "")}`;
	}
	return String(
		data.room ??
		data.room_name ??
		data.roomName ??
		data.topic_id ??
		data.topicId ??
		data.stream_id ??
		data.streamId ??
		"call",
	);
}

function shouldEmitDesktopCallAlert(data: Record<string, unknown>): boolean {
	if (!browser) return false;
	if (callEventIsMine(data)) return false;

	// DIRECT NUDGES are not tied to a room — they fire from a person and
	// must always ring through (the pair throttle lives server-side).
	// Only the TARGET sees the popup: other sessions of the nudge event
	// (none today — it publishes on user:{target}) stay silent.
	if (data.direct === true) {
		return String(data.target_id ?? "") === currentUserId();
	}

	const room = String(data.room ?? data.room_name ?? data.roomName ?? "");
	if (room && callStore.currentRoomName === room) return false;
	// The user LEFT this room via the Leave button — they opted out of the
	// call: no desktop popup for it while it runs on (ring suppression
	// mirrors this in calls/events.ts).
	if (room && callStore.hasLeftRoom(room)) return false;

	const key = callAlertKey(data);
	const now = Date.now();
	const previous = recentDesktopCallAlerts.get(key) ?? 0;
	if (now - previous < CALL_ALERT_DEDUPE_MS) return false;

	recentDesktopCallAlerts.set(key, now);
	for (const [k, at] of recentDesktopCallAlerts) {
		if (now - at > CALL_ALERT_DEDUPE_MS * 4) recentDesktopCallAlerts.delete(k);
	}

	return true;
}

function showIncomingCallDesktopAlert(
	data: Record<string, unknown>,
	kind: "call" | "raid",
): void {
	if (!shouldEmitDesktopCallAlert(data)) return;

	const caller = firstCallText(
		data,
		"caller_name",
		"callerName",
		"actor_name",
		"actorName",
		"created_by_name",
		"createdByName",
		"user_name",
		"userName",
		"name",
	);

	const place = firstCallText(
		data,
		"label",
		"topic_subject",
		"topicSubject",
		"stream_name",
		"streamName",
		"room_label",
		"roomLabel",
	);

	// A DIRECT nudge (profile-card ring) arrives with direct: true and no
	// stream — retitle so the popup reads "Nudge from X", not a raid.
	const isDirectNudge = data.direct === true;
	const isNudgedAtMe =
		isDirectNudge && String(data.target_id ?? "") === currentUserId();

	const title =
		kind === "raid"
			? isNudgedAtMe
				? caller
					? `Nudge from ${caller}`
					: "Someone nudged you"
				: caller
					? `Raid call from ${caller}`
					: "Incoming raid call"
			: caller
				? `Incoming call from ${caller}`
				: "Incoming SprintFlow call";

	const body =
		place ||
		(kind === "raid"
			? isNudgedAtMe
				? "A direct ring to get your attention."
				: "Open SprintFlow to join the raid."
			: "Open SprintFlow to answer.");

	const sid = String(data.stream_id ?? data.streamId ?? "") || null;
	const tid = String(data.topic_id ?? data.topicId ?? "") || null;

	void showDesktopNotification({
		title,
		body,
		tag: `call-${callAlertKey(data)}`,
		// Calls & raids answer to the "Calls & raids" family toggle
		// (Settings → Alerts) in addition to the desktop master switch.
		family: "call",
		force: true,
		data: {
			notification_type: kind === "raid" ? "call_raid" : "call_incoming",
			topic_id: tid,
			stream_id: sid,
			// SPA route for sw.js click navigation (topic → stream → root).
			url: tid && sid ? `/streams/${sid}/topics/${tid}` : sid ? `/streams/${sid}` : "/",
		},
	});
}

let callEventsRegistered = false;



/** Row shape of `GET /api/calls/active`. The ActiveCall DTO is a

 * CamelizedBaseStruct → camelCase on the wire (topicId, streamId,

 * streamName, isDm, resourceId); snake_case is accepted as a fallback so

 * a future serializer flip can't silently strip the ids again (that exact

 * regression made bell Join a silent no-op after a tab reopen). */

type ActiveCallRow = Record<string, unknown>;



function pickRow(row: ActiveCallRow, snake: string, camel: string): string | undefined {

    const v = row[camel] ?? row[snake];

    return v == null ? undefined : String(v);

}



function rowToSync(row: ActiveCallRow) {

    return {

        room: String(row.room ?? ""),

        participants: Number(row.participants ?? 1),

        mode: row.mode === "meeting" ? "meeting" : "voice",

        scope: pickRow(row, "scope", "scope"),

        resourceId: pickRow(row, "resource_id", "resourceId"),

        topicId: pickRow(row, "topic_id", "topicId"),

        streamId: pickRow(row, "stream_id", "streamId"),

        label: (row.label as string | null | undefined) ?? undefined,

        streamName: pickRow(row, "stream_name", "streamName"),

        isDm: row.isDm === true || row.is_dm === true,

    };

}



/** Shared fetch+map for both call-list scopes. The >0-participant filter

 * lives in the store — the all-view must see (and pin) the room this tab

 * is joined to even while the media server briefly reports 0. */

async function fetchActiveRows(query: string) {

    const res = await fetchWithAuth(`/api/calls/active${query}`);

    if (!res.ok) return null;

    const data = await res.json().catch(() => null);

    return ((data?.rooms ?? data ?? []) as ActiveCallRow[]).map(rowToSync);

}



/**

 * Reconcile the live-call map against the media server: rooms that exist

 * stay (with fresh counts/labels), rooms that vanished (a `call.ended`

 * webhook missed while we were offline) are dropped — animations stop.

 */

/** perf(2026-10-25 boot-burst): boot hydration + the WS `connected`
 *  handler both reconcile within seconds of each other — one request per
 *  2s window, shared in-flight promise. A reconnect after the window still
 *  refreshes immediately, so offline catch-up is unaffected. */
const ACTIVE_REFRESH_MIN_INTERVAL_MS = 2000;
let activeRefreshInflight: Promise<void> | null = null;
let activeRefreshedAt = 0;

async function refreshActiveCalls(): Promise<void> {

    if (activeRefreshInflight) return activeRefreshInflight;

    if (Date.now() - activeRefreshedAt < ACTIVE_REFRESH_MIN_INTERVAL_MS) return;

    activeRefreshInflight = (async () => {

        try {

            const rows = await fetchActiveRows("");

            if (rows) callStore.syncLiveCalls(rows);

        } catch {

            /* calls are optional — indicators just stay as they are */

        } finally {

            activeRefreshedAt = Date.now();

            activeRefreshInflight = null;

        }

    })();

    return activeRefreshInflight;

}



/**

 * Reconcile the SUPERUSER all-scope list (`?view=all`): every live room

 * on the server, DMs included but labeled "Direct message". The backend

 * clamps non-superusers to their own list, so a stale toggle on a demoted

 * account just resolves to the same rooms as the regular list.

 */

async function refreshAllActiveCalls(): Promise<void> {

    try {

        const rows = await fetchActiveRows("?view=all");

        if (rows) callStore.syncAllCalls(rows);

    } catch {

        /* oversight list is best-effort */

    }

}



/**

 * Dock toggle: switch the dock's call list between the user-scoped map

 * and the platform-wide map (superuser). Turning it OFF clears the

 * all-rooms map so foreign rooms never linger stale.

 */

export async function setAllCallsScope(on: boolean): Promise<void> {

    callStore.allScope = on;

    // remember the oversight toggle across reloads (only superusers see the

    // switch, and non-superusers are clamped server-side anyway)

    uiPrefSetBool("callsAllScope", on);

    if (on) {

        void refreshAllActiveCalls();

        // Same media-server race as the boot hydration: a call that just

        // went live can still report 0 participants and get filtered.

        // Fire-and-forget settle passes re-reconcile over the next few

        // seconds WITHOUT an awaited chain — the join navigation must

        // never be able to orphan the toggle's bookkeeping. The dock

        // additionally synthesizes the current room from live state, so

        // these passes only need to catch FOREIGN rooms.

        for (const delay of [2_000, 5_000, 9_000]) {

            setTimeout(() => {

                if (callStore.allScope) void refreshAllActiveCalls();

            }, delay);

        }

    } else {

        callStore.syncAllCalls([]);

    }

}



/** Reconciliation interval — missed `call.ended` events self-heal here. */

const CALLS_REFRESH_MS = 60_000;



/**

 * Subscribe the omni websocket to call lifecycle events (idempotent).

 * `call.active` arrives when someone starts/joins, `call.ended` from the

 * LiveKit room_finished webhook (and when the last participant leaves),

 * `call.participants` from join/leave and `call.raid` when someone rings

 * the whole lobby.

 */

export function registerCallEvents(ws: {

    on: (event: string, handler: (data: any) => void) => void;

}): void {

    if (callEventsRegistered) return;

    callEventsRegistered = true;

    ws.on("call.active", (data: Record<string, unknown>) => {
		// Keep the existing store behavior (live-call bookkeeping + Web Audio
		// ringtone) and add a native desktop fallback for Safari/macOS, where
		// background Web Audio may be suspended.
		callStore.handleCallActive(data as Parameters<typeof callStore.handleCallActive>[0]);
		showIncomingCallDesktopAlert(data, "call");
	});

    ws.on("call.participants", (data: { room?: string; count?: number }) => {

        if (!data.room) return;

        // count 0 = everyone left → the store drops the room (animations stop)

        callStore.markLive(data.room, data.count ?? 1);

    });

    ws.on("call.ended", (data: { room?: string }) => {

        if (data.room) callStore.markEnded(data.room);

        // Host-only call start (2026-12 Phase 2): the meeting is over — a
        // pill still waiting for this room would never flip (its
        // `call.active` is never coming), so drop it.
        if (data.room) callStore.clearWaitingForRoom(data.room);

    });

    ws.on("call.recording", (data: { room?: string; recording?: boolean }) => {

        if (data.room) callStore.applyRecordingEvent(data.room, data.recording === true);

    });

    ws.on("call.raid", (data: Record<string, unknown>) => {
		callStore.handleRaidEvent(data as Parameters<typeof callStore.handleRaidEvent>[0]);
		showIncomingCallDesktopAlert(data, "raid");
	});

    // Hydrate live rooms once on boot (a page refresh — or a tab reopened

    // while a call was running — must still show live indicators AND the

    // calling-place labels — topic subject / stream name / DM peer,

    // resolved server-side per viewer), then reconcile every minute so

    // missed end-events self-heal. The first hydration also RINGS for

    // ongoing calls the returning user can join: no `call.active` event

    // will ever arrive for a call that started while the tab was closed.

    // ⚠️ One quick SECOND pass covers the boot race where the media

    // server still reports 0 participants for a call that just went live

    // (the room list lags the first join by a beat) — without it the

    // returning user misses both the ring and the dock row for a full

    // reconcile minute.

    const bootHydration = async (): Promise<void> => {

        await refreshActiveCalls();

        if (

            callStore.liveCallList().length === 0 &&

            !callStore.active &&

            !callStore.connecting

        ) {

            await new Promise((r) => setTimeout(r, 3_500));

            await refreshActiveCalls();

        }

        callStore.alertReturningUser();

    };

    void bootHydration();

    if (browser) {

        const timer = setInterval(() => {

            // background tabs don't need fresh badges — skip the churn

            if (document.visibilityState !== "visible") return;

            void refreshActiveCalls();

            // superuser oversight list reconciles on the same cadence (foreign

            // rooms send no realtime events to this client — no channels)

            if (callStore.allScope) void refreshAllActiveCalls();

        }, CALLS_REFRESH_MS);

        // one app-lifetime interval; stop it if the page is being torn down

        window.addEventListener("pagehide", () => clearInterval(timer), { once: true });

    }

}