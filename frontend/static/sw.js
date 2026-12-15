/*
 * SprintFlow service worker — desktop notification delivery + media cache.
 *
 * Two jobs, both passive:
 *   1. Notifications: the worker holds no app state and is only a
 *      notification surface plus a click router.
 *   2. Media cache (2026-10): uploaded images/videos served from
 *      /api/attachments/{id}/raw get a browser-side Cache-API store so
 *      re-rendered chats, boards and previews stop re-downloading bytes.
 *      The raw endpoint sends no Cache-Control headers (auth is the
 *      HttpOnly token cookie), so the HTTP cache alone never engages.
 */

/* eslint-env serviceworker */

const MEDIA_CACHE = "sprintflow-media-v1";
/** Never store bodies larger than this (big videos stream, not cache). */
const MEDIA_MAX_BYTES = 48 * 1024 * 1024;
/** Bounded cache — trim oldest entries beyond this count. */
const MEDIA_MAX_ENTRIES = 250;
/** Attachment raw URLs: /api/attachments/<uuid>/raw */
const MEDIA_PATH_RE = /^\/api\/attachments\/[0-9a-fA-F-]{36}\/raw$/;

self.addEventListener("install", () => {
	self.skipWaiting();
});

self.addEventListener("activate", (event) => {
	// Drop media caches from older cache-name generations (bump the
	// MEDIA_CACHE suffix when the stored format changes).
	event.waitUntil(
		(async () => {
			try {
				const names = await caches.keys();
				await Promise.all(
					names
						.filter((n) => n.startsWith("sprintflow-media-") && n !== MEDIA_CACHE)
						.map((n) => caches.delete(n)),
				);
			} catch (_) {
				// cleanup is best-effort
			}
			await self.clients.claim();
		})(),
	);
});

/**
 * Resolve a navigation target from notification data.
 * Preference: topic → stream → root.
 */
function targetUrl(data) {
	// 2026-10: the show-side computes the SPA route (data.url) — prefer it
	// so the link and the in-app bell row always agree.
	if (data && data.url) return data.url;
	if (data && data.stream_id && data.topic_id) {
		return `/streams/${data.stream_id}/topics/${data.topic_id}`;
	}

	if (data && data.stream_id) {
		return `/streams/${data.stream_id}`;
	}

	return "/";
}

/**
 * Focus an existing SprintFlow window if possible.
 * Otherwise open a new window.
 */
async function focusOrOpen(url) {
	const clientList = await self.clients.matchAll({
		type: "window",
		includeUncontrolled: true,
	});

	for (const client of clientList) {
		if (!("focus" in client)) {
			continue;
		}

		try {
			await client.focus();

			// Let the SPA handle navigation.
			client.postMessage({
				type: "notification.click",
				url,
			});

			// Best-effort fallback navigation.
			if (
				"navigate" in client &&
				new URL(client.url).pathname !== url
			) {
				try {
					await client.navigate(url);
				} catch (_) {
					/*
					 * postMessage above is the primary navigation
					 * mechanism.
					 */
				}
			}

			return client;
		} catch (_) {
			// Try another client or eventually open a new window.
		}
	}

	return self.clients.openWindow(url);
}

/**
 * Make notification behavior consistent across browsers.
 *
 * Safari/macOS can display notifications silently unless an audible
 * notification is explicitly requested.
 */
function withAudibleNotification(options = {}) {
	return {
		...options,
		// Keep app identity consistent for push and page-message delivery.
		icon: "/pwa-icon-192.png",
		badge: "/Sprintflow.png",

		// Important for Safari/macOS.
		silent: false,
	};
}

/**
 * Handle notification clicks.
 */
self.addEventListener("notificationclick", (event) => {
	const data = event.notification.data || {};
	const url = targetUrl(data);

	event.notification.close();

	// The "Open" action button and the notification body both deep-link;
	// a future "dismiss"-style action would return without navigating.
	if (event.notification.action === "dismiss") return;

	event.waitUntil(focusOrOpen(url));
});

self.addEventListener("notificationclose", () => {
	// No-op today; explicit handler avoids noisy "unhandled event" logs
	// and leaves a hook for read-state sync later.
});

/**
 * Future Web Push support.
 *
 * Supported payload:
 *
 * {
 *   notification: {
 *     title,
 *     body,
 *     tag,
 *     data
 *   }
 * }
 */
