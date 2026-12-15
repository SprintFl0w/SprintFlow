/**
 * ui-mode.svelte.ts — the DESKTOP UI MODE selector (Settings → Appearance):
 *
 *   expert   the existing full desktop chrome (default)
 *   compact  everything visible, tighter density (paddings/rows/topbar)
 *   minimal  low-priority chrome hidden — distraction-free reading surface
 *
 * The mode is persisted under `sprintflow.ui.desktopMode` and applied as
 * `data-ui-mode` on <html> — the SAME pattern as data-theme/data-font, so
 * a pre-paint script in app.html can set it before first paint (no flash
 * of expert chrome) and the mode CSS in lib/styles/ui-modes.css keys off
 * the attribute. Mobile (≤767px) ignores the mode entirely: phones always
 * get the mobile layout.
 *
 * Expert needs NO attribute (absence = expert), so first runs and invalid
 * stored values degrade to the existing desktop with zero CSS impact.
 */

import { uiPrefGet, uiPrefSet } from "$lib/utils/ui-prefs";
import { writable } from "svelte/store";

export const DESKTOP_UI_MODES = ["expert", "compact", "minimal"] as const;
export type DesktopUiMode = (typeof DESKTOP_UI_MODES)[number];

export const DESKTOP_UI_MODE_LABELS: Record<DesktopUiMode, string> = {
	expert: "Expert",
	compact: "Compact",
	minimal: "Minimal",
};

export const DESKTOP_UI_MODE_DESCRIPTIONS: Record<DesktopUiMode, string> = {
	expert: "Full desktop chrome — every affordance visible (today's layout).",
	compact: "Same chrome, tighter density — more rows on screen.",
	minimal: "Low-priority chrome hidden — titles, state and unread only.",
};

function normalize(raw: string): DesktopUiMode {
	return (DESKTOP_UI_MODES as readonly string[]).includes(raw)
		? (raw as DesktopUiMode)
		: "expert";
}

/** Read the persisted mode (validated; falls back to expert). */
export function getDesktopUiMode(): DesktopUiMode {
	if (typeof window === "undefined") return "expert";
	return normalize(uiPrefGet("desktopMode", "expert"));
}

/** Apply the data-ui-mode attribute (no-op for expert — absence IS expert). */
export function applyDesktopUiModeAttr(mode: DesktopUiMode = getDesktopUiMode()): void {
	if (typeof document === "undefined") return;
	const m = normalize(mode);
	if (m === "expert") {
		delete document.documentElement.dataset.uiMode;
	} else {
		document.documentElement.dataset.uiMode = m;
	}
}

/** Persist + apply in one call (Settings selector). */
export function setDesktopUiMode(mode: DesktopUiMode): void {
	const m = normalize(mode);
	uiPrefSet("desktopMode", m);
	applyDesktopUiModeAttr(m);
	desktopUiMode.set(m);
}

/** Reactive view of the current desktop mode — components that need to
 *  re-layout on a density change (sidebar rail docking, the right rail)
 *  subscribe to this instead of re-reading the attribute. Seeded from the
 *  persisted mode so the first render matches the pre-paint attribute. */
export const desktopUiMode = writable<DesktopUiMode>(getDesktopUiMode());
