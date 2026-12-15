// Client-side navigation lifecycle: butter-smooth route transitions via the
// View Transitions API. Falls back to instant navigation where unsupported.
// See: https://svelte.dev/docs/kit/accessibility#Reduced-motion
import type { Navigation } from "@sveltejs/kit";

export function onNavigate(navigation: Navigation) {
	// No support (or reduced motion requested) → default instant navigation.
	if (!document.startViewTransition) {
		return;
	}
	if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
		return;
	}

	// Snapshot the old DOM, run the callback (which awaits the SvelteKit
	// navigation — `complete` is a Promise in this kit version), then
	// cross-fade to the new DOM.
	const transition = document.startViewTransition(async () => {
		await navigation.complete;
	});

	// Returning a promise makes SvelteKit wait for the crossfade to settle.
	return transition.finished.catch(() => undefined);
}
