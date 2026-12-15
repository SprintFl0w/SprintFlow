/**
 * TaskCard pure helpers — extracted from TaskCard.svelte so the card
 * component stays lean. No runes, no side effects: every function takes
 * its inputs as parameters and derives an output.
 *
 * Menu item builders are parameterized on the CURRENT value instead of
 * being module-level constants derived from one topic — each caller maps
 * its own topic/selection state.
 */
import {
	PRIORITY_META,
	PRIORITY_ORDER,
	PROGRESS_META,
	PROGRESS_ORDER,
	STATUS_META,
	STATUS_ORDER,
	normalizeProgress,
} from "$lib/utils/emoji-utils";
import type { OptionMenuItem } from "$lib/components/OptionMenu.svelte";
import type { SprintSummary, StreamStatusDef, Topic, TopicParticipant } from "$lib/types";

// ── Dates ────────────────────────────────────────────────────────────

export function formatDueDate(iso: string | null | undefined): string {
	if (!iso) return "";
	return new Date(iso).toLocaleDateString(undefined, {
		month: "short",
		day: "numeric",
	});
}

/**
 * Due date as `dd/mm` — the icon-sized chip format (2026-10 user ask:
 * "make dd/mm in one icon size"). Local time, zero-padded, tabular —
 * the same date basis `formatDueDate` uses. The full date stays in the
 * chip's title tooltip.
 */
