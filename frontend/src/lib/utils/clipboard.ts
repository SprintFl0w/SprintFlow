/**
 * Clipboard + drag helpers for the compose boxes.
 *
 * Paste-to-attach: screenshots / copied images land on the paste event's
 * `clipboardData` as File items — pull them out so the composer can run
 * them through the same upload+stage path as the 📎 file picker. The same
 * shape covers desktop drag-and-drop (`dataTransfer`), so chat, the lobby
 * and the task file list share ONE extraction rule.
 */

/** All files carried by a paste event (screenshots, copied files, …). */
export function filesFromPaste(event: ClipboardEvent): File[] {
	const files: File[] = [];
	const items = event.clipboardData?.items;
	if (!items) return files;
	for (const item of Array.from(items)) {
		if (item.kind !== "file") continue; // plain text/urls fall through
		const file = item.getAsFile();
		if (file) files.push(file);
	}
	return files;
}

/** True while a drag carries files (not selected text, not links).
 *  `types` is the only field readable while a drag is still in the air —
 *  `files`/`items` stay hidden until the drop actually lands. */
export function hasFiles(transfer: DataTransfer | null | undefined): boolean {
	if (!transfer) return false;
	return Array.from(transfer.types).includes("Files");
}

/** Dropped folder entries must go unnoticed: they arrive as opaque,
 *  zero-content File objects and would upload as empty files. Firefox and
 *  older WebKit have no entry API — treat those entries as plain files. */
function entryIsFile(entry: unknown): boolean {
	const isFile = (entry as { isFile?: () => boolean } | null)?.isFile;
	return typeof isFile === "function" ? isFile.call(entry) : true;
}

/** All files carried by a drop (`dragover` previews included). */
export function filesFromDataTransfer(transfer: DataTransfer | null): File[] {
	const files: File[] = [];
	if (!transfer) return files;
	for (const item of Array.from(transfer.items || [])) {
		if (item.kind !== "file") continue;
		let entry: unknown = null;
		try {
			// not in the standard DataTransferItem typings
			entry = (item as { webkitGetAsEntry?: () => unknown }).webkitGetAsEntry?.() ?? null;
		} catch {
			entry = null;
		}
		if (entry && !entryIsFile(entry)) continue;
		const file = item.getAsFile();
		if (file) files.push(file);
	}
	// No `items` (older engines) → fall back to the plain file list.
	return files.length > 0 ? files : Array.from(transfer.files || []);
}

