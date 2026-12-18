/**
 * attachment-markdown.ts — the ONE place that turns a staged attachment into
 * its markdown reference, shared by the description composer, the chat
 * composer and the lobby composer (2026-12: attachments ride the BODY — the
 * reference is spliced into the text at the caret so the sender chooses
 * where it shows; the staged chip stays until send).
 */
import type { Attachment } from "$lib/types";

/** Markdown-safe label: brackets/parens would break the link target. */
export function safeAttachmentName(name: string): string {
	return (
		name
			.replace(/[[\]()]/g, " ")
			.replace(/\s+/g, " ")
			.trim() || "file"
	);
}

/** The attachment's browser URL (raw_url with the /api fallback). */
export function attachmentUrl(att: Attachment): string {
	return att.raw_url || `/api/attachments/${att.id}/raw`;
}

/** Image → embeds inline (`![name](url)`); VIDEO → embeddable ref with the
 *  `"video"` title marker the markdown renderer turns into an inline player;
 *  anything else → `[name](url)` (a plain, composable link). */
const VIDEO_EXT = /\.(mp4|webm|mov|m4v|mkv|avi|ogv)(\?|#|$)/i;
export function attachmentMarkdownRef(att: Attachment): string {
	const url = attachmentUrl(att);
	const name = safeAttachmentName(att.filename);
	const isImage =
		att.preview_kind === "image" ||
		att.mime_type?.startsWith("image/") ||
		/\.(png|jpe?g|gif|webp|avif|svg)$/i.test(att.filename || "");
	if (isImage) return `![${name}](${url})`;
	const isVideo =
		att.preview_kind === "video" ||
		att.mime_type?.startsWith("video/") ||
		VIDEO_EXT.test(att.filename || "");
	if (isVideo) return `![${name}](${url} "video")`;
	return `[${name}](${url})`;
}

/** Insert `snippet` at `caret`, gluing with a space onto non-whitespace so
 *  `word![img](…)` never eats the link. Returns the new text + caret. */
export function insertSnippetAtCaret(
	text: string,
	caret: number,
	snippet: string,
): { text: string; caret: number } {
	const pos = Math.max(0, Math.min(caret, text.length));
	const needsSpace = pos > 0 && !/\s/.test(text[pos - 1] ?? "");
	const glued = `${needsSpace ? " " : ""}${snippet}`;
	const next = text.slice(0, pos) + glued + text.slice(pos);
	return { text: next, caret: pos + glued.length };
}

/** True when the message body already carries this attachment's URL — the
 *  renderer uses it to skip the duplicate card (the markdown ref IS the
 *  attachment display). */
export function contentReferencesUrl(content: string | null | undefined, url: string): boolean {
	if (!content) return false;
	return content.includes(url);
}
