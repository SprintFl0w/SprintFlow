import type {
	Attachment,
	FeatureFlags,
	Message,
	MessageReaction,
	Notification,
	NotificationList,
	ReactionAggregate,
	SprintStats,
	SprintSummary,
	Stream,
	StreamActivityItem,
	StreamLibraryItem,
	Team,
	TeamCreate,
	TeamMember,
	TeamMemberModify,
	TeamMemberUpdate,
	TeamUpdate,
	Topic,
	TopicParticipantsResponse,
	User,
} from "$lib/types";
import { wsService } from "$lib/services/websocket";
import { API_BASE, IS_MOBILE, getApiUrl } from "$lib/api/config";
import { isNativeSession, MobileSessionExpiredError, refreshMobileSession } from "$lib/services/native/secure-session";
export { API_BASE };
let isRefreshing = false;
const refreshWaiters: Array<{
	resolve: (token: string) => void;
	reject: (err: unknown) => void;
}> = [];
let refreshTimer: ReturnType<typeof setInterval> | null = null;

// Access tokens live 30 days (backend, guards.py — raised from 7 in
// 2026-12 so the JWT, the `token` cookie for <img> auth, and the WS
// ?token= param all expire together AFTER the frontend's refresh
// threshold); refresh once they are older than 5/6 of their TTL so the
// session slides forward forever while in use — and a tab that sleeps
// for weeks still refreshes on wake instead of hitting a wall.
const TOKEN_REFRESH_AFTER_MS = 25 * 24 * 60 * 60 * 1000;
// Cross-tab lock so parallel tabs never race the rotating refresh token
// (presenting a just-rotated token would revoke the whole token family
// server-side and log every tab out).
const REFRESH_LOCK_KEY = "sf-refresh-lock";
const REFRESH_LOCK_TTL_MS = 10000;

/**
 * The /login URL carrying the current in-app location as `?next=` so the
 * login page (and the SIGNED OAuth state) can restore it after auth —
 * invite links carry `?call=meeting` and losing it kills the auto-join.
 * Same-origin app paths only — never navigate off-app with it.
 */
function loginUrlWithNext(): string {
	if (typeof window === "undefined") return "/login";
	// Already on the login page (or heading there) — never wrap it in
	// another ?next=, or login bounces /login?next=/login?next=… forever.
	if (window.location.pathname === "/login") return "/login";
	const wanted = window.location.pathname + window.location.search;
	// A `?call=`-style invite param may already have been consumed off the
	// URL by the time a 401 surfaces — the auth-bounce stash holds the
	// ORIGINAL full URL (written before the strip in the same mount flush).
	const stashed = localStorage.getItem("sprintflow-last-route") || "";
	const target =
		!wanted.includes("?") && stashed.split("?")[0] === wanted && stashed.includes("?") ? stashed : wanted;
	const safe = target.startsWith("/") && !target.startsWith("//") && !target.startsWith("/\\");
	return safe ? `/login?next=${encodeURIComponent(target)}` : "/login";
}

function decodeTokenIat(token: string): number | null {
	try {
		const payload = token.split(".")[1];
		if (!payload) return null;
		const json = atob(payload.replace(/-/g, "+").replace(/_/g, "/"));
		const claims = JSON.parse(json) as { iat?: number };
		return typeof claims.iat === "number" ? claims.iat * 1000 : null;
	} catch {
		return null;
	}
}

export function tokenNeedsRefresh(token: string): boolean {
	const iat = decodeTokenIat(token);
	if (iat === null) return false;
	return Date.now() - iat > TOKEN_REFRESH_AFTER_MS;
}

function acquireRefreshLock(): boolean {
	const raw = localStorage.getItem(REFRESH_LOCK_KEY);
	if (raw) {
		try {
			const { ts } = JSON.parse(raw) as { ts: number };
			if (Date.now() - ts < REFRESH_LOCK_TTL_MS) return false;
		} catch {
			/* stale/corrupt lock — overwrite below */
		}
	}
	localStorage.setItem(REFRESH_LOCK_KEY, JSON.stringify({ ts: Date.now() }));
	return true;
}

