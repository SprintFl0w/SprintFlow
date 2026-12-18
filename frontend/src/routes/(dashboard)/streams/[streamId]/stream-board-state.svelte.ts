/**
 * Stream task board state — runes factory extracted from `+page.svelte`
 * (refactor 2026-10; per-group pagination rework 2026-10-14).
 *
 * PAGINATION MODEL: the board no longer pulls one flat newest-first feed
 * and buckets it client-side. Every group (sprint board, status bucket,
 * priority, progress, Backlog/Completed/Cancelled) fetches ITS OWN pages
 * from the server (`topicsApi.getGroupPage` — sprint_id / multi-status /
 * progress filters) and renders PAGE NUMBERS under its section. One
 * group's pagination never feeds or blocks another group's.
 *
 * Owns: group shells + per-group page state, pins (+ pinned topic
 * records), sprints (+ server stats), group-by cluster, the TaskFilterBar
 * glue (filter mode = server `topics/search` + client page numbers), GTD
 * bulk selection, read-all and the WS merge surface.
 *
 * Call `createStreamBoardState(input)` once during component initialization
 * — the $effect registrations inside must live in component init context.
 * All page-owned state it reads (stream id, users, sort config, the board
 * scroll element, the current view) arrives as reactive getter closures, so
 * Svelte 5 tracks every read inside the module's $derived/$effect blocks.
 */
import { browser } from "$app/environment";
import { confirmDialog } from "$lib/services/dialogs.svelte";
import { bumpTopicListCache, streamsApi, topicsApi } from "$lib/services/api";
import { classroomApi } from "$lib/services/api/_classroom";
import { streamStatuses } from "$lib/services/stream-statuses.svelte";
import { groupParentIds } from "$lib/utils/topic-groups";
import { featureFlags } from "$lib/services/features.svelte";
import { uiPrefEnum, uiPrefSetEnum } from "$lib/utils/ui-prefs";
import {
  parseTaskFilterQuery,
  taskQueryActive,
} from "$lib/utils/task-filter-query";
import type { SortConfig } from "$lib/utils/sorting";
import type { SprintStats, SprintSummary, Topic } from "$lib/types";
import {
  buildBulkSprintItems,
  buildGroupShells,
  buildStatusOptions,
  buildStatusSubsections,
  groupFilterToken,
  hotRefinePage,
  orderSprintsForBoard,
  pageList,
  resolvePinnedTopics,
  serverOrderByFor,
  sortSprintsByRank,
  type GroupQuery,
  type GroupSection,
  type StreamPin,
} from "./stream-board-helpers";

export type BoardUser = { id: string; name: string; email?: string };

/** Page size of ONE board group (its pager walks pages of this size). */
export const GROUP_PAGE_SIZE = 20;
/** Filter mode fetches server matches once, then paginates client-side. */
const MATCH_LIMIT = 200;

type GroupPageState = {
  items: Topic[];
  page: number;
  total: number;
  loading: boolean;
  loaded: boolean;
};

export type StreamBoardStateInput = {
  /** Reactive stream id ("" while absent). */
  streamId: () => string;
  /** Caller's user id (omnibox completion context). */
  myUserId: string;
  /** Workspace users (assignee filters in the filter-bar context). */
  getUsers: () => BoardUser[];
  /** Toolbar sort config, owned by the page (persisted separately). */
  getSortConfig: () => SortConfig;
  /** Whether the tasks surface is the visible stream view. */
  isTasksView: () => boolean;
  /** Stream Options (2026-11): the stream is simple-mode (chat-only) —
   *  the tasks surface is unreachable, so NO board group pages are
   *  fetched for it (boot-budget rule: no wasted requests). */
  isSimpleStream?: () => boolean;
  /** Sprint kill switch (2026-11-16): sprints are disabled on this
   *  stream — sprint stats/doc-unread fetches are skipped (no wasted
   *  boot requests for a surface the stream opted out of). */
  sprintsDisabled?: () => boolean;
};

