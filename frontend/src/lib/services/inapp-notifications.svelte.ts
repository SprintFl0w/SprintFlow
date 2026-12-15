/**
 * In-app notification toasts — a small queue of bottom-right cards for
 * MENTIONS and REPLIES (2026-12 user ask: "add inapp popup for mentions
 * and replies, toggleable in settings").
 *
 * The queue lives in a module so the realtime hook (notifications.ts)
 * can push from anywhere the socket fires; the component drains it.
 * Each toast: id (stable key), title, body, deep-link route, type.
 */

import { writable } from "svelte/store";

export interface InAppNotificationToast {
	id: string;
	type: "mention" | "reply" | string;
	title: string;
	body: string;
	url: string | null;
	/** Message deep-link (?message=) when the row points at a reply. */
	messageId?: string | null;
}

export const inAppToasts = writable<InAppNotificationToast[]>([]);

const MAX_TOASTS = 4;
const TOAST_TTL_MS = 7000;

let seq = 0;

export function pushInAppToast(t: Omit<InAppNotificationToast, "id">): void {
	const id = `inapp-${Date.now()}-${seq++}`;
	inAppToasts.update((list) => {
		const next = [...list, { ...t, id }];
		// Newest wins; the oldest slides out beyond MAX.
		return next.slice(-MAX_TOASTS);
	});
	const ttl = setTimeout(() => dismissInAppToast(id), TOAST_TTL_MS);
	// Never hold the process open for a toast timer.
	(ttl as unknown as { unref?: () => void }).unref?.();
}

export function dismissInAppToast(id: string): void {
	inAppToasts.update((list) => list.filter((t) => t.id !== id));
}
