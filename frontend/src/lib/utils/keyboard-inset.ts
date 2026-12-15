/**
 * keyboard-inset.ts — keep the composer out from under the virtual keyboard
 * (ATT-009).
 *
 * THE PROBLEM: the composer pill is absolutely anchored to `bottom: 0` of its
 * column. On a desktop that is the bottom of the window; on a phone it is the
 * bottom of the LAYOUT viewport, which an on-screen keyboard happily paints
 * over — Android Chrome keeps the layout viewport at full height and only
 * shrinks the VISUAL one, so the pill (and every staged-attachment chip on it)
 * sits behind the keyboard exactly when the user is composing.
 *
 * THE FIX: `visualViewport` carries the truth (`height` + `offsetTop` describe
 * the visible area inside the layout viewport), so the height of whatever
 * covers the bottom is a subtraction. `keyboardAware` writes that number into a
 * CSS custom property on the host element and the component decides what to do
 * with it (SharedComposer lifts the pill).
 *
 * THE GUARDS, in order:
 *  • desktop is not involved at all — the action installs nothing unless the
 *    device is touch-first (`isTouchLike`), so no extra listeners, no writes;
 *  • no `visualViewport` (pre-iOS-13 WebKit) → nothing is written, the pill
 *    stays exactly where it always was;
 *  • events are coalesced into one frame (a keyboard animation fires dozens).
 *
 * `visualBottomInset` is pure so the math can be proven without a device.
 */
import { isTouchLike } from "./mobile";

/** The custom property the action writes; components read it in CSS. */
export const KEYBOARD_INSET_VAR = "--sf-keyboard-inset";

/** The visual-viewport half of the window (or a stub in a test). */
export interface ViewportLike {
	height: number;
	offsetTop: number;
	addEventListener?: (type: string, fn: () => void) => void;
	removeEventListener?: (type: string, fn: () => void) => void;
}

export interface ViewportHost {
	innerHeight: number;
	visualViewport: ViewportLike | null;
}

/** Minimum style surface the action needs to write the inset. */
export interface InsetTarget {
	style: {
		setProperty: (name: string, value: string) => void;
		removeProperty: (name: string) => void;
	};
}

/**
 * Height of whatever covers the bottom of the layout viewport, in CSS px — the
 * keyboard on Android, and nothing (0) wherever the visual viewport already is
 * the layout viewport (iOS reports the shrink through `innerHeight` instead).
 * Clamped, because `offsetTop` can put the visible area's bottom past it while
 * the page is being scrolled.
 */
export function visualBottomInset(host: ViewportHost): number {
	const vv = host.visualViewport;
	if (!vv) return 0;
	return Math.max(0, host.innerHeight - vv.height - vv.offsetTop);
}

export interface InsetOptions {
	/** Property to write (default `--sf-keyboard-inset`). */
	varName?: string;
	/** Coalescing scheduler — injectable so tests run synchronously. */
	schedule?: (run: () => void) => void;
}

/**
 * Wire the inset onto one element. Returns the teardown. Only the visual
 * viewport's own `resize`/`scroll` events are used; `window.resize` is watched
 * too because some Android builds only fire that one when a keyboard appears.
 */
export function installBottomInset(
	node: InsetTarget,
	host: ViewportHost & { addEventListener?: ViewportLike["addEventListener"]; removeEventListener?: ViewportLike["removeEventListener"] },
	options: InsetOptions = {},
): () => void {
	const varName = options.varName ?? KEYBOARD_INSET_VAR;
	const vv = host.visualViewport;
	if (!vv) return () => {};

	const apply = (): void => {
		node.style.setProperty(varName, `${visualBottomInset(host)}px`);
	};

	const run = options.schedule ?? defaultSchedule;
	let queued = false;
	const schedule = (): void => {
		if (queued) return;
		queued = true;
		run(() => {
			queued = false;
			apply();
		});
	};

	apply();
	vv.addEventListener?.("resize", schedule);
	vv.addEventListener?.("scroll", schedule);
	host.addEventListener?.("resize", schedule);

	return () => {
		vv.removeEventListener?.("resize", schedule);
		vv.removeEventListener?.("scroll", schedule);
		host.removeEventListener?.("resize", schedule);
		node.style.removeProperty(varName);
	};
}

function defaultSchedule(run: () => void): void {
	if (typeof requestAnimationFrame === "function") requestAnimationFrame(run);
	else setTimeout(run, 16);
}

/**
 * Svelte action: lift the composer pill by the keyboard height. Installed on the
 * element whose CSS reads `--sf-keyboard-inset`.
 */
export function keyboardAware(node: HTMLElement, options: InsetOptions = {}): { destroy: () => void } {
	if (typeof window === "undefined" || !isTouchLike()) return { destroy: () => {} };
	const host = {
		get innerHeight() {
			return window.innerHeight;
		},
		visualViewport: window.visualViewport ?? null,
		addEventListener: (type: string, fn: () => void) => window.addEventListener(type, fn as EventListener),
		removeEventListener: (type: string, fn: () => void) => window.removeEventListener(type, fn as EventListener),
	};
	const destroy = installBottomInset(node, host, options);
	return { destroy };
}
