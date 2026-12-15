/**
 * Pure helpers for the stream task board — NO Svelte/store imports.
 *
 * Extracted from `+page.svelte` (refactor 2026-10; per-group pagination
 * rework 2026-10-14): stat computations, sprint ordering + section-header
 * meta, status semantics, the group SHELL builder (sections + their
 * server queries — items arrive through each group's own paginated
 * fetches) and pager math. Everything here is a function of its
 * arguments only, so it stays unit-testable and reactive-host agnostic.
 */
import type { OptionMenuItem } from "$lib/components/OptionMenu.svelte";
import {
  normalizeStatus,
  PRIORITY_META,
  PRIORITY_ORDER,
  PROGRESS_META,
  PROGRESS_ORDER,
  STATUS_META,
  STATUS_ORDER,
} from "$lib/utils/emoji-utils";
import type { SprintSummary, StreamStatusDef, Topic } from "$lib/types";
import { term } from "$lib/services/vocabulary";

/** A stream pin (merged endpoint shape — topic pins only matter here). */
export type StreamPin = {
  id: string;
  topic_id?: string | null;
  message_id?: string | null;
  label?: string | null;
};

/** One picker/section vocabulary entry (custom workflow or global). */
export type StatusOption = {
  id: string;
  emoji: string;
  label: string;
  color?: string;
  custom: boolean;
};

export type SubSection = {
  id: string;
  emoji: string;
  label: string;
  color?: string;
  topics: Topic[];
};

export type GroupSection = {
  id: string;
  emoji: string;
  label: string;
  color?: string;
  topics: Topic[];
  subSections?: SubSection[];
  /** Set when the section IS a sprint board — drives the sprint meta
   *  (status badge, dates, progress, scope-doc link) in the header. */
  sprint?: SprintSummary;
  /** Set when the section IS a lesson (classroom lessons-as-tasks) —
   *  drives the lesson header (Open call, assignment rollup). */
  lessonTopic?: Topic;
  /** Render even when empty (the CURRENT sprint is the anchor of the
   *  default board — it must never silently disappear). */
  alwaysShow?: boolean;
};

/** Status groups rendered as sections. A stream's custom workflow
 *  (stream.statuses) replaces the global vocabulary when present. */
export function buildStatusOptions(custom: StreamStatusDef[] | null): StatusOption[] {
  if (custom && custom.length > 0) {
    return custom.map((s) => ({
      id: s.value,
      emoji: s.emoji || "🏷️",
      label: s.label,
      color: s.color || "#6E56CF",
      custom: true,
    }));
  }
  return STATUS_ORDER.map((id) => ({
    id,
    ...STATUS_META[id],
    custom: false,
  }));
}

export function statusMatches(topicStatus: string, sectionId: string, custom: boolean): boolean {
  return custom ? topicStatus === sectionId : normalizeStatus(topicStatus) === sectionId;
}

// ── Status semantics for the sprint board's non-sprint trio ──────────
// Custom workflows map their statuses onto semantics ("done", "cancelled");
// global-vocabulary streams fall through to the standard normalizer.
export function statusSemanticOf(
  status: string | null | undefined,
  custom: StreamStatusDef[] | null,
): string {
  const raw = (status || "").toLowerCase().replace(/\s+/g, "_");
  if (custom && custom.length > 0) {
    const match = custom.find((c) => (c.value || "").toLowerCase() === raw);
    if (match?.semantic) return match.semantic;
  }
  return normalizeStatus(raw);
}

export function isDoneLike(status: string | null | undefined, custom: StreamStatusDef[] | null): boolean {
  const sem = statusSemanticOf(status, custom);
  return sem === "done" || sem === "completed";
}

export function isCancelledLike(
  status: string | null | undefined,
  custom: StreamStatusDef[] | null,
): boolean {
  return statusSemanticOf(status, custom) === "cancelled";
}

// ── Sprint ordering ──────────────────────────────────────────────────
/** Boards sort sprints FIRST by lifecycle: active → planned → closed. */
export function sprintRank(s: SprintSummary): number {
  return s.status === "active" ? 0 : s.status === "planned" ? 1 : 2;
}

