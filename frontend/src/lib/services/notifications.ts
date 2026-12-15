/**
 * Notifications store — single source of truth for the TopBar bell.
 *
 * Realtime pings (`notification.created` over the omni WebSocket user
 * channel) trigger a refetch of the notification list; the list itself is
 * served from the REST API which is the authoritative source.
 *
 * Alert surfaces driven from the realtime pings + message events:
 *   - sounds: distinct motifs per type (mention / assignment / message)
 *   - desktop notifications via the service worker — every family now
 *     (server notifications, message.created, dm.message), each with its
 *     own Settings → Alerts toggle (2026-10)
 */
import { get } from "svelte/store";
import { flashTitleOnNotification } from "$lib/utils/title-flash";
import { writable } from "svelte/store";
import { browser } from "$app/environment";
import { notificationsApi } from "$lib/services/api";
import { wsService } from "$lib/services/websocket";
import {
	notificationsEnabled,
	soundMentionEnabled,
	soundAssignmentEnabled,
	soundGeneralEnabled,
	soundDmEnabled,
	soundMessageEnabled,
	soundRepliesInAppEnabled,
	inappMentionsEnabled,
	inappAssignmentsEnabled,
	inappSprintAlertsEnabled,
	inappNewTasksEnabled,
	desktopDmsEnabled,
	playBeep,
	playDmSound,
	playMentionSound,
	playAssignmentSound,
	playMessageSound,
	playSprintSound,
	playStreamAddedSound,
} from "$lib/utils/sound";
import { pushInAppToast } from "$lib/services/inapp-notifications.svelte";
import { showDesktopNotification } from "$lib/services/desktop-notifications";
import {
	isStreamMuted,
	isStreamPersonallyMuted,
	isStreamSubscribed,
} from "$lib/services/subscribed-streams";
import type { Notification } from "$lib/types";

interface NotificationsState {
	items: Notification[];
	unreadCount: number;
	loading: boolean;
	loaded: boolean;
}

const MAX_ITEMS = 30;

export const notificationsStore = writable<NotificationsState>({
	items: [],
	unreadCount: 0,
	loading: false,
	loaded: false,
});

let fetchInFlight: Promise<void> | null = null;

// perf(2026-10): coalesce refetch storms. Every `notification.created` ping
// used to trigger a full list+badge refetch — with 30 concurrent users on a
// busy stream, pings arrive every few seconds PER USER and the two REST
// calls (notifications + unread-count) dominated the network panel and the
// backend. A ping within MIN_REFETCH_INTERVAL_MS of the last completed
// fetch now schedules ONE trailing refetch instead of fetching immediately.
const MIN_REFETCH_INTERVAL_MS = 2500;
let lastFetchCompletedAt = 0;
let trailingTimer: ReturnType<typeof setTimeout> | null = null;

/** Fetch the notification list + unread badge from the REST API. */
export async function fetchNotifications(): Promise<void> {
	if (!browser) return;

	const sinceLast = Date.now() - lastFetchCompletedAt;
	if (sinceLast < MIN_REFETCH_INTERVAL_MS) {
		// inside the coalescing window — one trailing refresh covers the burst
		if (trailingTimer === null) {
			trailingTimer = setTimeout(() => {
				trailingTimer = null;
				void fetchNotifications();
			}, MIN_REFETCH_INTERVAL_MS - sinceLast);
		}
		return;
	}
	if (fetchInFlight) return fetchInFlight;

	notificationsStore.update((s) => ({ ...s, loading: true }));
	fetchInFlight = (async () => {
		try {
			const [list, unreadCount] = await Promise.all([
				notificationsApi.list(false, MAX_ITEMS),
				notificationsApi.unreadCount(),
			]);
			notificationsStore.set({
				items: list.items,
				unreadCount,
				loading: false,
				loaded: true,
			});
		} catch (err) {
			console.error("[Notifications] Failed to fetch:", err);
			notificationsStore.update((s) => ({ ...s, loading: false }));
		} finally {
			fetchInFlight = null;
			lastFetchCompletedAt = Date.now();
		}
	})();
	return fetchInFlight;
}

/** Lightweight badge-only refresh. */
export async function refreshUnreadCount(): Promise<void> {
	if (!browser) return;
	try {
		const unreadCount = await notificationsApi.unreadCount();
		notificationsStore.update((s) => ({ ...s, unreadCount }));
	} catch {
		// badge is best-effort
	}
}

