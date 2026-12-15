/**
 * Pure helpers for the right-hand user list panel — grouping, name/role
 * formatting, call-row and feed shaping. NO svelte imports: everything
 * here is testable without a component and takes its reactive inputs
 * (presence status lookups, subscriber payloads) as plain arguments.
 */
import type { StreamActivityItem } from "$lib/types";
import type { StreamSubscribersResponse } from "$lib/services/api";
import { PROGRESS_ORDER, normalizeProgress } from "$lib/utils/emoji-utils";

// ── Identity formatting ──────────────────────────────────────────────

export function getInitials(name: string): string {
	if (!name) return "??";
	const parts = name.split(" ");
	if (parts.length >= 2) {
		return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
	}
	return name.slice(0, 2).toUpperCase();
}

export function getAvatarColor(name: string): string {
	if (!name) return "#6B7280";
	const colors = ["#6E56CF", "#FB923C", "#60A5FA", "#34D399", "#F87171", "#A78BFA"];
	const hash = name.split("").reduce((a, b) => a + b.charCodeAt(0), 0);
	return colors[hash % colors.length];
}

/** Hover tooltip: full name first, email as the secondary line — the
    compact row may ellipsize long names, the tooltip never does. */
export function userTitle(name?: string | null, email?: string | null): string {
	const n = name || "";
	const e = email || "";
	if (n && e && n !== e) return `${n} · ${e}`;
	return n || e;
}

// ── Roster rows / grouping ───────────────────────────────────────────

/** One roster row — a direct subscriber or an assigned-team member. */
export interface MemberRow {
	user_id: string;
	name?: string | null;
	email?: string | null;
	avatar_url?: string | null;
	is_superuser?: boolean;
	/** Subscription row id — null for team-reached users (no remove action). */
	subscription_id?: string | null;
}

export interface MemberGroup {
	key: string;
	title: string;
	isTeam: boolean;
	members: MemberRow[];
}

export const PRESENCE_RANK: Record<string, number> = { online: 0, away: 1, offline: 2 };

/** Human presence label — "Active" for online (the wording the roster shows). */
export function presenceLabel(status: string): string {
	return status === "online" ? "Active" : status === "away" ? "Away" : "Offline";
}

/**
 * "Offline for N days" hover label (2026-11 user ask) — derived from the
 * presence snapshot's raw last_seen stamp. Days once past 24h, hours under
 * that, minutes under an hour; null/unknown reads as plain "Offline".
 */
export function offlineDurationLabel(lastSeenAgoMs: number | null | undefined): string {
	if (lastSeenAgoMs == null || !Number.isFinite(lastSeenAgoMs) || lastSeenAgoMs < 0) {
		return "Offline";
	}
	const mins = Math.floor(lastSeenAgoMs / 60000);
	if (mins < 1) return "Offline · just now";
	if (mins < 60) return `Offline · ${mins} min`;
	const hours = Math.floor(mins / 60);
	if (hours < 24) return `Offline · ${hours} hour${hours === 1 ? "" : "s"}`;
	const days = Math.floor(hours / 24);
	return `Offline · ${days} day${days === 1 ? "" : "s"}`;
}

/** Whether RoleBadges would render anything for this user (mirrors the
 *  component's conditions) — the identity sub-line renders only then. */
export function hasRoleBadge(
	userId: string,
	isSuperuser?: boolean | null,
	streamOwnerId?: string | null,
	teamAdminIds?: string[] | null,
): boolean {
	if (isSuperuser) return true;
	if (streamOwnerId && streamOwnerId === userId) return true;
	return Boolean(teamAdminIds && teamAdminIds.includes(userId));
}

/** Active first, then away, then offline; alphabetical inside a bucket.
 *  `statusFor` is injected so the caller can read its reactive presence
 *  store inside $derived — groups re-sort live. */
export function sortRoster(rows: MemberRow[], statusFor: (userId: string) => string): MemberRow[] {
	return [...rows].sort((a, b) => {
		const pa = PRESENCE_RANK[statusFor(a.user_id)] ?? 2;
		const pb = PRESENCE_RANK[statusFor(b.user_id)] ?? 2;
		if (pa !== pb) return pa - pb;
		const na = (a.name || a.email || "").toLowerCase();
		const nb = (b.name || b.email || "").toLowerCase();
		return na.localeCompare(nb);
	});
}