/** Sprint-section order for the sprint board (rank, then latest end first). */
export function orderSprintsForBoard(sprints: SprintSummary[]): SprintSummary[] {
  return [...sprints].sort(
    (a, b) =>
      sprintRank(a) - sprintRank(b) ||
      new Date(b.ends_at).getTime() - new Date(a.ends_at).getTime(),
  );
}

/** The load-time ordering of the stream's sprint list (rank only). */
export function sortSprintsByRank(list: SprintSummary[]): SprintSummary[] {
  return [...list].sort((a, b) => sprintRank(a) - sprintRank(b));
}

// ── Sprint section-header meta ────────────────────────────────────────
export function sprintDaysLeft(endsAt: string): number {
  return Math.max(0, Math.ceil((new Date(endsAt).getTime() - Date.now()) / 86400000));
}

export function sprintDate(iso: string): string {
  return new Date(iso).toLocaleDateString("en", { month: "short", day: "numeric" });
}

export function sprintRange(s: SprintSummary): string {
  return `${sprintDate(s.starts_at)} → ${sprintDate(s.ends_at)}`;
}

/** F7: lobby rail rollup (server-paginated total + loaded-topic states). */
export function computeLobbyStats(topics: Topic[], total: number): {
  total: number;
  inProgress: number;
  done: number;
} {
  return {
    total,
    inProgress: topics.filter(
      (t) => t.status === "in_progress" || t.status === "in-progress",
    ).length,
    done: topics.filter((t) => t.status === "completed").length,
  };
}

/** Read-all chip total — every unread/mention count on loaded topics. */
export function countUnread(topics: Topic[]): number {
  return topics.reduce((n, t) => n + (t.unread_count ?? 0), 0);
}

/** Topics pinned to the top of the stream, in pin order. The cap is the
 *  server's (StreamPinService.MAX_PINS_PER_STREAM) — the same pins drive the
 *  bar ChatBox renders on every topic of this stream. */
export function resolvePinnedTopics(pins: StreamPin[], allTopics: Topic[]): Topic[] {
  const byId = new Map(allTopics.map((t) => [t.id, t]));
  return pins
    .filter((p): p is StreamPin & { topic_id: string } => !!p.topic_id && byId.has(p.topic_id))
    .map((p) => byId.get(p.topic_id) as Topic);
}

/** F7 v3: the (lobby) topic is stream-global chat, not a task — the
 *  Task Board never shows it (it lives in the Lobby composer by default). */
export function filterTaskPool(topics: Topic[], streamId: string): Topic[] {
  return topics
    .filter((t) => t.topic_type !== "lobby")
    .filter((t) => (streamId ? t.stream_id === streamId : true));
}

// ── Per-group pagination (2026-10) ───────────────────────────────────────
// The board no longer pulls one flat newest-first feed and buckets it —
// every group fetches ITS OWN pages from the server (page numbers under
// each section), so one group's pagination never feeds another.

/** Server filter descriptor for one board group. */
export type GroupQuery = {
  /** Sprint uuid, or the literal "none" (backlog). */
  sprintId?: string;
  /** Lesson uuid, or the literal "none" (unfiled — no parent). */
  parentTopicId?: string;
  statuses?: string[];
  priorities?: string[];
  progress?: string[];
};

/** Canonical status → every raw spelling the DB may hold for it. */
const STATUS_ALIAS_EXPANSIONS: Record<string, string[]> = {
  not_started: ["not_started", "not-started", "new"],
  in_progress: ["in_progress", "in-progress", "started"],
  "checked-in": ["checked-in", "checked_in", "review"],
  completed: ["completed"],
  blocked: ["blocked"],
  cancelled: ["cancelled"],
  deployed: ["deployed"],
};

/** Canonical progress bucket → every raw spelling the DB may hold. */
const PROGRESS_ALIAS_EXPANSIONS: Record<string, string[]> = {
  empty: ["empty", "not_started", "not-started"],
  started: ["started", "in_progress", "in-progress", "progress"],
  progressing: ["progressing", "mid"],
  mostly_done: ["mostly_done", "mostly-done", "ready"],
  complete: ["complete", "completed", "done", "finished"],
};

