/**
 * sidebar-wayfinding.ts — pure helpers for the sidebar's two wayfinding
 * behaviors (2026-10): the FLIP-animated "move to top" lift and the
 * open-behavior scroll that keeps the active stream row visible right
 * after navigation.
 */
import { cubicOut } from "svelte/easing";

export const REDUCE_MOTION =
	typeof matchMedia !== "undefined" &&
	matchMedia("(prefers-reduced-motion: reduce)").matches;
export const REORDER_MS = REDUCE_MOTION ? 0 : 220;

/** Glide a scroll container to top with the same easing/duration as the
 *  FLIP lift (CSS smooth-scroll timing is browser-controlled and cannot be
 *  synced to the animation). `fromStart` is the position captured BEFORE
 *  the reorder mutated the list — the reorder swaps trees around, so the
 *  content height can shrink and the browser clamps scrollTop before this
 *  runs; gliding from the captured value keeps the motion continuous. */
export function glideScrollToTop(el: HTMLElement, duration = REORDER_MS, fromStart?: number): void {
	if (duration <= 0) {
		el.scrollTop = 0;
		return;
	}
	const start = Math.min(fromStart ?? el.scrollTop, el.scrollHeight - el.clientHeight);
	if (start <= 0) return;
	const t0 = performance.now();
	const step = (now: number) => {
		const p = Math.min(1, (now - t0) / duration);
		el.scrollTop = start * (1 - cubicOut(p));
		if (p < 1) requestAnimationFrame(step);
	};
	requestAnimationFrame(step);
}

// ── Arrival wayfinding (2026-10-30 user ask: "where am I?") ─────────────
// The route-sync in Sidebar.svelte scrolls the ACTIVE row into view on
// every surface change. Two helpers keep that logic out of the component.

/**
 * One-shot DOM query for the row that represents the current route.
 *
 * `tid` routes (topic/DM/note/scope-doc) match the row's href; the lobby
 * surface has no topic row — its `.surface-seg.lobby-link` toggle inside
 * the open tree is the "you are here" marker instead. In rail mode the
 * 56px chip is what the user can actually SEE (the full tree only renders
 * inside the hover flyout), so rail chips win there and the flyout copy
 * is the fallback — scrolling it while closed still positions the flyout
 * for the next hover.
 */
export function findActiveRow(
	root: HTMLElement | null | undefined,
	streamId: string,
	topicId: string | null,
): Element | null {
	if (!root) return null;
	const inRail = root.classList.contains("rail-mode");
	if (topicId) {
		const href = `/streams/${streamId}/topics/${topicId}`;
		const chip = inRail ? `.rail-item[href="${href}"], ` : "";
		// NOTE: document order decides — `.note-link` (the notes-section
		// anchor) precedes its own inner `.topic-link` copy, so note rows
		// ping the element that carries the `active` class.
		return root.querySelector(
			`${chip}.topic-link[href="${href}"], .dm-link[href="${href}"], .note-link[href="${href}"], .sprint-row[href="${href}"]`,
		);
	}
	return root.querySelector(`.surface-seg.lobby-link[href="/streams/${streamId}"]`);
}

/** Draw the eye to the row the route just landed on: one expanding accent
 *  ring + a brightness flash (`sf-arrival`, global CSS in app.css) that
 *  self-removes on animationend. Skipped under prefers-reduced-motion —
 *  the static active highlight already carries "you are here" there.
 *  Deliberately does NOT move DOM focus: navigation lands the user in
 *  chat (composer first), and yanking focus into the sidebar would break
 *  type-immediately muscle memory; the ping is visual attention, not
 *  keyboard focus.
 *
 *  ⚠️ `delayMs` is not cosmetic: a navigation ALSO plays the FLIP lift,
 *  the open-behavior glide and the tree-fly transition in the same
 *  0–300ms window. A ping started inside that window forces layout
 *  (the restart reflow) and repaints a child of a transform-animating
 *  group every frame — the "opening a stream is sometimes very junky"
 *  regression. The default delay lands the ping as a second beat AFTER
 *  the motion settles (and keeps the reflow out of Svelte's flush). */
export const PING_DELAY_MS = REORDER_MS + 130;

export function pingArrival(row: Element | null | undefined, delayMs: number = PING_DELAY_MS): void {
	if (REDUCE_MOTION) return;
	if (!(row instanceof HTMLElement)) return;
	const apply = () => {
		row.classList.remove("sf-arrival");
		// force a style flush so re-pinging the same row restarts the animation
		void row.offsetWidth;
		row.classList.add("sf-arrival");
		row.addEventListener(
			"animationend",
			() => row.classList.remove("sf-arrival"),
			{ once: true },
		);
	};
	if (delayMs > 0) setTimeout(apply, delayMs);
	else apply();
}

/**
 * Tree-reveal action — keeps an accordion wrapper's height animated to its
 * content for the WHOLE lifecycle: the mount reveal AND later growth.
 *
 * Why an action instead of an intro transition: the tree's content height
 * is ASYNC — the wrapper mounts before `loadTopics` lands, so a transition
 * measures the "No topics yet" stub height and the loaded rows then snap
 * in (the "accordion ends abruptly, then jumps" report). The
 * ResizeObserver re-targets the animation whenever the inner content
 * changes, so 0 → stub → full list is one continuous glide.
 *
 * The wrapper gets `overflow: hidden` + an explicit height kept in sync
 * with the inner content; pair with `out:treeSlide` in Sidebar.svelte for
 * the close. `.tree-slide` must stay `display: flow-root` so the inner
 * margins are contained in every measured height.
 */
export function treeReveal(node: HTMLElement): { destroy(): void } {
	node.style.overflow = "hidden";
	node.style.height = "0px";
	const inner = node.firstElementChild as HTMLElement | null;
	if (!inner) {
		// nothing to measure (shouldn't happen) — natural height, no animation
		node.style.height = "";
		return { destroy() {} };
	}
	const innerStyle = getComputedStyle(inner);
	let anim: Animation | undefined;
	const ro = new ResizeObserver(() => {
		const margins = (parseFloat(innerStyle.marginTop) || 0) + (parseFloat(innerStyle.marginBottom) || 0);
		const target = inner.getBoundingClientRect().height + margins;
		const from = node.getBoundingClientRect().height;
		if (Math.abs(target - from) < 1) return;
		anim?.cancel();
		if (REDUCE_MOTION) {
			node.style.height = `${target}px`;
			return;
		}
		const duration = Math.min(300, 150 + Math.abs(target - from) * 0.35);
		anim = node.animate([{ height: `${from}px` }, { height: `${target}px` }], {
			duration,
			easing: "cubic-bezier(0.16, 1, 0.3, 1)",
		});
		anim.finished
			.then(() => {
				if (anim) {
					node.style.height = `${target}px`;
					anim = undefined;
				}
			})
			.catch(() => {});
	});
	ro.observe(inner);
	return {
		destroy() {
			ro.disconnect();
			anim?.cancel();
		},
	};
}