export async function markNotificationRead(id: string): Promise<void> {
	try {
		await notificationsApi.markRead(id);
		notificationsStore.update((s) => {
			const items = s.items.map((n) => (n.id === id ? { ...n, is_read: true } : n));
			const unreadCount = items.filter((n) => !n.is_read).length;
			return { ...s, items, unreadCount };
		});
		// Keep the authoritative count in sync (local estimate may drift)
		refreshUnreadCount();
	} catch (err) {
		console.error("[Notifications] Failed to mark read:", err);
	}
}

export async function markAllNotificationsRead(): Promise<void> {
	try {
		await notificationsApi.markAllRead();
		notificationsStore.update((s) => ({
			...s,
			items: s.items.map((n) => ({ ...n, is_read: true })),
			unreadCount: 0,
		}));
	} catch (err) {
		console.error("[Notifications] Failed to mark all read:", err);
	}
}

/**
 * Mark ONE panel's rows read — the per-panel "Mark all read" affordance
 * (QA 2026-10-24: the calls panel had no way to clear its notifications).
 * The backend `read-all` endpoint has no category filter, so the panel's
 * unread rows go through the per-row endpoint and the store syncs ONCE
 * (never one refreshUnreadCount per row). Rows the API refused stay
 * unread locally.
 */
export async function markPanelNotificationsRead(rows: Notification[]): Promise<void> {
	const unread = rows.filter((n) => !n.is_read);
	if (unread.length === 0) return;
	const results = await Promise.allSettled(unread.map((n) => notificationsApi.markRead(n.id)));
	const readIds = new Set(
		results.flatMap((r, i) => (r.status === "fulfilled" ? [unread[i].id] : [])),
	);
	if (readIds.size === 0) {
		console.error("[Notifications] Failed to mark panel read");
		return;
	}
	notificationsStore.update((s) => {
		const items = s.items.map((n) => (readIds.has(n.id) ? { ...n, is_read: true } : n));
		const unreadCount = items.filter((n) => !n.is_read).length;
		return { ...s, items, unreadCount };
	});
	// Keep the authoritative count in sync (local estimate may drift)
	refreshUnreadCount();
}

/** Reset state on logout. */
export function resetNotifications(): void {
	notificationsStore.set({
		items: [],
		unreadCount: 0,
		loading: false,
		loaded: false,
	});
}

// ── Deep-link routing (2026-10) ───────────────────────────────────────
// Every notification that is tied to a topic opens the TOPIC view —
// never the stream board. Preference order:
//   1. topic_id + stream_id  → the topic route
//   2. resource_type "topic" + resource_id (legacy rows that predate
//      the topic_id column — resource_id IS the topic id there)
//   3. stream_id             → the stream (stream_added, call raids…)
export function notificationRoute(n: {
	topic_id?: string | null;
	stream_id?: string | null;
	resource_type?: string | null;
	resource_id?: string | null;
}): string | null {
	// resource_type "message" (reply notifications, 2026-11) deep-links
	// straight to the reply ROW — the ChatBox ?message= consumer locates
	// it, paging back through history when needed.
	if (n.resource_type === "message" && n.resource_id && n.topic_id && n.stream_id) {
		return `/streams/${n.stream_id}/topics/${n.topic_id}?message=${n.resource_id}`;
	}
	if (n.topic_id && n.stream_id) return `/streams/${n.stream_id}/topics/${n.topic_id}`;
	if (n.resource_type === "topic" && n.resource_id && n.stream_id) {
		return `/streams/${n.stream_id}/topics/${n.resource_id}`;
	}
	if (n.stream_id) return `/streams/${n.stream_id}`;
	return null;
}

// ── Realtime pings ─────────────────────────────────────────────────
// A `notification.created` event refreshes the list and raises the right
// alert surface: a per-type sound always, a desktop notification for
// mentions/assignments. `message_new` pings stay silent — message sounds
// come from the `message.created` stream events below (one source of
// truth, no double beeps).

let realtimeHooked = false;

export function hookNotificationRealtime(): void {
	if (!browser || realtimeHooked) return;
	realtimeHooked = true;

	wsService.on("notification.created", (data: any) => {
		handleNotificationPing(data);
		pushInAppToastForNotification(data);
		flashTitleOnNotification(); // backgrounded tab ⇒ flashing title bar
		void fetchNotifications();
	});
}

