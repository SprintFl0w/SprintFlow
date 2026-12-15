/**
 * TaskCard UI state — one $state class instance owned by TaskCard and
 * shared with its `task/` children (TaskCardMenus). Class instances are
 * NOT proxied by Svelte 5 (each $state field is its own signal), so
 * children can mutate through the instance without prop-ownership
 * warnings, and every reader stays fine-grained reactive.
 */
export type TaskCardMenu = "status" | "priority" | "progress" | "assignee" | "sprint";

export class TaskCardState {
	/** Which option menu is open — one at a time across the whole card. */
	openMenu = $state<TaskCardMenu | null>(null);

	// Native-<dialog> popup anchors for the menus that stay on the card
	// (assignee + sprint; the front-cluster triggers live inside
	// TaskCardMenus — see Popover.svelte: top layer, immune to the
	// dashboard's stacking contexts and frost traps).
	// ⚠ $state — plain-let bindings are untracked, so a popover opened
	// right after these elements are (re)created could anchor to a stale
	// or null ref.
	assigneeTrigger = $state<HTMLButtonElement | null>(null);
	sprintTrigger = $state<HTMLButtonElement | null>(null);

	editingSubject = $state(false);
	subjectDraft = $state("");
	saving = $state(false);
	editingDue = $state(false);

	/** Description row visibility (owned by TaskCardDescription via a
	    $bindable prop; mirrored here so the title-row 📄 button can label
	    itself). */
	descExpanded = $state(false);

	closeMenus = () => {
		this.openMenu = null;
	};

	toggleMenu = (menu: TaskCardMenu) => {
		this.openMenu = this.openMenu === menu ? null : menu;
	};
}
