/**
 * mobile.ts — platform capability probes for the mobile attachment path
 * (ATT-008…ATT-009).
 *
 * WHY this exists: every mobile affordance in the app is ADDITIVE — a phone or
 * tablet gains camera / photo-library entry points and touch-sized controls, a
 * desktop keeps the markup, the shortcuts and the drag-and-drop it already had.
 * That split needs ONE place that answers "is this a touch-first device?",
 * because the answer decides which controls get rendered at all.
 *
 * The probe is the standard capability pair — `(hover: none) and
 * (pointer: coarse)` — not a user-agent sniff: a touchscreen laptop still
 * reports a fine PRIMARY pointer, so it keeps the desktop controls, while a
 * phone or tablet (any engine) gets the touch ones.
 *
 * `detectTouchLike` is pure (env injected) so `bun scripts/*.tmp.ts` can prove
 * the matrix without a browser; `isTouchLike` is the memoised global probe the
 * components call.
 */

/** The one media query that separates touch-first devices from desktop. */
export const TOUCH_QUERY = "(hover: none) and (pointer: coarse)";

/** Everything the probes may read; each piece is optional so a test can pass a
 *  stub (or nothing at all) instead of a browser. */
export interface TouchEnv {
	matchMedia?: ((query: string) => { matches?: boolean } | null) | undefined;
	maxTouchPoints?: number | undefined;
}

/**
 * Touch-first device? The media query decides when it is available. Without
 * `matchMedia` (ancient engines, or a bare test env) fall back to touch points
 * — best-effort, since a Windows touchscreen desktop also reports points; every
 * engine the app runs on has `matchMedia`.
 */
export function detectTouchLike(env: TouchEnv = {}): boolean {
	const query = typeof env.matchMedia === "function" ? env.matchMedia(TOUCH_QUERY) : null;
	if (query && typeof query.matches === "boolean") return query.matches;
	return (env.maxTouchPoints ?? 0) > 0;
}

/** The live browser's touch capability, probed once (devices do not change
 *  input class mid-session). `false` outside a browser (SSR) or on desktop. */
export function isTouchLike(): boolean {
	if (cached === null) cached = detectTouchLike(browserEnv());
	return cached;
}

let cached: boolean | null = null;

function browserEnv(): TouchEnv {
	if (typeof window === "undefined") return {};
	return {
		// Older/odd engines without matchMedia fall through to the probe's
		// fallback instead of throwing here.
		matchMedia: typeof window.matchMedia === "function" ? (query) => window.matchMedia(query) : undefined,
		maxTouchPoints: typeof navigator === "undefined" ? 0 : navigator.maxTouchPoints,
	};
}

/**
 * Camera capture (`<input capture>`) is the one intake the desktop must NOT get
 * — desktop Chrome honours `capture` by opening the webcam, which is never what
 * a paperclip click should do. So capture rides the touch probe.
 */
export function supportsCameraCapture(): boolean {
	return isTouchLike();
}

/**
 * Multi-file selection: the ATTRIBUTE is broadly supported, what varies is
 * whether the OS picker offers multi-select (the iOS camera never does, an
 * Android/Files picker does). We set it where the engine reflects it and let the
 * picker decide — see docs/ATTACHMENTS.md §2 of Part 3.
 */
export function supportsMultipleSelection(): boolean {
	if (multipleCached === null) multipleCached = detectMultiple();
	return multipleCached;
}

let multipleCached: boolean | null = null;

function detectMultiple(): boolean {
	if (typeof document === "undefined") return false;
	return "multiple" in document.createElement("input");
}
