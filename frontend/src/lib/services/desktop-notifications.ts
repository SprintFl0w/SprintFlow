/**
 * Desktop notifications via the service worker (`/static/sw.js`).
 *
 * Why a service worker instead of `new Notification()`:
 *   - `registration.showNotification()` keeps working when the tab is
 *     backgrounded or closed,
 *   - clicks are routed centrally in `sw.js`,
 *   - the same surface is ready for Web Push later.
 *
 * Policy: notifications are only shown while the app window is hidden or
 * unfocused. While the user is actively looking at SprintFlow the in-app
 * bell + sound already cover it — except for urgent call/raid rings
 * (`force: true`) and the "show even while focused" preference. Every
 * suppression is logged (console.debug, [DesktopNotifications]) so a
 * missing popup can always be explained from the console.
 */
import { writable, get } from "svelte/store";
import { browser } from "$app/environment";
import { Capacitor } from "@capacitor/core";
import { androidBackgroundNotificationsRunning } from "$lib/services/native/background-notifications";
import { LocalNotifications } from "@capacitor/local-notifications";
import {
	desktopCallsEnabled,
	desktopDmsEnabled,
	desktopMessagesEnabled,
	desktopNotificationsEnabled,
	desktopPopupsWhenFocused,
} from "$lib/utils/sound";

export type DesktopPermissionState =
	| "unsupported"
	| "default"
	| "granted"
	| "denied";

/**
 * Which settings switch a popup belongs to. `"general"` (mentions,
 * assignments, sprints, stream invites, …) answers only to the desktop
 * master switch; the other families have their own toggles in
 * Settings → Alerts (2026-10).
 */
export type DesktopNotificationFamily =
	| "general"
	| "message"
	| "dm"
	| "call";

export interface DesktopNotificationData {
	notification_id?: string | null;
	notification_type?: string | null;
	topic_id?: string | null;
	stream_id?: string | null;
	/** SPA route to the related content — sw.js navigates here on click. */
	url?: string | null;
	[key: string]: unknown;
}

export interface DesktopNotificationInput {
	title: string;
	body?: string | null;
	/** Unique tag so repeat events replace instead of stack. */
	tag?: string | null;
	data?: DesktopNotificationData;
	/**
	 * Bypass the "window hidden/unfocused" gate. Used by explicit Test
	 * buttons in notification preferences and by urgent call/raid rings.
	 */
	force?: boolean;
	/** Settings family this popup belongs to (default: "general"). */
	family?: DesktopNotificationFamily;
}

const NOTIFICATION_BRANDING = {
	icon: "/pwa-icon-192.png",
	badge: "/Sprintflow.png",
};