self.addEventListener("push", (event) => {
	let payload = {};

	try {
		payload = event.data
			? event.data.json()
			: {};
	} catch (_) {
		payload = {
			body: event.data
				? event.data.text()
				: "",
		};
	}

	const notification =
		payload.notification || payload;

	if (
		!notification ||
		!notification.title
	) {
		return;
	}

	const tag =
		notification.tag ||
		notification.tag_key ||
		undefined;

	const options = withAudibleNotification({
		body: notification.body || "",

		tag,

		data:
			notification.data || {},

		renotify:
			Boolean(tag),

		requireInteraction: false,

		icon:
			notification.icon,

		badge:
			notification.badge,

		image:
			notification.image,

		actions:
			notification.actions,
	});

	/*
	 * Remove undefined optional properties.
	 *
	 * Safari/WebKit can be stricter than Chromium when optional
	 * NotificationOptions contain undefined values.
	 */
	for (const key of Object.keys(options)) {
		if (options[key] === undefined) {
			delete options[key];
		}
	}

	event.waitUntil(
		self.registration.showNotification(
			notification.title,
			options,
		),
	);
});

/**
 * Page → Service Worker notification path.
 *
 * Expected message:
 *
 * {
 *   type: "show-notification",
 *   title,
 *   options
 * }
 */
self.addEventListener("message", (event) => {
	const msg = event.data || {};

	/*
	 * Optional helper used by the app after registering an updated
	 * service worker.
	 */
	if (msg.type === "skip-waiting-hint") {
		self.skipWaiting();
		return;
	}

	if (
		msg.type !== "show-notification" ||
		!msg.title
	) {
		return;
	}

	const options =
		withAudibleNotification(
			msg.options || {},
		);

	event.waitUntil(
		self.registration.showNotification(
			msg.title,
			options,
		),
	);
});

/* ── Media cache (2026-10) ─────────────────────────────────────────────
 *
 * Cache-first store for uploaded media. Raw attachment responses carry
 * no cache headers, so chat re-renders, board thumbnails and preview
 * popups re-downloaded the same image/video over and over. The Cache API
 * is per-origin AND per-browser-profile (private), which is exactly the
 * scope an authenticated attachment cache may use.
 *
 * Requests authenticate via the HttpOnly `token` cookie. To keep two
 * accounts that share one browser profile from reading each other's
 * cached files, every entry is stamped with a hash of the requesting
 * cookie header (`X-SF-Owner`); a mismatch bypasses the cache entirely.
 */

/**
 * Tiny non-crypto string hash — enough to tell "same login" apart
 * without storing the cookie itself.
 */
function ownerHash(str) {
	if (!str) return "anon";
	let h = 5381;
	for (let i = 0; i < str.length; i++) {
		h = ((h << 5) + h + str.charCodeAt(i)) | 0;
	}
	return String(h);
}

function isMediaRequest(event) {
	const request = event.request;
	if (request.method !== "GET") return false;
	const url = new URL(request.url);
	if (url.origin !== self.location.origin) return false;
	return MEDIA_PATH_RE.test(url.pathname);
}

/** image/* + video/* only — keep documents/audio streaming as before. */
function cacheableContentType(response) {
	const type = (response.headers.get("content-type") || "").toLowerCase();
	return type.startsWith("image/") || type.startsWith("video/");
}

/** Copy a fetched response with writable headers (stamps the owner hash). */
function restamp(response, owner) {
	const headers = new Headers(response.headers);
	headers.set("X-SF-Owner", owner);
	// Media elements may seek; the SW answers ranges from the cached copy.
	headers.set("Accept-Ranges", "bytes");
	// The browser treats these as private media; explicitly cache-bust the
	// HTTP layer so the SW cache stays the single source of truth.
	headers.set("Cache-Control", "private, max-age=0, must-revalidate");
	return new Response(response.body, {
		status: response.status,
		statusText: response.statusText,
		headers,
	});
}

/** Trim the media cache to MEDIA_MAX_ENTRIES (oldest inserted first). */
async function trimMediaCache(cache) {
	try {
		const keys = await cache.keys();
		if (keys.length <= MEDIA_MAX_ENTRIES) return;
		for (const key of keys.slice(0, keys.length - MEDIA_MAX_ENTRIES)) {
			await cache.delete(key);
		}
	} catch (_) {
		// trimming is best-effort; a full cache just stops absorbing new files
	}
}

