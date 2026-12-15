/**
 * The MEETING PLACE helpers (2026-11-06 user ask): while a call is live
 * the dock follows every route — a user who navigated away (another
 * topic, a DM, /dashboard) needs ONE affordance to get back to where
 * the meeting lives.
 *
 * - `meetingPlaceUrl()` — the topic route for topic/DM meetings, the
 *   stream lobby for lobby meetings; null when nothing is live.
 * - `awayFromMeetingPlace()` — true when the CURRENT route is not that
 *   place (reactive: reads `page.url`, so call it inside templates or
 *   $derived/$effect).
 *
 * The affordance is a plain `<a href={meetingPlaceUrl()}>` (dock header
 * mini + rail button) — SvelteKit routes it client-side, and an anchor
 * keeps middle-click / new-tab semantics for free. No goto() needed.
 *
 * DMs ride the same topic route (`openDm` navigates to
 * `/streams/{host}/topics/{id}`) — no special casing needed.
 */
import { page } from "$app/state";
import { callStore } from "./state.svelte";

/** Where this live meeting lives (null when nothing is live). */
export function meetingPlaceUrl(): string | null {
	const live = callStore.active || callStore.connecting;
	if (!live) return null;
	if (callStore.topicId && callStore.streamId) {
		return `/streams/${callStore.streamId}/topics/${callStore.topicId}`;
	}
	// lobby meetings anchor to the stream's lobby view
	if (callStore.streamId) return `/streams/${callStore.streamId}?view=lobby`;
	return null;
}

/** Is the CURRENT route somewhere other than the meeting place? */
export function awayFromMeetingPlace(): boolean {
	if (!meetingPlaceUrl()) return false;
	if (callStore.topicId) {
		return page.url.pathname !== meetingPlaceUrl();
	}
	// lobby: at place only on the stream page WITH view=lobby
	return (
		page.url.pathname !== `/streams/${callStore.streamId}` ||
		page.url.searchParams.get("view") !== "lobby"
	);
}