const UUID_RE =
	/\b[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b/gi;

function safeDesktopText(value: string | null | undefined, fallback = ""): string {
	const cleaned = (value ?? "")
		.replace(UUID_RE, "")
		.replace(/\s{2,}/g, " ")
		.replace(/\s+([,.;:!?])/g, "$1")
		.replace(/(?:\s*[-–—:]\s*)+$/g, "")
		.trim();

	return cleaned || fallback;
}

/** Current permission state, mirrored from the browser. */
export const desktopPermission = writable<DesktopPermissionState>("default");

/** The service worker registration once available (null = unavailable). */
let swRegistration: ServiceWorkerRegistration | null = null;
let registerPromise: Promise<ServiceWorkerRegistration | null> | null = null;

function supported(): boolean {
	return browser && typeof Notification !== "undefined";
}

function syncPermissionState(): void {
	if (browser && Capacitor.isNativePlatform()) {
		void LocalNotifications.checkPermissions().then(({ display }) => {
			desktopPermission.set(display === "prompt" || display === "prompt-with-rationale" ? "default" : display);
		}).catch(() => desktopPermission.set("unsupported"));
		return;
	}
	if (!browser || !window.isSecureContext) {
		desktopPermission.set("unsupported");
		return;
	}
	if (!supported()) {
		desktopPermission.set("unsupported");
		return;
	}
	desktopPermission.set(Notification.permission as DesktopPermissionState);
}

/**
 * Register `/sw.js`. Safe to call repeatedly — a SUCCESSFUL registration
 * promise is cached.
 *
 * ⚠️ A FAILED registration must NOT be cached (2026-10 — the silent
 * killer): the old code memoized the resolved `null` forever, so one
 * failed first attempt (offline tab open, dev server restart, brief
 * 404 on /sw.js) silently downgraded EVERY popup for the whole session
 * to the in-page fallback — which some browsers (Safari) never show.
 * Failure clears the memo so the next popup retries registration.
 */
export function registerServiceWorker(): Promise<ServiceWorkerRegistration | null> {
	if (!browser) return Promise.resolve(null);
	if (!("serviceWorker" in navigator)) return Promise.resolve(null);
	if (registerPromise) return registerPromise;

	registerPromise = (async () => {
		try {
			const registration = await navigator.serviceWorker.register("/sw.js", {
				scope: "/",
			});

			swRegistration = registration;

			// Best-effort update check so a deployed notification fix is picked
			// up promptly. Failure here must not disable notifications.
			try {
				await registration.update();
			} catch {
				// Offline/update-check failure is harmless.
			}

			console.log("[DesktopNotifications] service worker registered");
			return registration;
		} catch (err) {
			console.warn(
				"[DesktopNotifications] service worker unavailable, falling back to in-page notifications:",
				err,
			);
			swRegistration = null;
			registerPromise = null; // retry on the next popup — do not cache failure
			return null;
		}
	})();

	return registerPromise;
}

/** Register the worker + mirror the current permission state. */
export function initDesktopNotifications(): void {
	if (!browser) return;
	syncPermissionState();
	void registerServiceWorker();

	// OS/browser permission can change out-of-band (site settings revocation,
	// browser-wide "quiet notifications" modes). The page only sees the new
	// state on regaining visibility/focus — re-sync then so Settings shows
	// the truth instead of a stale snapshot from page load.
	if (!permissionResyncHooked) {
		permissionResyncHooked = true;
		document.addEventListener("visibilitychange", syncPermissionState);
		window.addEventListener("focus", syncPermissionState);
	}
}

let permissionResyncHooked = false;

/**
 * Ask the user for notification permission.
 * MUST be called from a user gesture.
 */
export async function requestDesktopPermission(): Promise<DesktopPermissionState> {
	if (browser && Capacitor.isNativePlatform()) {
		const { display } = await LocalNotifications.requestPermissions();
		const state = display === "prompt" || display === "prompt-with-rationale" ? "default" : display;
		desktopPermission.set(state);
		return state;
	}
	if (!supported()) {
		desktopPermission.set("unsupported");
		return "unsupported";
	}

	syncPermissionState();

	if (Notification.permission === "granted") {
		await registerServiceWorker();
		return "granted";
	}

	try {
		const result = await Notification.requestPermission();
		desktopPermission.set(result as DesktopPermissionState);

		if (result === "granted") {
			await registerServiceWorker();
		}

		return result as DesktopPermissionState;
	} catch (err) {
		console.warn("[DesktopNotifications] permission request failed:", err);
		syncPermissionState();
		return Notification.permission as DesktopPermissionState;
	}
}

/** Explicit device test: bypass app mute/focus gates, but require a real OS notification. */
export async function testNativeNotification(): Promise<void> {
	if (browser && Capacitor.isNativePlatform()) {
		if (await requestDesktopPermission() !== "granted") throw new Error("Notification permission was not granted. Allow notifications in device settings.");
		await LocalNotifications.schedule({ notifications: [{ id: 1, title: "SprintFlow notification test", body: "Your device can display SprintFlow notifications.", extra: { url: window.location.pathname + window.location.search } }] });
		return;
	}
	if (!browser || !window.isSecureContext) {
		throw new Error("Notifications require HTTPS or localhost.");
	}
	if (!supported() || !("serviceWorker" in navigator)) {
		throw new Error("Notifications are unavailable here. On iPhone or iPad, open SprintFlow from your Home Screen on iOS 16.4 or later.");
	}
	// Request permission directly from the button gesture, before other async work.
	const permission = await requestDesktopPermission();
	if (permission !== "granted") {
		throw new Error("Notification permission was not granted. Allow notifications in your browser or device settings, then try again.");
	}
	const registration = await registerServiceWorker();
	if (!registration) {
		throw new Error("Could not start notifications. Reload SprintFlow and try again.");
	}
	// First install can return a registration before its worker is active.
	let timeout: ReturnType<typeof setTimeout> | undefined;
	try {
		await Promise.race([
			navigator.serviceWorker.ready,
			new Promise<never>((_, reject) => {
				timeout = setTimeout(() => reject(new Error("Notifications are still starting. Reload SprintFlow and try again.")), 10000);
			}),
		]);
		await registration.showNotification("SprintFlow native notification test", {
			body: "Your device can display SprintFlow notifications. Tap to return to SprintFlow.",
			...NOTIFICATION_BRANDING,
			tag: "sprintflow-test-native",
			renotify: true,
			silent: false,
			data: { url: window.location.pathname + window.location.search },
		} as ShowNotificationOptions);
	} finally {
		clearTimeout(timeout);
	}
}

/**
 * True when the app window is not actively being looked at.
 */
function windowIsIdle(): boolean {
	if (document.hidden) return true;
	return !document.hasFocus();
}

/**
 * `renotify` is part of the Notifications API spec but is missing from
 * some older lib.dom typings.
 */
interface ShowNotificationOptions extends NotificationOptions {
	renotify?: boolean;
	/** Notification action buttons — lib.dom lacks them (like renotify). */
	actions?: { action: string; title: string }[];
}

/**
 * Per-family settings gates (2026-10). The master switch
 * (`desktop_notifications`) is already checked by the caller via
 * `desktopNotificationsEnabled`; these are the finer toggles.
 */
function familyEnabled(family: DesktopNotificationFamily): boolean {
	switch (family) {
		case "message":
			return get(desktopMessagesEnabled);
		case "dm":
			return get(desktopDmsEnabled);
		case "call":
			return get(desktopCallsEnabled);
		default:
			return get(desktopNotificationsEnabled);
	}
}

/**
 * Show a desktop notification for an event.
 *
 * Safari/macOS note:
 * `silent: false` is set explicitly on every notification path. Do not rely
 * on the browser default if audible notifications are expected.
 */
export async function showDesktopNotification(
	input: DesktopNotificationInput,
): Promise<void> {
	const family = input.family ?? "general";

	// Every suppression logs WHY (console.debug) — popups used to fail
	// completely silently and users read the gate as "notifications are
	// broken". Enable verbose logs by filtering console on the
	// [DesktopNotifications] prefix.
	const suppress = (reason: string): void => {
		console.debug(
			`[DesktopNotifications] popup suppressed (${reason}):`,
			input.title,
		);
	};

	const native = browser && Capacitor.isNativePlatform();
	if (native && document.hidden && await androidBackgroundNotificationsRunning()) return suppress("native background service handles this event");
	if (!browser || (!native && !supported())) return suppress("browser unsupported");
	if (!get(desktopNotificationsEnabled)) return suppress("desktop popups muted");
	if (!familyEnabled(family)) return suppress(`family "${family}" muted`);
	const permission = native ? (await LocalNotifications.checkPermissions()).display : Notification.permission;
	if (permission !== "granted") {
		return suppress(`permission is ${permission}`);
	}
	// Urgent rings (calls/raids/tests, `force: true`) and the explicit
	// "show popups even while the app is focused" setting bypass the idle
	// gate; everything else stays quiet while the window is being looked at.
	if (!input.force && !get(desktopPopupsWhenFocused) && !windowIsIdle()) {
		return suppress("window focused (in-app bell already covers it)");
	}

	const tag = input.tag ?? `sprintflow-${Date.now()}`;
	const data = input.data ?? {};

	// Last line of defence: OS-level notifications must never expose internal
	// UUIDs even if a backend payload or future caller accidentally includes one.
	const title = safeDesktopText(input.title, "SprintFlow");
	const body = safeDesktopText(input.body, "");

	console.log("[DesktopNotifications] gates passed — showing:", {
		title,
		tag,
		force: !!input.force,
		permission,
	});
	if (native) {
		let id = 0;
		for (const char of tag) id = (Math.imul(id, 31) + char.charCodeAt(0)) | 0;
		try {
			await LocalNotifications.schedule({ notifications: [{ id: (id & 0x7fffffff) || 2, title, body, extra: data }] });
		} catch (err) {
			console.warn("[DesktopNotifications] native notification failed:", err);
		}
		return;
	}

	try {
		const registration = swRegistration ?? (await registerServiceWorker());

		if (registration) {
			const options: ShowNotificationOptions = {
				...NOTIFICATION_BRANDING,
				body,
				tag,
				renotify: true,
				// Action button: clicking it (or the notification body) lands
				// on the related content — sw.js routes data.url.
				actions: [{ action: "open", title: "Open" }],
				// Data rides along; sw.js turns clicks into deep links.
				data,
				// Important for Safari/macOS: explicitly request an audible
				// system notification instead of relying on the default.
				silent: false,
			};

			await registration.showNotification(title, options);
			return;
		}
	} catch (err) {
		console.warn(
			"[DesktopNotifications] worker notification failed, falling back:",
			err,
		);
	}

	// Fallback when the SW path is unavailable.
	try {
		const notification = new Notification(title, {
			...NOTIFICATION_BRANDING,
			body,
			tag,
			silent: false,
		});

		notification.onclick = () => {
			window.focus();
			const url = notificationTargetUrl(data);
			if (url !== "/") window.location.assign(url);
			notification.close();
		};
	} catch (err) {
		console.warn("[DesktopNotifications] could not show notification:", err);
	}
}

/** Deep-link path for a notification's data payload. Topic FIRST — a
 *  topic-tied notification never lands on the board (2026-10); legacy
 *  rows may carry only resource_type "topic" + resource_id. */
export function notificationTargetUrl(data: DesktopNotificationData & { resource_type?: string | null; resource_id?: string | null }): string {
	if (data.stream_id && data.topic_id) {
		return `/streams/${data.stream_id}/topics/${data.topic_id}`;
	}
	if (data.stream_id && data.resource_type === "topic" && data.resource_id) {
		return `/streams/${data.stream_id}/topics/${data.resource_id}`;
	}
	if (data.stream_id) return `/streams/${data.stream_id}`;
	return "/";
}

/**
 * React to notification clicks routed through the service worker.
 */
export function handleDesktopNotificationClicks(
	navigate: (url: string) => void,
): () => void {
	if (!browser) return () => {};
	if (Capacitor.isNativePlatform()) {
		let removed = false;
		const listener = LocalNotifications.addListener("localNotificationActionPerformed", ({ notification }) => {
			const url = notification.extra?.url;
			if (typeof url === "string" && url.startsWith("/") && !url.startsWith("//")) navigate(url);
		});
		void listener.then((handle) => { if (removed) void handle.remove(); });
		return () => { removed = true; void listener.then((handle) => handle.remove()); };
	}
	if (!("serviceWorker" in navigator)) return () => {};

	const onMessage = (event: MessageEvent) => {
		const msg = event.data || {};
		if (msg.type === "notification.click" && typeof msg.url === "string") {
			navigate(msg.url);
		}
	};

	navigator.serviceWorker.addEventListener("message", onMessage);

	return () => {
		navigator.serviceWorker.removeEventListener("message", onMessage);
	};
}