function expandAll(map: Record<string, string[]>, keys: string[]): string[] {
  const out = new Set<string>();
  for (const key of keys) for (const v of map[key] ?? [key]) out.add(v);
  return [...out];
}

/**
 * The three semantic buckets the sprint board hangs under the sprints
 * (Backlog / Completed / Cancelled), expressed as SERVER status-value
 * lists: custom workflows contribute their own values via `semantic`,
 * the global vocabulary contributes every alias spelling.
 */
export function semanticStatusBuckets(custom: StreamStatusDef[] | null): {
  open: string[];
  done: string[];
  cancelled: string[];
} {
  if (custom && custom.length > 0) {
    const open: string[] = [];
    const done: string[] = [];
    const cancelled: string[] = [];
    for (const c of custom) {
      const sem = (c.semantic || "open").toLowerCase();
      if (sem === "done" || sem === "completed") done.push(c.value);
      else if (sem === "cancelled") cancelled.push(c.value);
      else open.push(c.value);
    }
    return { open, done, cancelled };
  }
  return {
    // "deployed" stays OPEN here on purpose: the board's trio follows the
    // frontend's isDoneLike semantics (completed only) — same as before.
    open: expandAll(STATUS_ALIAS_EXPANSIONS, ["not_started", "in_progress", "checked-in", "blocked", "deployed"]),
    done: expandAll(STATUS_ALIAS_EXPANSIONS, ["completed"]),
    cancelled: expandAll(STATUS_ALIAS_EXPANSIONS, ["cancelled"]),
  };
}

/**
 * Section shells + their server queries for the current group-by mode —
 * NO topic data (each group's items arrive via its own paginated fetch).
 */