// ── In-app popups (2026-12 user ask) ─────────────────────────────────
// Bottom-right cards INSIDE the app even while the window is focused
// (the desktop gate suppresses while focused, leaving nothing visible).
// Families: mention, reply, task assignment, sprint started, new task on
// a subscribed sprint (message_new), Sprinty replies. Per-family toggles
// in Settings → Alerts.
function pushInAppToastForNotification(data: any): void {
	const type = data?.notification_type as string | undefined;
	if (!type) return;

	// Family gate — one settings key per row in Settings → Alerts.
	let enabled = false;
	switch (type) {
		case "mention":
			enabled = get(soundMentionEnabled) && get(inappMentionsEnabled);
			break;
		case "reply":
			enabled = get(soundRepliesInAppEnabled);
			break;
		case "topic_assigned":
			enabled = get(inappAssignmentsEnabled);
			break;
		case "sprint_started":
			enabled = get(inappSprintAlertsEnabled);
			break;
		case "message_new":
			enabled = get(inappNewTasksEnabled);
			break;
		default:
			return; // unknown types stay silent (bell + desktop cover them)
	}
	if (!enabled) return;

	const title = firstDisplayValue(data?.title, data?.user_name, data?.actor_name) ||
		defaultTitleForType(type);
	const body = messagePopupBody(
		firstDisplayValue(data?.content_preview, data?.message_preview, data?.body) || "",
	);

	const sid = data?.stream_id ?? null;
	const tid = data?.topic_id ?? null;
	let url = tid && sid ? `/streams/${sid}/topics/${tid}` : sid ? `/streams/${sid}` : "/";
	if (data?.resource_type === "message" && data?.resource_id && tid && sid) {
		url += `?message=${data.resource_id}`;
	}

	pushInAppToast({
		type,
		title,
		body,
		url,
		messageId: data?.resource_id ?? null,
	});
}

function defaultTitleForType(type: string): string {
	switch (type) {
		case "mention": return "You were mentioned";
		case "reply": return "New reply";
		case "topic_assigned": return "Task assigned to you";
		case "sprint_started": return "Sprint started";
		case "message_new": return "New task on a sprint you follow";
		default: return "Notification";
	}
}


