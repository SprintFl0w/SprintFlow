/**
 * sidebar-keyboard.ts — the sidebar's keyboard-walker (FALLBACK surface).
 *
 * With no content surface consuming the arrows (dashboard home, admin
 * pages…), ↑/↓ or j/k walk the visible stream/topic rows, Enter opens the
 * highlighted row, Esc clears. Selection lives on the DOM (`kbsel` class)
 * because the walkable rows are spread across the sidebar's child
 * components; each owning component styles its own `.kbsel` highlight.
 */
export class SidebarKeyWalker {
	private active: HTMLElement | null = null;

	constructor(private root: () => HTMLElement | null) {}

	private rows(): HTMLElement[] {
		const root = this.root();
		if (!root) return [];
		return [...root.querySelectorAll<HTMLElement>(".stream-link, .topic-link, .sprint-row")].filter(
			(el) => el.offsetParent !== null, // skip collapsed/hidden rows
		);
	}

	clear(): void {
		this.active?.classList.remove("kbsel");
		this.active = null;
	}

	move(dir: 1 | -1): boolean {
		const rows = this.rows();
		if (rows.length === 0) return false;
		const idx = this.active ? rows.indexOf(this.active) : -1;
		let next = idx + dir;
		if (idx < 0) next = dir === 1 ? 0 : rows.length - 1;
		next = Math.max(0, Math.min(rows.length - 1, next));
		if (next === idx) return false; // clamped at an end — let it fall through
		this.clear();
		this.active = rows[next];
		this.active.classList.add("kbsel");
		this.active.scrollIntoView({ block: "nearest", behavior: "smooth" });
		return true;
	}

	open(): boolean {
		if (!this.active) return false;
		this.active.click(); // rows are real links — navigate
		return true;
	}

	get hasActive(): boolean {
		return this.active !== null;
	}
}
