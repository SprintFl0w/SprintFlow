/**
 * attachment-file.ts — how a stored file is opened, downloaded and previewed
 * (ATT-013…ATT-014).
 *
 * One place for the three questions every file surface asks: what URL renders
 * it inline, what URL SAVES it (the server's `?download=1`, so the original
 * name survives and the browser cannot execute what it is handed), and what can
 * actually be previewed inside the app instead of being handed to the browser.
 */

export type PreviewKind = "image" | "pdf" | "video" | "audio" | "text" | "other";

/** Text previews are read into the modal — beyond this, offer a download. */
export const MAX_PREVIEW_TEXT_BYTES = 256 * 1024;

interface AttachmentLike {
	raw_url: string;
	filename?: string;
	preview_kind?: string;
}

/** Inline URL — the stored `raw_url`, unchanged for every existing surface. */
export function attachmentRawUrl(att: AttachmentLike): string {
	return att.raw_url;
}

/** `?download=1` on the raw URL: save under the real filename (ATT-014). */
export function attachmentDownloadUrl(att: AttachmentLike): string {
	return att.raw_url.includes("?")
		? `${att.raw_url}&download=1`
		: `${att.raw_url}?download=1`;
}

/** Kinds the preview modal renders in place; `other` is save-only. */
export function isPreviewableKind(kind?: string | null): boolean {
	return kind === "image" || kind === "pdf" || kind === "video" || kind === "audio" || kind === "text";
}

/** Preview kind the modal can lay out, falling back to `other`. */
export function previewKindOf(att: AttachmentLike): PreviewKind {
	const kind = att.preview_kind ?? "other";
	return isPreviewableKind(kind) ? (kind as PreviewKind) : "other";
}

/**
 * Save an attachment through the browser's own download flow. The `download`
 * attribute is a hint only — the server sets the disposition too, so the file
 * still lands on disk (under its real name) when the hint is ignored, e.g. for a
 * cross-origin API base.
 */
export function requestAttachmentDownload(att: AttachmentLike): void {
	if (typeof document === "undefined") return;
	const link = document.createElement("a");
	link.href = attachmentDownloadUrl(att);
	link.download = att.filename ?? "";
	link.rel = "noreferrer";
	link.style.display = "none";
	document.body.appendChild(link);
	link.click();
	link.remove();
}

/** Decode a blob slice to text without feeding a giant file into the DOM. */
export async function previewTextFromBlob(blob: Blob, maxBytes = MAX_PREVIEW_TEXT_BYTES): Promise<string> {
	const truncated = blob.size > maxBytes;
	const slice = truncated ? blob.slice(0, maxBytes) : blob;
	const text = await slice.text();
	return truncated ? `${text}\n\n… truncated — download the rest.` : text;
}