export function formatDueShort(iso: string | null | undefined): string {
	if (!iso) return "";
	const d = new Date(iso);
	return `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}`;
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

export function dueColor(iso: string | null | undefined): string {
	if (!iso) return "";
	const days = (new Date(iso).getTime() - Date.now()) / 86400000;
	if (days < 0) return "#F87171";
	if (days < 2) return "#FB923C";
	return "var(--text-tertiary)";
}

// ── Status meta resolution (custom per-stream workflow → global) ─────

export interface StatusOption {
	value: string;
	label: string;
	emoji: string;
	color: string;
}

export interface StatusInfo {
	label: string;
	emoji: string;
	color: string;
}

/**
 * The stream's status vocabulary: custom workflow when the stream defines
 * one, global STATUS_META order otherwise.
 */
export function resolveStatusOptions(
	customStatuses: StreamStatusDef[] | null,
): StatusOption[] {
	if (customStatuses && customStatuses.length > 0) {
		return customStatuses.map((s) => ({
			value: s.value,
			label: s.label,
			emoji: s.emoji || "🏷️",
			color: s.color || "#6E56CF",
		}));
	}
	return STATUS_ORDER.map((s) => ({ value: s, ...STATUS_META[s] }));
}

/** Label/emoji/color for a topic's current status (custom workflow wins). */
export function resolveStatusInfo(
	customStatuses: StreamStatusDef[] | null,
	status: string | null | undefined,
): StatusInfo {
	const custom = customStatuses?.find((s) => s.value === status);
	if (custom) {
		return {
			label: custom.label,
			emoji: custom.emoji || "🏷️",
			color: custom.color || "#6E56CF",
		};
	}
	return (
		STATUS_META[status ?? ""] ?? {
			label: status || "New",
			emoji: "☀️",
			color: "#FBBF24",
		}
	);
}

// ── OptionMenu item builders (shared menu panel — OptionMenu.svelte) ──

export function buildProgressItems(current: Topic["progress"]): OptionMenuItem[] {
	return PROGRESS_ORDER.map((pr) => ({
		value: pr,
		label: PROGRESS_META[pr].label,
		emoji: PROGRESS_META[pr].emoji,
		selected: pr === current,
	}));
}

export function buildStatusItems(
	options: StatusOption[],
	current: Topic["status"],
): OptionMenuItem[] {
	// 2026-10 user mandate: NO colored dot in the status menu — the dot
	// palette is byte-identical to PRIORITY_META's, so the rows read as
	// "priority circles". The status emoji alone carries the state.
	return options.map((info) => ({
		value: info.value,
		label: info.label,
		emoji: info.emoji,
		selected: info.value === current,
	}));
}

export function buildPriorityItems(current: Topic["priority"]): OptionMenuItem[] {
	// 2026-10 user mandate: the menu's circle color MUST match the priority
	// border/badge color (PRIORITY_META) — the emoji circles (🔴🟡🔵🟢⚪)
	// spoke a different palette (blue normal vs amber border, yellow high vs
	// orange border). Dot-only rows, same swatch the borders use.
	return PRIORITY_ORDER.map((p) => ({
		value: p,
		label: PRIORITY_META[p].label,
		color: PRIORITY_META[p].color,
		selected: p === current,
	}));
}

export function buildSprintItems(
	sprints: SprintSummary[],
	current: string | null | undefined,
): OptionMenuItem[] {
	const items: OptionMenuItem[] = sprints.map((sp) => ({
		value: sp.sprint_id,
		label: `${sp.name}${sp.status === "active" ? " ●" : ""}`,
		emoji: "⚡",
		selected: current === sp.sprint_id,
	}));
	if (current) {
		items.push({ value: "__none__", label: "✕ Remove from sprint" });
	}
	return items;
}

/** Minimal user shape TaskCard needs (accepts both avatar_url casings). */
export interface TaskCardUser {
	id: string;
	name: string;
	email?: string;
	avatar_url?: string | null;
	avatarUrl?: string | null;
}

export function buildAssigneeItems(
	users: TaskCardUser[],
	current: string | null | undefined,
): OptionMenuItem[] {
	const items: OptionMenuItem[] = [
		{ value: "", label: "— Unassigned", selected: !current },
	];
	for (const u of users) {
		items.push({ value: u.id, label: u.name, selected: u.id === current });
	}
	return items;
}

/** The NEXT progress value in the cycle (left-click advance:
    empty → started → progressing → mostly_done → complete). */
export function nextProgressValue(current: Topic["progress"]): string {
	const order = PROGRESS_ORDER;
	const idx = order.indexOf(normalizeProgress(current));
	return order[(idx + 1) % order.length] ?? order[0];
}

// ── People ───────────────────────────────────────────────────────────

export type TaskCardAvatar = {
	id: string;
	name: string;
	active: boolean;
	title: string;
	avatarUrl?: string | null;
};

export function buildUserMap(users: TaskCardUser[]): Map<string, TaskCardUser> {
	const map = new Map<string, TaskCardUser>();
	for (const u of users) {
		map.set(u.id, {
			id: u.id,
			name: u.name,
			email: u.email,
			avatar_url: u.avatar_url ?? u.avatarUrl ?? null,
		});
	}
	return map;
}

/**
 * Participant avatar row: participants sorted by last activity (assignee
 * excluded — they have their dedicated button), plus the reporter when
 * they are not already present.
 */
export function buildParticipantAvatars(
	topic: Topic,
	participants: TopicParticipant[],
	userById: Map<string, TaskCardUser>,
): TaskCardAvatar[] {
	const map = new Map<string, TaskCardAvatar>();
	const ACTIVE_MS = 24 * 60 * 60 * 1000;
	const isActive = (iso?: string | null) =>
		iso ? Date.now() - new Date(iso).getTime() < ACTIVE_MS : false;

	const assigneeId =
		typeof topic.assignee === "object" && topic.assignee
			? topic.assignee.id
			: topic.assignee_id;
	// The assignee is represented by the dedicated assignee button —
	// keep them out of the participant avatar row to avoid a duplicate.

	const sorted = [...participants].sort(
		(a, b) =>
			new Date(b.last_active_at || 0).getTime() -
			new Date(a.last_active_at || 0).getTime(),
	);
	for (const p of sorted) {
		if (assigneeId && p.id === assigneeId) continue;
		const existing = map.get(p.id);
		if (existing) {
			if (isActive(p.last_active_at)) existing.active = true;
			continue;
		}
		map.set(p.id, {
			id: p.id,
			name: p.name,
			active: isActive(p.last_active_at),
			title: `${p.name}${isActive(p.last_active_at) ? " · active" : ""}`,
			avatarUrl: p.avatar_url ?? userById.get(p.id)?.avatar_url ?? null,
		});
	}

	const reporterId =
		typeof topic.reporter === "object" && topic.reporter
			? topic.reporter.id
			: topic.reporter_id;
	if (reporterId && reporterId !== assigneeId && !map.has(reporterId)) {
		const reporterName = userById.get(reporterId)?.name || "Unknown";
		map.set(reporterId, {
			id: reporterId,
			name: reporterName,
			active: false,
			title: `${reporterName} · reporter`,
			avatarUrl: userById.get(reporterId)?.avatar_url ?? null,
		});
	}
	return [...map.values()];
}
