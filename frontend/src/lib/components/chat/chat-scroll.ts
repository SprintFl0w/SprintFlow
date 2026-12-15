/**
 * Scroll anchoring + jump-to-message math for the chat message list.
 * Pure module — DOM geometry only, no Svelte imports. Reactivity stays in
 * the component (it owns the `atBottom` latch and the tick/rAF flush).
 */

/** Is the reader within `threshold` px of the bottom of the list? */
export function nearBottom(
	container: HTMLDivElement | null,
	threshold = 200,
): boolean {
	if (!container) return true;
	return (
		container.scrollHeight -
			container.scrollTop -
			container.clientHeight <
		threshold
	);
}

/** Bring a message row into view without jumping the scroll context. */
export function revealMessage(id: string): void {
	const el = document.querySelector(`.message[data-message-id="${id}"]`);
	// INSTANT (2026-11-11 "several clicks to jump"): a smooth glide is a
	// cancellable animation — the auto-load sentinel's page loads write
	// scrollTop mid-glide (preserveScroll) and leave the jump short, so a
	// deep jump needed several clicks. One atomic write cannot be raced.
	el?.scrollIntoView({ block: "nearest", behavior: "auto" });
}

/**
 * Media (attachment images, markdown images, videos) decodes AFTER its
 * message row has rendered and been scrolled to. Capture-phase listeners:
 * load/loadedmetadata don't bubble. While the reader sits at the bottom,
 * re-pin to the newest content instead of letting the growth shove it out
 * of view; while they read history, compensate when media decoded entirely
 * above the viewport so their reading position stays anchored.
 */
export function createMediaLoadAnchor(
	container: HTMLDivElement,
	isAtBottom: () => boolean,
): (e: Event) => void {
	return (e: Event) => {
		const el = e.target as HTMLElement | null;
		if (!el || (el.tagName !== "IMG" && el.tagName !== "VIDEO")) return;
		if (isAtBottom()) {
			// Parked at the bottom: re-pin one frame LATER — the
			// decode-triggered re-render (placeholder → exact reserved box)
			// flushes in a microtask after this event, so pinning
			// synchronously would strand the viewport above the growth.
			requestAnimationFrame(() => {
				if (isAtBottom()) container.scrollTop = container.scrollHeight;
			});
			return;
		}
		// Reading history: remember where the top-edge message sits BEFORE
		// the decode re-render, then undo only the drift the browser's own
		// scroll anchoring didn't already absorb (Chrome/Firefox anchor
		// natively; Safari doesn't — measuring the reference row's drift
		// avoids double-compensating where anchoring already ran).
		const hostTop = container.getBoundingClientRect().top;
		const ref = [...container.querySelectorAll(".message")].find(
			(r) => r.getBoundingClientRect().top >= hostTop,
		);
		const refTop = ref?.getBoundingClientRect().top ?? null;
		requestAnimationFrame(() => {
			if (isAtBottom() || refTop === null || !ref?.isConnected) return;
			const drift = ref.getBoundingClientRect().top - refTop;
			if (Math.abs(drift) > 1) container.scrollTop += drift;
		});
	};
}