function releaseRefreshLock(): void {
	localStorage.removeItem(REFRESH_LOCK_KEY);
}

/** Wait for another tab's refresh to land a fresh token in localStorage. */
async function waitForSiblingRefresh(
	timeoutMs = 8000,
): Promise<string | null> {
	const deadline = Date.now() + timeoutMs;
	while (Date.now() < deadline) {
		await new Promise((r) => setTimeout(r, 250));
		const token = localStorage.getItem("token");
		if (token && !tokenNeedsRefresh(token)) return token;
	}
	return null;
}

function getAuthHeaders() {
	const token = localStorage.getItem("token");
	return {
		Authorization: `Bearer ${token}`,
		"Content-Type": "application/json",
	};
}

function notifySubscribers(token: string) {
	refreshWaiters.forEach((w) => w.resolve(token));
	refreshWaiters.length = 0;
}

function rejectSubscribers(err: unknown) {
	refreshWaiters.forEach((w) => w.reject(err));
	refreshWaiters.length = 0;
}

/**
 * Refresh the access token for callers that cannot use `fetchWithAuth` — the
 * XHR upload transport (ATT-010) is the only one. Null on any failure: an
 * upload reports its own problem rather than throwing into a composer.
 */
export async function refreshAuthToken(): Promise<string | null> {
	try {
		return await refreshToken();
	} catch (error) {
		console.error("[AuthToken] refreshAuthToken failed:", error);
		return null;
	}
}

/**
 * POST /api/access/refresh with transient-failure retries (2026-12-12,
 * "token loss bug is back"): a deploy window / granian restart makes the
 * refresh endpoint 5xx (or drop the connection) for a couple of seconds —
 * that MUST NOT cost the session. Two quick retries (≈1.6s total) stay
 * well inside the 10s cross-tab refresh lock. 5xx/429 and network errors
 * are retried; any other status (200, 401, 400…) is final for this call.
 */
const REFRESH_RETRY_DELAYS_MS = [400, 1200];

async function fetchRefreshWithRetry(): Promise<Response> {
	let lastError: unknown = null;
	for (let attempt = 0; attempt <= REFRESH_RETRY_DELAYS_MS.length; attempt++) {
		if (attempt > 0) {
			await new Promise((r) => setTimeout(r, REFRESH_RETRY_DELAYS_MS[attempt - 1]));
		}
		try {
			const response = await fetch(`${API_BASE}/access/refresh`, {
				method: "POST",
				credentials: "include",
			});
			if (response.status >= 500 || response.status === 429) {
				lastError = new Error(`Refresh endpoint HTTP ${response.status}`);
				continue;
			}
			return response;
		} catch (error) {
			lastError = error; // network failure — retry, then surface it
		}
	}
	throw lastError ?? new Error("Refresh endpoint unreachable");
}

