/**
 * file-drop.ts — desktop drag-and-drop for the attachment surfaces (ATT-005).
 *
 * Two pieces, both plain DOM (no runes, no component state — the highlight is
 * an ATTRIBUTE the surface styles with CSS, so a drop never re-renders a store):
 *
 * • `fileDropZone` — a Svelte action that turns one element into a drop zone.
 *   It only reacts to drags that actually carry files (`hasFiles`), so text
 *   drags, link drags and the app's own drag experiments stay untouched, and
 *   it cancels the drop so the browser never takes the files.
 * • `startFileDropGuard` — the window-level half. A file released OUTSIDE any
 *   zone would otherwise replace the page (Chrome/Safari/Firefox all open the
 *   dropped file), so the guard cancels file drags everywhere else and resets
 *   every zone's highlight. Installed once, from the root layout.
 *
 * Files that reach a zone go to the surface's `onFiles` callback — which is
 * always the shared `AttachmentManager` (validation + crop + upload), never a
 * local copy of that pipeline.
 */
import { filesFromDataTransfer, hasFiles } from "./clipboard";

/** Attribute a highlighted zone carries; CSS in the owning component styles it. */
export const FILE_DROP_ATTRIBUTE = "data-file-drop";

export interface FileDropOptions {
	/** Files landed here — already folder-free. */
	onFiles?: (files: File[]) => void;
	/** `false` turns the zone off (locked composers): the drop then falls
	 *  through to the window guard, which merely swallows it. Default true. */
	enabled?: boolean;
}

/** Every live zone, so one global event can retire stale highlights. */
const zones = new Set<() => void>();

/**
 * Drop zone for desktop files (Windows Explorer / macOS Finder / Linux
 * file managers — all arrive as the same `Files` drag).
 */
export function fileDropZone(node: HTMLElement, options: FileDropOptions = {}) {
	let opts = options;
	// dragenter/dragleave fire for every descendant the pointer crosses, so
	// the highlight follows a counter rather than the individual events.
	let depth = 0;

	const clear = (): void => {
		depth = 0;
		node.removeAttribute(FILE_DROP_ATTRIBUTE);
	};
	const carriesFiles = (event: DragEvent): boolean => hasFiles(event.dataTransfer);
	const off = (): boolean => opts.enabled === false;

	function onDragEnter(event: DragEvent): void {
		if (off() || !carriesFiles(event)) return;
		depth += 1;
		node.setAttribute(FILE_DROP_ATTRIBUTE, "true");
	}

	function onDragLeave(): void {
		if (depth <= 0) return;
		depth -= 1;
		if (depth === 0) node.removeAttribute(FILE_DROP_ATTRIBUTE);
	}

	function onDragOver(event: DragEvent): void {
		if (off() || !carriesFiles(event)) return;
		// Accepting dragover is what makes `drop` fire at all.
		event.preventDefault();
		if (event.dataTransfer) event.dataTransfer.dropEffect = "copy";
	}

	function onDrop(event: DragEvent): void {
		clear();
		if (off() || !carriesFiles(event)) return;
		// Cancelled + stopped: the browser never handles the drop (no
		// navigation) and no ancestor zone double-handles the same files.
		event.preventDefault();
		event.stopPropagation();
		const files = filesFromDataTransfer(event.dataTransfer);
		if (files.length > 0) opts.onFiles?.(files);
	}

	zones.add(clear);
	node.addEventListener("dragenter", onDragEnter);
	node.addEventListener("dragleave", onDragLeave);
	node.addEventListener("dragover", onDragOver);
	node.addEventListener("drop", onDrop);

	return {
		update(next: FileDropOptions): void {
			opts = next;
			if (off()) clear();
		},
		destroy(): void {
			clear();
			zones.delete(clear);
			node.removeEventListener("dragenter", onDragEnter);
			node.removeEventListener("dragleave", onDragLeave);
			node.removeEventListener("dragover", onDragOver);
			node.removeEventListener("drop", onDrop);
		},
	};
}

/**
 * Retire every zone's highlight before the drop reaches its target (capture
 * phase), so a handled drop — or a drop on a surface that owns no zone —
 * can never leave a stale "drop files" pill behind.
 */
function resetZones(): void {
	for (const clear of [...zones]) clear();
}

function onCancelFileDrag(event: Event): void {
	// `dragenter`/`dragover`/`drop` are all DragEvents; only `types` is
	// readable while the drag is still in the air, which is all we need.
	if (hasFiles((event as DragEvent).dataTransfer)) event.preventDefault();
}

/** Retires every highlight; deliberately does NOT stop propagation, so the
 *  zones still receive the event (registered in the capture phase). */
function onReset(): void {
	resetZones();
}

let guard: { teardown: () => void; refs: number } | null = null;

/**
 * Install the window-level file-drop guard. Reference-counted so several
 * mounts (or a dev HMR reload) share one pair of listeners; call the returned
 * function to tear it down again.
 */
export function startFileDropGuard(): () => void {
	if (!guard) {
		const enter = (event: Event) => onCancelFileDrag(event);
		window.addEventListener("dragenter", enter);
		window.addEventListener("dragover", enter);
		window.addEventListener("drop", onCancelFileDrag);
		// Capture phase: runs before any zone's own handler.
		document.addEventListener("drop", onReset, true);
		document.addEventListener("dragend", onReset, true);
		guard = {
			teardown: () => {
				window.removeEventListener("dragenter", enter);
				window.removeEventListener("dragover", enter);
				window.removeEventListener("drop", onCancelFileDrag);
				document.removeEventListener("drop", onReset, true);
				document.removeEventListener("dragend", onReset, true);
			},
			refs: 0,
		};
	}
	guard.refs += 1;
	let done = false;
	return () => {
		if (done || !guard) return;
		done = true;
		guard.refs -= 1;
		if (guard.refs === 0) {
			guard.teardown();
			guard = null;
		}
	};
}