/**
 * Build a 206 slice out of a cached full 200 for a Range request.
 *
 * The total comes from Content-Length when present (the attachment raw
 * endpoint always sets it) so a full-cover range ("bytes=0-") can answer
 * with the cached copy WHOLE — no buffer materialization at all. Partial
 * slices are the only case that pays for an arrayBuffer.
 */
async function sliceForRange(cachedResponse, rangeHeader) {
	try {
		const match = /bytes=(\d*)-(\d*)/.exec(rangeHeader || "");
		if (!match) return cachedResponse;
		const lengthHeader = parseInt(cachedResponse.headers.get("content-length") || "", 10);
		let total = Number.isFinite(lengthHeader) ? lengthHeader : NaN;
		const needsBody = !Number.isFinite(total);
		const buffer = needsBody ? await cachedResponse.clone().arrayBuffer() : null;
		if (needsBody) total = buffer.byteLength;

		let start = match[1] === "" ? undefined : parseInt(match[1], 10);
		let end = match[2] === "" ? undefined : parseInt(match[2], 10);
		if (start === undefined) {
			// suffix range: last N bytes
			const suffix = end ?? 0;
			start = Math.max(0, total - suffix);
			end = total - 1;
		} else if (end === undefined || end >= total) {
			end = total - 1;
		}
		if (start >= total || start > end) {
			return new Response(null, {
				status: 416,
				headers: { "Content-Range": `bytes */${total}` },
			});
		}
		if (start === 0 && end === total - 1) {
			// the range covers everything — serve the cached copy whole instead
			// of duplicating the buffer just to label it 206
			const headers = new Headers(cachedResponse.headers);
			headers.set("Accept-Ranges", "bytes");
			return new Response(cachedResponse.body, { status: 200, statusText: "OK", headers });
		}
		const source = buffer ?? (await cachedResponse.clone().arrayBuffer());
		const slice = source.slice(start, end + 1);
		return new Response(slice, {
			status: 206,
			headers: {
				"Content-Type": cachedResponse.headers.get("content-type") || "application/octet-stream",
				"Content-Length": String(slice.byteLength),
				"Content-Range": `bytes ${start}-${end}/${total}`,
				"Accept-Ranges": "bytes",
			},
		});
	} catch (_) {
		return cachedResponse;
	}
}

async function handleMediaRequest(event) {
	const request = event.request;
	const owner = ownerHash(request.headers.get("cookie"));
	let cache = null;
	try {
		cache = await caches.open(MEDIA_CACHE);
	} catch (_) {
		cache = null;
	}

	if (cache) {
		try {
			const cached = await cache.match(request.url);
			if (cached && cached.headers.get("X-SF-Owner") === owner && cached.ok) {
				const range = request.headers.get("range");
				return range ? sliceForRange(cached, range) : cached.clone();
			}
		} catch (_) {
			// fall through to the network
		}
	}

	// Miss: fetch the FULL body (Range stripped — a ranged fetch would 206,
	// which Cache.put rejects), then cache when it is a small image/video.
	const range = request.headers.get("range");
	const fullRequest = new Request(request.url, {
		method: "GET",
		credentials: "same-origin",
		redirect: "follow",
	});
	let response;
	try {
		response = await fetch(fullRequest);
	} catch (err) {
		// Offline and no cache copy — surface the network failure as-is.
		return Response.error();
	}

	if (response.ok && cacheableContentType(response) && cache) {
		try {
			const size = parseInt(response.headers.get("content-length") || "0", 10);
			if (!size || size <= MEDIA_MAX_BYTES) {
				await cache.put(request.url, restamp(response.clone(), owner));
				event.waitUntil(trimMediaCache(cache));
			}
		} catch (_) {
			// quota/put failures are non-fatal — serve the fetched copy
		}
	}

	if (range && response.status === 200) {
		return sliceForRange(response.clone(), range);
	}
	return response;
}

self.addEventListener("fetch", (event) => {
	if (!isMediaRequest(event)) return;
	event.respondWith(handleMediaRequest(event));
});
