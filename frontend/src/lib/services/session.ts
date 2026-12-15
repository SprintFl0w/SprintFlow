/**
 * Session helpers — read the logged-in user from localStorage.
 *
 * The app stores the authenticated user at login (`localStorage.user`,
 * written by Login.svelte). Components load it the same way at init
 * (root layout, dashboard layout, Sidebar) because slot props do not
 * reliably flow down to every runes-mode consumer — reading the session
 * store directly is the pattern that provably works everywhere.
 */
import { browser } from "$app/environment";
import { getApiUrl } from "$lib/api/config";

export interface SessionUser {
	id?: string;
	email?: string;
	name?: string | null;
	isSuperuser?: boolean;
	isVerified?: boolean;
	[key: string]: unknown;
}

/** The stored session user (or null when logged out / not in browser). */
export function getSessionUser(): SessionUser | null {
	if (!browser) return null;
	try {
		const raw = localStorage.getItem("user");
		if (!raw) return null;
		return JSON.parse(raw) as SessionUser;
	} catch {
		return null;
	}
}

/** The current user's id (or null when logged out). */
export function getSessionUserId(): string | null {
	return getSessionUser()?.id ?? null;
}

/**
 * Fetch the full /api/me profile and persist it as the session user.
 *
 * ⚠️ The login response carries ONLY tokens — no user object. Without this
 * the stored user has no `id`, `getSessionUserId()` returns null, and the
 * omni socket never subscribes to `user/{id}` — so mention/assignment/
 * invite pings (notification.created, stream.subscription_added) never
 * reach the client: no mention sound, no desktop popup, no realtime bell.
 *
 * perf(2026-09): the login handoff used to fire this twice (Login component
 * + dashboard layout both hydrate immediately after auth) — concurrent and
 * near-successive calls now share one request.
 */
const hydrationInFlight = new Map<string, Promise<SessionUser | null>>();
let hydrationDoneAt = 0;
const HYDRATION_TTL_MS = 5000;
let lastHydratedUser: SessionUser | null = null;
let lastHydratedToken: string | null = null;

export function hydrateSessionUser(
	token: string,
	_fallbackEmail?: string,
): Promise<SessionUser | null> {
	if (!browser) return Promise.resolve(null);
	// An older request must not hydrate a session which has since logged out
	// or switched accounts.
	if (localStorage.getItem("token") !== token) return Promise.resolve(null);
	// recently hydrated — reuse without a network round-trip
	if (lastHydratedToken === token && lastHydratedUser && Date.now() - hydrationDoneAt < HYDRATION_TTL_MS) {
		return Promise.resolve(lastHydratedUser);
	}
	// share the in-flight request (login component + layout boot race)
	const existing = hydrationInFlight.get(token);
	if (existing) return existing;
	const request = (async () => {
		try {
			const res = await fetch(getApiUrl("/me"), {
				headers: { Authorization: `Bearer ${token}` },
			});
			if (!res.ok) throw new Error(`status ${res.status}`);
			const me = await res.json();
			if (!me?.id) throw new Error("no id in /api/me");
			if (localStorage.getItem("token") !== token) return null;
			// the wire is camelCase (avatarUrl) but several surfaces read the
			// snake key (SidebarUserBar, rail, DM rows) — mirror it so an avatar
			// set outside this browser still shows on the next session
			if (me.avatarUrl && !me.avatar_url) me.avatar_url = me.avatarUrl;
			localStorage.setItem("user", JSON.stringify(me));
			lastHydratedUser = me as SessionUser;
			lastHydratedToken = token;
			hydrationDoneAt = Date.now();
			return lastHydratedUser;
		} catch (err) {
			console.warn("[Session] could not hydrate user profile:", err);
			return null;
		}
	})();
	hydrationInFlight.set(token, request);
	void request.then(
		() => { if (hydrationInFlight.get(token) === request) hydrationInFlight.delete(token); },
		() => { if (hydrationInFlight.get(token) === request) hydrationInFlight.delete(token); },
	);
	return request;
}