async function refreshToken(): Promise<string> {
	if (isRefreshing) {
		return new Promise<string>((resolve, reject) => {
			refreshWaiters.push({ resolve, reject });
		});
	}

	// Another tab may be mid-refresh; wait for its result instead of
	// presenting the same (about-to-rotate) refresh token a second time.
	if (!acquireRefreshLock()) {
		const sibling = await waitForSiblingRefresh();
		if (sibling) return sibling;
		if (!acquireRefreshLock()) {
			throw new Error("Token refresh lock busy");
		}
	}

	isRefreshing = true;
	const refreshStart = Date.now();
	console.log(`[AuthToken] Refresh started at ${new Date().toISOString()}`);

	try {
		if (isNativeSession()) {
			const newToken = await refreshMobileSession();
			localStorage.setItem("token", newToken);
			wsService.refreshWithCurrentToken();
			notifySubscribers(newToken);
			return newToken;
		}
		const response = await fetchRefreshWithRetry();

		if (!response.ok) {
			const elapsed = Date.now() - refreshStart;
			console.error(
				`[AuthToken] Refresh failed (${elapsed}ms): HTTP ${response.status}`,
			);
			rejectSubscribers(new Error(`Refresh failed: HTTP ${response.status}`));
			if (response.status === 401) {
				// DEFINITIVE rejection (2026-12-12 token-loss fix): no cookie,
				// or an invalid/expired/revoked refresh family — the session
				// is truly dead, so drop the token and land on /login.
				localStorage.removeItem("token");
				console.log("[AuthToken] Redirecting to login...");
				window.location.href = loginUrlWithNext();
			}
			// ⚠️ ANY other non-ok status is NOT proof the session died (a
			// mid-deploy 502, a throttled 429 after retries…). Keep the
			// token — a stale token merely 401s again; a wiped one costs
			// the user their session. The next tick / wake-check retries.
			throw new Error(`Refresh failed: HTTP ${response.status}`);
		}

		// Backend sends OAuth2 response with access_token in JSON body
		const data = (await response.json()) as { access_token?: string };
		const newToken = data.access_token;

		if (!newToken) {
			throw new Error("No access_token found in refresh response");
		}

		const elapsed = Date.now() - refreshStart;
		localStorage.setItem("token", newToken);
		console.log(`[AuthToken] Refresh OK in ${elapsed}ms (session slid forward)`);

		// Re-authenticate the realtime socket so it never runs on stale
		// credentials (it would silently degrade to anonymous subscriptions)
		wsService.refreshWithCurrentToken();

		notifySubscribers(newToken);
		return newToken;
	} catch (error) {
		rejectSubscribers(error);
		if (error instanceof MobileSessionExpiredError) {
			localStorage.removeItem("token");
			localStorage.removeItem("user");
			window.location.href = loginUrlWithNext();
		}
		throw error;
	} finally {
		isRefreshing = false;
		releaseRefreshLock();
	}
}

function checkAndRefreshToken() {
	const token = localStorage.getItem("token");
	if (!token) {
		console.log("[AuthToken] Auto-refresh: No token found, stopping timer");
		stopAutoRefresh();
		return;
	}
	if (!tokenNeedsRefresh(token)) return;
	refreshToken().catch((error) => {
		console.error("[AuthToken] Auto-refresh failed:", error);
	});
}

export function startAutoRefresh() {
	if (refreshTimer) return;

	console.log("[AuthToken] Starting auto-refresh (checks every 10 min)");
	// Initial check shortly after startup (also covers tokens from a
	// previous session that may be past their refresh threshold)
	setTimeout(checkAndRefreshToken, 5000);
	refreshTimer = setInterval(checkAndRefreshToken, 10 * 60 * 1000);
	// 2026-12 (team: sessions degrading after idle): a tab that sleeps
	// for days must refresh the MOMENT the user returns — not at the next
	// 10-minute tick. Background tabs throttle timers, so hook the same
	// wake event the WS layer uses.
	if (typeof document !== "undefined") {
		document.addEventListener("visibilitychange", () => {
			if (!document.hidden) checkAndRefreshToken();
		});
	}
}

export function stopAutoRefresh() {
	if (refreshTimer) {
		clearInterval(refreshTimer);
		refreshTimer = null;
	}
}

