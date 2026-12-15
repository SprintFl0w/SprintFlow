/**
 * Ref-hover preview controller — the 4chan-style popup overview shown when
 * a ref id is hovered:
 *   - `>>shortid` reply refs inside a message body (.msg-ref)
 *   - backlink chips on a message's top bar (.msg-backlink)
 *   - the message's own #shortid (.msg-short-id)
 *
 * Shared by BOTH chat surfaces (topic/DM ChatBox + Stream Lobby feed).
 * Delegated listeners live on the scroll container, so refs injected via
 * {@html} and chips rendered in row snippets are covered without per-row
 * wiring. The popup itself is pointer-events:none — a pure preview; the
 * click lands on the ref beneath it and jumps as before.
 *
 * Plain TS (no runes): state flows out through the `setState` callback so
 * the owning component keeps one `$state` variable to feed the popup.
 */
import type { Message } from "$lib/types";

export interface RefPreviewData {
	/** Full id of the previewed message. */
	id: string;
	/** Its short id (header chip). */
	short: string;
	/** Loaded snapshot; null while an unloaded target is being fetched. */
	message: Message | null;
	/** Fixed-position anchor (popup top-left, already clamped). */
	x: number;
	y: number;
	/** false → the card renders ABOVE the anchor (translateY(-100%)). */
	below: boolean;
}

export interface RefHoverOptions {
	/** The scroll container the listeners attach to (called lazily). */
	container: () => HTMLElement | null;
	/** Loaded-message snapshot, or null when the id is not in the set. */
	resolve: (id: string) => Message | null;
	/** Optional fetch for unloaded targets — the popup fills in on landing. */
	fetchMissing?: (id: string) => Promise<Message | null>;
	/** Hover delay before the popup appears (ms). */
	delay?: number;
}

const POPUP_WIDTH = 360;
const POPUP_MARGIN = 8;
/** Above this anchor top the card flips above; below it hangs below. */
const FLIP_SPACE = 250;

// The row's own #shortid is NOT previewable (2026-10-28 user request):
// hovering your own ref showing your own message is noise — clicking it
// REPLIES instead (handled in ChatMessageMeta / LobbyFeed).
const REF_SELECTOR = ".msg-ref, .msg-backlink";

export function createRefHover(
	setState: (data: RefPreviewData | null) => void,
	opts: RefHoverOptions,
) {
	const delay = opts.delay ?? 120;
	let timer: ReturnType<typeof setTimeout> | null = null;
	let hovered: Element | null = null;
	let openId: string | null = null;
	let fetchSeq = 0;

	function clearTimer() {
		if (timer) {
			clearTimeout(timer);
			timer = null;
		}
	}

	function hide() {
		clearTimer();
		hovered = null;
		openId = null;
		fetchSeq += 1; // invalidate in-flight fetchMissing fills
		setState(null);
	}

	/** The previewed id for a hovered ref element: refs/backlinks carry
	 *  data-target-id; the row's own #shortid resolves via its row. */
	function targetIdOf(el: Element): { id: string; short: string } | null {
		const direct = el.getAttribute("data-target-id");
		if (direct) {
			return {
				id: direct,
				short: el.textContent?.replace(/[^0-9a-f]/g, "").slice(-16) || direct.slice(-6),
			};
		}
		const row = el.closest("[data-message-id]");
		const rowId = row?.getAttribute("data-message-id");
		if (rowId) {
			return {
				id: rowId,
				short: el.textContent?.replace(/^#/, "").trim() || rowId.slice(-6),
			};
		}
		return null;
	}

	function show(el: Element) {
		const parsed = targetIdOf(el);
		if (!parsed) return;
		hovered = el;
		const rect = el.getBoundingClientRect();
		const x = Math.max(
			POPUP_MARGIN,
			Math.min(rect.left - 4, window.innerWidth - POPUP_WIDTH - POPUP_MARGIN),
		);
		const below = rect.top < FLIP_SPACE;
		const y = below ? rect.bottom + 6 : Math.max(POPUP_MARGIN, rect.top - 6);
		const known = opts.resolve(parsed.id) ?? null;
		openId = parsed.id;
		setState({ id: parsed.id, short: parsed.short, message: known, x, y, below });
		if (!known && opts.fetchMissing) {
			const seq = ++fetchSeq;
			void opts
				.fetchMissing(parsed.id)
				.then((fresh) => {
					// still hovered, still the same popup → fill the preview in
					if (seq !== fetchSeq || openId !== parsed.id) return;
					setState({
						id: parsed.id,
						short: parsed.short,
						message: fresh,
						x,
						y,
						below,
					});
				})
				.catch(() => {});
		}
	}

	function onMouseOver(e: MouseEvent) {
		const el = (e.target as Element | null)?.closest?.(REF_SELECTOR);
		if (!el) {
			// moved off onto plain content — close unless a timer is mid-flight
			if (hovered) hide();
			return;
		}
		if (el === hovered) return; // bubbling between the ref's own children
		clearTimer();
		hovered = el;
		timer = setTimeout(() => show(el), delay);
	}

	function onMouseOut(e: MouseEvent) {
		if (!hovered) return;
		const to = e.relatedTarget as Element | null;
		if (to && hovered.contains(to)) return;
		if (to && to.closest?.(REF_SELECTOR) === hovered) return;
		hide();
	}

	function onMouseDown() {
		// a click jumps — the preview served its purpose
		hide();
	}

	function onScroll(e: Event) {
		// any scroll (incl. inner) leaves the anchor stale — close instantly
		void e;
		if (openId || timer) hide();
	}

	function onKeyDown(e: KeyboardEvent) {
		// only an OPEN preview claims Escape (stage-0 dismiss) — a pending
		// timer must never swallow the staged Esc of the keyboard surface
		if (e.key === "Escape" && openId) {
			hide();
			e.stopPropagation();
		}
	}

	/** Bind onto the container; returns the cleanup (call inside $effect). */
	function attach(container: HTMLElement): () => void {
		container.addEventListener("mouseover", onMouseOver);
		container.addEventListener("mouseout", onMouseOut);
		container.addEventListener("mousedown", onMouseDown, true);
		container.addEventListener("scroll", onScroll, true);
		container.addEventListener("keydown", onKeyDown);
		return () => {
			container.removeEventListener("mouseover", onMouseOver);
			container.removeEventListener("mouseout", onMouseOut);
			container.removeEventListener("mousedown", onMouseDown, true);
			container.removeEventListener("scroll", onScroll, true);
			container.removeEventListener("keydown", onKeyDown);
			hide();
		};
	}

	return { attach, hide };
}
