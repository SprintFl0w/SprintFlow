import type { Topic } from "$lib/types";

export type SortOption = "hot" | "status" | "updated" | "activity" | "progress" | "recent";
export type SortDirection = "asc" | "desc";

/** Personal context for the "User's Recent" sort: who is looking, and when
 *  they last opened each topic (backend `GET /api/topics/visited`). */
export interface SortContext {
	userId?: string | null;
	/** topic_id → ISO timestamp of the caller's last visit. */
	visitedAt?: Record<string, string | undefined>;
}

export interface SortConfig {
	option: SortOption;
	direction: SortDirection;
}

const STORAGE_KEY = "topic-sort-preference";

// Load sort preference from localStorage
export function loadSortPreference(): SortConfig {
	try {
		const stored = localStorage.getItem(STORAGE_KEY);
		if (stored) {
			const parsed = JSON.parse(stored) as SortConfig;
			if (SORT_OPTIONS.includes(parsed.option)) {
				return parsed;
			}
		}
	} catch (e) {
		console.warn("Failed to load sort preference:", e);
	}
	// Default (2026-10): Hot — unread first, then last updated, then
	// activity. Attention first, recency breaking ties (sidebar parity).
	return { option: "hot", direction: "desc" };
}

/** Every selectable option, toolbar order. */
export const SORT_OPTIONS: SortOption[] = [
	"hot",
	"recent",
	"status",
	"updated",
	"activity",
	"progress",
];

// Save sort preference to localStorage
export function saveSortPreference(config: SortConfig): void {
	try {
		localStorage.setItem(STORAGE_KEY, JSON.stringify(config));
	} catch (e) {
		console.warn("Failed to save sort preference:", e);
	}
}

// Get display label for sort option
export function getSortLabel(option: SortOption): string {
	const labels: Record<SortOption, string> = {
		hot: "Hot",
		recent: "User's Recent",
		status: "Status",
		updated: "Updated",
		activity: "Activity",
		progress: "Progress",
	};
	return labels[option];
}

// Compare function for status sorting
function compareByStatus(a: Topic, b: Topic): number {
	const statusOrder: Record<string, number> = {
		"new": 1,
		not_started: 1,
		"in-progress": 2,
		in_progress: 2,
		"checked-in": 3,
		checked_in: 3,
		completed: 4,
		blocked: 5,
		cancelled: 6,
	};

	const aOrder = statusOrder[a.status] || 0;
	const bOrder = statusOrder[b.status] || 0;

	return aOrder - bOrder;
}

// Compare function for updated sorting (based on updated_at or created_at)
function compareByUpdated(a: Topic, b: Topic): number {
	const aDate = new Date(a.updated_at || a.created_at || 0).getTime();
	const bDate = new Date(b.updated_at || b.created_at || 0).getTime();
	return aDate - bDate;
}

// Compare function for activity sorting (based on updated_at or created_at)
function compareByActivity(a: Topic, b: Topic): number {
	// Use updated_at as the primary indicator of activity
	// Fall back to created_at if updated_at is not available
	const aDate = new Date(a.updated_at || a.created_at || 0).getTime();
	const bDate = new Date(b.updated_at || b.created_at || 0).getTime();
	return aDate - bDate;
}

// Compare function for progress sorting (progress is a stage label, not a number)
const progressOrder: Record<string, number> = {
	empty: 0,
	not_started: 0,
	started: 1,
	in_progress: 1,
	"in-progress": 1,
	progressing: 2,
	mid: 2,
	mostly_done: 3,
	"mostly-done": 3,
	ready: 3,
	complete: 4,
	completed: 4,
	done: 4,
	finished: 4,
};

function compareByProgress(a: Topic, b: Topic): number {
	const aProgress = progressOrder[a.progress] ?? -1;
	const bProgress = progressOrder[b.progress] ?? -1;
	return aProgress - bProgress;
}

// ── User's Recent ─────────────────────────────────────────────────────
// The caller's personal ordering: tasks ASSIGNED to them first, then tasks
// they VISITED (their own read-state timestamps), then everything else —
// within each tier the most recently touched topic wins. The comparator
// sorts ascending (lower rank first); sortTopics reverses for `desc`, so a
// HIGHER rank lands on top of the board.
function userRecentRank(
	topic: Topic,
	ctx: SortContext | undefined,
): { tier: number; recency: number } {
	const updated = new Date(topic.updated_at || topic.created_at || 0).getTime();
	const mine = ctx?.userId ? String(topic.assignee_id ?? "") === String(ctx.userId) : false;
	if (mine) return { tier: 3, recency: updated };
	const visitedAt = ctx?.visitedAt?.[topic.id];
	if (visitedAt) {
		return { tier: 2, recency: new Date(visitedAt).getTime() || updated };
	}
	return { tier: 1, recency: updated };
}

function makeUserRecentCompare(ctx: SortContext | undefined) {
	return (a: Topic, b: Topic): number => {
		const ra = userRecentRank(a, ctx);
		const rb = userRecentRank(b, ctx);
		if (ra.tier !== rb.tier) return ra.tier - rb.tier;
		if (ra.recency !== rb.recency) return ra.recency - rb.recency;
		return 0;
	};
}

// Main sorting function
export function sortTopics(
	topics: Topic[],
	sortConfig: SortConfig,
	ctx?: SortContext,
): Topic[] {
	const { option, direction } = sortConfig;

	const sorted = [...topics];

	switch (option) {
		case "hot":
			// Hot (2026-10): unread topics bubble to the top, then last
			// updated, then activity — the sidebar's composite, board-side.
			// Ascending-worst-first like every comparator here (read topics,
			// oldest first): the desc direction below reverses it into
			// unread-first / newest-first.
			sorted.sort((a, b) => {
				const ha = (a.unread_count ?? 0) > 0 || !!a.has_mention ? 0 : 1;
				const hb = (b.unread_count ?? 0) > 0 || !!b.has_mention ? 0 : 1;
				if (ha !== hb) return hb - ha;
				const ua = a.updated_at ?? "";
				const ub = b.updated_at ?? "";
				if (ua !== ub) return ua < ub ? -1 : 1;
				const ta = a.last_activity_at ?? "";
				const tb = b.last_activity_at ?? "";
				if (ta !== tb) return ta < tb ? -1 : 1;
				return b.subject.localeCompare(a.subject);
			});
			break;
		case "status":
			sorted.sort(compareByStatus);
			break;
		case "updated":
			sorted.sort(compareByUpdated);
			break;
		case "activity":
			sorted.sort(compareByActivity);
			break;
		case "progress":
			sorted.sort(compareByProgress);
			break;
		case "recent":
			sorted.sort(makeUserRecentCompare(ctx));
			break;
	}

	// Apply direction
	if (direction === "desc") {
		sorted.reverse();
	}

	return sorted;
}

// Toggle sort direction
export function toggleDirection(direction: SortDirection): SortDirection {
	return direction === "asc" ? "desc" : "asc";
}
