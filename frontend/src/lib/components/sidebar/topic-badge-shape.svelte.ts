/**
 * Sidebar topic-badge shape switch (design review, 2026-10).
 *
 * The composite topic badge ships in two candidate designs:
 *   "circle" — progress drawn as a ring around the status emoji
 *   "square" — progress traced along a rounded-square border
 *
 * Persisted per browser like the other UI prefs (`sprintflow.ui.*`).
 * Default "circle" (2026-10 final ruling — the square stays selectable
 * via Settings → Sidebar or the stored pref). Synced into the $state on the first client mount so
 * SSR never hydrates with the wrong shape; the E2E (and any future
 * settings toggle) flips it via set() or localStorage + reload.
 */
import { browser } from "$app/environment";

export type BadgeShape = "circle" | "square";

const KEY = "sprintflow.ui.sidebarBadgeShape";

function read(): BadgeShape {
	if (!browser) return "circle";
	// circle unless the browser explicitly stored the square
	return localStorage.getItem(KEY) === "square" ? "square" : "circle";
}

class SidebarBadgeShape {
	shape = $state<BadgeShape>("circle");
	#synced = false;

	/** Pull the stored shape into state — safe to call from every row. */
	sync(): void {
		if (this.#synced || !browser) return;
		this.#synced = true;
		this.shape = read();
	}

	set(next: BadgeShape): void {
		if (!browser) return;
		localStorage.setItem(KEY, next);
		this.shape = next;
	}
}

export const sidebarBadgeShape = new SidebarBadgeShape();