export function buildGroupShells(args: {
  groupBy: "status" | "sprint" | "priority" | "progress" | "lesson";
  statusOptions: StatusOption[];
  sprints: SprintSummary[];
  customStatuses: StreamStatusDef[] | null;
  /** M2: lesson ids for the lesson group-by (from the stream's topics
   *  list — the board passes the tag:lesson subset). */
  lessonIds?: string[];
}): { sections: GroupSection[]; queries: Record<string, GroupQuery> } {
  const { groupBy, statusOptions, sprints, customStatuses } = args;
  const queries: Record<string, GroupQuery> = {};
  const sections: GroupSection[] = [];

  if (groupBy === "lesson") {
    // M2 (2026-12): sections = lesson topics, rows = their assignments
    // (parent_topic_id filter). One shell per lesson id (`lesson:<uuid>`,
    // label replaced with the subject at inject time), plus the "Unfiled"
    // bucket for parentless tasks. The `lessons` pseudo-group fetches the
    // stream's topics so the board can filter tag:lesson for the headers
    // and compute the per-lesson rollups.
    for (const id of args.lessonIds ?? []) {
      sections.push({
        id: `lesson:${id}`,
        emoji: "📚",
        label: id, // replaced with the real subject at inject time
        topics: [],
      });
      queries[`lesson:${id}`] = { parentTopicId: id };
    }
    // NO grouping until a lesson exists (user mandate 2026-12-07): the
    // Lessons view with zero lessons shows ONLY the composer — no
    // Unfiled bucket pretending to be a group.
    if ((args.lessonIds?.length ?? 0) > 0) {
      sections.push({
        id: "unfiled",
        emoji: "📥",
        label: "Unfiled",
        topics: [],
      });
      queries.unfiled = { parentTopicId: "none" };
    }
    sections.push({
      id: "lessons",
      emoji: "📚",
      label: "Lessons",
      topics: [],
    });
    queries.lessons = {};
    return { sections, queries };
  }

  // (M2 2026-12: lesson grouping RESTORED as its own group-by mode —
  // lessons are a tag AND the hierarchy key.)

  if (groupBy === "priority") {
    for (const p of PRIORITY_ORDER) {
      sections.push({
        id: p,
        emoji: PRIORITY_META[p]?.emoji ?? "⚪",
        label: PRIORITY_META[p]?.label ?? p,
        color: PRIORITY_META[p]?.color,
        topics: [],
      });
      queries[p] = { priorities: [p] };
    }
    return { sections, queries };
  }

  if (groupBy === "progress") {
    for (const p of PROGRESS_ORDER) {
      sections.push({
        id: p,
        emoji: PROGRESS_META[p]?.emoji ?? "⬜️",
        label: PROGRESS_META[p]?.label ?? p,
        color: PROGRESS_META[p]?.color,
        topics: [],
      });
      queries[p] = { progress: PROGRESS_ALIAS_EXPANSIONS[p] ?? [p] };
    }
    return { sections, queries };
  }

  if (groupBy === "sprint") {
    for (const s of orderSprintsForBoard(sprints)) {
      const id = `sprint:${s.sprint_id}`;
      sections.push({
        id,
        emoji: "⚡",
        label: s.name,
        color: s.status === "active" ? "#34D399" : undefined,
        topics: [],
        sprint: s,
        // Sprint planning (2026-10): the ACTIVE sprint is the board's anchor
        // AND planned sprints render (empty, with their Start action) so the
        // next sprints are manageable right here. Closed sprints only show
        // while they still hold tasks.
        alwaysShow: s.status === "active" || s.status === "planned",
      });
      queries[id] = { sprintId: s.sprint_id };
    }
    const buckets = semanticStatusBuckets(customStatuses);
  const backlogLabel = term("backlog");
  sections.push({ id: "backlog", emoji: "📥", label: backlogLabel, topics: [] });
    queries.backlog = { sprintId: "none", statuses: buckets.open };
    sections.push({ id: "completed", emoji: "✅", label: "Completed", topics: [] });
    queries.completed = { sprintId: "none", statuses: buckets.done };
    sections.push({ id: "cancelled", emoji: "🚫", label: "Cancelled", topics: [] });
    queries.cancelled = { sprintId: "none", statuses: buckets.cancelled };
    return { sections, queries };
  }

  // status grouping — global vocabulary sections must match legacy rows
  // spelled with aliases ("in-progress", "review", …), so the server
  // filter carries the whole alias expansion.
  for (const st of statusOptions) {
    sections.push({
      id: st.id,
      emoji: st.emoji,
      label: st.label,
      color: st.color,
      topics: [],
    });
    queries[st.id] = st.custom
      ? { statuses: [st.id] }
      : { statuses: expandAll(STATUS_ALIAS_EXPANSIONS, [st.id]) };
  }
  return { sections, queries };
}

/** Status sub-groups inside a (sprint) section, over its loaded page. */
export function buildStatusSubsections(
  topics: Topic[],
  statusOptions: StatusOption[],
): SubSection[] {
  return statusOptions
    .map((st) => ({
      id: st.id,
      emoji: st.emoji,
      label: st.label,
      color: st.color,
      topics: topics.filter((t) => statusMatches(t.status, st.id, st.custom)),
    }))
    .filter((s) => s.topics.length > 0);
}

/** The toolbar sort mapped onto a SERVER orderable column. "hot" and
 *  "User's Recent" are caller-relative (unread bits / visit times) —
 *  they ride `updated_at` and keep a client-side within-page refine. */
export function serverOrderByFor(option: string): string {
  switch (option) {
    case "status":
      return "status";
    case "activity":
      return "last_activity_at";
    case "progress":
      return "progress";
    case "priority":
      return "priority";
    default:
      return "updated_at"; // hot / recent / updated
  }
}

/**
 * Page numbers with ellipsis — a proper pager window, never capped: always
 * shows the first/last page plus a ±2 window around the current one, and
 * the window stays wide near the edges (1 2 3 4 … N / 1 … N-2 N-1 N).
 * Prev/next stepping rides the strip's ‹ › arrow buttons, so ANY page is
 * reachable on groups of any size.
 */
