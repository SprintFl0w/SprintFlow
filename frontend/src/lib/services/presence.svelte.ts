/**
 * User presence — Online / Away / Offline.
 *
 * Sources of truth:
 * - boot hydration: `GET /api/presence` snapshot (derived server-side from
 *   user_account.last_seen_at + presence_status);
 * - live: `presence.updated` events on the shared `presence:all` omni
 *   channel (connect/disconnect + client-declared online/away);
 * - THIS tab's idle state: the client decides "away" after
 *   AWAY_AFTER_IDLE_MS without pointer/key input (only the client sees its
 *   input events) and declares "online" again on the next input. The omni
 *   ping loop (every 15s) keeps the server-side last_seen fresh.
 *
 * A surprising `offline` event (closed tab while ANOTHER tab is still
 * open on a different worker) is verified against the REST snapshot after
 * a short grace — the surviving tab's pings keep last_seen fresh, so the
 * premature offline flips back within seconds.
 */
import { browser } from "$app/environment";
import { presenceApi } from "$lib/services/api";
import { wsService } from "$lib/services/websocket";

export type PresenceStatus = "online" | "away" | "offline";

/** Idle threshold for the client-declared away state (15 minutes). */
export const AWAY_AFTER_IDLE_MS = 15 * 60 * 1000;

/** How often idle re-checks run. */
const IDLE_POLL_MS = 30_000;
/** Input events that count as activity. */
const ACTIVITY_EVENTS: string[] = [
	"pointermove",
	"pointerdown",
	"keydown",
	"wheel",
	"touchstart",
];

const state = $state<{ statuses: Record<string, PresenceStatus>; lastSeen: Record<string, string | null> }>({
	statuses: {},
	lastSeen: {},
});

let hydrated = false;
let hydrating: Promise<void> | null = null;
let myPresence: PresenceStatus | null = null; // what this tab last declared
let lastActivityAt = 0;
let idleTimer: ReturnType<typeof setInterval> | null = null;
let listenersHooked = false;
const offlineVerifications = new Set<string>();

function selfId(): string | null {
	try {
		const raw = localStorage.getItem("user");
		const me = raw ? JSON.parse(raw) : null;
		return me?.id ?? null;
	} catch {
		return null;
	}
}

function setStatus(userId: string, status: PresenceStatus) {
	if (state.statuses[userId] === status) return;
	state.statuses = { ...state.statuses, [userId]: status };
}

async function evaluateIdle() {
	const idleMs = Date.now() - lastActivityAt;
	const myId = selfId();
	if (!myId || !browser) return;

	if (idleMs >= AWAY_AFTER_IDLE_MS) {
		if (myPresence !== "away") {
			myPresence = "away";
			wsService.sendRaw({ type: "presence", status: "away" });
			setStatus(myId, "away");
		}
		return;
	}

	if (myPresence === "away") {
		// back under the threshold — declare online again
		myPresence = "online";
		wsService.sendRaw({ type: "presence", status: "online" });
		setStatus(myId, "online");
	} else if (myPresence === null && wsService.isOpen) {
		// first evaluation after boot — make sure the server knows we're here
		myPresence = "online";
		wsService.sendRaw({ type: "presence", status: "online" });
		setStatus(myId, "online");
	}
}

/**
 * An `offline` event can be premature when the user keeps another tab open
 * on a DIFFERENT worker (the disconnecting worker can't see that socket).
 * Verify against the REST snapshot — the surviving tab's pings keep
 * last_seen fresh, so a still-online user flips back within seconds.
 */
function scheduleOfflineVerification(userId: string) {
	if (offlineVerifications.has(userId)) return;
	offlineVerifications.add(userId);
	setTimeout(async () => {
		offlineVerifications.delete(userId);
		try {
			const data = await presenceApi.get([userId]);
			const status = data.statuses?.[userId];
			if (status === "online" || status === "away") {
				setStatus(userId, status);
				if (data.last_seen && userId in data.last_seen) {
					state.lastSeen = { ...state.lastSeen, [userId]: data.last_seen[userId] ?? null };
				}
			}
		} catch {
			/* snapshot failed — keep the offline the event reported */
		}
	}, 3000);
}

export const presenceStore = {
	get statuses(): Record<string, PresenceStatus> {
		return state.statuses;
	},

	/** Raw last_seen_at stamps (ISO strings) from the boot snapshot — the
	 *  "offline for N days" hover labels read this (2026-11). */
	get lastSeen(): Record<string, string | null> {
		return state.lastSeen;
	},

	/** How long ago the user was last seen, in ms (null when unknown). */
	lastSeenAgoMs(userId: string | null | undefined): number | null {
		if (!userId) return null;
		const iso = state.lastSeen[userId];
		if (!iso) return null;
		const t = new Date(iso).getTime();
		return Number.isFinite(t) ? Date.now() - t : null;
	},

	statusFor(userId: string | null | undefined): PresenceStatus {
		if (!userId) return "offline";
		return state.statuses[userId] ?? "offline";
	},

	/** Hydrate the boot snapshot once per page load (idempotent). */
	async hydrate(force = false): Promise<void> {
		if (!browser) return;
		if (hydrated && !force) return;
		if (hydrating) return hydrating;
		hydrating = (async () => {
			try {
				const data = await presenceApi.get();
				const statuses: Record<string, PresenceStatus> = {};
				for (const [uid, status] of Object.entries(data.statuses ?? {})) {
					if (status === "online" || status === "away" || status === "offline") {
						statuses[uid] = status;
					}
				}
				// locally-known states win over the (possibly lagging) snapshot
				state.statuses = { ...statuses, ...state.statuses };
				// last-seen stamps power the "offline for N days" hover labels
				// (2026-11): fill gaps, never clobber what we already have
				state.lastSeen = { ...(data.last_seen ?? {}), ...state.lastSeen };
				hydrated = true;
			} catch (e) {
				console.warn("[presence] hydrate failed:", e);
			} finally {
				hydrating = null;
			}
		})();
		return hydrating;
	},

	/** Start idle detection + live event listeners (idempotent). */
	start(): void {
		if (!browser || listenersHooked) return;
		listenersHooked = true;
		lastActivityAt = Date.now();

		const markActivity = () => {
			lastActivityAt = Date.now();
		};
		for (const evt of ACTIVITY_EVENTS) {
			document.addEventListener(evt, markActivity, { passive: true, capture: true });
		}
		document.addEventListener("visibilitychange", () => {
			// a tab becoming visible again is activity; a hidden tab says nothing
			if (document.visibilityState === "visible") markActivity();
		});

		wsService.on("presence.updated", (data: any) => {
			const userId = data?.user_id;
			const status = data?.status;
			if (!userId || (status !== "online" && status !== "away" && status !== "offline")) return;
			setStatus(userId, status);
			if (status === "offline") scheduleOfflineVerification(userId);
		});

		// our own socket lifecycle: a live connection means online
		wsService.on("connected", () => {
			if (myPresence !== "away") {
				myPresence = "online";
				const myId = selfId();
				if (myId) setStatus(myId, "online");
			}
		});

		idleTimer = setInterval(() => void evaluateIdle(), IDLE_POLL_MS);
		// evaluate once right away (covers wake-from-sleep etc.)
		void evaluateIdle();
	},

	stop(): void {
		if (idleTimer) {
			clearInterval(idleTimer);
			idleTimer = null;
		}
	},
};
