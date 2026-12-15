/**
 * viewport.svelte.ts — ONE reactive source of truth for responsive layout.
 *
 * `viewport.isMobile` matches the CSS breakpoint used across the app
 * (`@media (max-width: 767px)`) and `viewport.isTablet` the ≤1024px tier.
 * Components that branch in MARKUP read the store; components that only
 * restyle use the media query directly — both derive from the same
 * constants so they can never drift.
 *
 * SSR-safe: flags stay `false` until a browser hydrates (start() no-ops on
 * the server and is re-entrant). Import-time listeners are fine: the module
 * is only ever evaluated in a browser context for real navigations, and
 * matchMedia listeners are passive.
 */

export const MOBILE_BREAKPOINT = 767;
export const TABLET_BREAKPOINT = 1024;

class ViewportState {
	isMobile = $state(false);
	isTablet = $state(false);

	/** Chrome-overlay band: phone OR tablet (≤1024px). In this band the
	 *  right-hand panels and the navigation tree leave the flex row and
	 *  render as off-canvas drawers over a dim backdrop — a 264px sidebar
	 *  + 240px members column on an 857px screen left the chat ~350px. */
	get isOverlayChrome() {
		return this.isMobile || this.isTablet;
	}

	#started = false;

	start() {
		if (this.#started || typeof window === "undefined") return;
		this.#started = true;
		const mqMobile = window.matchMedia(`(max-width: ${MOBILE_BREAKPOINT}px)`);
		const mqTablet = window.matchMedia(`(max-width: ${TABLET_BREAKPOINT}px)`);
		const apply = () => {
			this.isMobile = mqMobile.matches;
			this.isTablet = mqTablet.matches;
		};
		apply();
		mqMobile.addEventListener("change", apply);
		mqTablet.addEventListener("change", apply);
	}
}

export const viewport = new ViewportState();

// Self-start on first import in a browser (module is imported by the shell
// components; SSR modules never run this branch).
if (typeof window !== "undefined") {
	viewport.start();
}
