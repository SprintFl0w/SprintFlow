/**
 * TopicHeader state — $state classes (Svelte 5 runes in .svelte.ts
 * modules) shared between TopicHeader.svelte and its `topic/` child
 * components. Pure helpers live in `./topic-header-helpers.ts`.
 *
 * ⚠ Instances must be created BEFORE the $effects that read them
 * (component script order — TDZ).
 */

/** Which direct-pick menu is open (emoji trio + assignee + sprint). */
export type HeaderMenu = "status" | "priority" | "progress" | "assignee" | "sprint";

/**
 * Dropdown menus (direct pick, like the dashboard task cards) and their
 * native-<dialog> popup anchors (Popover.svelte — top layer, opaque,
 * immune to stacking contexts / frost backdrop-filter traps).
 * ⚠ $state refs — plain-let bindings are untracked, so a popover opened
 * right after these elements are (re)created could anchor to a stale
 * or null ref.
 */
export class TopicHeaderMenuState {
	openMenu = $state<
		HeaderMenu | null
	>(null);
	priorityTrigger = $state<HTMLButtonElement | null>(null);
	progressTrigger = $state<HTMLButtonElement | null>(null);
	statusTrigger = $state<HTMLButtonElement | null>(null);
	assigneeTrigger = $state<HTMLButtonElement | null>(null);
	sprintTrigger = $state<HTMLButtonElement | null>(null);
}

/**
 * Field edits in flight. `editingDue` is flipped by TopicHeader's
 * exported `openDueEditor()` (the topic page's keyboard `d` verb) and
 * read by the due-date chip wherever the bar cluster renders.
 */
export class TopicHeaderEditState {
	isSaving = $state(false);
	editingDue = $state(false);
}

/** Call/raid button transients (one camera button per surface). */
export class TopicHeaderCallState {
	callStarting = $state(false);
	raidStarting = $state(false);
	/** Set to the notified-participant count right after a raid ring; cleared after 4s. */
	raidNotified = $state<number | null>(null);
	raidFeedbackTimer: ReturnType<typeof setTimeout> | null = null;
}