/** Group the subscriber payload: one section per assigned team (its ACTIVE
 *  members), then subscribers outside any team under "No team" (or
 *  "Subscribers" when there are no assigned teams at all). */
export function buildMemberGroups(
	subscribers: StreamSubscribersResponse | null,
	statusFor: (userId: string) => string,
): MemberGroup[] {
	if (!subscribers) return [];
	const subRows: MemberRow[] = subscribers.subscribers.map((s) => ({
		user_id: s.user_id,
		name: s.name,
		email: s.email,
		avatar_url: s.avatar_url,
		is_superuser: s.is_superuser,
		subscription_id: s.subscription_id,
	}));
	const subId = new Map(subRows.map((r) => [r.user_id, r.subscription_id]));
	const inAnyTeam = new Set<string>();
	const groups: MemberGroup[] = [];
	for (const team of subscribers.teams) {
		const members: MemberRow[] = (team.members ?? []).map((m) => ({
			user_id: m.user_id,
			name: m.name,
			email: m.email,
			avatar_url: m.avatar_url,
			is_superuser: m.is_superuser,
			subscription_id: subId.get(m.user_id) ?? null,
		}));
		for (const m of members) inAnyTeam.add(m.user_id);
		groups.push({
			key: `team-${team.id}`,
			title: team.name,
			isTeam: true,
			members: sortRoster(members, statusFor),
		});
	}
	const rest = subRows.filter((r) => !inAnyTeam.has(r.user_id));
	if (rest.length > 0 || groups.length === 0) {
		groups.push({
			key: "no-team",
			title: groups.length > 0 ? "No team" : "Subscribers",
			isTeam: false,
			members: sortRoster(rest, statusFor),
		});
	}
	return groups;
}

/** People actually listed in the grouped roster (unique across groups —
 *  a member of two teams is one person). Drives the header count so it
 *  always matches the visible rows; the payload's participant_count is
 *  the notification audience and may include inactive team members. */
export function countRosterMembers(groups: MemberGroup[]): number {
	return new Set(groups.flatMap((g) => g.members.map((m) => m.user_id))).size;
}

// ── Activities feed row shaping ──────────────────────────────────────

export function feedTime(iso: string): string {
	const diff = Date.now() - new Date(iso).getTime();
	const mins = Math.floor(diff / 60000);
	if (mins < 1) return "now";
	if (mins < 60) return `${mins}m`;
	const hours = Math.floor(mins / 60);
	if (hours < 24) return `${hours}h`;
	return `${Math.floor(hours / 24)}d`;
}

export function feedIcon(item: StreamActivityItem): string {
	return /message/.test(item.type) ? "ph-chat-circle" : "ph-pencil-simple";
}

/** Event rows link OUT instead of inlining details. Message rows deep-link
 *  to the exact message (`?message=<id>` is consumed by ChatBox once the
 *  message list contains it); lobby rows land on the stream lobby; task
 *  transitions open their topic. */
export function feedLink(item: StreamActivityItem, streamId?: string | null): string {
	const sid = streamId ?? "";
	if (/message/.test(item.type)) {
		if (item.topic_type === "lobby") return `/streams/${sid}`;
		return `/streams/${sid}/topics/${item.topic_id}?message=${item.id}`;
	}
	return `/streams/${sid}/topics/${item.topic_id}`;
}

/** Values stay terse — the sidebar shows events; the thread holds detail. */
export function feedVal(v?: string | null): string {
	if (v == null || v === "") return "—";
	return v.length > 24 ? `${v.slice(0, 24)}…` : v;
}

// ── Docked topic ─────────────────────────────────────────────────────

/** Numeric percent for the docked-topic progress bar: numeric payloads
 *  pass through; string workflow states map through PROGRESS_ORDER. */
export function dtProgressPercent(t: { progress?: string | number | null }): number {
	if (typeof t.progress === "number") return Math.max(0, Math.min(100, t.progress));
	const state = normalizeProgress(t.progress == null ? "" : String(t.progress));
	if (state === "empty") return 0;
	const idx = PROGRESS_ORDER.indexOf(state);
	if (idx < 0) return 0;
	return Math.round(((idx + 1) / PROGRESS_ORDER.length) * 100);
}