const UUID_RE =
	/\b[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\b/gi;

function cleanNotificationText(value: unknown, fallback = ""): string {
	if (typeof value !== "string") return fallback;
	const cleaned = value
		.replace(UUID_RE, "")
		.replace(/\s{2,}/g, " ")
		.replace(/\s+([,.;:!?])/g, "$1")
		.replace(/(?:\s*[-–—:]\s*)+$/g, "")
		.trim();
	return cleaned || fallback;
}

function firstDisplayValue(...values: unknown[]): string {
	for (const value of values) {
		const cleaned = cleanNotificationText(value);
		if (cleaned) return cleaned;
	}
	return "";
}

function desktopCopyForNotification(data: any, type?: string): {
	title: string;
	body: string;
} {
	const person = firstDisplayValue(
		data?.user_name,
		data?.actor_name,
		data?.sender_name,
		data?.assigned_by_name,
		data?.caller_name,
		data?.other_user_name,
	);

	const task = firstDisplayValue(
		data?.task_name,
		data?.topic_subject,
		data?.topic_name,
		data?.subject,
	);

	const context = firstDisplayValue(
		data?.context,
		data?.content,
		data?.message,
		data?.body,
	);

	switch (type) {
		case "mention":
			return {
				title: person ? `${person} mentioned you` : "You were mentioned",
				body: task
					? cleanNotificationText(`${task}${context ? ` — ${context}` : ""}`, task)
					: cleanNotificationText(context, "Open SprintFlow to view the mention."),
			};

		case "reply":
			return {
				title: person ? `${person} replied to your message` : "New reply to your message",
				body: cleanNotificationText(context, "Open SprintFlow to view the reply."),
			};

		case "topic_assigned":
			return {
				title: task ? `Task assigned: ${task}` : "New task assigned",
				body: person
					? `${person} assigned this task to you.`
					: cleanNotificationText(context, "A task was assigned to you."),
			};

		case "stream_added":
			return {
				title: "Added to a stream",
				body: cleanNotificationText(
					firstDisplayValue(data?.stream_name, task, context),
					"Open SprintFlow to view the stream.",
				),
			};

		case "sprint_started":
			return {
				title: "Sprint started",
				body: cleanNotificationText(
					firstDisplayValue(data?.sprint_name, task, context),
					"Open SprintFlow to view the sprint.",
				),
			};
	}

	if (type?.startsWith("call_")) {
		return {
			title: person ? `Incoming call from ${person}` : "Incoming SprintFlow call",
			body: cleanNotificationText(
				firstDisplayValue(task, data?.room_name, context),
				"Open SprintFlow to answer.",
			),
		};
	}

	return {
		title: cleanNotificationText(data?.title, "SprintFlow"),
		body: cleanNotificationText(context, ""),
	};
}

function shouldDesktopNotifyCall(type?: string): boolean {
	if (!type?.startsWith("call_")) return false;

	// Lifecycle updates should not create another desktop popup. Raids are
	// excluded too — the realtime `call.raid` handler already raises the
	// (forced) raid popup with a stable per-stream OS tag; this second row
	// would double-pop with a different tag.
	if (type === "call_raid") return false;

	return !/(connected|answered|accepted|ended|left|declined|rejected|cancelled|canceled)/i.test(
		type,
	);
}

function handleNotificationPing(data: any): void {
	const type = data?.notification_type as string | undefined;
	console.log(
		"[Notifications] ping received:",
		type,
		"| title:",
		data?.title,
		"| sound mentions:",
		get(soundMentionEnabled),
		"| sound assignments:",
		get(soundAssignmentEnabled),
		"| sound general:",
		get(soundGeneralEnabled),
		"| sound all:",
		get(notificationsEnabled),
	);

	// ── sound: a DISTINCT cue per notification family ──
	// mention → ding-ding · assignment → ta-da · sprint → fanfare ·
	// stream_added → knock-knock · everything else → blip-blop.
	// message_new stays silent (message sounds come from message.created
	// events below) and call_* pings stay silent too — real raids/calls
	// already ring through the call event paths; a second cue here would
	// double-ring.
	if (type === "mention" && get(soundMentionEnabled)) {
		void playMentionSound();
	} else if (type === "reply" && get(soundMentionEnabled)) {
		// A reply IS directed-at-you communication (2026-11): someone
		// >>ref-ed one of your messages. Same family cue as a mention —
		// the user's picked mention motif plays for replies too.
		void playMentionSound();
	} else if (type === "topic_assigned" && get(soundAssignmentEnabled)) {
		void playAssignmentSound();
	} else if (type === "sprint_started" && get(soundGeneralEnabled)) {
		void playSprintSound();
	} else if (type === "stream_added" && get(soundGeneralEnabled)) {
		void playStreamAddedSound();
	} else if (
		type &&
		type !== "message_new" &&
		!type.startsWith("call_") &&
		get(soundGeneralEnabled)
	) {
		// Generic ping for the remaining types (status changes, …).
		void playBeep();
	}

	// ── desktop (service worker) ──
	// Never expose raw UUIDs in the OS notification surface. Build copy from
	// human-readable names/task subjects first and sanitize again before show.
	//
	// 2026-10: EVERY notification family desktop-notifies now (user report:
	// "no longer fire for any noti" — the old mention/assignment-only gate
	// made most events silent on the desktop). Call notifications are
	// allowed as a Safari/macOS fallback because Web Audio ringtones can be
	// suspended/throttled in a background tab; call lifecycle events such
	// as connected/ended remain excluded. Gates (enabled, permission,
	// window idle) live inside showDesktopNotification — a DENIED browser
	// permission is surfaced in Settings → Alerts with unblock guidance.
	const desktopCall = shouldDesktopNotifyCall(type);
	if (type !== "message_new" && (!(type ?? "").startsWith("call_") || desktopCall)) {
		const copy = desktopCopyForNotification(data, type);

		console.log("[Notifications] requesting desktop popup for:", type, copy);

		// Deep link: topic → stream → app root. The SW navigates here on
		// click (action button or notification body). Message-typed rows
		// (replies) append the ?message= deep link so the click lands on
		// the reply row itself.
		const sid = data?.stream_id ?? null;
		const tid = data?.topic_id ?? null;
		let url = tid && sid ? `/streams/${sid}/topics/${tid}` : sid ? `/streams/${sid}` : "/";
		if (data?.resource_type === "message" && data?.resource_id && tid && sid) {
			url += `?message=${data.resource_id}`;
		}

		void showDesktopNotification({
			title: copy.title,
			body: copy.body,
			tag: data?.notification_id ?? undefined,
			// Calls must alert even while Safari is focused. This gives macOS
			// a native audible fallback when Web Audio ringtone playback is
			// suspended or blocked by WebKit. Call rows obey the desktop
			// "Calls & raids" family toggle like the realtime call events.
			family: desktopCall ? "call" : "general",
			force: desktopCall,
			data: {
				notification_id: data?.notification_id ?? null,
				notification_type: type ?? null,
				topic_id: tid,
				stream_id: sid,
				url,
			},
		});
	}
}

// ── Message sounds for participant streams ──────────────────────────
// `message.created` events arrive for every stream channel on the omni
// connection (current route + every stream in /subscriptions/mine, which
// covers direct subscriptions AND team-reached streams). Rules: never
// for my own messages, never for DMs (they have their own `dm.message`
// cue below), only for unmuted streams, deduped (the event is published to
// both topic: and stream: channels) and lightly throttled against
// bursts. Every incoming message pings — the open thread included.

const MESSAGE_DEDUPE_LIMIT = 300;
const MESSAGE_SOUND_THROTTLE_MS = 1000;

let messageSoundsHooked = false;
const recentMessageIds = new Set<string>();
let lastMessageSoundAt = 0;
let lastDmSoundAt = 0;

export function hookMessageSounds(): void {
	if (!browser || messageSoundsHooked) return;
	messageSoundsHooked = true;

	wsService.on("message.created", (data: any) => {
		void handleRealtimeMessage(data);
	});
	// DMs ride the personal `user:{id}` channel as a dedicated event —
	// DM traffic never touches stream channels, and with the thread
	// closed this is the ONLY copy that arrives. That is why DMs were
	// silent before: the topic-channel message.created gate required a
	// subscribed stream, and the DM host stream is never subscribed.
	wsService.on("dm.message", (data: any) => {
		void handleDmMessage(data);
	});
}

function currentUserId(): string | null {
	try {
		const raw = localStorage.getItem("user");
		if (!raw) return null;
		const user = JSON.parse(raw);
		return user?.id ?? null;
	} catch {
		return null;
	}
}

function rememberMessageId(messageId: string | undefined): boolean {
	if (!messageId) return true; // no id → cannot dedupe, treat as new
	if (recentMessageIds.has(messageId)) return false;
	recentMessageIds.add(messageId);
	if (recentMessageIds.size > MESSAGE_DEDUPE_LIMIT) {
		// Bound memory: drop the oldest recorded ids.
		let drop = recentMessageIds.size - MESSAGE_DEDUPE_LIMIT + 50;
		for (const id of recentMessageIds) {
			if (drop-- <= 0) break;
			recentMessageIds.delete(id);
		}
	}
	return true;
}

/**
 * Message bodies for the OS popup surface: strip markdown syntax (images,
 * links, code fences, emphasis) so chat formatting never leaks as noise.
 */
function messagePopupBody(content: unknown): string {
	if (typeof content !== "string") return "";
	return cleanNotificationText(
		content
			.replace(/```[\s\S]*?```/g, " [code] ")
			.replace(/!\[[^\]]*\]\([^)]*\)/g, " [attachment] ")
			.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
			.replace(/`([^`]*)`/g, "$1")
			.replace(/^#{1,6}\s+/gm, "")
			.replace(/[*_~]{1,3}([^*_~]+)[*_~]{1,3}/g, "$1"),
	)
		.slice(0, 200)
		.trim();
}

/** Desktop deep link for a message event payload. */
function messagePopupUrl(data: { stream_id?: string | null; topic_id?: string | null }): string {
	const sid = data.stream_id ?? null;
	const tid = data.topic_id ?? null;
	return tid && sid ? `/streams/${sid}/topics/${tid}` : sid ? `/streams/${sid}` : "/";
}

/**
 * Desktop popup for a new stream message (2026-10). Same gates as the
 * sound (own messages, unsubscribed/muted streams, dedupe across the
 * topic:/stream: copies) — but NO burst throttle: every message raises
 * its own popup, deduplicated per message id by the OS tag so multiple
 * tabs can't stack copies. The window-idle gate inside
 * showDesktopNotification keeps popups off while the user is reading.
 */
function messageDesktopPopup(data: {
	message_id?: string;
	topic_id?: string;
	stream_id?: string;
	content?: string;
	message?: { sender?: { name?: string; username?: string } | null } | null;
}): void {
	const sender =
		data.message?.sender?.name?.trim() ||
		data.message?.sender?.username?.trim() ||
		"Someone";
	const body = messagePopupBody(data.content) || "New message";

	void showDesktopNotification({
		title: `${sender} — new message`,
		body,
		tag: data.message_id ? `msg-${data.message_id}` : undefined,
		family: "message",
		data: {
			topic_id: data.topic_id ?? null,
			stream_id: data.stream_id ?? null,
			url: messagePopupUrl(data),
		},
	});
}

async function handleRealtimeMessage(data: any): Promise<void> {
	if (!data || data.type !== "message.created") return;

	// DMs play their own cue from the `dm.message` personal-channel event
	// (which arrives even with the thread closed) — never here.
	if (data.is_dm === true) return;

	// The same event is published to topic:{id} AND stream:{id}; when both
	// channels are on the omni path the socket receives it twice.
	if (!rememberMessageId(data.message_id ?? data.message?.id)) return;

	// Own messages never ping.
	const me = currentUserId();
	if (!me || data.sender_id === me) return;

	// Only participant, unmuted streams (/subscriptions/mine covers direct
	// subscriptions AND team-reached streams).
	if (!isStreamSubscribed(data.stream_id)) return;
	if (isStreamMuted(data.stream_id)) return;
	// A personally muted (sidebar-hidden) stream stays quiet too — the user
	// hid it; its events still arrive on the omni path but never ping.
	if (isStreamPersonallyMuted(data.stream_id)) return;

	// Desktop popup first (2026-10): independent of the sound settings so
	// muting sounds can't silently kill the OS surface.
	messageDesktopPopup(data);

	// Respect settings (sound).
	if (!get(soundMessageEnabled)) return;

	// Throttle bursts (someone pasting 10 lines → one chime).
	const now = Date.now();
	if (now - lastMessageSoundAt < MESSAGE_SOUND_THROTTLE_MS) return;
	lastMessageSoundAt = now;

	void playMessageSound();
}

/**
 * DM message ping — rides the personal `user:{id}` channel, so it fires
 * whether the thread is open or closed (when it is open the topic
 * channel ALSO delivers message.created with `is_dm: true`; that copy is
 * skipped above so exactly one cue plays). Own messages stay silent.
 */
async function handleDmMessage(data: any): Promise<void> {
	if (!data || data.type !== "dm.message") return;
	if (!data.message_id) return;

	// Own messages never ping (the sender is one of the two recipients
	// the backend pings).
	const me = currentUserId();
	if (!me || data.sender_id === me) return;

	// Desktop popup first (2026-10): independent of the sound settings.
	// `content_preview` + `sender_name` are provided by the backend event.
	void showDesktopNotification({
		title: `${(data.sender_name || "Someone").trim()} — direct message`,
		body: messagePopupBody(data.content_preview) || "New direct message",
		tag: `dm-${data.message_id}`,
		family: "dm",
		data: {
			topic_id: data.topic_id ?? null,
			stream_id: data.stream_id ?? null,
			url: messagePopupUrl(data),
		},
	});

	// In-app popup for UNFOCUSED windows (2026-12 user ask): the desktop
	// surface is suppressed while focused, but an unfocused-but-visible
	// window (second monitor, half-screen) gets nothing — the in-app card
	// fills that hole. Gated by the same desktop_dm family toggle.
	// SPRINTY REPLIES (2026-12 user ask): bot-sent DMs always toast — the
	// assistant answering you is actionable wherever you are.
	const isBot = data.sender_type === "bot" || data.sender_id?.startsWith?.("bot:");
	const unfocused = typeof document !== "undefined" && !document.hasFocus();
	if (isBot || (get(desktopDmsEnabled) && unfocused)) {
		pushInAppToast({
			type: isBot ? "sprinty" : "dm",
			title: `${(data.sender_name || "Sprinty").trim()} — ${isBot ? "Sprinty reply" : "direct message"}`,
			body: messagePopupBody(data.content_preview) || "New direct message",
			url: messagePopupUrl(data),
			messageId: data.message_id ?? null,
		});
	}

	// Every incoming DM pings — including the open thread (matching the
	// stream-message cue; one chime per message either way).
	if (!get(soundDmEnabled)) return;

	// Throttle bursts like stream messages.
	const now = Date.now();
	if (now - lastDmSoundAt < MESSAGE_SOUND_THROTTLE_MS) return;
	lastDmSoundAt = now;

	void playDmSound();
}