/**
 * Lobby helpers — pure functions + constants extracted from StreamLobby.svelte.
 *
 * NO svelte imports here: everything is deterministic given its inputs
 * (message grouping, date-divider math, status/presence label helpers,
 * time formatting). The component imports these names back 1:1.
 */
import type {
	Message,
	StreamActivityItem,
	Topic,
	TopicParticipantsInfo,
} from "$lib/types";
import { normalizeStatus, STATUS_META } from "$lib/utils/emoji-utils";

/** Message-shaped view of a feed chat row — the ChatBox-parity view-model
 *  shared by StreamLobby's children (LobbyFeed rows/keyboard ↔ LobbyComposer
 *  ↑-select-newest + reply refs). OLDEST-FIRST array order (see
 *  StreamLobby's `feedMessages` derivation). */
export type FeedMessage = Message & { activity: StreamActivityItem };

// ── Feed filters ────────────────────────────────────────────────────────
// Server types: message.created | topic.status_changed | topic.sprint_changed.
// First messages render as "created task" moments client-side.
// `transcripts` is NOT a server type — it flips the includeTranscripts
// param (meeting-transcript lines are OFF by default, 2026-09).
// Status flips are OFF by default (2026-10): a team moving cards around
// the board flooded the lobby chat with 🔄 rows; the chip (and the
// "All activity" button) brings them back, and the choice persists.
export type FilterKey = "messages" | "status" | "sprint" | "transcripts";

export const FILTER_META: Record<FilterKey, { label: string; icon: string; type: string }> = {
	messages: { label: "Messages", icon: "ph-chats-circle", type: "message.created" },
	status: { label: "Status", icon: "ph-arrows-clockwise", type: "topic.status_changed" },
	sprint: { label: "Sprint", icon: "ph-lightning", type: "topic.sprint_changed" },
	transcripts: { label: "Transcripts", icon: "ph-microphone", type: "transcripts" },
};

export const FILTER_KEYS: FilterKey[] = ["messages", "status", "sprint", "transcripts"];
// only these map onto the server's csv `types` filter
export const TYPE_FILTER_KEYS: FilterKey[] = ["messages", "status", "sprint"];

export const PAGE_SIZE = 50;

// ── Message grouping / date dividers ────────────────────────────────────
export interface FeedGroup {
	label: string;
	/** The stamp that opened this day section — powers the day divider's
	 *  full-ISO hover (date-chip contract, `$lib/utils/date-chip`). */
	iso: string;
	items: StreamActivityItem[];
}

export function dayKey(iso: string): string {
	const d = new Date(iso);
	return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
}

export function dayLabel(iso: string): string {
	const d = new Date(iso);
	const now = new Date();
	const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
	const day = new Date(d.getFullYear(), d.getMonth(), d.getDate());
	const diff = Math.round((today.getTime() - day.getTime()) / 86_400_000);
	if (diff === 0) return "TODAY";
	if (diff === 1) return "YESTERDAY";
	return d
		.toLocaleDateString(undefined, { month: "short", day: "numeric" })
		.toUpperCase();
}

/** Group the (newest-first) feed into chronological day sections. */
export function groupFeedByDay(items: StreamActivityItem[]): FeedGroup[] {
	// Chat-like order: oldest at the top, newest at the bottom. The
	// store stays newest-first (pages arrive that way) — only the render
	// order flips.
	const chronological = [...items].reverse();
	const groups: FeedGroup[] = [];
	let currentKey = "";
	for (const item of chronological) {
		const key = dayKey(item.created_at);
		if (key !== currentKey) {
			currentKey = key;
			groups.push({ label: dayLabel(item.created_at), iso: item.created_at, items: [] });
		}
		groups[groups.length - 1].items.push(item);
	}
	return groups;
}

// ── Time formatting ─────────────────────────────────────────────────────
export function fmtTime(iso: string): string {
	return new Date(iso).toLocaleTimeString(undefined, {
		hour: "2-digit",
		minute: "2-digit",
	});
}

// ── Status / presence labels ────────────────────────────────────────────
export function statusMeta(value: string | null | undefined) {
	if (!value) return null;
	return STATUS_META[normalizeStatus(value)] ?? null;
}

export function personInitials(name?: string | null, email?: string | null): string {
	const source = name || email || "?";
	return source
		.split(/\s+/)
		.map((p) => p[0])
		.join("")
		.slice(0, 2)
		.toUpperCase();
}