export async function fetchWithAuth(
	url: string,
	options: RequestInit = {},
): Promise<Response> {
	// Keep legacy callers that pass /api/... in sync with the configured
	// backend origin (mobile builds cannot resolve those paths against the
	// WebView's https://localhost origin).
	const requestUrl = IS_MOBILE && /^\/?api(?:\/|[?#]|$)/.test(url) ? getApiUrl(url) : url;
	const headers: Record<string, string> = {
		...getAuthHeaders(),
		...(options.headers as Record<string, string> | undefined),
	};
	// FormData bodies carry a browser-generated multipart boundary; a forced
	// JSON content-type hides it and the backend sees an empty form (this made
	// every avatar/team/stream-logo upload fail with 400 "Missing 'file'
	// part"). Drop the header for multipart bodies and let fetch() set it.
	if (typeof FormData !== "undefined" && options.body instanceof FormData) {
		delete headers["Content-Type"];
		delete headers["content-type"];
	}
	const response = await fetch(requestUrl, {
		...options,
		headers,
		credentials: "include", // Include cookies for refresh token
	});

	if (
		response.status === 401 &&
		(!isNativeSession() || (
			!!localStorage.getItem("token") && headers.Authorization === `Bearer ${localStorage.getItem("token")}`
		)) &&
		(!isRefreshing || isNativeSession())
	) {
		try {
			const newToken = await refreshToken();
			const newHeaders = { ...headers, Authorization: `Bearer ${newToken}` };
			return await fetch(requestUrl, {
				...options,
				headers: newHeaders,
				credentials: "include",
			});
		} catch (error) {
			console.error("Token refresh failed:", error);
			throw error;
		}
	}

	return response;
}

/** Shape returned by Advanced Alchemy `OffsetPagination` endpoints. */
export interface OffsetPage<T> {
	items: T[];
	limit: number;
	offset: number;
	total: number;
}

/**
 * Fetch one page from an Advanced Alchemy limit/offset endpoint using the
 * framework's built-in filter parameters (`currentPage` is 1-indexed).
 */
export async function fetchPage<T>(
	path: string,
	{
		page = 1,
		pageSize = 50,
		extra = {},
	}: { page?: number; pageSize?: number; extra?: Record<string, string | string[]> } = {},
): Promise<OffsetPage<T>> {
	const params = new URLSearchParams();
	params.set("currentPage", String(page));
	params.set("pageSize", String(pageSize));
	// Array values ride as REPEATED params (?ids=a&ids=b) — the backend's
	// collection filters (id_filter etc.) read list params, not CSV blobs.
	for (const [key, value] of Object.entries(extra)) {
		if (Array.isArray(value)) {
			for (const v of value) params.append(key, v);
		} else {
			params.set(key, value);
		}
	}
	const response = await fetchWithAuth(`${API_BASE}${path}?${params.toString()}`);
	if (!response.ok) {
		throw new Error(`Failed to fetch ${path}: ${response.status}`);
	}
	/* Some endpoints answer with a bare array or the legacy [items, total]
	   tuple instead of the paginated object — normalize so every caller
	   sees { items, total }. */
	const raw = await response.json();
	const data: Partial<OffsetPage<T>> & { results?: T[] } = Array.isArray(raw)
		? Array.isArray(raw[0]) && raw.length === 2
			? { items: raw[0] as T[], total: Number(raw[1]) || raw[0].length }
			: { items: raw as T[], total: raw.length }
		: raw;
	return {
		items: data.items ?? data.results ?? [],
		limit: data.limit ?? pageSize,
		offset: data.offset ?? 0,
		total: data.total ?? 0,
	};
}

/**
 * Fetch every page of a paginated collection via the built-in
 * `currentPage`/`pageSize` filters — for views that need the complete set
 * (pickers, sidebar grouping, admin tables) without one giant query.
 */
export async function fetchAllPages<T>(
	path: string,
	{
		pageSize = 100,
		extra = {},
		maxPages = 200,
	}: {
		pageSize?: number;
		extra?: Record<string, string>;
		maxPages?: number;
	} = {},
): Promise<T[]> {
	const out: T[] = [];
	for (let page = 1; page <= maxPages; page++) {
		const { items, total } = await fetchPage<T>(path, { page, pageSize, extra });
		out.push(...items);
		// ⚠️ Never stop on `items.length < pageSize`: endpoints that filter
		// rows AFTER the paginated query (e.g. /streams drops streams the
		// caller can't see) return short pages long before the end — the old
		// heuristic silently truncated the list (fresh streams past the first
		// raw page never reached the sidebar). `total` counts the RAW rows,
		// so ceil(total/pageSize) is the exact page bound regardless of
		// post-filtering.
		const lastPage = Math.max(1, Math.ceil((total || 0) / pageSize));
		if (page >= lastPage || items.length === 0) break;
	}
	return out;
}