export function pageList(current: number, total: number): (number | "…")[] {
  if (total <= 7) return Array.from({ length: total }, (_, i) => i + 1);
  const pages = new Set<number>([1, total, current - 2, current - 1, current, current + 1, current + 2]);
  const sorted = [...pages].filter((p) => p >= 1 && p <= total).sort((a, b) => a - b);
  const out: (number | "…")[] = [];
  let prev = 0;
  for (const p of sorted) {
    if (p - prev > 1) out.push("…");
    out.push(p);
    prev = p;
  }
  return out;
}

/** Quote a filter-token value when it isn't token-safe (spaces, colons…)
 *  — the parser keeps "quoted segments" as ONE token. */
function quoteTokenValue(value: string): string {
  return /^[A-Za-z0-9_.-]+$/.test(value) ? value : `"${value.replace(/"/g, "")}"`;
}

/**
 * The filter-bar operator token that narrows the board to ONE group's
 * slice — the pager strip's search icon drops it into the TaskFilterBar
 * (which runs the SERVER search, so the narrowing spans the whole stream).
 * Built from the group's own server query so the token names the same
 * member set: status:/priority:/progress: carry the canonical value (the
 * backend search expands the legacy spellings — search_query aliases),
 * sprints quote their name, and the sprint trio narrows by sprint:none
 * (+ the status half only where the vocabulary is global and nameable).
 */
export function groupFilterToken(
  section: GroupSection | undefined,
  query: GroupQuery | undefined,
  customStatuses: StreamStatusDef[] | null,
): string {
  if (!query) return "";
  if (query.sprintId) {
    if (query.sprintId === "none") {
      // Backlog / Completed / Cancelled under the sprints: custom workflows
      // hold status VALUES the search parser cannot name — `sprint:none`
      // alone still narrows to the non-sprint pool for them.
      if (customStatuses && customStatuses.length > 0) return "sprint:none";
      if (query.statuses?.includes("cancelled")) return "sprint:none status:cancelled";
      if (query.statuses?.includes("completed")) return "sprint:none status:done";
      return "sprint:none status:open";
    }
    const name = section?.sprint?.name;
    return name ? `sprint:${quoteTokenValue(name)}` : "sprint:current";
  }
  if (query.statuses?.length) return `status:${quoteTokenValue(query.statuses[0])}`;
  if (query.priorities?.length) return `priority:${quoteTokenValue(query.priorities[0])}`;
  if (query.progress?.length) return `progress:${quoteTokenValue(query.progress[0])}`;
  return "";
}

/**
 * "Hot" within-page refine: unread/mentioned tasks bubble to the top of
 * THEIR page (server ordering decides page membership — this only
 * reorders the visible page, never across pages).
 */
export function hotRefinePage(items: Topic[]): Topic[] {
  const hot = items.filter((t) => (t.unread_count ?? 0) > 0 || !!t.has_mention);
  if (hot.length === 0 || hot.length === items.length) return items;
  const rest = items.filter((t) => !hot.includes(t));
  return [...hot, ...rest];
}

/** Quick keys over the task board: pinned topics first, then grouped
 *  sections/subsections, de-duplicated. */
export function flattenKbTopics(pinnedTopics: Topic[], sections: GroupSection[]): Topic[] {
  const flat: Topic[] = [...pinnedTopics];
  for (const section of sections) {
    if (section.subSections) {
      for (const sub of section.subSections) flat.push(...sub.topics);
    }
    flat.push(...section.topics);
  }
  // de-dupe (a topic could appear pinned AND grouped)
  const seen = new Set<string>();
  return flat.filter((t) => (seen.has(t.id) ? false : (seen.add(t.id), true)));
}

/** Bulk ⚡ Sprint menu entries — every loaded sprint + "remove from sprint". */
export function buildBulkSprintItems(sprints: SprintSummary[]): OptionMenuItem[] {
  return [
    ...sprints.map((sp) => ({
      value: sp.sprint_id,
      label: `${sp.name}${sp.status === "active" ? " ●" : ""}`,
      emoji: "⚡",
    })),
    { value: "__none__", label: "✕ Remove from sprint" },
  ];
}
