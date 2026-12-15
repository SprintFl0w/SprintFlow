/**
 * sidebar-groups.ts — PURE sidebar tree logic (no svelte imports, no state).
 *
 * Everything here takes its inputs as arguments and returns new values:
 * topic grouping (sprint/backlog/completed/cancelled/transcripts), the
 * composite sidebar sort, badge formatting, chip colors and the little
 * display strings (sprint meta, call titles, initials). Reactive state
 * lives in `sidebar-state.svelte.ts` / `sidebar-data.svelte.ts`; this
 * module is the typed, testable vocabulary they and the child components
 * share.
 */
import { uiPrefEnum } from "$lib/utils/ui-prefs";
import type { LiveCall } from "$lib/services/calls.svelte";
import type { SprintSummary, Stream, Topic } from "$lib/types";
import { normalizeStatus, STATUS_ORDER } from "$lib/utils/emoji-utils";
import { hueFromId } from "$lib/utils/identity";

// Constants for limiting display
export const MAX_VISIBLE_STREAMS = 10;
// Hidden host stream for DM threads — DMs surface only in the dedicated
// DIRECT MESSAGES section below, never as a stream row (with its lobby,
// sprints and topic rows) in the STREAMS list.
export const DM_HOST_STREAM_SLUG = "direct-messages";
export const MAX_VISIBLE_TOPICS = 20;
export const MAX_COMPLETED_VISIBLE = 4;
export const MAX_BACKLOG_VISIBLE = 8;

// ── Sidebar group collapse (2026-10) ────────────────────────────────────
// EVERY group caption in the stream tree (SPRINTS, CLOSED SPRINTS, BACKLOG,
// TOPICS, COMPLETED, NOTES, CANCELLED, TRANSCRIPTS) is a toggle button now.
// COMPLETED, NOTES and CANCELLED start collapsed by default (product
// decision — dead work and drafts stay out of the way), TRANSCRIPTS stays
// collapsed (call artifacts), CLOSED SPRINTS stays collapsed (2026-10-25
// user ask — finished sprints hide under their own expander), and SPRINTS,
// BACKLOG and TOPICS start expanded. Collapse state is per stream,
// session-only.
export type SidebarGroupKey =
	| "sprints"
	| "closed-sprints"
	| "lessons"
	| "backlog"
	| "topics"
	| "completed"
	| "notes"
	| "cancelled"
	| "transcripts";

export const GROUPS_COLLAPSED_BY_DEFAULT: SidebarGroupKey[] = [
	"closed-sprints",
	"completed",
	"notes",
	"cancelled",
	"transcripts",
];

// ── Stream surface rows (2026-10): Lobby / Task Board / Reading Room ──
// Three SEPARATE entries with their own active states (supersedes the old
// one-row toggle whose label flipped between the two surfaces — a toggle
// can never show WHERE you are, and the Reading Room surface had no
// sidebar entry at all). Active-state resolution mirrors the stream page
// (2026-11 routing): an explicit `?view=tasks` / `?view=reading` param
// wins; the BARE route lands on the REMEMBERED surface
// (`sprintflow.ui.streamView`) — first visit defaults to the LOBBY.
// `?view=lobby` is never produced: the lobby is the bare route, and
// deterministic lobby jumps write memory=lobby, then navigate bare.
export const STREAM_VIEWS = ["lobby", "tasks", "reading"] as const;
export type StreamView = (typeof STREAM_VIEWS)[number];

/** Surface gates from a stream's options (Stream Options 2026-11):
 *  simple mode has NO tasks surface; `lobbyEnabled=false` soft-hides the
 *  lobby. Undefined/null gates = legacy stream → no restrictions. */
export interface StreamViewGates {
	/** stream.mode === "simple" */
	simple?: boolean;
	/** stream.lobby_enabled ?? true */
	lobbyEnabled?: boolean;
}

/** The last surface the user selected (first visit → Lobby). */
export function rememberedStreamView(): StreamView {
	return uiPrefEnum<StreamView>("streamView", STREAM_VIEWS, "lobby");
}

