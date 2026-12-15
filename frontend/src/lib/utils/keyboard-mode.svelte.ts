/**
 * keyboard-mode.svelte.ts — central keyboard mode + router ("normal mode").
 *
 * The app has one explicit keyboard mode at any time:
 *
 *   insert  → the caret is in a text field (composer, inline edit, search…)
 *   normal  → everything else; single-letter keys drive the focused surface
 *
 * and one focus ZONE — which pane the keyboard is driving:
 *
 *   main  → the content surface (board, chat, lobby, lists)
 *   left  → the sidebar (arrows walk stream/topic rows)
 *   right → the right panel (stream pages: live calls / participants)
 *
 * `[` / `]` toggle the side zones (their surfaces register zone tags and are
 * boosted above content surfaces while active); Esc returns to main.
 *
 * Surfaces (topic chat, lobby, taskboard, inbox, saved, search, sidebar)
 * register a KeyboardSurface here instead of attaching their own window
 * keydown listeners — ONE window listener dispatches by priority, so keys
 * can never double-handle and new surfaces are safe to add.
 *
 * Escape is STAGED (vim-like), handled centrally:
 *   1. surface stage  — cancel the nearest editing state (inline edit,
 *      confirm dialog, open slash menu…)
 *   2. zone stage     — leave the sidebar/right pane → back to main
 *   3. blur stage     — leave any text field → read-only ("NORMAL")
 *   4. list stage     — clear the surface's list selection
 *
 * Global normal-mode keys: `?` opens the cheat sheet (open-keyboard-help
 * DOM event → KeyboardCheatSheet.svelte), `/` focuses the omnibar
 * (sf-focus-omni DOM event → TopBar).
 *
 * Guards: IME composition (e.isComposing) is never intercepted, and while
 * ANY <dialog> is open the router stands down entirely — native Esc must
 * close modals/popovers (Popover/Modal/Dialog/CommandPalette rely on it).
 */

import { browser } from "$app/environment";
import { isTypingTarget } from "./keyboard-list.svelte";

export type KeyboardMode = "normal" | "insert";
export type KeyboardZone = "main" | "left" | "right";

export interface KeyboardSurface {
	/** Debug/dispatch id, e.g. "topic-chat". */
	id: string;
	/** Higher wins when several surfaces are mounted (default 0). */
	priority?: number;
	/** Zone this surface belongs to; boosted +100 while that zone is active. */
	zone?: Exclude<KeyboardZone, "main">;
	/**
	 * Escape stage 1 — cancel the nearest editing state (edit composer,
	 * delete confirm, open picker…). Return true when this press was
	 * consumed and staging must stop.
	 */
	onEscapeStage?: () => boolean;
	/**
	 * Normal-mode keys (only fired while focus is NOT in a text field).
	 * Return true when the key was consumed. Consume handlers must call
	 * e.preventDefault() for keys that scroll or type. `i` (focus the
	 * surface's composer → insert mode) is the surface's responsibility.
	 */
	consume?: (e: KeyboardEvent) => boolean;
}

/** Reactive mode — read via getKeyboardMode() so runes track across modules. */
let mode = $state<KeyboardMode>("normal");

export function getKeyboardMode(): KeyboardMode {
	return mode;
}

/** Reactive focus zone — read via getKeyboardZone() for pane highlights. */
let zone = $state<KeyboardZone>("main");

export function getKeyboardZone(): KeyboardZone {
	return zone;
}

export function setKeyboardZone(z: KeyboardZone): void {
	zone = z;
}

function refreshMode(): void {
	mode = browser && isTypingTarget(document.activeElement) ? "insert" : "normal";
}

let refreshTimer: ReturnType<typeof setTimeout> | null = null;
function scheduleRefresh(): void {
	// focusout fires before the next focusin lands; re-check next tick.
	if (refreshTimer) clearTimeout(refreshTimer);
	refreshTimer = setTimeout(refreshMode, 0);
}

const surfaces: KeyboardSurface[] = [];

function effectivePriority(s: KeyboardSurface): number {
	return (s.priority ?? 0) + (s.zone && s.zone === zone ? 100 : 0);
}

function sorted(): KeyboardSurface[] {
	return [...surfaces].sort((a, b) => effectivePriority(b) - effectivePriority(a));
}

export function registerKeyboardSurface(surface: KeyboardSurface): () => void {
	surfaces.push(surface);
	return () => {
		const i = surfaces.indexOf(surface);
		if (i >= 0) surfaces.splice(i, 1);
	};
}

/** DOM event name that opens the cheat sheet (KeyboardCheatSheet listens). */
export const KEYBOARD_HELP_EVENT = "open-keyboard-help";

/** DOM event that focuses the TopBar omnibar (`/` in normal mode). */
export const OMNI_FOCUS_EVENT = "sf-focus-omni";

function dialogOpen(): boolean {
	if (!browser) return false;
	return !!document.querySelector("dialog[open]");
}

function routerKeydown(e: KeyboardEvent): void {
	if (e.isComposing) return;
	if (dialogOpen()) return; // native Esc + focused widget win

	const typing = isTypingTarget(e.target);

	if (e.key === "Escape") {
		// Stage 1 — let the top-priority surfaces cancel their edit states.
		for (const s of sorted()) {
			if (s.onEscapeStage?.()) {
				e.preventDefault();
				return;
			}
		}
		// Stage 2 — leave the pane zone, then insert mode, then selection.
		if (zone !== "main") {
			e.preventDefault();
			setKeyboardZone("main");
			return;
		}
		if (typing) {
			e.preventDefault();
			(document.activeElement as HTMLElement | null)?.blur?.();
			refreshMode();
			return;
		}
		// Stage 3 — clear list selections.
		for (const s of sorted()) {
			if (s.consume?.(e)) return;
		}
		return;
	}

	// Insert mode: everything except Escape belongs to the text field.
	if (typing) return;
	if (e.metaKey || e.ctrlKey || e.altKey) return;

	// Global: `?` opens the cheat sheet, `/` focuses the omnibar.
	if (e.key === "?") {
		e.preventDefault();
		document.dispatchEvent(new CustomEvent(KEYBOARD_HELP_EVENT));
		return;
	}
	if (e.key === "/") {
		e.preventDefault();
		document.dispatchEvent(new CustomEvent(OMNI_FOCUS_EVENT));
		return;
	}

	// Dispatch to surfaces by priority (zone-active surfaces boosted).
	for (const s of sorted()) {
		if (s.consume?.(e)) return;
	}
}

let installed = false;

/** Install the single window keydown router + focus tracking. Idempotent. */
export function installKeyboardRouter(): void {
	if (installed || !browser) return;
	installed = true;
	window.addEventListener("keydown", routerKeydown);
	document.addEventListener("focusin", refreshMode);
	document.addEventListener("focusout", scheduleRefresh);
	refreshMode();
}
