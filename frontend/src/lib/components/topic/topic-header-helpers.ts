/**
 * TopicHeader — PURE helpers (no svelte imports): receipt icons/titles,
 * avatar hues, relative time, due-date display/color math and the
 * status/priority/progress display info shared by TopicHeader.svelte and
 * its `topic/` child components. All state lives in
 * `./topic-header-state.svelte.ts`; UI lives in TopicHeader.svelte and
 * its `topic/` child components.
 */
import type { Topic, StreamStatusDef } from "$lib/types";
import {
	PRIORITY_META,
	PROGRESS_META,
	STATUS_META,
	normalizePriority,
	normalizeProgress,
	normalizeStatus,
} from "$lib/utils/emoji-utils";

/** Admin read receipt row (`topicsApi.readReceipts`). */
export type ReceiptRow = {
	user_id: string;
	name?: string | null;
	avatar_url?: string | null;
	role: "reporter" | "assignee" | "member";
	status: "unread" | "catching_up" | "read";
	unread_count: number;
	last_read_at?: string | null;
};

export function receiptIcon(status: ReceiptRow["status"]): string {
	if (status === "read") return "ph-check-circle receipt-read";
	if (status === "catching_up") return "ph-eye receipt-partial";
	return "ph-circle-dashed receipt-unread";
}

export function receiptTitle(r: ReceiptRow): string {
	if (r.status === "read") return "Read — caught up";
	if (r.status === "catching_up")
		return `Catching up — ${r.unread_count} unread (last read ${r.last_read_at ? new Date(r.last_read_at).toLocaleString() : "recently"})`;
	return "Not read yet — never opened";
}

export function timeAgo(iso: string | null | undefined): string {
	if (!iso) return "";
	const diff = Date.now() - new Date(iso).getTime();
	const mins = Math.floor(diff / 60000);
	if (mins < 1) return "just now";
	if (mins < 60) return `${mins}m ago`;
	const hours = Math.floor(mins / 60);
	if (hours < 24) return `${hours}h ago`;
	const days = Math.floor(hours / 24);
	if (days < 7) return `${days}d ago`;
	return new Date(iso).toLocaleDateString();
}

export function getAvatarColor(id: string): string {
	const colors = ["#6E56CF", "#FB923C", "#60A5FA", "#34D399", "#F87171"];
	const hash = id?.split("").reduce((a, b) => a + b.charCodeAt(0), 0) || 0;
	return colors[hash % colors.length];
}

/** Human due-date line ("Due today" / "Overdue 3d" / locale date). */
export function getDueDateDisplay(topic: Pick<Topic, "due_date">): string {
	if (!topic.due_date) return "";
	const date = new Date(topic.due_date);
	const now = new Date();
	const diff = date.getTime() - now.getTime();
	const days = Math.ceil(diff / (1000 * 60 * 60 * 24));

	if (days === 0) return "Due today";
	if (days === 1) return "Due tomorrow";
	if (days < 0) return `Overdue ${Math.abs(days)}d`;
	if (days <= 7) return `Due in ${days}d`;
	return date.toLocaleDateString();
}

/** Chip color for the due date — red when overdue, orange when < 2 days. */
export function dueColor(topic: Pick<Topic, "due_date">): string {
	if (!topic.due_date) return "";
	const days =
		(new Date(topic.due_date).getTime() - Date.now()) / 86400000;
	if (days < 0) return "#F87171";
	if (days < 2) return "#FB923C";
	return "var(--text-tertiary)";
}

/** Display info for one vocabulary slot (emoji · label · color). */
export type HeaderMetaInfo = { label: string; emoji: string; color: string };

/** Status info — custom per-stream workflow wins over the global vocabulary. */
export function statusInfoOf(
	topic: Pick<Topic, "status">,
	customStatuses: StreamStatusDef[] | null | undefined,
): HeaderMetaInfo {
	const custom = customStatuses?.find((s) => s.value === topic.status);
	if (custom) {
		return {
			label: custom.label,
			emoji: custom.emoji || "🏷️",
			color: custom.color || "#6E56CF",
		};
	}
	return (
		STATUS_META[normalizeStatus(topic.status)] ?? {
			label: topic.status || "New",
			emoji: "☀️",
			color: "#FBBF24",
		}
	);
}

/** Priority info (global vocabulary). */
export function priorityInfoOf(topic: Pick<Topic, "priority">): HeaderMetaInfo {
	return PRIORITY_META[normalizePriority(topic.priority)] ?? PRIORITY_META.normal;
}

/** Progress info (global vocabulary). */
export function progressInfoOf(topic: Pick<Topic, "progress">): HeaderMetaInfo {
	return PROGRESS_META[normalizeProgress(topic.progress)] ?? PROGRESS_META.empty;
}