export function createStreamBoardState(input: StreamBoardStateInput) {
  const sid = input.streamId;

  // ── Pins ────────────────────────────────────────────────────────────
  let pins = $state<StreamPin[]>([]);
  /** Topic records behind the pins (fetched by ids — pinned tasks may sit
   *  on any page of any group, or in none after they're all completed). */
  let pinnedTopicRecords = $state<Topic[]>([]);

  // ── Sprints ─────────────────────────────────────────────────────────
  let sprints = $state<SprintSummary[]>([]);
  /** Server rollup per sprint (progress in section headers is TRUE total,
   *  not page-limited). */
  let sprintStatsMap = $state<Record<string, SprintStats | undefined>>({});
  /** Pins too — keyed by stream, stale rows would render under the wrong
   *  course after a sidebar navigation (same class of bug as groupPages). */
  let lastDataStreamId = "";
  /** Sprint sections folded header-only (2026-12): closed sprints fold by
   *  default, planned/active may be folded by hand. The Set is reassigned
   *  WHOLE on every change — Svelte 5 Set mutation is not reactive. */
  let collapsedGroups = $state<Set<string>>(new Set());
  /** The user's explicit fold/unfold choice per sprint section id. The
   *  closed-by-default rule only applies where the user has not chosen,
   *  so a manually expanded closed sprint survives `loadSprints()`
   *  reloads (the Set is rebuilt from the sprint list each load and these
   *  choices are kept for ids that still exist). Plain record — no
   *  template reads it, so it needs no reactivity of its own. */
  let userGroupFold: Record<string, boolean> = {};

  // ── Sprint scope-doc unread (2026-11 user ask: sprint topics never
  // showed unread) ──
  // Scope docs are `topic_type: "doc"` chat threads — they never ride the
  // board's task group pages, so their unread comes from
  // `topicsApi.unreadSummary` (the exact read-state rollup every badge
  // renders), filtered to the sprints' doc topics. Refreshed with the
  // sprint list, on stream message activity (debounced) and cleared by
  // read events.
  let docUnreadMap = $state<Record<string, { count: number; mention: boolean }>>({});
  let docUnreadTimer: ReturnType<typeof setTimeout> | null = null;

  async function loadDocUnread() {
    if (!sid() || sprints.length === 0) {
      docUnreadMap = {};
      return;
    }
    try {
      const summary = await topicsApi.unreadSummary(sid());
      const next: Record<string, { count: number; mention: boolean }> = {};
      for (const sp of sprints) {
        const entry = summary[sp.doc_topic_id];
        next[sp.doc_topic_id] = { count: entry?.unread_count ?? 0, mention: !!entry?.has_mention };
      }
      docUnreadMap = next;
    } catch {
      /* scope-doc badges are best-effort — never block the board */
    }
  }

  /** Stream message activity — one debounced honest recompute (handles
   *  mention flags and multi-message bursts). */
  function scheduleDocUnreadRefresh() {
    if (docUnreadTimer) clearTimeout(docUnreadTimer);
    docUnreadTimer = setTimeout(() => {
      docUnreadTimer = null;
      void loadDocUnread();
    }, 800);
  }

  /** topic.read — the watermark moved, this doc's unread is 0 (monotonic
   *  server upsert; a message landing right after re-raises via the
   *  debounced refresh). */
  function clearTopicDocUnread(topicId: string) {
    if ((docUnreadMap[topicId]?.count ?? 0) > 0) {
      docUnreadMap = { ...docUnreadMap, [topicId]: { count: 0, mention: false } };
    }
  }

  function clearAllDocUnread() {
    const dirty = Object.keys(docUnreadMap).filter((id) => (docUnreadMap[id]?.count ?? 0) > 0);
    if (dirty.length === 0) return;
    const next = { ...docUnreadMap };
    for (const id of dirty) next[id] = { count: 0, mention: false };
    docUnreadMap = next;
  }

  /** One sprint's scope-doc unread — reactive through `docUnreadMap`. */
  function sprintDocUnread(docTopicId: string): { count: number; mention: boolean } {
    return docUnreadMap[docTopicId] ?? { count: 0, mention: false };
  }

  // ── Task filter bar (2026-10) — the omnibox operator vocabulary applied
  // to this stream's board. ACTIVE mode queries the SERVER search (same
  // parser as the omnibox) so matches span the whole stream regardless of
  // pagination; results are page-numbered client-side.
  let taskFilterQuery = $state("");
  const parsedTaskFilter = $derived(parseTaskFilterQuery(taskFilterQuery));
  const taskFilterActive = $derived(taskQueryActive(parsedTaskFilter));
  const taskFilterCtx = $derived({
    myUserId: input.myUserId,
    users: input.getUsers(),
    sprints,
  });

  // ── Status vocabulary (custom workflow wins over the global one) ──
  const statusOptions = $derived.by(() => buildStatusOptions(streamStatuses.get(sid())));

  /** Topics pinned to the top of the stream, in pin order. */
  const pinnedTopics = $derived.by(() => resolvePinnedTopics(pins, pinnedTopicRecords));

  // ── Board group-by: the INITIAL DEFAULT is EDUCATION-AWARE (2026-12-17
  //  user ask): classroom-enabled orgs start on "lesson" — the course view
  //  IS the task view. Every choice — lesson included — is remembered
  //  (`sprintflow.ui.boardGroupBy`); the flag loads async, so the default
  //  is resolved on first board render (see boardDefaultGroupBy below) —
  //  a stored preference always wins.
  let groupBy = $state<"status" | "sprint" | "priority" | "progress" | "lesson">(
    uiPrefEnum("boardGroupBy", ["sprint", "status", "priority", "progress", "lesson"] as const, "sprint"),
  );

  /** First-render default: classroom orgs WITHOUT a stored preference get
   *  "lesson" (the board switches there once the flags land). Stored
   *  prefs — sprint included — always win. Guarded for SSR: localStorage
   *  only exists in the browser. */
  const boardDefaultGroupBy = $derived(
    browser &&
    featureFlags.classroomEnabled &&
    localStorage.getItem("sprintflow.ui.boardGroupBy") === null
      ? "lesson"
      : null,
  );

  function handleGroupChange(mode: "status" | "sprint" | "priority" | "progress" | "lesson") {
    groupBy = mode;
    // remember the cluster choice — sprint included (localStorage
    // `sprintflow.ui.boardGroupBy`); it is the initial default
    uiPrefSetEnum("boardGroupBy", mode);
  }

  /** Classroom on/off — gates the Lessons chip label + composer. */
  const classroomOn = $derived(featureFlags.classroomEnabled);

  // Apply the education default once the flags have loaded: classroom orgs
  // with NO stored preference flip the board to "lesson" (one-time — a
  // later explicit choice is remembered and never overridden).
  $effect(() => {
    const target = boardDefaultGroupBy;
    if (!target) return;
    groupBy = target;
    uiPrefSetEnum("boardGroupBy", target);
  });

  /** Sprint grouping available? Backlog/Sprint are only applicable when
   *  the stream has sprints enabled (user mandate 2026-12-07) — a
   *  sprint-disabled stream groups flat (status/progress/priority) with
   *  no Sprint chip and no backlog section. */
  const sprintsOn = $derived(input.sprintsDisabled?.() !== true && sprints.length > 0);

  /** Group section ids — TOPIC GROUPING IS UNIVERSAL (2026-12-07): any
   *  topic referenced as a parent is a section, plus #lesson-tagged
   *  topics (an empty lesson still owns its section). No classroom gate.
   *  Parent ids that point at a DELETED topic are dropped — a section
   *  keyed by a ghost id renders a raw-uuid header and its members get
   *  a page fetch that matches nothing. */
  const lessonTopicIds = $derived.by(() => {
    const source = allTopicsForLesson();
    const tagged = source
      .filter((t) => (t.tags ?? []).some((tag) => tag.toLowerCase() === "lesson"))
      .map((t) => t.id);
    const known = new Set(source.map((t) => t.id));
    return groupParentIds(source, tagged).filter((id) => known.has(id));
  });

  function allTopicsForLesson(): Topic[] {
    return lessonSourceTopics;
  }

  /** Raw topic feed for the lesson rollups — the same coalesced
   *  `topicsApi.getAll()` the sidebar/Lesson picker share; re-runnable so
   *  new lessons appear without a remount. SCOPED to this stream (a
   *  workspace-wide fetch made every OTHER stream's parent topics render
   *  as empty uuid-labelled sections here). */
  let lessonSourceTopics = $state<Topic[]>([]);
  async function refreshLessonSources() {
    try {
      lessonSourceTopics = await topicsApi.getAll(sid(), { includeSimple: true });
    } catch {
      /* keep the previous list */
    }
  }
  $effect(() => {
    if (!sid()) return;
    void refreshLessonSources();
  });

  /** REDESIGN: "New lesson" — a lesson is a #lesson-tagged topic + its
   *  classroom_lesson meeting time. One call from the composer; the
   *  shells + headers re-derive from the refreshed source list. */
  async function createLesson(subject: string, startsAtLocal: string | null) {
    const topic = await topicsApi.create(sid(), subject, { tags: ["lesson"] });
    if (startsAtLocal) {
      const d = new Date(startsAtLocal);
      if (!Number.isNaN(d.getTime())) {
        await classroomApi.scheduleLesson(topic.id, { starts_at: d.toISOString() });
      }
    }
    await refreshLessonSources();
    await refreshAllGroups();
    return topic;
  }

  // ── Per-group page state (the pagination core) ──────────────────────
  let groupPages = $state<Record<string, GroupPageState>>({});

  /** Topics injected into a group page for NESTING ONLY (2026-12-08): a
   *  task→task drop files the child under its leader, but server ordering
   *  puts the freshly-touched child on PAGE 1 while the leader may sit on
   *  a deeper page — without injection the child renders nowhere the user
   *  is looking and the leader's nested group stays empty ("the backlog
   *  item disappeared"). Extras are dropped once a page refetch returns
   *  the topic for real, and only render while their parent is on the
   *  same page. */
  let groupExtras = $state<Record<string, Topic[]>>({});

  function pruneGroupExtras(groupId: string, pageItems: Topic[]) {
    const extras = groupExtras[groupId];
    if (!extras?.length) return;
    const kept = extras.filter((e) => !pageItems.some((i) => i.id === e.id));
    if (kept.length !== extras.length) {
      if (kept.length === 0) delete groupExtras[groupId];
      else groupExtras[groupId] = kept;
    }
  }

  /** Show moved rows nested on the page that holds their leader — see
   *  groupExtras. Pruned by pruneGroupExtras once a refetch returns them. */

  /** Group ids whose reload landed while their page fetch was in flight —
   *  retried the moment the current load settles. WITHOUT this a structural
   *  refresh (task moved between groups) that lands during ANY in-flight
   *  group fetch is dropped SILENTLY and the card stays frozen in its old
   *  group until some unrelated event (the "tasks don't move in realtime"
   *  bug). */
  const pendingGroupReloads = new Set<string>();

  function settleGroupReload(groupId: string) {
    if (!pendingGroupReloads.delete(groupId)) return;
    if (!shells.queries[groupId]) return; // group vanished — nothing to refetch
    const st = groupPages[groupId];
    if (st?.loading) return; // still loading — its own settle retries
    void loadGroupPage(groupId, st?.page || 1);
  }

  /** After a membership move the DESTINATION group must surface the card
   *  even when the user is deep-paged in it: page 1 (newest-first ordering
   *  puts the moved card there) is re-fetched alongside the debounced
   *  current-page refresh. Groups never loaded have nothing to update. */
  function ensureDestinationFresh(groupIds: Array<string | null | undefined>) {
    for (const gid of groupIds) {
      if (!gid) continue;
      const st = groupPages[gid];
      if (st?.loaded && st.page > 1) void loadGroupPage(gid, 1);
    }
  }

  /** Effective grouping — a persisted "sprint" collapses to "status" when
   *  the stream has no sprints (Backlog/Sprint are sprint-only concepts;
   *  user mandate 2026-12-07). "lesson" stays reachable even with zero
   *  lessons — the composer lives there and creates the first one. */
  const effectiveGroupBy = $derived(groupBy === "sprint" && !sprintsOn ? "status" : groupBy);

  /** Section shells + each group's server filter — NO topic data; items
   *  arrive through the group's own paginated fetches. */
  const shells = $derived.by(() =>
    buildGroupShells({
      groupBy: effectiveGroupBy,
      statusOptions,
      sprints,
      customStatuses: streamStatuses.get(sid()),
      lessonIds: lessonTopicIds,
    }),
  );

  /** M2: lesson topics keyed by id — powers the lesson section headers
   *  (real subject + class time) once the `lessons` group page lands. */
  const lessonById = $derived.by(() => {
    const map = new Map<string, Topic>();
    for (const t of lessonSourceTopics) map.set(t.id, t);
    return map;
  });

  /** M2: lesson meeting times (classroom_lesson) keyed by topic id —
   *  the board header's "Mon 10:00". Fetched for every known lesson;
   *  re-derived when the lesson set changes. Missing = unscheduled. */
  let lessonTimes = $state<Record<string, string | null>>({});
  $effect(() => {
    const ids = lessonTopicIds.filter((id) => lessonTimes[id] === undefined);
    if (ids.length === 0) return;
    void (async () => {
      const next = { ...lessonTimes };
      await Promise.allSettled(
        ids.map(async (id) => {
          try {
            const s = await classroomApi.lessonSchedule(id);
            next[id] = s.starts_at;
          } catch {
            next[id] = null;
          }
        }),
      );
      lessonTimes = next;
    })();
  });

  function lessonTimeOf(topicId: string): string | null {
    return lessonTimes[topicId] ?? null;
  }

  /**
   * Optimistic membership (2026-12-07 fix): a group page is a SERVER query
   * snapshot — after a move, the patched topic carries its NEW sprint/parent
   * while the page array it sits in doesn't. Filter each section's items by
   * the LIVE fields so the card leaves its old group the instant the patch
   * lands; the destination insert still rides the debounced refetch.
   * Status/priority/progress sections stay server-driven (their aliases
   * need the server's expansion).
   */
  function filterToSection(shell: GroupSection, items: Topic[]): Topic[] {
    if (shell.sprint) {
      const sprintId = shell.sprint.sprint_id;
      return items.filter((t) => t.sprint_id === sprintId);
    }
    if (shell.id === "backlog" || shell.id === "completed" || shell.id === "cancelled") {
      return items.filter((t) => !t.sprint_id);
    }
    if (shell.id.startsWith("lesson:")) {
      const lessonId = shell.id.slice("lesson:".length);
      return items.filter((t) => t.parent_topic_id === lessonId);
    }
    if (shell.id === "unfiled") {
      return items.filter((t) => !t.parent_topic_id);
    }
    return items;
  }

  /**
   * Renderable sections: shells with their CURRENT page items injected
   * (sprint sections get status subsections over the loaded page, like
   * before). Sections whose page 1 hasn't loaded (or loaded empty) render
   * nothing unless `alwaysShow` — the current sprint is the anchor.
   */
  const groupedSections = $derived.by(() => {
    const pinnedIds = new Set(pinnedTopics.map((t) => t.id));
    return shells.sections.map((shell) => {
      const st = groupPages[shell.id];
      const pageItems = st?.items ?? [];
      // nesting extras: children whose parent is on THIS page (see
      // groupExtras) — they render nested under it via nestTopics.
      // Page items come FIRST so they win the dedupe: the child may also
      // arrive on a fetched page (server re-ordering puts it on page 1)
      // and a duplicate key crashes the keyed #each (each_key_duplicate).
      const seen = new Set<string>();
      const combined = [...pageItems, ...(groupExtras[shell.id] ?? [])].filter((t) =>
        seen.has(t.id) ? false : (seen.add(t.id), true),
      );
      const items = filterToSection(
        shell,
        combined.filter((t) => !pinnedIds.has(t.id)),
      );
      const refined = sortOption === "hot" ? hotRefinePage(items) : items;
      const section: GroupSection = { ...shell, topics: refined };
      if (shell.sprint) section.subSections = buildStatusSubsections(refined, statusOptions);
      // M2: lesson sections get the REAL topic (subject, tags, class-time
      // identity) — the shell only carries the id until the `lessons`
      // group page lands.
      if (shell.id.startsWith("lesson:")) {
        const lesson = lessonById.get(shell.id.slice("lesson:".length));
        if (lesson) section.lessonTopic = lesson;
        if (lesson) section.label = lesson.subject;
      }
      // Folded sprint sections render header-only: no task rows, no
      // sub-sections, no pager. The fold is DOM-only — the group STILL
      // fetches its page (the shells effect is unchanged), so
      // `groupPageInfo(id).total` stays honest for the "N tasks" hint.
      // `kbTopics` flattens THIS derived, so keyboard navigation must not
      // skip into the folded rows either.
      if (shell.sprint && collapsedGroups.has(shell.id)) {
        section.topics = [];
        section.subSections = undefined;
      }
      return section;
    });
  });

  function groupPageInfo(groupId: string): GroupPageState | null {
    return groupPages[groupId] ?? null;
  }

  /** Fold/unfold a sprint section header-only (2026-12). New Set on each
   *  call — Svelte 5 Set mutation does not trigger reactivity. The user's
   *  explicit choice is remembered so the closed-by-default rebuild in
   *  `loadSprints()` keeps it across reloads. */
  function toggleGroupCollapsed(id: string) {
    const next = new Set(collapsedGroups);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    userGroupFold[id] = !collapsedGroups.has(id);
    collapsedGroups = next;
  }

  /** Page-number list for a group's pager (1 … c … N). */
  function groupPageList(groupId: string): (number | "…")[] {
    const st = groupPages[groupId];
    if (!st || st.total <= 0) return [];
    return pageList(st.page, Math.max(1, Math.ceil(st.total / GROUP_PAGE_SIZE)));
  }

  /** group id → the filter-bar operator token that narrows the board to
   *  that group (the pager strip's search icon drops it into the
   *  TaskFilterBar, which runs the whole-stream server search). */
  const groupFilterTokens = $derived.by(() => {
    const custom = streamStatuses.get(sid());
    const out: Record<string, string> = {};
    for (const section of shells.sections) {
      out[section.id] = groupFilterToken(section, shells.queries[section.id], custom);
    }
    return out;
  });

  // ── Server-side ordering (the toolbar sort maps onto columns) ───────
  let sortOption = $derived(input.getSortConfig().option);
  let sortDirection = $derived(input.getSortConfig().direction);
  const sortSignature = $derived(`${sortOption}:${sortDirection}`);

  async function loadGroupPage(groupId: string, page: number) {
    if (!sid()) return;
    const query: GroupQuery | undefined = shells.queries[groupId];
    if (!query) return;
    const existing = groupPages[groupId];
    if (existing?.loading) {
      // a refresh landed mid-flight — honor it with ONE trailing reload
      // instead of dropping it on the floor (the frozen-card bug)
      pendingGroupReloads.add(groupId);
      return;
    }
    groupPages[groupId] = {
      items: existing?.items ?? [],
      page,
      total: existing?.total ?? 0,
      loading: true,
      loaded: existing?.loaded ?? false,
    };
    try {
      const res = await topicsApi.getGroupPage(sid(), page, GROUP_PAGE_SIZE, {
        ...query,
        excludeLobby: true,
        // scope docs are sprint attachments, not list items — never render
        // as (droppable) cards inside a board group (2026-12-08)
        excludeDocs: true,
        orderBy: serverOrderByFor(sortOption),
        sortOrder: sortDirection,
      });
      groupPages[groupId] = {
        items: res.items,
        page,
        total: res.total,
        loading: false,
        loaded: true,
      };
      // a topic the fresh page now carries for real no longer needs its
      // nesting injection
      pruneGroupExtras(groupId, res.items);
    } catch (e) {
      console.error(`Failed to load group page (${groupId}):`, e);
      const st = groupPages[groupId];
      if (st) groupPages[groupId] = { ...st, loading: false };
    } finally {
      // a refresh queued while THIS fetch ran now takes its turn
      settleGroupReload(groupId);
    }
  }

  /** Re-fetch the CURRENT page of every loaded group (structural changes:
   *  status/sprint moves, deletes, bulk ops, sprint lifecycle). Sprint
   *  stats follow on the debounced trailing reload — this runs per burst
   *  of WS events, not once per event. Lesson grouping additionally
   *  re-derives its section shells from the coalesced topic list (a group
   *  created in another tab only appears through it). */
  async function refreshAllGroups() {
    // ⚠ BUST the group-page coalescer FIRST: getGroupPage serves identical
    // queries from a 4s snapshot cache. A structural refresh exists precisely
    // because server state CHANGED (a move, a delete) — a cached snapshot
    // would overwrite the optimistic patch and resurrect the card in its OLD
    // group (reproduced: move into sprint via drop, move back via WS → the
    // card snapped back into the sprint until reload). WS events from OTHER
    // users never bump this cache themselves.
    if (sid()) bumpTopicListCache(sid());
    const ids = Object.keys(groupPages).filter((id) => groupPages[id]?.loaded);
    if (effectiveGroupBy === "lesson") scheduleLessonSourceRefresh();
    await Promise.allSettled(
      ids.map((id) => loadGroupPage(id, groupPages[id].page || 1)),
    );
    scheduleSprintStatsReload();
  }

  /** Debounced lesson-source re-derivation (4s coalescer absorbs repeats). */
  let lessonSourceTimer: ReturnType<typeof setTimeout> | null = null;
  function scheduleLessonSourceRefresh() {
    if (lessonSourceTimer) return; // one pending refresh is enough
    lessonSourceTimer = setTimeout(() => {
      lessonSourceTimer = null;
      void refreshLessonSources();
    }, 500);
  }

  // Structural events land in bursts (a card click fires several) — debounce
  // the group refresh so a rapid sequence costs one round of fetches.
  let refreshTimer: ReturnType<typeof setTimeout> | null = null;
  function scheduleStructuralRefresh() {
    if (refreshTimer) clearTimeout(refreshTimer);
    refreshTimer = setTimeout(() => {
      refreshTimer = null;
      void refreshAllGroups();
    }, 350);
  }

  // ── Board lifecycle effects ─────────────────────────────────────────
  // New/changed shells: initialize missing groups at page 1; a group-by
  // switch resets groups whose server query changed (stale pages of removed
  // groups are dropped — their totals must not leak into stream-wide
  // counters); a sort change re-fetches the CURRENT page of every loaded
  // group (server ordering).
  let lastSortSig = "";
  /** JSON of the GroupQuery each group's CURRENT page was loaded with. */
  let loadedQuerySigs: Record<string, string> = {};
  /** The stream the current pages were fetched for — groupPages are keyed
   *  by group id (backlog, sprint:<uuid>) which is NOT unique across
   *  streams, so a stream switch MUST wipe them or the new stream renders
   *  the old stream's rows (reproduced: Examples → Intro sidebar nav). */
  let lastStreamId = "";
  $effect(() => {
    const currentSid = sid();
    if (currentSid && lastStreamId && currentSid !== lastStreamId) {
      for (const key of Object.keys(groupPages)) {
        delete groupPages[key];
        delete loadedQuerySigs[key];
      }
      groupExtras = {};
    }
    lastStreamId = currentSid;
  });
  $effect(() => {
    const currentShells = shells;
    const sig = sortSignature;
    if (!sid()) return;
    // Simple-mode streams (Stream Options 2026-11): the tasks surface is
    // unreachable — never fetch board group pages for them (this effect
    // is reactive on the stream options, so a project→simple edit also
    // stops further fetches).
    if (input.isSimpleStream?.() === true) return;
    const liveIds = new Set(currentShells.sections.map((s) => s.id));
    for (const key of Object.keys(groupPages)) {
      if (!liveIds.has(key)) {
        delete groupPages[key];
        delete loadedQuerySigs[key];
      }
    }
    for (const section of currentShells.sections) {
      const qsig = JSON.stringify(currentShells.queries[section.id] ?? {});
      if (!groupPages[section.id]) {
        loadedQuerySigs[section.id] = qsig;
        void loadGroupPage(section.id, 1);
      } else if (loadedQuerySigs[section.id] !== qsig) {
        // same id, different server filter (a group-by switch) — restart at
        // page 1; loadGroupPage keeps the old cards visible while it runs
        loadedQuerySigs[section.id] = qsig;
        void loadGroupPage(section.id, 1);
      }
    }
    if (lastSortSig && sig !== lastSortSig) void refreshAllGroups();
    lastSortSig = sig;
  });

  /** Create one assignment under a lesson — the assignment is TAGGED
   *  "lesson" (general tag filtering surfaces lessons; the parent link
   *  keeps the tree). */
  async function createAssignment(lessonId: string, subject: string, assigneeId?: string | null, dueDate?: string | null) {
    const topic = await topicsApi.create(sid(), subject, {
      assignee_id: assigneeId ?? undefined,
      due_date: dueDate ?? undefined,
      parent_topic_id: lessonId,
      tags: ["lesson"],
    });
    await refreshAllGroups();
    return topic;
  }

  /** Promote/demote an assignment between lessons (or unfile it). */
  async function moveTopicToLesson(topicId: string, lessonId: string | null) {
    await topicsApi.update(topicId, { parent_topic_id: lessonId });
    applyTopicUpdate({ id: topicId, parent_topic_id: lessonId });
    ensureDestinationFresh([lessonId ? `lesson:${lessonId}` : "unfiled"]);
    scheduleStructuralRefresh();
  }

  /** DRAG-TO-GROUP: move one task into (or out of) a sprint. Single-topic
   *  twin of bulkAssignSprint (which is selection-bound). */
  async function moveTopicToSprint(topicId: string, sprintId: string | null) {
    await topicsApi.bulkAssignSprint([topicId], sprintId);
    applyTopicUpdate({ id: topicId, sprint_id: sprintId });
    // destination page 1 (the moved card is newest-first there) even when
    // the user is deep-paged in the target group
    ensureDestinationFresh([sprintId ? `sprint:${sprintId}` : "backlog"]);
    scheduleStructuralRefresh();
  }

  /** BUCKET SWITCH (2026-12-10): in the status/progress/priority groupings
   *  a header drop moves the task to THAT bucket only — the field named
   *  by the current grouping. Task grouping (parent_topic_id) is NEVER
   *  touched here: existing groups ride along untouched, only the bucket
   *  membership changes. A group payload ([leader, ...children]) switches
   *  every member's field so the group moves as one, exactly like the
   *  sprint move does. */
  async function moveTopicToBucket(
    topicIds: string[],
    field: "status" | "progress" | "priority",
    value: string,
  ) {
    for (const id of topicIds) {
      try {
        if (field === "status") {
          // the /status endpoint applies the linked transitions and
          // returns the authoritative topic — the card menu's own path
          const updated = await topicsApi.updateStatus(id, value as Topic["status"]);
          applyTopicUpdate({ ...(updated ?? {}), id });
        } else {
          await topicsApi.update(id, { [field]: value } as Partial<Topic>);
          applyTopicUpdate({ id, [field]: value } as Partial<Topic> & { id: string });
        }
      } catch (e) {
        console.error(`Bucket switch (${field}=${value}) failed:`, e);
      }
    }
    scheduleStructuralRefresh();
  }

  /** WHOLE-GROUP drag (2026-12): move EXPLICIT topics into/out of a
   *  sprint — the selection-independent twin of bulkAssignSprint. The
   *  dragged card's payload carries the ids; the selection-bound function
   *  would read selectedIds (usually empty → silent no-op) and take the
   *  id ARRAY as the sprintId (a 4xx at best). */
  async function moveTopicsToSprint(ids: string[], sprintId: string | null) {
    if (ids.length === 0) return;
    try {
      await topicsApi.bulkAssignSprint(ids, sprintId);
      for (const id of ids) applyTopicUpdate({ id, sprint_id: sprintId });
    } catch (e) {
      console.error("Group sprint move failed:", e);
    }
    ensureDestinationFresh([sprintId ? `sprint:${sprintId}` : "backlog"]);
    scheduleStructuralRefresh();
  }

  /** DRAG OUT OF A GROUP (2026-12-10): clear parent_topic_id on each id —
   *  "from group to outside". A leader's group payload carries
   *  [leader, ...children]; the group SURVIVES through the children's
   *  pointers (they point at the leader), so every carried id must be
   *  cleared or the group just re-forms. Ids absent from the loaded pool
   *  still PATCH server-side. Rows un-nest in place (same section). */
  async function moveTopicsOutGroup(ids: string[]) {
    if (ids.length === 0) return;
    for (const id of ids) {
      try {
        await topicsApi.update(id, { parent_topic_id: null });
        applyTopicUpdate({ id, parent_topic_id: null });
      } catch (e) {
        console.error("Group dissolve failed:", id, e);
      }
    }
    scheduleStructuralRefresh();
  }

  // ── Filter mode: server search + client page numbers ────────────────
  let matchItems = $state<Topic[]>([]);  let matchLoading = $state(false);
  let matchPage = $state(1);
  const matchPageCount = $derived(Math.max(1, Math.ceil(matchItems.length / GROUP_PAGE_SIZE)));
  const matchPageItems = $derived(
    matchItems.slice((matchPage - 1) * GROUP_PAGE_SIZE, matchPage * GROUP_PAGE_SIZE),
  );

  async function loadMatches() {
    if (!sid() || !taskFilterActive) return;
    matchLoading = true;
    try {
      // excludeLobby: the lobby topic is stream chat, not a task — a group
      // token must narrow to EXACTLY the board group's member set.
      matchItems = await topicsApi.search(taskFilterQuery, MATCH_LIMIT, sid(), {
        excludeLobby: true,
        excludeDocs: true,
      });
      matchPage = 1;
    } catch (e) {
      console.error("Board filter search failed:", e);
      matchItems = [];
    } finally {
      matchLoading = false;
    }
  }
  // Debounced: the filter bar fires per keystroke — one server search per
  // pause, not per character (the omnibox's SEARCH_DEBOUNCE_MS behavior).
  // ⚠️ reads the RAW query, not just `taskFilterActive` — the active flag
  // stays `true` across edits and a derived-only read never re-ran the
  // search when the text changed mid-filter (stale Matches bug).
  let matchTimer: ReturnType<typeof setTimeout> | null = null;
  $effect(() => {
    const query = taskFilterQuery;
    if (!query.trim() || !taskFilterActive || !sid()) return;
    if (matchTimer) clearTimeout(matchTimer);
    matchTimer = setTimeout(() => {
      matchTimer = null;
      void loadMatches();
    }, 300);
    return () => {
      if (matchTimer) {
        clearTimeout(matchTimer);
        matchTimer = null;
      }
    };
  });

  function gotoMatchPage(page: number) {
    matchPage = Math.min(Math.max(1, page), matchPageCount);
  }

  // ── Quick keys over the task board (Tier 1 parity with chat) ──
  // Display order = pinned topics first, then grouped sections/subsections
  // (filter mode: pinned + the server matches). M2: the `lessons`
  // pseudo-group is data-only — its rows never enter keyboard navigation.
  const kbTopics = $derived.by(() =>
    taskFilterActive
      ? flattenKbTopics(pinnedTopics, [{ id: "__matches__", emoji: "🔍", label: "Matches", topics: matchItems }])
      : flattenKbTopics(
          pinnedTopics,
          groupedSections.filter((s) => s.id !== "lessons"),
        ),
  );

  /** Sprint progress from the SERVER rollup (true totals, filter-proof). */
  function sprintProgress(sprintId: string): { done: number; total: number; percent: number } {
    const stats = sprintStatsMap[sprintId];
    if (!stats) return { done: 0, total: 0, percent: 0 };
    return { done: stats.completed, total: stats.total, percent: stats.percent };
  }

  async function loadSprintStats() {
    if (!sid() || sprints.length === 0) return;
    const results = await Promise.allSettled(
      sprints.map(async (s) => [s.sprint_id, await topicsApi.sprintStats(s.sprint_id)] as const),
    );
    const next: Record<string, SprintStats | undefined> = { ...sprintStatsMap };
    for (const r of results) {
      if (r.status === "fulfilled") next[r.value[0]] = r.value[1] ?? undefined;
    }
    sprintStatsMap = next;
  }

  // perf(2026-10): structural WS events land in bursts and each used to fan
  // `refreshAllGroups` out into one GET /sprints/{id} PER sprint. Mark dirty
  // + ONE trailing reload at least 2s after the previous one — the per-id
  // service cache absorbs overlaps, this kills the fan-out itself. Boot and
  // sprint-lifecycle follow-ups (loadSprints) still load immediately.
  let sprintStatsDirty = false;
  let sprintStatsTimer: ReturnType<typeof setTimeout> | null = null;
  let sprintStatsLoadedAt = 0;
  const SPRINT_STATS_MIN_INTERVAL = 2000;

  function scheduleSprintStatsReload() {
    sprintStatsDirty = true;
    if (sprintStatsTimer !== null) return; // a trailing reload is pending
    const wait = Math.max(
      0,
      SPRINT_STATS_MIN_INTERVAL - (Date.now() - sprintStatsLoadedAt),
    );
    sprintStatsTimer = setTimeout(() => {
      sprintStatsTimer = null;
      if (!sprintStatsDirty) return;
      sprintStatsDirty = false;
      sprintStatsLoadedAt = Date.now();
      void loadSprintStats();
    }, wait);
  }

  $effect(() => {
    // destroy-only: a pending trailing reload must not fire after the page
    // is gone (stray per-sprint requests from a dead board).
    return () => {
      if (sprintStatsTimer !== null) {
        clearTimeout(sprintStatsTimer);
        sprintStatsTimer = null;
      }
    };
  });

  // ── Read-all (2026-10): catch up on this ENTIRE stream in one click ──
  // Same endpoint the sidebar/dashboard buttons drive; the chips on this
  // page's cards clear locally the moment the server confirms.
  let loadedTopics = $derived.by(() => {
    const seen = new Set<string>();
    const out: Topic[] = [...pinnedTopicRecords];
    for (const t of pinnedTopicRecords) seen.add(t.id);
    for (const st of Object.values(groupPages)) {
      for (const t of st?.items ?? []) {
        if (!seen.has(t.id)) {
          seen.add(t.id);
          out.push(t);
        }
      }
    }
    return out;
  });
  const streamUnreadTotal = $derived(loadedTopics.reduce((n, t) => n + (t.unread_count ?? 0), 0));
  /** Sum of every group's SERVER total — the honest stream-wide count. */
  const totalTopics = $derived.by(() =>
    Object.values(groupPages).reduce((n, st) => n + (st?.total ?? 0), 0),
  );
  let readAllBusy = $state(false);

  function clearAllUnreadLocally() {
    const clear = (t: Topic) =>
      (t.unread_count ?? 0) > 0 || t.has_mention
        ? { ...t, unread_count: 0, has_mention: false }
        : t;
    if (pinnedTopicRecords.some((t) => (t.unread_count ?? 0) > 0 || t.has_mention)) {
      pinnedTopicRecords = pinnedTopicRecords.map(clear);
    }
    for (const [id, st] of Object.entries(groupPages)) {
      if (st?.items.some((t) => (t.unread_count ?? 0) > 0 || t.has_mention)) {
        groupPages[id] = { ...st, items: st.items.map(clear) };
      }
    }
  }

  async function markStreamRead() {
    if (readAllBusy || !sid()) return;
    readAllBusy = true;
    try {
      const result = await streamsApi.markAllRead(sid());
      if (result) {
        clearAllUnreadLocally();
        clearAllDocUnread();
        if (taskFilterActive && parsedTaskFilter.seen === "no") {
          // the board is filtered to unread — refetch so Matches empties
          // the moment the stream is caught up
          void loadMatches();
        }
      }
    } finally {
      readAllBusy = false;
    }
  }

  /** Pin or unpin a topic; pins cap server-side. */
  async function handlePinToggle(topicId: string, pinned: boolean) {
    if (!sid()) return;
    if (pinned) {
      const pin = (await topicsApi.pin(sid(), { topic_id: topicId })) as StreamPin | null;
      if (pin && !pins.some((p) => p.id === pin.id)) {
        pins = [...pins, pin];
        void loadPinnedTopics();
      } else console.error("Pin failed — stream pin limit reached");
    } else {
      const existing = pins.find((p) => p.topic_id === topicId);
      if (existing && (await topicsApi.unpin(existing.id))) {
        pins = pins.filter((p) => p.id !== existing.id);
      }
    }
  }

  // ── Loading ─────────────────────────────────────────────────────────
  /** Boot the board: sprints (+ their stats) and pins. Group page 1s load
   *  through the shells effect. On a STREAM SWITCH the previous stream's
   *  sprints/pins/pages must all clear BEFORE the next render — stale
   *  sections under a foreign course header is the worst kind of wrong. */
  async function loadTopics() {
    const currentSid = sid();
    if (currentSid && lastDataStreamId && currentSid !== lastDataStreamId) {
      sprints = [];
      sprintStatsMap = {};
      pinnedTopicRecords = [];
      pins = [];
      for (const key of Object.keys(groupPages)) {
        delete groupPages[key];
        delete loadedQuerySigs[key];
      }
      groupExtras = {};
    }
    lastDataStreamId = currentSid;
    await Promise.allSettled([loadSprints(), loadPins()]);
  }

  async function loadPinnedTopics() {
    if (!sid()) return;
    const ids = pins
      .filter((p): p is StreamPin & { topic_id: string } => !!p.topic_id)
      .map((p) => p.topic_id);
    if (ids.length === 0) {
      pinnedTopicRecords = [];
      return;
    }
    try {
      const res = await topicsApi.getGroupPage(sid(), 1, 50, {
        ids,
        excludeLobby: true,
      });
      // keep the pin order, drop records whose topic vanished
      const byId = new Map(res.items.map((t) => [t.id, t]));
      pinnedTopicRecords = ids.map((id) => byId.get(id)).filter((t): t is Topic => !!t);
    } catch (e) {
      console.error("Failed to load pinned topics:", e);
    }
  }

  async function loadSprints() {
    if (!sid()) return;
    // Simple-mode streams (Stream Options 2026-11) have no sprints — skip
    // the fetch (and its per-sprint stats + doc-unread follow-ups).
    if (input.isSimpleStream?.() === true) return;
    // Sprints disabled (2026-11-16): same skip — the strip renders the
    // disabled whisper from the stream row, no per-sprint requests.
    if (input.sprintsDisabled?.() === true) return;
    try {
      const list = await topicsApi.listSprints(sid());
      // boards sort the current (active) sprint first — see sprintRank
      sprints = sortSprintsByRank(list);
      // Fold closed sprints by default (2026-12): rebuild the Set from the
      // FRESH list — every closed sprint section starts folded, but the
      // user's manual toggles from the previous load are kept for ids
      // that still exist (userGroupFold records the explicit choice;
      // entries for vanished sprints are pruned).
      const foldNow: Record<string, boolean> = {};
      const nextCollapsed = new Set<string>();
      for (const s of sprints) {
        const id = `sprint:${s.sprint_id}`;
        const choice = userGroupFold[id];
        if (choice !== undefined) foldNow[id] = choice;
        if (choice !== undefined ? choice : s.status === "closed") nextCollapsed.add(id);
      }
      userGroupFold = foldNow;
      collapsedGroups = nextCollapsed;
      void loadSprintStats();
      void loadDocUnread();
    } catch {
      /* the board simply shows no sprint sections */
    }
  }

  async function loadPins() {
    if (!sid()) return;
    try {
      const list = await topicsApi.listPins(sid());
      pins = list as StreamPin[];
      void loadPinnedTopics();
    } catch {
      /* the board simply shows no pinned section */
    }
  }
  $effect(() => {
    // pins list changed → refresh the pinned records behind it
    void loadPinnedTopics();
  });

  // ── Topic list mutations (WS payloads, card edits, quick capture) ──
  /** Merge a topic patch into every page that holds it (in-place card
   *  updates + WS payloads). Membership changes are the caller's job
   *  (scheduleStructuralRefresh). */
  function applyTopicUpdate(patch: Partial<Topic> & { id: string }) {
    let touched = false;
    const merge = (t: Topic) => {
      if (t.id !== patch.id) return t;
      touched = true;
      return { ...t, ...patch };
    };
    const nextPinned = pinnedTopicRecords.map(merge);
    if (nextPinned !== pinnedTopicRecords) pinnedTopicRecords = nextPinned;
    for (const [id, st] of Object.entries(groupPages)) {
      if (!st?.items.some((t) => t.id === patch.id)) continue;
      groupPages[id] = { ...st, items: st.items.map(merge) };
    }
    return touched;
  }

  function handleTopicUpdated(topicId: string, patch: Partial<Topic>) {
    const structural =
      "status" in patch ||
      "sprint_id" in patch ||
      "parent_topic_id" in patch ||
      "topic_type" in patch ||
      "stream_id" in patch;
    applyTopicUpdate({ ...patch, id: topicId });
    if (structural) scheduleStructuralRefresh();
  }

  /** topic.deleted — drop the topic everywhere + refresh affected groups. */
  function forgetTopic(topicId: string) {
    for (const [id, st] of Object.entries(groupPages)) {
      if (st?.items.some((t) => t.id === topicId)) {
        groupPages[id] = { ...st, items: st.items.filter((t) => t.id !== topicId) };
      }
    }
    pinnedTopicRecords = pinnedTopicRecords.filter((t) => t.id !== topicId);
    scheduleStructuralRefresh();
  }

  /** topic.moved out of this stream — drop it and refresh totals. */
  function transferOutTopic(topicId: string) {
    forgetTopic(topicId);
  }

  /** topic.moved into this stream — take the authoritative payload in. */
  function transferInTopic(topic: Topic) {
    scheduleStructuralRefresh();
  }

  /**
   * DRAG A TASK ONTO A TASK → GROUP (2026-12, BasKet-style) — ONE LEVEL
   * OF NESTING, everywhere (2026-12-08 user spec): a drop files the card
   * under the TARGET'S ROOT LEADER, never under a mid-chain child, so a
   * chain can never form (a chain swallowed rows in nestTopics). Dropping
   * onto a child files under that child's leader; dropping onto a card
   * inside the DRAGGED card's own group is refused (the root would be the
   * dragged card itself). "The group lives where the leader lives": the
   * dragged card AND its own children follow the leader's sprint.
   */
  async function moveTopicUnder(draggedId: string, targetId: string) {
    if (draggedId === targetId) return;
    const byId = new Map(loadedTopics.map((t) => [t.id, t]));
    let target = byId.get(targetId);
    let dragged = byId.get(draggedId);

    // Resolve cards missing from the loaded pool (they re-ordered to
    // another page, or were created by someone else mid-session) — filing
    // with a stub patch renders a subject-less row, and an unresolved
    // chain files under the wrong leader.
    for (const [id, slot] of [
      [targetId, "target"],
      [draggedId, "dragged"],
    ] as const) {
      if (byId.has(id)) continue;
      try {
        const fetched = await topicsApi.getById(id);
        byId.set(id, fetched);
        if (slot === "target") target = fetched;
        else dragged = fetched;
      } catch {
        /* unknown topic — proceed with what we have */
      }
    }
    const rootOf = (id: string): string => {
      const seen = new Set<string>();
      let cur = id;
      while (!seen.has(cur)) {
        seen.add(cur);
        const pid = byId.get(cur)?.parent_topic_id;
        if (!pid || !byId.has(pid) || seen.has(pid)) break;
        cur = pid;
      }
      return cur;
    };
    const leaderId = target ? rootOf(targetId) : targetId;
    if (leaderId === draggedId) return; // target sits inside the dragged group
    // A scope doc is a sprint ATTACHMENT, not a group container (2026-12-08):
    // filing under it dragged tasks into whatever sprint the doc row pointed
    // at. Docs are no longer reachable on the board, but a pinned doc card
    // still is — refuse the filing instead.
    if (byId.get(leaderId)?.topic_type === "doc" || target?.topic_type === "doc") return;

    await topicsApi.update(draggedId, { parent_topic_id: leaderId });

    // the whole dragged subtree joins the leader's sprint (one level:
    // children render under the leader, so their sprint must match or
    // filterToSection drops them out of the section). An UNKNOWN leader
    // (not in the loaded pool) has no knowable sprint — keep the dragged
    // card's own membership rather than yanking it out on a guess.
    const leader = byId.get(leaderId);
    const targetSprint = leader ? (leader.sprint_id ?? null) : (dragged?.sprint_id ?? null);
    const childIds = [...byId.values()]
      .filter((t) => t.parent_topic_id === draggedId)
      .map((t) => t.id);

    const draggedPatch = {
      ...(dragged ?? ({ id: draggedId } as Topic)),
      id: draggedId,
      parent_topic_id: leaderId,
      sprint_id: targetSprint,
    };
    applyTopicUpdate(draggedPatch);
    const childPatches = childIds.map((cid) => {
      const patch = { id: cid, sprint_id: targetSprint };
      applyTopicUpdate(patch);
      return { ...(byId.get(cid) as Topic), ...patch };
    });

    const movingIds = [draggedId, ...childIds];
    if (movingIds.some((id) => (byId.get(id)?.sprint_id ?? null) !== targetSprint)) {
      try {
        await topicsApi.bulkAssignSprint(movingIds, targetSprint);
      } catch (e) {
        // closed sprint etc. — the filing itself stands, membership doesn't
        console.error("Group sprint-follow failed:", e);
      }
    }

    // NEST ACROSS PAGES: place the moved rows on the page that holds the
    // leader (the page the user is looking at) — the fresh rows re-order
    // to the destination's page 1 server-side and would otherwise render
    // nowhere until a refetch.
    const hostGid = Object.keys(groupPages).find((g) =>
      groupPages[g]?.items.some((i) => i.id === leaderId),
    );
    if (hostGid) {
      groupExtras[hostGid] = [
        ...(groupExtras[hostGid] ?? []).filter(
          (e) => e.id !== draggedId && !childIds.includes(e.id),
        ),
        draggedPatch as Topic,
        ...childPatches,
      ];
      void loadGroupPage(hostGid, groupPages[hostGid].page || 1);
    }
    ensureDestinationFresh([targetSprint ? `sprint:${targetSprint}` : "backlog"]);
    scheduleStructuralRefresh();
  }

  /** Quick-add capture: the fresh task lands in its group on the next
   *  debounced refresh (page 1 holds newest tasks). */
  function handleQuickCreated(_topic: Topic) {
    scheduleStructuralRefresh();
  }

  // ── Filter-bar counters ─────────────────────────────────────────────
  /** Tasks in scope BEFORE the filter query (the count denominator). */
  const taskPoolCount = $derived(totalTopics);
  /** Filter mode shows server matches; otherwise the loaded pool. */
  /** Filter mode shows server matches (through the unread lens); otherwise
   *  the loaded pool. */
  const filteredTopics = $derived(taskFilterActive ? matchItems : loadedTopics);

  // ── GTD bulk-selection state ("quickly mark multiple tasks") ──
  let selectionMode = $state(false);
  let selectedIds = $state<string[]>([]);
  let bulkBusy = $state(false);
  const bulkSprintItems = $derived(buildBulkSprintItems(sprints));

  function handleSelect(topicId: string, selected: boolean) {
    selectedIds = selected
      ? [...selectedIds, topicId]
      : selectedIds.filter((id) => id !== topicId);
  }

  function toggleSelectionMode() {
    selectionMode = !selectionMode;
    selectedIds = [];
  }

  function exitSelectionMode() {
    selectionMode = false;
    selectedIds = [];
  }

  /** Apply one status to every selected task (complete / reopen). */
  async function bulkSetStatus(status: "completed" | "in_progress") {
    if (bulkBusy || selectedIds.length === 0) return;
    bulkBusy = true;
    const ids = [...selectedIds];
    const results = await Promise.allSettled(
      ids.map((id) => topicsApi.updateStatus(id, status)),
    );
    results.forEach((result, i) => {
      if (result.status === "fulfilled") {
        // the response carries the backend's linked transitions — trust it
        const updated = result.value;
        applyTopicUpdate({ ...(updated ?? {}), id: ids[i] });
      }
    });
    const failed = results.filter((r) => r.status === "rejected").length;
    if (failed > 0) {
      console.error(`Bulk status: ${failed} of ${ids.length} failed`);
    }
    bulkBusy = false;
    exitSelectionMode();
    scheduleStructuralRefresh();
  }

  /** Move every selected task into (or out of) a sprint — ONE request. */
  async function bulkAssignSprint(sprintId: string | null) {
    if (bulkBusy || selectedIds.length === 0) return;
    bulkBusy = true;
    const ids = [...selectedIds];
    try {
      // F7 v3 perf: ONE request moves them all (single transaction + one
      // scope-doc sync per sprint, instead of N calls each syncing the doc).
      await topicsApi.bulkAssignSprint(ids, sprintId);
      for (const id of ids) applyTopicUpdate({ id, sprint_id: sprintId });
    } catch (e) {
      console.error("Bulk sprint assign failed:", e);
    }
    bulkBusy = false;
    scheduleStructuralRefresh();
  }

  /** Delete every selected task after a confirm gate. */
  async function bulkDelete() {
    if (bulkBusy || selectedIds.length === 0) return;
    const n = selectedIds.length;
    if (
      !(await confirmDialog({
        title: "Delete tasks",
        message: `Delete ${n} task${n === 1 ? "" : "s"}? This cannot be undone.`,
        confirmText: "Delete",
        danger: true,
      }))
    )
      return;
    bulkBusy = true;
    const ids = [...selectedIds];
    const results = await Promise.allSettled(
      ids.map((id) => topicsApi.remove(id)),
    );
    bulkBusy = false;
    exitSelectionMode();
    // totals + membership refresh through the debounced structural refresh
    scheduleStructuralRefresh();
    const failed = results.filter((r) => r.status === "rejected").length;
    if (failed > 0) console.error(`Bulk delete: ${failed} of ${ids.length} failed`);
  }

  // ── Multi-select → GROUP (2026-12, BasKet-style) ─────────────────────
  // The bulk bar's "Group" action files every selected task under a
  // LEADER the user picks (parent_topic_id = leader id) — or under a NEW
  // parent topic created on the fly. Children keep following their
  // leader afterwards, so groups move as one everywhere.
  async function bulkGroupUnderLeader(leaderId: string) {
    if (bulkBusy) return;
    bulkBusy = true;
    const ids = selectedIds.filter((id) => id !== leaderId);
    const results = await Promise.allSettled(
      ids.map((id) => topicsApi.update(id, { parent_topic_id: leaderId })),
    );
    results.forEach((result, i) => {
      if (result.status === "fulfilled" && result.value) {
        applyTopicUpdate({
          ...(result.value as Partial<Topic>),
          id: ids[i],
        });
      } else if (result.status === "fulfilled") {
        applyTopicUpdate({ id: ids[i], parent_topic_id: leaderId });
      }
    });
    const failed = results.filter((r) => r.status === "rejected").length;
    if (failed > 0) console.error(`Bulk group: ${failed} of ${ids.length} failed`);
    bulkBusy = false;
    exitSelectionMode();
    scheduleStructuralRefresh();
  }

  /** Group under a brand-new parent topic (its "leader" doesn't exist
   *  yet): create the simple topic, then file everyone under it. */
  async function bulkGroupUnderNewParent(name: string) {
    if (bulkBusy || !sid()) return;
    bulkBusy = true;
    try {
      const parent = await topicsApi.create(sid(), name, { topic_type: "simple" });
      const ids = [...selectedIds];
      const results = await Promise.allSettled(
        ids.map((id) => topicsApi.update(id, { parent_topic_id: parent.id })),
      );
      results.forEach((result, i) => {
        if (result.status === "fulfilled") {
          applyTopicUpdate({ id: ids[i], parent_topic_id: parent.id });
        }
      });
      // The new parent itself: apply as-is (NO self-parenting — a topic
      // whose parent_topic_id === its own id would be swallowed by
      // nestTopics and vanish from the board).
      applyTopicUpdate(parent as Topic);
      const failed = results.filter((r) => r.status === "rejected").length;
      if (failed > 0) console.error(`Bulk group(new): ${failed} of ${ids.length} failed`);
    } catch (e) {
      console.error("Bulk group: creating the parent failed:", e);
    } finally {
      bulkBusy = false;
      exitSelectionMode();
      scheduleStructuralRefresh();
    }
  }

  // ── Sprint planning (2026-10): manage the NEXT sprints ──────────────
  let planningBusy = $state(false);
  let planningError = $state("");

  async function planSprint(name: string, startsAt: string, endsAt: string, goal?: string | null) {
    if (!sid() || planningBusy) return null;
    planningBusy = true;
    planningError = "";
    try {
      const created = await topicsApi.planSprint(sid(), name, startsAt, endsAt, goal);
      if (!created) throw new Error("Could not plan the sprint");
      await loadSprints();
      return created;
    } catch (e) {
      planningError = e instanceof Error ? e.message : "Could not plan the sprint";
      return null;
    } finally {
      planningBusy = false;
    }
  }

  async function activateSprint(sprintId: string) {
    if (planningBusy) return null;
    planningBusy = true;
    planningError = "";
    try {
      const activated = await topicsApi.activateSprint(sprintId);
      if (!activated) throw new Error("Could not start the sprint — is another sprint still active?");
      await loadSprints();
      await refreshAllGroups();
      return activated;
    } catch (e) {
      planningError = e instanceof Error ? e.message : "Could not start the sprint";
      return null;
    } finally {
      planningBusy = false;
    }
  }

  async function editSprint(
    sprintId: string,
    patch: { name?: string; goal?: string | null; starts_at?: string; ends_at?: string },
  ) {
    if (planningBusy) return null;
    planningBusy = true;
    planningError = "";
    try {
      const updated = await topicsApi.editSprint(sprintId, patch);
      if (!updated) throw new Error("Could not update the sprint");
      await loadSprints();
      return updated;
    } catch (e) {
      planningError = e instanceof Error ? e.message : "Could not update the sprint";
      return null;
    } finally {
      planningBusy = false;
    }
  }

  async function deleteSprintById(sprintId: string) {
    if (planningBusy) return false;
    if (
      !(await confirmDialog({
        title: "Delete sprint",
        message: "Delete this sprint? Its tasks fall back to the backlog and its scope doc is removed.",
        confirmText: "Delete sprint",
        danger: true,
      }))
    )
      return false;
    planningBusy = true;
    planningError = "";
    try {
      const ok = await topicsApi.deleteSprint(sprintId);
      if (!ok) throw new Error("Could not delete the sprint");
      await loadSprints();
      await refreshAllGroups();
      return true;
    } catch (e) {
      planningError = e instanceof Error ? e.message : "Could not delete the sprint";
      return false;
    } finally {
      planningBusy = false;
    }
  }

  /** Close a sprint with carryover to a chosen planned sprint (or the backlog). */
  async function closeSprint(sprintId: string, nextSprintId: string | null) {
    if (planningBusy) return null;
    planningBusy = true;
    planningError = "";
    try {
      const summary = await topicsApi.closeSprint(sprintId, nextSprintId);
      if (!summary) throw new Error("Could not close the sprint");
      await loadSprints();
      await refreshAllGroups();
      return summary;
    } catch (e) {
      planningError = e instanceof Error ? e.message : "Could not close the sprint";
      return null;
    } finally {
      planningBusy = false;
    }
  }

  return {
    // loaded data + paging
    get allTopics() { return loadedTopics; },
    get filteredTopics() { return filteredTopics; },
    get totalTopics() { return totalTopics; },
    get taskPoolCount() { return taskPoolCount; },
    loadTopics,
    loadSprints,
    loadPins,

    // lessons-as-tasks (classroom, 2026-12)
    createAssignment,
    moveTopicToLesson,
    moveTopicToSprint,
    moveTopicsToSprint,
    moveTopicsOutGroup,
    moveTopicToBucket,

    // per-group pagination (2026-10)
    get groupPageSize() { return GROUP_PAGE_SIZE; },
    groupPageInfo,
    groupPageList,
    get groupFilterTokens() { return groupFilterTokens; },
    loadGroupPage,
    refreshAllGroups,
    scheduleStructuralRefresh,

    // filter mode (server search + client page numbers)
    get matchItems() { return matchItems; },
    get matchLoading() { return matchLoading; },
    get matchPage() { return matchPage; },
    get matchPageCount() { return matchPageCount; },
    get matchPageItems() { return matchPageItems; },
    gotoMatchPage,

    // pins
    get pins() { return pins; },
    get pinnedTopics() { return pinnedTopics; },
    handlePinToggle,

    // sprints + grouping
    get sprints() { return sprints; },
    get sprintStatsMap() { return sprintStatsMap; },
    get groupBy() { return effectiveGroupBy; },
    handleGroupChange,
    /** M2: lesson mode support — classroom gate + lesson topic lookup. */
    get classroomOn() { return classroomOn; },
    get sprintsOn() { return sprintsOn; },
    get lessonTopicIds() { return lessonTopicIds; },
    lessonById,
    lessonTimeOf,
    createLesson,
    get statusOptions() { return statusOptions; },
    get groupedSections() { return groupedSections; },
    get kbTopics() { return kbTopics; },
    // sprint section folding (2026-12): closed sprints default-collapsed,
    // any sprint section may be toggled by hand
    get collapsedGroups() { return collapsedGroups; },
    toggleGroupCollapsed,
    sprintProgress,
    sprintDocUnread,
    scheduleDocUnreadRefresh,
    clearTopicDocUnread,
    clearAllDocUnread,

    // filter bar glue
    get taskFilterQuery() { return taskFilterQuery; },
    set taskFilterQuery(v: string) { taskFilterQuery = v; },
    get parsedTaskFilter() { return parsedTaskFilter; },
    get taskFilterActive() { return taskFilterActive; },
    get taskFilterCtx() { return taskFilterCtx; },

    // read-all
    get streamUnreadTotal() { return streamUnreadTotal; },
    get readAllBusy() { return readAllBusy; },
    clearAllUnreadLocally,
    markStreamRead,

    // topic mutations (WS + card edits)
    applyTopicUpdate,
    handleTopicUpdated,
    forgetTopic,
    transferOutTopic,
    transferInTopic,
    handleQuickCreated,
    moveTopicUnder,

    // GTD bulk selection
    get selectionMode() { return selectionMode; },
    get selectedIds() { return selectedIds; },
    get bulkBusy() { return bulkBusy; },
    get bulkSprintItems() { return bulkSprintItems; },
    handleSelect,
    toggleSelectionMode,
    exitSelectionMode,
    bulkSetStatus,
    bulkGroupUnderLeader,
    bulkGroupUnderNewParent,
    bulkAssignSprint,
    bulkDelete,

    // sprint planning (2026-10)
    get planningBusy() { return planningBusy; },
    get planningError() { return planningError; },
    planSprint,
    activateSprint,
    editSprint,
    deleteSprint: deleteSprintById,
    closeSprint,
  };
}

/** Quick keys over the task board: pinned topics first, then grouped
 *  sections/subsections, de-duplicated. */
function flattenKbTopics(pinnedTopics: Topic[], sections: GroupSection[]): Topic[] {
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

export type StreamBoardState = ReturnType<typeof createStreamBoardState>;
export type { GroupSection, StreamPin };
