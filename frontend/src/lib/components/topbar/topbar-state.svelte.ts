/**
 * TopBar state — $state classes (Svelte 5 runes in .svelte.ts modules)
 * for the omnibox command/suggestion surface and the notification
 * bar/popover, shared between `TopBar.svelte` and its `topbar/` child
 * components. Pure helpers live in `./topbar-omni`; the UI lives in
 * `TopBarOmnibox.svelte` (omnibox) and `TopBarNotifications.svelte`
 * (notification popover).
 */
import type { Suggestion, NotifPanel } from "./topbar-omni";
import { duePickerLabel, duePickerCells } from "./topbar-omni";

/**
 * Omnibox command/suggestion state (slash commands + merged search +
 * operator completion + due-date picker).
 */
export class OmniState {
	commandInput = $state("");
	suggestions = $state<Suggestion[]>([]);
	selectedIndex = $state(-1);
	isOpen = $state(false);
	loading = $state(false);
	error = $state("");
	/** Input element — OMNI_FOCUS_EVENT (`/`) focuses it; clear blurs it. */
	omniInputEl = $state<HTMLInputElement | null>(null);
	/** The omnibox bar — anchors the native-<dialog> suggestions popover. */
	omniBarTrigger = $state<HTMLElement | null>(null);
	/** Debounce timer of the live search (plain, not reactive). */
	searchTimeout: number | null = null;
	/** Guards against out-of-order async completion/search responses. */
	seq = 0;
	/** Canonical key of the operator whose completion is showing ("" otherwise).
	 * "due" additionally renders the inline date-picker calendar. */
	activeOpKey = $state("");
	/** Viewed month of the due-date picker. */
	pickerMonth = $state<{ y: number; m: number } | null>(null);

	/** Rows grouped into consecutive labeled sections for the dropdown. */
	sections = $derived.by(() => {
		const out: { label: string; rows: { row: Suggestion; index: number }[] }[] = [];
		this.suggestions.forEach((row, index) => {
			const label = row.group ?? "";
			const sec = out[out.length - 1];
			if (sec && sec.label === label) sec.rows.push({ row, index });
			else out.push({ label, rows: [{ row, index }] });
		});
		return out;
	});

	pickerLabel = $derived(this.pickerMonth ? duePickerLabel(this.pickerMonth) : "");

	pickerCells = $derived(this.pickerMonth ? duePickerCells(this.pickerMonth) : []);
}

/**
 * Notification bar/popover state. The trigger ELEMENTS are bound on
 * TopBar's own buttons; the popover itself renders in
 * `TopBarNotifications.svelte` and is anchored to whichever button
 * opened it.
 */
export class NotifState {
	showNotifications = $state(false);
	/** Which notification surface the popover is showing ("mentions" |
	 * "general" | "calls" — one button per type, see topbar-omni.ts). */
	notifPanel = $state<NotifPanel>("general");
	/** Bell element — anchors the native-<dialog> notifications popover.
	 *  ⚠ $state, not plain let: notifTrigger is a $derived over these refs,
	 *  and a plain-let binding is untracked — the derived would cache null
	 *  from before the buttons mounted and the popover would render at its
	 *  static DOM position (top-left) whenever notifPanel didn't change. */
	bellTrigger = $state<HTMLElement | null>(null);
	/** @-mentions button element — anchors the mentions popover. */
	mentionTrigger = $state<HTMLElement | null>(null);
	/** Phone (calls) button element — anchors the calls popover. */
	phoneTrigger = $state<HTMLElement | null>(null);
	/** The popover anchors to whichever button opened it. */
	notifTrigger = $derived(
		this.notifPanel === "mentions" ? this.mentionTrigger : this.notifPanel === "calls" ? this.phoneTrigger : this.bellTrigger,
	);
}
