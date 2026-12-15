/**
 * reading-helpers.ts — pure helpers for the ReadingRoom: meta formatting
 * (bytes / dates / icons / review pills), shelf selection lookups and the
 * library-item manage rule. No Svelte imports — every function takes its
 * inputs explicitly.
 */
import type { SavedItem, SharedFileRow } from "$lib/services/api";
import type { StreamLibraryItem, Topic } from "$lib/types";

/** What is open in the viewer (a shelf row of one of the six kinds). */
export type Selection =
	| { type: "doc"; id: string }
	| { type: "transcript"; id: string }
	| { type: "file"; id: string }
	| { type: "shared"; id: string }
	| { type: "link"; id: string }
	| { type: "saved"; id: string };

/** One rendered line of a meeting transcript in the viewer. */
export interface TranscriptLine {
	name: string | null;
	content: string;
	created_at: string;
}

/** True while the selected item still exists on the shelf. */
export function selectionExists(
	sel: Selection,
	lists: {
		docs: Topic[];
		transcripts: Topic[];
		files: StreamLibraryItem[];
		sharedFiles: SharedFileRow[];
		links: StreamLibraryItem[];
		saves: SavedItem[];
	},
): boolean {
	if (sel.type === "doc") return lists.docs.some((d) => d.id === sel.id);
	if (sel.type === "transcript") return lists.transcripts.some((t) => t.id === sel.id);
	if (sel.type === "file") return lists.files.some((f) => f.id === sel.id);
	if (sel.type === "shared") return lists.sharedFiles.some((f) => f.id === sel.id);
	if (sel.type === "link") return lists.links.some((l) => l.id === sel.id);
	return lists.saves.some((s) => s.id === sel.id);
}

/** The shelf row backing a file/link selection. */
export function currentShelfItem(
	type: string,
	id: string,
	files: StreamLibraryItem[],
	links: StreamLibraryItem[],
): StreamLibraryItem | undefined {
	return type === "file" ? files.find((f) => f.id === id) : links.find((l) => l.id === id);
}

// ── meta formatting ──────────────────────────────────────────────────────

export function fmtBytes(n: number | undefined): string {
	if (!n) return "";
	if (n < 1024) return `${n} B`;
	if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
	return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

export function fmtDate(iso: string | null | undefined): string {
	if (!iso) return "";
	try {
		return new Date(iso).toLocaleString(undefined, {
			month: "short",
			day: "numeric",
			hour: "2-digit",
			minute: "2-digit",
		});
	} catch {
		return iso ?? "";
	}
}

/** Icon for any attachment-shaped row (library file or shared file). */
export function fileIcon(att: { preview_kind?: string | null } | null | undefined): string {
	switch (att?.preview_kind) {
		case "image":
			return "ph-image";
		case "pdf":
			return "ph-file-pdf";
		case "video":
			return "ph-video-camera";
		case "audio":
			return "ph-speaker-high";
		case "text":
			return "ph-file-text";
		default:
			return "ph-file";
	}
}

export const REVIEW_META: Record<string, { label: string; cls: string }> = {
	pending: { label: "Pending review", cls: "pending" },
	approved: { label: "Approved", cls: "approved" },
	changes_requested: { label: "Changes requested", cls: "changes" },
};

export function reviewMeta(status: string): { label: string; cls: string } {
	return REVIEW_META[status] ?? REVIEW_META.pending;
}

/** One-glyph review status for the compact shelf rows. */
export function reviewGlyph(status: string): string {
	return status === "approved" ? "✓" : status === "changes_requested" ? "!" : "·";
}

// ── manage rule ──────────────────────────────────────────────────────────

/** Current user id from the boot localStorage snapshot (null when absent). */
export function currentUserId(): string | null {
	try {
		return JSON.parse(localStorage.getItem("user") || "null")?.id ?? null;
	} catch {
		return null;
	}
}

/** Uploader or superuser may manage a library item — the backend also
 *  allows the stream owner and enforces the same rule server-side. */
export function canManageLibraryItem(item: StreamLibraryItem, meId: string | null): boolean {
	if (item.uploader_id === meId) return true;
	try {
		return Boolean(JSON.parse(localStorage.getItem("user") || "null")?.isSuperuser);
	} catch {
		return false;
	}
}