// ── Ownership / bot classification ──────────────────────────────────────
export const currentUserId = (() => {
	try {
		return JSON.parse(localStorage.getItem("user") || "{}")?.id || "";
	} catch {
		return "";
	}
})();

export function isBotItem(item: StreamActivityItem): boolean {
	return item.actor?.is_bot === true;
}

export function isOwnItem(item: StreamActivityItem): boolean {
	return (
		!!currentUserId &&
		item.actor?.id === currentUserId &&
		!isBotItem(item)
	);
}

// ── System-activity pill helpers ────────────────────────────────────────
export function fieldLabel(field: string | null | undefined): string {
	if (!field) return "field";
	return field.replace(/_id$/, "").replace(/_/g, " ");
}

/** Compact display for field values in update pills (UUIDs/long text). */
export function shortValue(value: string | null | undefined): string {
	if (value == null || value === "") return "—";
	if (/^[0-9a-f-]{16,}$/i.test(value)) return value.slice(0, 8) + "…";
	return value.length > 40 ? value.slice(0, 40) + "…" : value;
}

/** Reactions attached to a feed row (the activity snapshot may omit them). */
export function itemReactionsOf(item: StreamActivityItem) {
	return item.reactions ?? [];
}

// ── Feed-derived topic list ─────────────────────────────────────────────
export interface FeedTopic {
	id: string;
	subject: string;
	topic_type: string;
}

/** Distinct topics seen in the feed — fallback for the narrow dropdown. */
export function collectFeedTopics(items: StreamActivityItem[]): FeedTopic[] {
	const map = new Map<string, { subject: string; topicType: string }>();
	for (const i of items)
		if (!map.has(i.topic_id))
			map.set(i.topic_id, { subject: i.topic_subject, topicType: i.topic_type ?? "task" });
	return [...map.entries()].map(([id, v]) => ({
		id,
		subject: v.subject,
		topic_type: v.topicType,
	}));
}

// ── Rail (All-Seeing Eye) computations ──────────────────────────────────
export interface StreamStats {
	total: number;
	inProgress: number;
	done: number;
}

/** Stream pulse: parent rollup when provided, else derived from topics. */
export function computePulse(
	stats: StreamStats | undefined,
	topics: Topic[],
): StreamStats {
	return (
		stats ?? {
			total: topics.length,
			inProgress: topics.filter(
				(t) => t.status === "in_progress" || t.status === "in-progress",
			).length,
			done: topics.filter((t) => t.status === "completed").length,
		}
	);
}

export interface BusiestTopic {
	id: string;
	count: number;
	pct: number;
}

/** Busiest topics by message count across the loaded feed. */
export function busiestTopicsOf(items: StreamActivityItem[]): BusiestTopic[] {
	const counts = new Map<string, number>();
	for (const i of items) {
		if (i.type !== "message.created") continue;
		counts.set(i.topic_id, (counts.get(i.topic_id) ?? 0) + 1);
	}
	const max = Math.max(0, ...counts.values());
	return [...counts.entries()]
		.map(([id, count]) => ({
			id,
			count,
			pct: max > 0 ? Math.round((count / max) * 100) : 0,
		}))
		.sort((a, b) => b.count - a.count)
		.slice(0, 4);
}

export interface LiveTopic {
	id: string;
	subject: string;
	people: TopicParticipantsInfo["participants"];
}

/** Topics with known participants (presence-ish), busiest first. */
export function liveTopicsOf(
	participantsInfo: Record<string, TopicParticipantsInfo>,
	subjectFor: (topicId: string) => string,
): LiveTopic[] {
	return Object.entries(participantsInfo)
		.map(([id, info]) => ({
			id,
			subject: subjectFor(id),
			people: info.participants ?? [],
		}))
		.filter((t) => t.people.length > 0)
		.sort((a, b) => b.people.length - a.people.length)
		.slice(0, 4);
}

// ── Read watermark ──────────────────────────────────────────────────────
/** Items newer than the caller's last lobby visit ("new since visit"). */
export function newSinceVisitOf(
	items: StreamActivityItem[],
	lastSeenAt: string | null,
): { count: number; firstId: string } {
	if (!lastSeenAt) return { count: 0, firstId: "" };
	const seenTs = new Date(lastSeenAt).getTime();
	let count = 0;
	let firstId = "";
	for (const item of items) {
		if (new Date(item.created_at).getTime() > seenTs) {
			count += 1;
			if (!firstId) firstId = item.id;
		}
	}
	return { count, firstId };
}