/** Apply the surface gates: a requested-but-disabled surface falls back —
 *  tasks in simple mode → lobby (or reading when the lobby is off too);
 *  lobby when disabled → tasks (or reading in simple mode). */
export function gatedStreamView(view: StreamView, gates?: StreamViewGates | null): StreamView {
	if (!gates) return view;
	if (view === "tasks" && gates.simple) {
		return gates.lobbyEnabled !== false ? "lobby" : "reading";
	}
	if (view === "lobby" && gates.lobbyEnabled === false) {
		return gates.simple ? "reading" : "tasks";
	}
	return view;
}

/**
 * The surface a stream URL opens: an explicit param wins (legacy
 * `?view=task` tolerated), the bare route lands on the remembered surface.
 * `gates` (when given) folds the stream's options in: requested-but-disabled
 * surfaces fall back instead of rendering an unreachable view.
 */
export function resolveStreamView(urlView: string | null, gates?: StreamViewGates | null): StreamView {
	let view: StreamView;
	if (urlView === "tasks" || urlView === "task") view = "tasks";
	else if (urlView === "reading") view = "reading";
	else if (urlView === "lobby") view = "lobby";
	else view = rememberedStreamView();
	return gatedStreamView(view, gates);
}

export const TOPIC_SORTS = [
	{ key: "priority", label: "Hot" },
	{ key: "recent", label: "My Recent" },
	{ key: "status", label: "Status" },
	{ key: "updated", label: "Updated" },
	{ key: "activity", label: "Activity" },
	{ key: "progress", label: "Progress" },
] as const;
export type TopicSortKey = (typeof TOPIC_SORTS)[number]["key"];

export const STREAM_SORTS = [
	{ key: "activity", label: "Activity" },
	{ key: "tasks", label: "Open tasks" },
	{ key: "created", label: "Created" },
	{ key: "sprints", label: "Sprints" },
] as const;
export type StreamSortKey = (typeof STREAM_SORTS)[number]["key"];

export const PRIORITY_RANK: Record<string, number> = {
	urgent: 0,
	high: 1,
	normal: 2,
	low: 3,
	trivial: 4,
};

/** Sidebar order (2026-10, "Hot"): UNREAD topics bubble to the top, then
 *  last updated (most recent first), then most recent activity, then name.
 *  Work that needs attention surfaces first; recency breaks the tie. */
export function sortSidebarTopics(topics: Topic[]): Topic[] {
	const hot = (t: Topic) => (t.unread_count ?? 0) > 0 || !!t.has_mention;
	return [...topics].sort((a, b) => {
		const ha = hot(a) ? 0 : 1;
		const hb = hot(b) ? 0 : 1;
		if (ha !== hb) return ha - hb; // unread first
		const ua = a.updated_at ?? "";
		const ub = b.updated_at ?? "";
		if (ua !== ub) return ua < ub ? 1 : -1; // last updated, newest first
		const ta = a.last_activity_at ?? "";
		const tb = b.last_activity_at ?? "";
		if (ta !== tb) return ta < tb ? 1 : -1; // then activity, newest first
		return a.subject.localeCompare(b.subject);
	});
}

// Doc topics (auto-created sprint hub docs — "… — Scope") belong UNDER
// their sprint row (the sprint row links straight to the doc), never in
// the flat BACKLOG (Not in Sprint)/backlog or completed lists. Meeting
// transcripts are call artifacts — never in ANY task group; they get
// their own collapsible TRANSCRIPTS group below. Draft NOTE topics are
// not tasks either — they render in their own NOTES group (below
// COMPLETED, collapsed by default) and never count as task rows.
// SIMPLE topics (Stream Options 2026-11) are non-task chat topics —
// their own 💬 TOPICS group (expanded by default), never a task row.
export function isNonTaskTopic(t: Topic): boolean {
	return (
		t.topic_type === "doc" ||
		t.topic_type === "transcript" ||
		t.topic_type === "note" ||
		t.topic_type === "simple"
	);
}

/** Flat topic rows — the (lobby) chat topic is the Lobby entry itself,
 * never a row. Completed tasks are pulled out of the main flow and grouped
 * under their own COMPLETED header (rev-2 product decision); the rest keep
 * the user's chosen sort. */
