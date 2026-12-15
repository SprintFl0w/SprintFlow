/**
 * Subscribed-streams store — which stream channels the current user
 * cares about for realtime message notifications.
 *
 * The omni WebSocket path gains a `stream/{id}` segment per subscription
 * (see `omni-path.ts`), so `message.created` events arrive for streams
 * the user is not currently viewing — that is what powers "new message"
 * sounds for subscribed streams. The list refreshes on:
 *   - app start / login (dashboard layout),
 *   - every WebSocket (re)connect,
 *   - membership realtime events on channels we do receive,
 *   - `stream_added` notification pings (invite landed while we were
 *     not subscribed to that stream's channel yet).
 */
import { derived, writable } from "svelte/store";
import { browser } from "$app/environment";
import { streamsApi, streamSubscriptionsApi } from "$lib/services/api";
import { wsService } from "$lib/services/websocket";

export interface SubscribedStream {
	stream_id: string;
	is_muted: boolean;
	/** Null for team-reached streams — participants without a direct
	 * subscription row (they still receive message events + sounds). */
	subscription_id: string | null;
}

export const subscribedStreams = writable<SubscribedStream[]>([]);

/** Set of subscribed stream ids (convenience for path building / checks). */
export const subscribedStreamIds = derived(
	subscribedStreams,
	($streams) => new Set($streams.map((s) => s.stream_id)),
);

/**
 * Streams the current user PERSONALLY muted (sidebar-hidden).
 *
 * Kept beside the subscription list so the notification sound layer can
 * stay quiet about streams the user deliberately hid — a muted stream
 * still delivers realtime events (its omni channel remains on the path),
 * it just must not ping. Refreshed by the same debounced/coalesced cycle
 * as the subscriptions and patched optimistically by the mute/unmute
 * personal-channel events.
 */
export const mutedStreamIds = writable<Set<string>>(new Set());

/** True when the user personally muted this stream (hidden + quiet). */
export function isStreamPersonallyMuted(
	streamId: string | undefined | null,
): boolean {
	if (!streamId) return false;
	let muted = false;
	mutedStreamIds.subscribe((ids) => {
		muted = ids.has(streamId);
	})();
	return muted;
}

export function isStreamSubscribed(streamId: string | undefined | null): boolean {
	if (!streamId) return false;
	let subscribed = false;
	subscribedStreams.subscribe((streams) => {
		subscribed = streams.some((s) => s.stream_id === streamId);
	})();
	return subscribed;
}

export function isStreamMuted(streamId: string | undefined | null): boolean {
	if (!streamId) return false;
	let muted = false;
	subscribedStreams.subscribe((streams) => {
		muted = streams.some((s) => s.stream_id === streamId && s.is_muted);
	})();
	return muted;
}

let debounceTimer: ReturnType<typeof setTimeout> | null = null;
let inFlight = false;
let refreshAgain = false;
/** perf(2026-09): each omni socket (re)connect fires `connected` — the boot
 *  sequence opens 2 sockets, which used to trigger 2 extra back-to-back
 *  fetches on top of the app-start refresh. A fresh-successful refresh
 *  within this window is authoritative enough; skip the repeats.
 *  perf(2026-10-25): 10s (was 1.5s) — the omni socket currently
 *  RECONNECTS on every topic navigation (the path embeds topic:{id}, so
 *  each SPA nav leg fires `connected` and used to re-pull
 *  subscriptions/mine + streams/muted). The sound-gate list is cosmetic;
 *  join/leave events still land within the window's worst case. */
let lastSuccessAt = 0;
const REFRESH_MIN_INTERVAL_MS = 10_000;

/**
 * Refresh the subscription list from the REST API (debounced + coalesced
 * so bursts of realtime events cause one fetch).
 */
export function refreshSubscribedStreams(delayMs = 300): void {
	if (!browser) return;

	if (Date.now() - lastSuccessAt < REFRESH_MIN_INTERVAL_MS) return;

	if (debounceTimer) clearTimeout(debounceTimer);
	debounceTimer = setTimeout(async () => {
		debounceTimer = null;
		if (inFlight) {
			refreshAgain = true;
			return;
		}
		inFlight = true;
		try {
			do {
				refreshAgain = false;
				// Guard at FETCH time too: a coalesce request queued while a
				// fetch was in flight must not immediately re-run right after
				// that fetch already returned fresh data.
				if (Date.now() - lastSuccessAt < REFRESH_MIN_INTERVAL_MS) break;
				const response = await streamSubscriptionsApi.mySubscriptions();
				subscribedStreams.set(response.streams);
				// The personal mute set rides the same coalesced cycle — one
				// debounce window, two cheap reads (failures leave the old
				// set; the sound gate is cosmetic and self-corrects later).
				streamsApi
					.getMutedStreams()
					.then((ids) => mutedStreamIds.set(new Set(ids)))
					.catch(() => {});
				lastSuccessAt = Date.now();
			} while (refreshAgain);
		} catch (err) {
			console.warn("[SubscribedStreams] refresh failed:", err);
		} finally {
			inFlight = false;
		}
	}, delayMs);
}

/** Clear local state on logout. */
export function resetSubscribedStreams(): void {
	if (debounceTimer) {
		clearTimeout(debounceTimer);
		debounceTimer = null;
	}
	lastSuccessAt = 0;
	subscribedStreams.set([]);
	mutedStreamIds.set(new Set());
}

let realtimeHooked = false;

/**
 * Keep the store in sync with realtime membership changes.
 * One listener set per app lifetime — call from the dashboard layout.
 */
export function hookSubscriptionRealtime(): void {
	if (!browser || realtimeHooked) return;
	realtimeHooked = true;

	// Socket (re)connects — covers login, token refresh reconnects and
	// any missed events while offline.
	wsService.on("connected", () => refreshSubscribedStreams());

	// Membership churn on channels we happen to receive.
	wsService.on("stream.joined", () => refreshSubscribedStreams());
	wsService.on("stream.left", () => refreshSubscribedStreams());
	wsService.on("stream.subscription_added", () => refreshSubscribedStreams());
	wsService.on("stream.subscription_removed", () => refreshSubscribedStreams());
	wsService.on("stream.teams_assigned", () => refreshSubscribedStreams());

	// Personal mute toggles (arrive on MY user:{id} channel — my own action
	// from this or another tab). Patch the sound-gate set optimistically;
	// the next coalesced refresh re-reads the authoritative list.
	wsService.on("stream.muted", (data: any) => {
		if (!data?.stream_id) return;
		mutedStreamIds.update((ids) => new Set(ids).add(data.stream_id));
	});
	wsService.on("stream.unmuted", (data: any) => {
		if (!data?.stream_id) return;
		mutedStreamIds.update((ids) => {
			const next = new Set(ids);
			next.delete(data.stream_id);
			return next;
		});
	});

	// Direct invite while we are not on the stream's channel: the
	// notification ping arrives on the personal user channel.
	wsService.on("notification.created", (data: any) => {
		if (data?.notification_type === "stream_added") {
			refreshSubscribedStreams();
		}
	});
}
