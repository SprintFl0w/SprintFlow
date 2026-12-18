/**
 * composer-input.ts — the textarea-shaped CONTRACT that every composer
 * surface consumes (caret math, focus, event wiring), implemented over a
 * CodeMirror view. 2026-12: the chat/lobby/description composers all edit
 * through CM now; the autocomplete machinery (MentionAutocomplete,
 * composerArrowUp, insertMeetingLink, upload-ref splices) keeps reading
 * `value` / `selectionStart` / setSelectionRange / focus / events — this
 * adapter provides exactly that surface, so none of that code changes.
 *
 * A native HTMLTextAreaElement structurally satisfies ComposerTextInput,
 * so widening a parameter type to it is backwards-compatible everywhere.
 */
import type { EditorView } from "@codemirror/view";

export interface ComposerTextInput {
	/** The document text. Writing replaces the whole doc (selection maps
	 *  through the change) — insertTriggerSuggestion's `textarea.value = x`
	 *  keeps working. */
	value: string;
	selectionStart: number;
	selectionEnd: number;
	focus(options?: FocusOptions): void;
	blur(): void;
	setSelectionRange(start: number, end: number): void;
	/** Forwarded to the CM contentDOM so `dispatchEvent(new Event("input"))`
	 *  re-triggers the autocomplete scans (they bubble to the host). */
	dispatchEvent(event: Event): boolean;
	addEventListener(
		type: string,
		fn: EventListenerOrEventListenerObject,
		options?: boolean | AddEventListenerOptions,
	): void;
	removeEventListener(
		type: string,
		fn: EventListenerOrEventListenerObject,
		options?: boolean | EventListenerOptions,
	): void;
	getBoundingClientRect(): DOMRect;
	readonly scrollLeft: number;
	readonly scrollTop: number;
	/** The element `getComputedStyle` reads — getCaretPoint's mirror styling. */
	readonly element: HTMLElement;
	/** True once destroy() ran — late callers (async scans) no-op safely. */
	readonly destroyed: boolean;
	/** Mark dead — the CM view is gone; every method no-ops. */
	destroy(): void;
}

export function createComposerTextInput(view: EditorView): ComposerTextInput {
	let dead = false;
	return {
		get value() {
			return dead ? "" : view.state.doc.toString();
		},
		set value(next: string) {
			if (dead) return;
			if (view.state.doc.toString() === next) return;
			view.dispatch({
				changes: { from: 0, to: view.state.doc.length, insert: next },
			});
		},
		get selectionStart() {
			if (dead) return 0;
			return view.state.selection.main.head;
		},
		get selectionEnd() {
			if (dead) return 0;
			return view.state.selection.main.anchor;
		},
		focus(options) {
			if (dead) return;
			view.contentDOM.focus(options);
		},
		blur() {
			if (dead) return;
			view.contentDOM.blur();
		},
		setSelectionRange(start, end) {
			if (dead) return;
			const len = view.state.doc.length;
			const s = Math.max(0, Math.min(start, len));
			const e = Math.max(0, Math.min(end, len));
			view.dispatch({ selection: { anchor: s, head: e } });
		},
		dispatchEvent(event) {
			if (dead) return false;
			return view.contentDOM.dispatchEvent(event);
		},
		addEventListener(type, fn, options) {
			if (dead) return;
			view.contentDOM.addEventListener(type, fn, options);
		},
		removeEventListener(type, fn, options) {
			if (dead) return;
			view.contentDOM.removeEventListener(type, fn, options);
		},
		getBoundingClientRect() {
			// the scroll container hosts the visible box (contentDOM is the
			// inner editable and its rect tracks the scroller anyway)
			return dead ? new DOMRect(0, 0, 0, 0) : view.scrollDOM.getBoundingClientRect();
		},
		get scrollLeft() {
			return dead ? 0 : view.scrollDOM.scrollLeft;
		},
		get scrollTop() {
			return dead ? 0 : view.scrollDOM.scrollTop;
		},
		get element() {
			return dead ? document.createElement("div") : view.scrollDOM;
		},
		get destroyed() {
			return dead;
		},
		destroy() {
			dead = true;
		},
	};
}