export function sidebarTopicList(topics: Topic[] | undefined): Topic[] {
	return (topics ?? []).filter((t) => t.topic_type !== "lobby");
}

export function transcriptTopics(topics: Topic[] | undefined): Topic[] {
	return (topics ?? []).filter((t) => t.topic_type === "transcript");
}

export function activeSidebarTopics(topics: Topic[] | undefined): Topic[] {
	return sidebarTopicList(topics).filter(
		(t) =>
			(t.status || "not_started") !== "completed" &&
			normalizeStatus(t.status) !== "cancelled" &&
			!isNonTaskTopic(t),
	);
}

// Cancelled tasks are their own dead-pool group (2026-10) — they used to
// leak into the sprint/backlog lists as if they were active work.
export function cancelledSidebarTopics(topics: Topic[] | undefined): Topic[] {
	return sidebarTopicList(topics).filter(
		(t) => normalizeStatus(t.status) === "cancelled" && !isNonTaskTopic(t),
	);
}

export function completedSidebarTopics(topics: Topic[] | undefined): Topic[] {
	return sidebarTopicList(topics).filter(
		(t) =>
			(t.status || "not_started") === "completed" &&
			!isNonTaskTopic(t),
	);
}

/** Draft note topics — the stream's NOTES group (below COMPLETED). */
export function noteTopics(topics: Topic[] | undefined): Topic[] {
	return (topics ?? []).filter((t) => t.topic_type === "note");
}

/** Simple (non-task chat) topics — the stream's 💬 TOPICS group (2026-11,
 *  Stream Options). Expanded by default; never mixed into BACKLOG. */
export function simpleTopics(topics: Topic[] | undefined): Topic[] {
	return (topics ?? []).filter((t) => t.topic_type === "simple");
}

// Sprint-first hierarchy: every sprint nests its OWN tasks in the tree —
// unfinished tasks directly under the sprint row (2026-10-30: PLANNED and
// CLOSED sprints expand too — they used to render as bare scope-doc links
// with no way to see their tasks) and completed tasks under a folded
// COMPLETED caption INSIDE the sprint (never in the stream's top-level
// COMPLETED group). BACKLOG keeps only topics assigned to NO sprint.
export function sprintSidebarTopics(topics: Topic[] | undefined, sprintId: string | null | undefined): Topic[] {
	if (!sprintId) return [];
	return activeSidebarTopics(topics).filter((t) => t.sprint_id === sprintId);
}

/** One sprint's COMPLETED tasks — the folded subtree inside the sprint
 *  (2026-10-30 user ask: completed sprint tasks stay inside sprints, not
 *  in the stream-level COMPLETED group). */
export function sprintCompletedTopics(topics: Topic[] | undefined, sprintId: string | null | undefined): Topic[] {
	if (!sprintId) return [];
	return completedSidebarTopics(topics).filter((t) => t.sprint_id === sprintId);
}

/** BACKLOG (Not in Sprint): active topics whose sprint_id is NOT one of
 *  the stream's known sprints (ANY status — a planned sprint's tasks must
 *  not masquerade as backlog, and a closed sprint's leftovers stay inside
 *  their sprint). `sprintIds` = every known sprint id of the stream. */
export function backlogSidebarTopics(topics: Topic[] | undefined, sprintIds: string[]): Topic[] {
	const known = new Set(sprintIds);
	return activeSidebarTopics(topics).filter((t) => !t.sprint_id || !known.has(t.sprint_id));
}

// ── Classroom lessons in the sidebar tree (2026-12) ─────────────────────
// A lesson IS a #lesson-tagged task topic; its assignments are the tasks
// with parent_topic_id pointing at it. Same shape as the sprint tree:
// one expandable row per lesson, assignments nested under it.

/** All lesson topics of a stream (tagged `lesson` — only createLesson
 *  sets that tag, so it is the identity; no type filter needed). */
