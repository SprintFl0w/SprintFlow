// Shared emoji utilities for SprintFlow
// All components should use these functions for consistency

/**
 * Get priority emoji based on priority value
 * @param priority - Priority level (urgent, high, normal, low, trivial)
 * @returns Single emoji character
 */
export function getPriorityEmoji(priority: string | undefined): string {
	if (!priority) return "🔵";

	const normalized = priority.toLowerCase().replace(/[_\s]/g, "-");

	const map: Record<string, string> = {
		urgent: "🔴",
		high: "🟡",
		normal: "🔵",
		low: "🟢",
		trivial: "⚪",
	};

	return map[normalized] || "🔵";
}

/**
 * Get progress emoji based on progress percentage
 * @param progress - Progress percentage (0-100)
 * @returns Single emoji character representing progress level
 */
export function getProgressEmoji(progress: string | undefined | null): string {
	if (!progress) return "⬜️";

	const normalized = progress.toLowerCase().replace(/[_\s]/g, "_");

	const map: Record<string, string> = {
		// Empty / Not started
		empty: "⬜️",
		not_started: "⬜️",

		// Started / In progress (same visual)
		started: "🟨",
		in_progress: "🟨",
		"in-progress": "🟨",
		progress: "🟨",

		// Progressing / Mid-stage
		progressing: "🟧",
		mid: "🟧",

		// Mostly done / Ready (same visual)
		mostly_done: "🟦",
		"mostly-done": "🟦",
		ready: "🟦",

		// Complete
		complete: "🟩",
		completed: "🟩",
		done: "🟩",
		finished: "🟩",
	};

	return map[normalized] || "⬜️";
}

/**
 * Get status emoji based on status value
 * @param status - Status value (new, in-progress, checked-in, completed, blocked, etc.)
 * @returns Single emoji character
 */
export function getStatusEmoji(status: string | undefined): string {
	if (!status) return "☀️";

	const normalized = status.toLowerCase().replace(/[_\s]/g, "-");

	const map: Record<string, string> = {
		"new": "☀️",
		started: "🛠️",
		"in-progress": "🛠️",
		in_progress: "🛠️",
		"checked-in": "🔳",
		checked_in: "🔳",
		completed: "✅",
		blocked: "🚫",
		cancelled: "❌",
		deployed: "🔵",
	};

	return map[normalized] || "☀️";
}

/**
 * Get all three emojis for a topic (priority, progress, status)
 * @param topic - Topic object with priority, progress, and status
 * @returns Array of three emoji strings
 */
export function getTopicEmojis(topic: {
	priority?: string;
	progress?: string | null;
	status?: string;
}): { priority: string; progress: string; status: string } {
	return {
		priority: getPriorityEmoji(topic.priority),
		progress: getProgressEmoji(topic.progress),
		status: getStatusEmoji(topic.status),
	};
}

// ── Shared task metadata (labels, colors, options) ──────────────────

export const STATUS_META: Record<
	string,
	{ label: string; emoji: string; color: string }
> = {
	not_started: { label: "New", emoji: "☀️", color: "#FBBF24" },
	in_progress: { label: "In Progress", emoji: "🛠️", color: "#FB923C" },
	"checked-in": { label: "Checked In", emoji: "🔳", color: "#60A5FA" },
	completed: { label: "Completed", emoji: "✅", color: "#34D399" },
	blocked: { label: "Blocked", emoji: "🚫", color: "#F87171" },
	cancelled: { label: "Cancelled", emoji: "❌", color: "#9CA3AF" },
};

export const STATUS_ORDER = [
	"not_started",
	"in_progress",
	"checked-in",
	"completed",
	"blocked",
	"cancelled",
];

export const PRIORITY_META: Record<
	string,
	{ label: string; emoji: string; color: string }
> = {
	// 2026-10 user mandate: the color IS the emoji circle's color — sampled
	// from the priority dropdown screenshot (Material emoji palette). Every
	// priority surface (badge borders, menu dots, board groups, dashboard
	// dots) reads this table, so they all stay in lockstep with 🔴🟡🔵🟢⚪.
	urgent: { label: "Urgent", emoji: "🔴", color: "#F44336" },
	high: { label: "High", emoji: "🟡", color: "#FFCC32" },
	normal: { label: "Normal", emoji: "🔵", color: "#1976D2" },
	low: { label: "Low", emoji: "🟢", color: "#7CB342" },
	trivial: { label: "Trivial", emoji: "⚪", color: "#E0E0E0" },
};

export const PRIORITY_ORDER = ["urgent", "high", "normal", "low", "trivial"];

export const PROGRESS_META: Record<
	string,
	{ label: string; emoji: string; color: string }
> = {
	empty: { label: "Not started", emoji: "⬜️", color: "#9CA3AF" },
	started: { label: "Started", emoji: "🟨", color: "#FBBF24" },
	progressing: { label: "Progressing", emoji: "🟧", color: "#FB923C" },
	mostly_done: { label: "Mostly done", emoji: "🟦", color: "#60A5FA" },
	complete: { label: "Complete", emoji: "🟩", color: "#34D399" },
};

export const PROGRESS_ORDER = [
	"empty",
	"started",
	"progressing",
	"mostly_done",
	"complete",
];

/**
 * Strip baked-in leading emoji prefixes from a subject
 * (older save flows stored "🟡⬜️☀️ Fix login bug" in the subject).
 * Handles variation selectors (U+FE0F) and ZWJ sequences.
 */
export function stripLeadingEmojis(subject: string): string {
	if (!subject) return "";
	return subject
		.replace(/^[\p{Extended_Pictographic}\u{FE0F}\u{200D}\u{20E3}\s]+/u, "")
		.trim();
}

/** Initials from a display name ("Test User 2" -> "TU", "Phyo" -> "PH"). */
export function getInitialsFromName(name: string | null | undefined): string {
	if (!name) return "?";
	const parts = name.trim().split(/\s+/);
	if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
	return (parts[0][0] + (parts[1]?.[0] ?? "")).toUpperCase();
}

// ── Value normalizers ───────────────────────────────────────────────
// Topics can carry legacy spellings from older clients ("in-progress",
// "ready", "review", "new"…). Map everything to the canonical values
// used by STATUS_ORDER / PRIORITY_ORDER / PROGRESS_ORDER.

const STATUS_ALIASES: Record<string, string> = {
	"not-started": "not_started",
	new: "not_started",
	"in-progress": "in_progress",
	started: "in_progress",
	"checked-in": "checked-in",
	checked_in: "checked-in",
	review: "checked-in",
	completed: "completed",
	blocked: "blocked",
	cancelled: "cancelled",
};

export function normalizeStatus(status: string | null | undefined): string {
	const raw = (status || "not_started").toLowerCase().replace(/\s+/g, "-");
	return STATUS_ALIASES[raw] ?? raw;
}

const PROGRESS_ALIASES: Record<string, string> = {
	"not-started": "empty",
	not_started: "empty",
	in_progress: "started",
	"in-progress": "started",
	progress: "started",
	mid: "progressing",
	"mostly-done": "mostly_done",
	ready: "mostly_done",
	completed: "complete",
	done: "complete",
	finished: "complete",
};

export function normalizeProgress(
	progress: string | null | undefined,
): string {
	const raw = (progress || "empty").toLowerCase().replace(/[\s-]/g, "_");
	return PROGRESS_ALIASES[raw] ?? raw;
}

export function normalizePriority(
	priority: string | null | undefined,
): string {
	return (priority || "normal").toLowerCase().replace(/[\s-]/g, "_");
}
