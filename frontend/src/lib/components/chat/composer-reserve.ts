/**
 * composer-reserve.ts — keeps a feed's bottom padding in sync with the
 * floating composer's REAL height.
 *
 * The composer overlay is bottom-anchored over the scroll container, and a
 * scroller can only reserve a FIXED pad in pure CSS — sized for the base
 * composer. Anything that grows the overlay at runtime (the typing pills,
 * the reply banner, staged attachments, a multi-line draft) then slides
 * the composer in front of the newest rows and eats their clicks.
 *
 * This observes `.composer-overlay` inside the surface root, publishes its
 * measured height as `--sf-composer-h` on the root, and — when the reader
 * is pinned to the bottom — follows the growth so the newest row stays
 * visible. The scroller consumes it with:
 *   padding-bottom: max(<base>px, calc(var(--sf-composer-h, 0px) + <gap>px));
 */

/** Empty space kept between the newest row and the composer. 33px is
 *  exactly the gap the static 130px reserve left for the base composer
 *  (chat desktop), so the base layout never shifts — the padding only
 *  grows beyond that when the composer actually grows. */
export const COMPOSER_RESERVE_GAP_PX = 33;

/**
 * Watch the surface's `.composer-overlay` and publish its height.
 * Returns a disconnect function (drop it from the `$effect` cleanup).
 *
 * @param getRoot   the surface root that owns both the overlay and the
 *                  scroller (`.chat-container` / `.lobby`) — carries the
 *                  `--sf-composer-h` custom property.
 * @param follow    is the reader parked at the bottom? (only then growth
 *                  scrolls the view; reading history is never moved)
 * @param scrollToBottom  pin the view to the bottom (after the padding grew)
 */
export function createComposerReserve(
	getRoot: () => HTMLElement | null,
	follow: () => boolean,
	scrollToBottom: () => void,
): () => void {
	let ro: ResizeObserver | null = null;
	let mo: MutationObserver | null = null;
	let observed: HTMLElement | null = null;
	let lastPx = -1;

	const apply = () => {
		const root = getRoot();
		if (!root || !observed) return;
		const h = Math.round(observed.getBoundingClientRect().height);
		if (h === lastPx) return; // width-only resize (window drag) — no churn
		const grew = lastPx >= 0 && h > lastPx;
		lastPx = h;
		root.style.setProperty("--sf-composer-h", `${h}px`);
		// The var just grew the scroller's padding; a pinned reader must
		// scroll down with it or the newest row ends up behind the composer.
		if (grew && follow()) scrollToBottom();
	};

	const bind = (overlay: HTMLElement) => {
		ro?.disconnect();
		observed = overlay;
		lastPx = -1;
		ro = new ResizeObserver(() => apply());
		ro.observe(overlay);
		apply();
	};

	const sync = () => {
		const root = getRoot();
		if (!root) return;
		const overlay = root.querySelector<HTMLElement>(".composer-overlay");
		if (overlay) {
			// found — the wait watcher is no longer needed
			mo?.disconnect();
			mo = null;
			if (overlay !== observed) bind(overlay);
			else apply();
			return;
		}
		// The composer may mount AFTER this effect runs (child effect
		// ordering, conditional wrappers): watch the subtree until the
		// overlay appears, then bind it. Cheap once bound — the watcher
		// disconnects itself and only revives if the overlay disappears.
		if (!mo) {
			mo = new MutationObserver(() => {
				if (observed?.isConnected) return; // still bound & alive
				sync();
			});
			mo.observe(root, { childList: true, subtree: true });
		}
	};

	sync();
	return () => {
		ro?.disconnect();
		ro = null;
		mo?.disconnect();
		mo = null;
		observed = null;
	};
}
