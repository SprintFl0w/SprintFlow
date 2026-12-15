/**
 * feed-scroll.svelte.ts — LobbyFeed's scroll-anchoring engine, extracted
 * from LobbyFeed.svelte (phase-4 modularization).
 *
 * Owns everything that keeps the feed pinned to the newest item while the
 * reader is parked at the bottom, and keeps the reading position anchored
 * while they are not:
 *   - scrollFeedToBottom / jumpToItem (robust against async layout settling)
 *   - a subtree MutationObserver pin (coalesced to one rAF) for content
 *     growth that is not IMG/VIDEO (pins block, unread banner, late
 *     markdown/fonts)
 *   - the at-bottom tracker (writes lobby.atBottom)
 *   - media load re-pin / reading-position compensation (capture phase)
 *   - the infinite-scroll sentinel (gated by lobby.booting)
 *
 * `createScrollAnchoring` must be called during component initialization —
 * it creates $effects bound to the caller's lifecycle.
 */
import type { LobbyState } from "./lobby-state.svelte";

/** Pin the feed to the newest item (bottom) — robust against async
 *  markdown/layout settling. */
export function createScrollAnchoring(lobby: LobbyState, getStreamId: () => string) {
	function jumpToItem(itemId: string) {
		// The EXACT row first — the old comma selector
		// (`[data-message-id="x"], [data-kb-index]`) returned the FIRST
		// kb row in document order (the feed's top) for every jump, so a
		// pinned-item/unread jump never moved (2026-11-11).
		const el =
			lobby.feedEl?.querySelector(`[data-message-id="${itemId}"]`) ??
			lobby.feedEl?.querySelector("[data-kb-index]");
		if (el) {
			el.scrollIntoView({ block: "center", behavior: "smooth" });
			return;
		}
		scrollFeedToBottom();
	}

	function scrollFeedToBottom(smooth = false) {
		if (!lobby.feedEl) return;
		const jump = () => lobby.feedEl?.scrollTo({ top: lobby.feedEl.scrollHeight, behavior: smooth ? "smooth" : "auto" });
		jump();
		requestAnimationFrame(jump);
		setTimeout(jump, 150);
	}

	/** Re-pin the bottom whenever content grows while the reader is parked
	 *  there. loadFeed only jumps once + at rAF/150ms, but the feed keeps
	 *  growing after that: the async pins block, the "new since your last
	 *  visit" banner/row (lobby-read lands after the rows), late markdown
	 *  and fonts. None of those are IMG/VIDEO, so the media-load re-anchor
	 *  effect never fires for them, and browsers without native scroll
	 *  anchoring (Safari) never compensate — leaving the newest message
	 *  stranded below the fold. Browsers WITH anchoring absorb growth above
	 *  the viewport but still drop rows added inside/below it. A subtree
	 *  MutationObserver (coalesced to one rAF pin) covers every source. */
	$effect(() => {
		const el = lobby.feedEl;
		if (!el) return;
		let raf = 0;
		const mo = new MutationObserver(() => {
			if (raf) return; // coalesce bursts into one pin next frame
			raf = requestAnimationFrame(() => {
				raf = 0;
				// only while parked at the bottom — reading history is untouched
				if (lobby.atBottom && el.scrollTop < el.scrollHeight - el.clientHeight) {
					el.scrollTop = el.scrollHeight;
				}
			});
		});
		mo.observe(el, { childList: true, subtree: true, characterData: true });
		return () => {
			mo.disconnect();
			if (raf) cancelAnimationFrame(raf);
		};
	});

	// Track "at bottom" so live items can queue behind the pill when scrolled
	// away (chat-like order: newest render at the bottom).
	$effect(() => {
		const el = lobby.feedEl;
		if (!el) return;
		const onScroll = () => {
			lobby.atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 120;
		};
		el.addEventListener("scroll", onScroll, { passive: true });
		return () => el.removeEventListener("scroll", onScroll);
	});

	// Media in message bodies (image previews via ChatMessageBody) decodes
	// AFTER the rows render and the feed has been pinned. Capture phase:
	// `load` doesn't bubble. While parked at the bottom, re-pin to the
	// newest item instead of letting the growth shove it out of view; while
	// reading history, compensate when media decoded entirely above the
	// viewport so the reading position stays anchored.
	$effect(() => {
		const el = lobby.feedEl;
		if (!el) return;
		const onMediaLoad = (e: Event) => {
			const target = e.target as HTMLElement | null;
			if (!target || (target.tagName !== "IMG" && target.tagName !== "VIDEO")) return;
			if (lobby.atBottom) {
				// One frame later: the decode-triggered re-render (placeholder →
				// exact reserved box) flushes in a microtask after this event.
				requestAnimationFrame(() => {
					if (lobby.atBottom) el.scrollTop = el.scrollHeight;
				});
				return;
			}
			// Reading history: undo only the drift the browser's scroll
			// anchoring didn't already absorb (see ChatBox — avoids
			// double-compensation where anchoring already ran).
			const hostTop = el.getBoundingClientRect().top;
			const ref = [...el.querySelectorAll(".message")].find(
				(r) => r.getBoundingClientRect().top >= hostTop,
			);
			const refTop = ref?.getBoundingClientRect().top ?? null;
			requestAnimationFrame(() => {
				if (lobby.atBottom || refTop === null || !ref?.isConnected) return;
				const drift = ref.getBoundingClientRect().top - refTop;
				if (Math.abs(drift) > 1) el.scrollTop += drift;
			});
		};
		el.addEventListener("load", onMediaLoad, true);
		el.addEventListener("loadedmetadata", onMediaLoad, true);
		return () => {
			el.removeEventListener("load", onMediaLoad, true);
			el.removeEventListener("loadedmetadata", onMediaLoad, true);
		};
	});

	// Infinite scroll sentinel (same pattern as the tasks dashboard).
	// `lobby.booting` gates it during the initial load: the top sentinel is briefly
	// on-screen before the feed scrolls to the bottom (chat-like order), and
	// an eager loadMore there would pin the viewport to the older content.
	$effect(() => {
		const el = lobby.feedEl;
		if (!el) return;
		const observer = new IntersectionObserver(
			(entries) => {
				if (lobby.booting) return;
				if (entries.some((entry) => entry.isIntersecting)) lobby.loadMore(getStreamId(), lobby.typesParam);
			},
			{ root: el, rootMargin: "400px" },
		);
		const sentinel = el.querySelector(".load-more-sentinel");
		if (sentinel) observer.observe(sentinel);
		return () => observer.disconnect();
	});

	return { scrollFeedToBottom, jumpToItem };
}
