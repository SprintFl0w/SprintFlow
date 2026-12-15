/**
 * keyboard-list.svelte.ts — shared quick-keys for list surfaces.
 *
 * One behavior everywhere (chat, task board, lobby, search, inbox, saved):
 *   ↑/↓ or j/k  — move selection (wraps)
 *   gg / G      — jump to first / last item (gg takes a count: 3gg = #3)
 *   5j / 3k     — counted moves (clamped, no wrap)
 *   Enter       — open the selected item
 *   Escape      — clear selection
 *   x/p/…       — surface-specific extras via onAction
 *
 * Keys are ignored while typing in inputs/textareas/contenteditables.
 * The selected row needs `data-kb-row` + `data-kb-index={i}` in the DOM
 * so movement can scroll it into view.
 */

export function isTypingTarget(t: EventTarget | null): boolean {
	const el = t as HTMLElement | null;
	return (
		!!el &&
		(el.tagName === "INPUT" ||
			el.tagName === "TEXTAREA" ||
			el.isContentEditable ||
			el.tagName === "SELECT")
	);
}

export interface KeyboardListOptions<T> {
	/** Reactive items getter — the list the selection indexes into. */
	items: () => T[];
	/** Enter on a selected item. */
	onOpen?: (item: T, index: number) => void;
	/** Extra per-surface keys; return true when consumed. */
	onAction?: (key: string, item: T, index: number) => boolean | void;
	/**
	 * Extra `g`-prefix commands (vim "go" motions): called with the key
	 * after a pending `g` — `gt`, `gl`, `gb`… Return true when consumed.
	 * `gg` (jump to first) is handled internally and never reaches this.
	 */
	onGCommand?: (key: string, count: number) => boolean;
	/** Wrap around the ends (default true). */
	wrap?: boolean;
	/** DOM selector for the row elements (default "[data-kb-row]"). */
	rowSelector?: string;
}

export function createKeyboardList<T>(opts: KeyboardListOptions<T>) {
	let index = $state(-1);

	const rowSel = opts.rowSelector ?? "[data-kb-row]";

	function scrollIntoView(): void {
		const el = document.querySelector(
			`${rowSel}[data-kb-index="${index}"]`,
		) as HTMLElement | null;
		el?.scrollIntoView({ block: "nearest", behavior: "smooth" });
	}

	function move(delta: number): void {
		const items = opts.items();
		if (items.length === 0) {
			index = -1;
			return;
		}
		const wrap = opts.wrap ?? true;
		let next = index + delta;
		if (next < 0) next = wrap ? items.length - 1 : 0;
		if (next >= items.length) next = wrap ? 0 : items.length - 1;
		index = next;
		scrollIntoView();
	}

	function open(): boolean {
		const items = opts.items();
		if (index < 0 || index >= items.length) return false;
		opts.onOpen?.(items[index], index);
		return true;
	}

	function clear(): void {
		index = -1;
	}

	/** Jump straight to the last item (chat-style feeds: enter at newest). */
	function selectLast(): void {
		const items = opts.items();
		if (items.length === 0) return;
		index = items.length - 1;
		scrollIntoView();
	}

	/** Jump straight to the first item. */
	function selectFirst(): void {
		const items = opts.items();
		if (items.length === 0) return;
		index = 0;
		scrollIntoView();
	}

	/** Relative move clamped to the ends (counted moves never wrap). */
	function clampMove(delta: number): void {
		const items = opts.items();
		if (items.length === 0) {
			index = -1;
			return;
		}
		const next = Math.max(0, Math.min(items.length - 1, index + delta));
		if (next !== index) {
			index = next;
			scrollIntoView();
		}
	}

	// ── vim prefix state: counts (5j) and the g pending key (gg) ──
	let countBuffer = "";
	let pendingG = false;
	let gTimer: ReturnType<typeof setTimeout> | null = null;

	function clearPrefix(): void {
		countBuffer = "";
		pendingG = false;
		if (gTimer) {
			clearTimeout(gTimer);
			gTimer = null;
		}
	}

	/** Consume the vim prefix keys (digits, g, G). True → handled. */
	function consumePrefix(e: KeyboardEvent): boolean {
		if (e.metaKey || e.ctrlKey || e.altKey) {
			clearPrefix();
			return false;
		}
		// Count prefix: digits 1-9 start/extend (0 is not a count in vim).
		if (/^[1-9]$/.test(e.key) && countBuffer.length < 3) {
			countBuffer += e.key;
			return true;
		}
		const count = countBuffer ? parseInt(countBuffer, 10) : 0;
		// g-prefixed commands (gt / gl / gb…) — surfaces extend the `g`
		// namespace; `gg` stays internal (jump to first).
		if (pendingG && e.key !== "g" && opts.onGCommand) {
			const handled = opts.onGCommand(e.key, count);
			clearPrefix();
			if (handled) return true;
		}
		if (e.key === "g") {
			if (pendingG) {
				// gg — first item (count N → item N, 1-based, clamped)
				clearPrefix();
				const items = opts.items();
				if (items.length > 0) {
					index = Math.max(0, Math.min(items.length - 1, (count || 1) - 1));
					scrollIntoView();
				}
				return true;
			}
			pendingG = true;
			if (gTimer) clearTimeout(gTimer);
			gTimer = setTimeout(clearPrefix, 1000);
			return true;
		}
		if (e.key === "G") {
			clearPrefix();
			selectLast();
			return true;
		}
		// Counted relative moves (5j / 3k) — clamped, no wrap.
		if (count > 0 && (e.key === "j" || e.key === "ArrowDown")) {
			clearPrefix();
			clampMove(count);
			return true;
		}
		if (count > 0 && (e.key === "k" || e.key === "ArrowUp")) {
			clearPrefix();
			clampMove(-count);
			return true;
		}
		// Any other key: drop the pending prefix, then handle normally.
		clearPrefix();
		return false;
	}

	/**
	 * Consume a keydown; returns true when the event was handled and
	 * should not bubble further.
	 */
	function consume(e: KeyboardEvent): boolean {
		if (isTypingTarget(e.target)) return false;
		if (consumePrefix(e)) {
			e.preventDefault();
			return true;
		}
		if (e.metaKey || e.ctrlKey || e.altKey) return false;
		if (e.key === "ArrowDown" || e.key === "j") {
			e.preventDefault();
			move(1);
			return true;
		}
		if (e.key === "ArrowUp" || e.key === "k") {
			e.preventDefault();
			move(-1);
			return true;
		}
		if (e.key === "Enter") {
			if (index >= 0) {
				e.preventDefault();
				return open();
			}
			return false;
		}
		if (e.key === "Escape") {
			if (index >= 0) {
				index = -1;
				return true;
			}
			return false;
		}
		if (index >= 0 && opts.onAction) {
			const items = opts.items();
			const item = items[index];
			if (item !== undefined && opts.onAction(e.key, item, index) === true) {
				e.preventDefault();
				return true;
			}
		}
		return false;
	}

	return {
		get index() {
			return index;
		},
		move,
		open,
		clear,
		selectLast,
		selectFirst,
		clampMove,
		consume,
	};
}