export function lessonSidebarTopics(topics: Topic[] | undefined): Topic[] {
	return (topics ?? []).filter((t) => (t.tags ?? []).some((tag) => tag.toLowerCase() === "lesson"));
}

/** ONE lesson's assignments — its children by parent_topic_id, any
 *  status (the lesson panel carries the done/total rollup). */
export function lessonAssignments(topics: Topic[] | undefined, lessonId: string): Topic[] {
	return (topics ?? []).filter((t) => t.parent_topic_id === lessonId);
}

/** Ungrouped topics — everything NOT filed under a known lesson
 *  (excludes the lesson topics themselves: they are containers, not
 *  content). Grouping is exclusive: a filed topic shows ONLY under its
 *  lesson; this list is what renders flat. */
export function unfiledSidebarTopics(topics: Topic[] | undefined, lessonIds: string[]): Topic[] {
	const known = new Set(lessonIds);
	// Group containers are excluded (they render as expandable group
	// rows in the LESSONS group); children of known groups are excluded
	// (they nest under their container). Everything else is flat.
	return activeSidebarTopics(topics).filter(
		(t) =>
			!known.has(t.id) &&
			(!t.parent_topic_id || !known.has(t.parent_topic_id)) &&
			// Sprint hub docs ride INSIDE their sprint row (the row links to
			// the doc) — they are part of the sprint, NOT backlog (2026-12-07).
			!t.sprint_id,
	);
}

// Unread badge display (99+ cap keeps the 264px sidebar tidy)
export function formatUnreadCount(count: number | undefined): string {
	const n = count ?? 0;
	return n > 99 ? "99+" : String(n);
}

/** Stream display initials for the collapsed rail chips (up to 2 letters). */
export function streamInitials(name: string): string {
	const words = name.trim().split(/\s+/).filter(Boolean);
	if (words.length === 0) return "#";
	const first = words[0][0] ?? "";
	const second =
		words.length > 1 ? (words[1][0] ?? "") : (words[0][1] ?? "");
	return (first + second).toUpperCase();
}

/** Deterministic hue per stream/thread — chip colors stay stable across
 *  sessions (F5 follow-up: unique color per project icon). Shared
 *  implementation in $lib/utils/identity.ts (same algorithm the rail has
 *  always used, so existing colors don't shift). */
export function chipStyle(id: string): string {
	return `--chip-h: ${hueFromId(id)};`;
}

/** Visually private = explicitly flagged private OR team-restricted.
 *  A stream with assigned teams is reachable only by its members (plus
 *  owner/subscribers), so team-only streams get the lock treatment too. */
export function streamIsPrivate(stream: Stream): boolean {
	return Boolean(stream.is_private || (stream.teams?.length ?? 0) > 0);
}

/** Is this payload a task topic (counts toward the open-tasks badge)?
 *  Draft notes and simple chat topics are not tasks (2026-11). */
export function payloadIsTask(data: { topic_type?: string }): boolean {
	return (
		!data.topic_type ||
		!["dm", "lobby", "doc", "transcript", "note", "simple"].includes(data.topic_type)
	);
}

export function sprintDaysLeft(endsAt: string): number {
	return Math.max(0, Math.ceil((new Date(endsAt).getTime() - Date.now()) / 86400000));
}

export function sprintRowMeta(sp: SprintSummary): string {
	if (sp.status === "active") return `${sprintDaysLeft(sp.ends_at)}d left`;
	if (sp.status === "planned") return "planned";
	return "closed";
}

export function callIcon(call: LiveCall): string {
	return call.mode === "meeting" ? "ph-video-camera" : "ph-phone-call";
}

export function callLiveTitle(call: LiveCall): string {
	const kind = call.mode === "meeting" ? "Ongoing meeting" : "Ongoing call";
	return `${kind} · ${call.count} ${call.count === 1 ? "person" : "people"} in call — click to join`;
}

/** Total participants across a stream's live calls (badge number). */
export function liveHeadcount(calls: LiveCall[]): number {
	return calls.reduce((n, c) => n + c.count, 0);
}

// Re-export the shared nesting math so sidebar modules import from one place.
export { groupParentIds } from "$lib/utils/topic-groups";
