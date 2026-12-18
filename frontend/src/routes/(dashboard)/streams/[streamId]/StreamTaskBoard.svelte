<script lang="ts">
  /**
   * StreamTaskBoard — the tasks view of a stream route (2026-10 extraction
   * from +page.svelte): sticky frosted-glass capture bar + sort/group
   * toolbar, the grouped task board (pinned section, sprint boards, status
   * subsections) and the board keyboard layer.
   *
   * PAGINATION (2026-10-14 rework; featured strip 2026-10): every group
   * renders its own PAGER STRIP under the section (`board.loadGroupPage`)
   * — one group's pages never feed another group's. The strip is a proper
   * navigator for groups of ANY size: a search icon that narrows the
   * filter bar to exactly this group (server search + focus), ‹ › arrows
   * with ellipsised page numbers (no more "stuck after page 5"), the task
   * total, and the UNREAD badge at the far right — clicking it triggers
   * the seen:no FILTER (the server search view of every unread task in
   * the stream, Hot-ordered; click again clears it). Filter
   * mode collapses the board into ONE server-backed "Matches" section
   * (page-numbered client-side). Sprint section headers carry the sprint
   * planning actions (start / edit / close).
   * Board DATA lives in ./stream-board-state.svelte.ts — this component
   * renders `board` and reports user intent back through callbacks.
   */
  import { flip } from "svelte/animate";
  import { tick } from "svelte";
  import { goto } from "$app/navigation";
  import QuickAddTask from "$lib/components/QuickAddTask.svelte";
  import { classroomApi } from "$lib/services/api/_classroom";
  import Select from "$lib/components/Select.svelte";
  import EmptyState from "$lib/components/EmptyState.svelte";
  import OptionMenu, { type OptionMenuItem } from "$lib/components/OptionMenu.svelte";
  import SprintStrip from "$lib/components/SprintStrip.svelte";
  import TaskCard from "$lib/components/TaskCard.svelte";
  import TaskFilterBar from "$lib/components/TaskFilterBar.svelte";
  import TaskFullView from "$lib/components/TaskFullView.svelte";
  import TaskInspector from "$lib/components/TaskInspector.svelte";
  import { taskFullView } from "$lib/stores/task-full-view.svelte";
  import { viewport } from "$lib/utils/viewport.svelte";
  import { createKeyboardList, isTypingTarget } from "$lib/utils/keyboard-list.svelte";
  import { registerKeyboardSurface } from "$lib/utils/keyboard-mode.svelte";
  import { joinStreamCall } from "$lib/services/call-join";
  import { confirmDialog } from "$lib/services/dialogs.svelte";
  import { removeTaskFilterToken, type TaskFilterValues } from "$lib/utils/task-filter-query";
  import type { SortConfig, SortDirection } from "$lib/utils/sorting";
  import type { Topic, TopicParticipantsInfo } from "$lib/types";
  import { isoRangeTitle } from "$lib/utils/date-chip";
  import { pageList, sprintDaysLeft, sprintRange } from "./stream-board-helpers";
  import SprintEditModal from "$lib/components/SprintEditModal.svelte";
  import type { BoardUser, StreamBoardState } from "./stream-board-state.svelte";
  import type { SprintSummary } from "$lib/types";
  import { consumeCaptureFocus } from "$lib/utils/capture-focus";

  let {
    streamId,
    streamName = "",
    board,
    users,
    participantsInfo,
    sortConfig,
    setView,
    canManage = false,
    sprintsDisabled = false,
    onSortChange,
    onDirectionToggle,
    onQuickCreated,
  }: {
    streamId: string;
    /** Stream display name — compose-box placeholder breadcrumbs. */
    streamName?: string;
    board: StreamBoardState;
    users: BoardUser[];
    participantsInfo: Record<string, TopicParticipantsInfo>;
    sortConfig: SortConfig;
    setView: (next: "lobby" | "tasks" | "reading") => void;
    /** Stream owner / superuser — rides down to the SprintStrip so the
     *  sprint-automation toggles render for managers only (2026-11). */
    canManage?: boolean;
    /** Per-stream sprint kill switch (2026-11-16) — rides down to the
     *  SprintStrip so a disabled stream hides planning affordances. */
    sprintsDisabled?: boolean;
    onSortChange: (
      option: "hot" | "recent" | "status" | "updated" | "activity" | "progress",
      direction?: SortDirection,
    ) => void;
    onDirectionToggle: () => void;
    onQuickCreated: (topic: Topic) => void;
  } = $props();

  /** bind:this handles for the rendered TaskCards — keyboard verbs (`e`,
      `E`, `d`, `s`, `P`, `=`, `a`) act on the selected card through them. */
  type TaskCardApi = {
    startSubjectEdit(): void;
    startDescriptionEdit(): void | Promise<void>;
    openDueEditor(): void;
    openStatusMenu(): void;
    openPriorityMenu(): void;
    openProgressMenu(): void;
    openAssigneeMenu(): void;
  };
  const cardRefs: Record<string, TaskCardApi | null> = {};
  let quickAddRef: { focusInput(): void } | null = $state(null);

  const kbList = createKeyboardList<Topic>({
    items: () => board.kbTopics,
    onOpen: (topic) => goto(`/streams/${streamId}/topics/${topic.id}`),
    onGCommand: (key) => {
      // g-prefixed view jumps: gl → lobby view · gt → already here
      if (key === "l") {
        setView("lobby");
        return true;
      }
      if (key === "t") return true;
      return false;
    },
    onAction: (key, topic) => {
      const card = cardRefs[topic.id];
      // REDESIGN: every editing verb routes to the DOCKED inspector — one
      // editing surface, always in the same place. p (pin) stays put.
      switch (key) {
        case "p":
          void board.handlePinToggle(topic.id, !board.pinnedTopics.some((p) => p.id === topic.id));
          return true;
        case "e":
        case "E":
        case "d":
        case "s":
        case "P":
        case "=":
        case "a":
          taskFullView.open(topic.id);
          return true;
        case "o":
          quickAddRef?.focusInput();
          return true;
        default:
          return false;
      }
    },
    rowSelector: "[data-kb-row]",
  });

  const kbIndex = $derived(kbList.index);

  function handleBoardKeydown(e: KeyboardEvent): boolean {
    if (isTypingTarget(e.target)) return false;
    if (e.metaKey || e.ctrlKey || e.altKey) return false;
    // Topic-level quick call — `c`/`C` (this stream, meeting mode).
    if (e.key === "c" || e.key === "C") {
      e.preventDefault();
      void joinStreamCall(streamId, "meeting").catch((err) =>
        console.error("quick call failed:", err),
      );
      return true;
    }
    // `i` focuses the quick-add composer (insert mode) from anywhere on
    // the board — selection not required.
    if (e.key === "i") {
      quickAddRef?.focusInput();
      return true;
    }
    return kbList.consume(e);
  }

  // Board normal mode lives in the central keyboard router. This component
  // is mounted only while the tasks view shows, so registering here matches
  // the page's old `view !== "tasks"` gate (unmount = unregister).
  $effect(() => {
    return registerKeyboardSurface({
      id: "task-board",
      priority: 10,
      consume: handleBoardKeydown,
    });
  });

  // ── Inbox capture → current stream (2026-12) ─────────────────────────
  // A global surface (CommandPalette "Capture a task here") asks the open
  // board to focus the composer: consume the mount latch, then answer LIVE
  // `sf-capture-here` events while mounted. `o`/`i` (keyboard layer) and
  // the toolbar ⌨ button share the same focusInput path.
  $effect(() => {
    if (consumeCaptureFocus()) void tick().then(() => quickAddRef?.focusInput());
    const onFocusCapture = () => void tick().then(() => quickAddRef?.focusInput());
    window.addEventListener("sf-capture-here", onFocusCapture);
    return () => window.removeEventListener("sf-capture-here", onFocusCapture);
  });

  /** Summed unread for a section header badge (2026-10 user mandate:
   *  section headers + every card show unread on the board). */
  function unreadOf(topics: { unread_count?: number | null }[]): number {
    return topics.reduce((sum, tp) => sum + (tp.unread_count ?? 0), 0);
  }

  // ── Pager strip (2026-10): search icon + navigator + unread badge ────
  /** bind:this handle for the filter bar — the strip's search icon drops
   *  the group token in and focuses the input there. */
  let filterBarRef: { focusInput(): void } | null = $state(null);

  // ── V3 mobile consolidation: ONE 40px toolbar row ─────────────────────
  // ≤767px the sticky head is a single icon row ([＋][⚡][▽][≡]); the
  // capture bar, the sprint strip and the filter bar slide open UNDER it
  // (one at a time), and ≡ opens the group/sort OptionMenu. Every piece is
  // mobile-only: .board-toolbar is .mobile-only, the panels are CSS-gated
  // (desktop wrappers are display:contents), and the sprint strip is
  // {#if}-mounted so no second fetch ever fires. Desktop keeps the exact
  // DOM it had (wrappers vanish via display:contents).
  let mobilePanel: "add" | "sprint" | "filter" | null = $state(null);
  /** Head collapsed (2026-12): the chevron hides the capture + filter
   *  rows entirely — the group chips row is what remains. Persisted. */
  let headCollapsed = $state(localStorage.getItem("sprintflow.ui.headCollapsed") === "1");
  function toggleMobilePanel(panel: "add" | "sprint" | "filter") {
    mobilePanel = mobilePanel === panel ? null : panel;
    // Opening ADD focuses the capture input after it is on screen — one
    // tap starts typing. (Desktop never calls this: the toolbar is
    // .mobile-only and QuickAddTask keeps its always-visible flow there.)
    if (mobilePanel === "add" && viewport.isMobile) {
      void tick().then(() => quickAddRef?.focusInput());
    }
  }

  import { nestTopics } from "$lib/utils/topic-groups";

  // ≡ group/sort menu — same options + handlers as the desktop chips/Select
  let groupSortMenuOpen = $state(false);
  let groupSortTrigger: HTMLButtonElement | null = $state(null);

  const SORT_OPTION_ITEMS: Array<{ value: string; label: string }> = [
    { value: "hot", label: "Hot" },
    { value: "recent", label: "My Recent" },
    { value: "status", label: "Status" },
    { value: "updated", label: "Updated" },
    { value: "activity", label: "Activity" },
    { value: "progress", label: "Progress" },
  ];

  const groupSortItems = $derived.by(() => {
    const items: OptionMenuItem[] = [
      // Sprint grouping is sprint-only (Backlog/Sprint are sprint concepts)
      ...(board.sprintsOn
        ? [
            {
              value: "group:sprint",
              label: "Group: Sprint",
              selected: board.groupBy === "sprint",
            },
          ]
        : []),
      { value: "group:status", label: "Group: Status", selected: board.groupBy === "status" },
      { value: "group:progress", label: "Group: Progress", selected: board.groupBy === "progress" },
      { value: "group:priority", label: "Group: Priority", selected: board.groupBy === "priority" },
    ];
    for (const opt of SORT_OPTION_ITEMS) {
      items.push({
        value: `sort:${opt.value}`,
        label: `Sort: ${opt.label}`,
        selected: sortConfig.option === opt.value,
      });
    }
    items.push({
      value: "sort-dir",
      label: `Sort direction: ${sortConfig.direction === "asc" ? "↑ Ascending" : "↓ Descending"}`,
    });
    // Bulk selection lives in the desktop ☑ chip — keep it one call away.
    items.push({
      value: "select-mode",
      label: board.selectionMode ? "Exit selection mode" : "Select multiple tasks",
      emoji: board.selectionMode ? "☑" : "☐",
    });
    return items;
  });

  function handleGroupSortPick(value: string) {
    if (value.startsWith("group:")) {
      groupSortMenuOpen = false;
      board.handleGroupChange(value.slice(6) as "sprint" | "status" | "progress" | "priority");
      return;
    }
    if (value.startsWith("sort:")) {
      groupSortMenuOpen = false;
      onSortChange(value.slice(5) as "hot" | "recent" | "status" | "updated" | "activity" | "progress");
      return;
    }
    if (value === "sort-dir") {
      groupSortMenuOpen = false;
      onDirectionToggle();
      return;
    }
    if (value === "select-mode") {
      groupSortMenuOpen = false;
      board.toggleSelectionMode();
    }
  }

  /** Active sprint's live percent for the ⚡ badge (null → no badge). */
  const activeSprintPercent = $derived.by(() => {
    const active = board.sprints.find((s) => s.status === "active");
    return active ? board.sprintProgress(active.sprint_id).percent : null;
  });

  /** Match count for the ▽ badge (only while a filter is active). */
  const filterMatchCount = $derived(board.taskFilterActive ? board.matchItems.length : 0);

  // ── Per-person WIP limit (2026-11) ────────────────────────────────────
  // The sprint stats rollup the board ALREADY fetched per sprint
  // (topicsApi.sprintStats → sprintStatsMap, no new requests) carries
  // `wip_limit` + `assignee_wip`; every assignee holding more working
  // sprint tasks than the limit renders a small warning chip in that
  // sprint's section header. The setter itself lives in SprintStrip.
  type OverWip = { userId: string; name: string; count: number; limit: number };

  function overWipAssignees(sprintId: string): OverWip[] {
    const stats = board.sprintStatsMap[sprintId];
    const limit = stats?.wip_limit ?? 0;
    if (!stats?.assignee_wip || !(limit > 0)) return [];
    const out: OverWip[] = [];
    for (const [userId, count] of Object.entries(stats.assignee_wip)) {
      if (count > limit) {
        out.push({
          userId,
          name: users.find((u) => u.id === userId)?.name ?? "Someone",
          count,
          limit,
        });
      }
    }
    // heaviest offender first — the header reads worst-case first
    return out.sort((a, b) => b.count - a.count);
  }

  /** Pager-strip entry points open the mobile filter panel first, then
   *  focus the input once it is on screen (desktop focuses directly). */
  function openFilterPanelThenFocus() {
    if (viewport.isMobile && mobilePanel !== "filter") {
      mobilePanel = "filter";
      void tick().then(() => filterBarRef?.focusInput());
      return;
    }
    filterBarRef?.focusInput();
  }

  /**
   * Strip search icon: narrow the board to THIS group through the task
   * filter search box. The group's operator token replaces any existing
   * token of the same key (other filters — assignee:, due:, tags — are
   * kept), the query lands in the bar and the input is focused so the
   * user can refine immediately.
   */
  function filterByGroup(sectionId: string) {
    const token = board.groupFilterTokens[sectionId];
    if (!token) return;
    const key = token.split(":")[0] as keyof TaskFilterValues;
    let q = removeTaskFilterToken(board.taskFilterQuery.trim(), key);
    board.taskFilterQuery = q ? `${q} ${token} ` : `${token} `;
    openFilterPanelThenFocus();
  }

  /** Strip unread badge: triggers the seen:no FILTER — the same mechanism
   *  as the filter bar (server search → Matches section, all unread across
   *  the stream, ordered unread-first via the Hot flip). Clicking again
   *  removes the seen token (toggle off); the chip ✕ / Clear in the bar
   *  does the same while the filter is active. */
  function toggleUnreadFilter() {
    if (board.parsedTaskFilter.seen === "no") {
      board.taskFilterQuery = removeTaskFilterToken(board.taskFilterQuery.trim(), "seen");
      return;
    }
    if (sortConfig.option !== "hot" || sortConfig.direction !== "desc") {
      onSortChange("hot", "desc"); // unread-first ordering for the lens
    }
    let q = removeTaskFilterToken(board.taskFilterQuery.trim(), "seen");
    board.taskFilterQuery = q ? `${q} seen:no ` : "seen:no ";
    openFilterPanelThenFocus();
  }

  // ── Sprint planning actions (2026-10) ─────────────────────────────────
  let editSprint: SprintSummary | null = $state(null);
  let menuSprintId = $state<string | null>(null);

  // ── REDESIGN: lesson composer + per-lesson assignment ────────────────
  let lessonName = $state("");
  let lessonWhen = $state("");
  let lessonBusy = $state(false);
  /** REDESIGN (no native dialogs): ＋ toggles an INLINE COMPOSER row
   *  under the lesson header — name + optional due date, Enter files it.
   *  `assignmentTarget` is the lesson id whose composer is open. */
  let assignmentTarget = $state<string | null>(null);
  let assignmentName = $state("");
  let assignmentDue = $state("");
  let assignmentBusy = $state(false);
  let assignmentNameRef: HTMLInputElement | null = $state(null);

  // ── DRAG-TO-GROUP (one language for lessons AND sprints) ─────────────
  // A dragged card carries text/sf-topic=<id>; every group header is a
  // drop target. Movable keys: lesson:<uuid> → parent_topic_id, unfiled
  // → parent_topic_id=null, sprint:<uuid> → sprint_id, backlog → null.
  // status/progress/priority sections drop as "bucket": the header drop
  // switches the dragged task's STATUS/PROGRESS/PRIORITY field only — it
  // NEVER writes parent_topic_id (2026-12-10: task grouping is untouched
  // in those modes; only bucket membership changes).
  let dragOverSection = $state<string | null>(null);

  // ── NESTED GROUPS INSIDE SECTIONS (2026-12-07, universal) ────────────
  // Within any section (sprint/status/progress/priority), a topic whose
  // parent is in the SAME section nests under a parent row — collapsed
  // by default in sprint sections, expanded in the group-by view. Board
  // UI state keyed `section:parentId`.
  let nestedOpen = $state<Record<string, boolean>>({});

  function nestedKey(sectionId: string, parentId: string): string {
    return `${sectionId}:${parentId}`;
  }

  function toggleNested(sectionId: string, parentId: string, defaultOpen: boolean) {
    const key = nestedKey(sectionId, parentId);
    nestedOpen = { ...nestedOpen, [key]: !(nestedOpen[key] ?? defaultOpen) };
  }

  function nestedIsOpen(sectionId: string, parentId: string, defaultOpen: boolean): boolean {
    return nestedOpen[nestedKey(sectionId, parentId)] ?? defaultOpen;
  }

  function nestedCountLabel(n: number): string {
    return n === 1 ? "1 in group" : `${n} in group`;
  }

  function dropTargetFor(sectionId: string): "lesson" | "unfiled" | "sprint" | "backlog" | "bucket" | null {
    if (sectionId.startsWith("lesson:")) return "lesson";
    if (sectionId === "unfiled") return "unfiled";
    if (sectionId.startsWith("sprint:")) return "sprint";
    if (sectionId === "backlog") return "backlog";
    // the `lessons` pseudo-group is data-only — never a drop target
    if (sectionId === "lessons") return null;
    // 2026-12-10: status/progress/priority sections ARE drop targets —
    // the drop switches the dragged task's bucket (see onSectionDrop).
    if (
      board.groupBy === "status" ||
      board.groupBy === "progress" ||
      board.groupBy === "priority"
    )
      return "bucket";
    return null;
  }

  // ── DRAG A TASK ONTO A TASK → GROUP (2026-12, BasKet-style) ──────────
  // Dropping a card on another card files the dragged task UNDER the
  // target (parent_topic_id = target.id) — the same universal grouping
  // the group-header drops use, but formed peer-to-peer. The child also
  // FOLLOWS ITS LEADER'S SPRINT (board.moveTopicUnder): dropping a
  // backlog card onto a sprint card brings it INTO the sprint — the
  // group lives where the leader lives. Cycle guards live in the board
  // state (it owns the loaded topic map).
  function groupUnder(draggedId: string, targetId: string) {
    void board.moveTopicUnder(draggedId, targetId);
  }

  /** Card→card grouping (drop a card on a card → file under it) is a
   *  GROUPING gesture: available in sprint/lesson modes only. In the
   *  status/progress/priority modes cards are NOT group-drop targets —
   *  parent_topic_id is never written there (2026-12-10). Bucket moves
   *  go through the section headers instead. */
  const allowCardGrouping = $derived(
    board.groupBy === "sprint" || board.groupBy === "lesson",
  );
  /** The TaskCard prop: grouping handler where allowed, undefined where
   *  a drop must do nothing to task grouping. */
  const cardGroupDrop = $derived(allowCardGrouping ? groupUnder : undefined);

  function onSectionDragOver(e: DragEvent, sectionId: string) {
    if (!dropTargetFor(sectionId)) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
    dragOverSection = sectionId;
  }

  function onSectionDragLeave(e: DragEvent, sectionId: string) {
    // 2026-12-10 PERF FIX: dragleave bubbles from every child element of
    // the header — ignore child-boundary churn (relatedTarget still
    // inside) or the drop-hover mark flickers off/on per element crossed.
    const header = e.currentTarget as HTMLElement;
    const to = e.relatedTarget as Node | null;
    if (to && header.contains(to)) return;
    if (dragOverSection === sectionId) dragOverSection = null;
  }

  function onSectionDrop(e: DragEvent, sectionId: string) {
    e.preventDefault();
    const kind = dropTargetFor(sectionId);
    dragOverSection = null;
    if (!kind) return;
    const groupRaw = e.dataTransfer?.getData("text/sf-topic-group");
    const topicId = e.dataTransfer?.getData("text/sf-topic");
    if (kind === "bucket") {
      // 2026-12-10: BUCKET SWITCH ONLY — the status/progress/priority
      // header drop re-buckets the dragged task into THIS section. A
      // group payload ([leader, ...children]) switches every member so
      // the group moves as one; parent_topic_id is never written here.
      let ids: string[] = [];
      if (groupRaw) {
        try {
          const parsed = JSON.parse(groupRaw);
          if (Array.isArray(parsed)) ids = parsed;
        } catch {
          /* malformed payload — fall through to the single id */
        }
      }
      if (ids.length === 0 && topicId) ids = [topicId];
      if (ids.length === 0) return;
      const field =
        board.groupBy === "status"
          ? ("status" as const)
          : board.groupBy === "progress"
            ? ("progress" as const)
            : ("priority" as const);
      void board.moveTopicToBucket(ids, field, sectionId);
      return;
    }
    // WHOLE-GROUP drag (2026-12, BasKet-style): a dragged parent card
    // carries text/sf-topic-group=[parentId, ...childIds] BESIDES its own
    // text/sf-topic. When present, the group moves as one: sprint/backlog
    // bulk-assign EVERY member (one request), lesson/unfiled refiles the
    // parent (children follow through nesting — they point at it).
    if (groupRaw) {
      try {
        const ids: string[] = JSON.parse(groupRaw);
        if (Array.isArray(ids) && ids.length > 0) {
          const arg = sectionId.includes(":") ? sectionId.split(":")[1] : null;
          if (kind === "sprint") void board.moveTopicsToSprint(ids, arg);
          else if (kind === "backlog") void board.moveTopicsToSprint(ids, null);
          else if (kind === "lesson") void board.moveTopicToLesson(ids[0], arg);
          else if (kind === "unfiled") void board.moveTopicToLesson(ids[0], null);
          return;
        }
      } catch {
        // malformed payload — fall through to single-topic handling
      }
    }
    if (!topicId) return;
    const arg = sectionId.includes(":") ? sectionId.split(":")[1] : null;
    if (kind === "lesson") void board.moveTopicToLesson(topicId, arg);
    else if (kind === "unfiled") void board.moveTopicToLesson(topicId, null);
    else if (kind === "sprint") void board.moveTopicToSprint(topicId, arg);
    else if (kind === "backlog") void board.moveTopicToSprint(topicId, null);
  }

  // ── DRAG-OUT BAR (2026-12-10) ────────────────────────────────────────
  // "From sprint to outside" / "from group to outside" had NO drop target
  // outside the sprint/lesson groupings (dropTargetFor returns null for
  // status/progress/priority sections), and NO grouping mode had a
  // dissolve-a-group target at all. While a card drag is in flight, a slim
  // bar offers the two "outside" moves; chips enable per the dragged
  // card's actual memberships (resolved from the loaded pool).
  let dragFlightId = $state<string | null>(null);
  let outsideHover = $state<"sprint" | "group" | null>(null);

  function onWindowDragStart(e: DragEvent) {
    const id = (e.target as HTMLElement | null)?.closest?.("[data-topic-id]")?.getAttribute("data-topic-id");
    if (!id) return;
    dragFlightId = id;
  }
  function onWindowDragEnd() {
    dragFlightId = null;
    outsideHover = null;
  }

  const dragFlightTopic = $derived(
    dragFlightId ? board.kbTopics.find((t) => t.id === dragFlightId) ?? null : null,
  );
  const canDropOutsideSprint = $derived(
    dragFlightTopic?.sprint_id != null && board.groupBy !== "sprint",
  );
  const canDropOutsideGroup = $derived.by(() => {
    if (!dragFlightTopic) return false;
    if (dragFlightTopic.parent_topic_id) return true;
    // a leader with children dissolves even when its own parent is null
    return board.kbTopics.some((t) => t.parent_topic_id === dragFlightTopic.id);
  });

  function outsideDragOver(kind: "sprint" | "group", e: DragEvent) {
    if (!(kind === "sprint" ? canDropOutsideSprint : canDropOutsideGroup)) return;
    e.preventDefault();
    if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
    outsideHover = kind;
  }

  function outsideDrop(kind: "sprint" | "group", e: DragEvent) {
    e.preventDefault();
    outsideHover = null;
    dragFlightId = null;
    const groupRaw = e.dataTransfer?.getData("text/sf-topic-group");
    const id = e.dataTransfer?.getData("text/sf-topic");
    let ids: string[] = [];
    if (groupRaw) {
      try {
        const parsed = JSON.parse(groupRaw);
        if (Array.isArray(parsed)) ids = parsed;
      } catch {
        /* malformed payload — fall through to the single id */
      }
    }
    if (ids.length === 0 && id) ids = [id];
    if (ids.length === 0) return;
    if (kind === "sprint") void board.moveTopicsToSprint(ids, null);
    else void board.moveTopicsOutGroup(ids);
  }


  function openAssignmentComposer(lessonId: string) {
    assignmentTarget = lessonId;
    assignmentName = "";
    assignmentDue = "";
    void tick().then(() => assignmentNameRef?.focus());
  }

  function closeAssignmentComposer() {
    assignmentTarget = null;
    assignmentName = "";
    assignmentDue = "";
  }

  async function fileAssignment() {
    if (!assignmentTarget || !assignmentName.trim()) return;
    assignmentBusy = true;
    try {
      await board.createAssignment(
        assignmentTarget,
        assignmentName.trim(),
        undefined,
        assignmentDue || null,
      );
      closeAssignmentComposer();
    } finally {
      assignmentBusy = false;
    }
  }

  /** "＋ New lesson" — name + optional class time; creates the tagged
   *  topic AND its meeting time in one go. */
  async function createLessonNow() {
    const name = lessonName.trim();
    if (!name) return;
    lessonBusy = true;
    try {
      await board.createLesson(name, lessonWhen || null);
      lessonName = "";
      lessonWhen = "";
    } finally {
      lessonBusy = false;
    }
  }

  function toggleSprintMenu(sprintId: string) {
    menuSprintId = menuSprintId === sprintId ? null : sprintId;
  }

  /** Condensed sprint header (2026-12): the whole header row toggles the
   *  section's fold — closed sprints fold by default, planned/active may
   *  be folded too. Inner controls (▶ Start, ⋯ and its menu items) keep
   *  their own clicks, so the toggle ignores clicks landing on a button. */
  function toggleSprintSectionCollapsed(e: MouseEvent, sectionId: string) {
    if ((e.target as HTMLElement | null)?.closest("button")) return;
    board.toggleGroupCollapsed(sectionId);
  }

  /** Keyboard twin of the row click: Enter/Space when the row itself is
   *  focused (a focused inner button keeps its own key handling). */
  function toggleSprintSectionKeydown(e: KeyboardEvent, sectionId: string) {
    if (e.target !== e.currentTarget) return;
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      board.toggleGroupCollapsed(sectionId);
    }
  }

  async function startPlannedSprint(sprintId: string) {
    menuSprintId = null;
    await board.activateSprint(sprintId);
  }

  async function closeActiveSprint(sprint: SprintSummary) {
    menuSprintId = null;
    // carryover: the next planned sprint (earliest start) is preselected;
    // the confirm explains the destination and allows backlog-only closes.
    const planned = board.sprints
      .filter((s) => s.status === "planned")
      .sort((a, b) => new Date(a.starts_at).getTime() - new Date(b.starts_at).getTime());
    const next = planned[0];
    const destination = next
      ? `Incomplete tasks carry to “${next.name}”.`
      : "Incomplete tasks carry to the backlog.";
    if (
      !(await confirmDialog({
        title: "Close sprint",
        message: `Close “${sprint.name}”? ${destination}`,
        confirmText: "Close sprint",
      }))
    )
      return;
    await board.closeSprint(sprint.sprint_id, next?.sprint_id ?? null);
  }

  function openSprintEdit(sprint: SprintSummary) {
    menuSprintId = null;
    editSprint = sprint;
  }

  /** Tag pill click → the board filters by that tag (filter mode is the
   *  server search, which parses the same tag: operator as the omnibox). */
  function filterByTag(tag: string) {
    const q = board.taskFilterQuery.trim();
    board.taskFilterQuery = `${q ? q + " " : ""}tag:${tag} `;
  }
</script>

<svelte:window ondragstart={onWindowDragStart} ondragend={onWindowDragEnd} />

<div class="board-with-dock">
    <!-- Task List Grouped by Status -->
    <div class="task-dashboard">
      <!-- Sticky head: capture bar and sort toolbar scroll together -->
      <div class="sticky-head">
        <!-- V3 mobile: ONE 40px icon row owns everything the desktop head
             spreads over rows — ＋ add · ⚡ sprint · ▽ filter · ≡ group/
             sort. Panels slide open under it, one at a time. -->
        <div class="board-toolbar mobile-only" role="toolbar" aria-label="Board actions">
          <button
            type="button"
            class="tb-btn"
            onclick={() => quickAddRef?.focusInput()}
            title="Add tasks"
            aria-label="Add tasks"
          >＋</button>
          <button
            type="button"
            class="tb-btn"
            class:active={mobilePanel === "sprint"}
            aria-pressed={mobilePanel === "sprint"}
            onclick={() => toggleMobilePanel("sprint")}
            title={activeSprintPercent === null ? "Sprint — none active" : `Sprint — ${activeSprintPercent}% done`}
            aria-label="Sprint"
          >
            ⚡
            {#if activeSprintPercent !== null}
              <span class="tb-badge">{activeSprintPercent}%</span>
            {/if}
          </button>
          <button
            type="button"
            class="tb-btn"
            class:active={mobilePanel === "filter"}
            class:filter-on={board.taskFilterActive && mobilePanel !== "filter"}
            aria-pressed={mobilePanel === "filter"}
            onclick={() => toggleMobilePanel("filter")}
            title={board.taskFilterActive
              ? `Filter — ${filterMatchCount} match${filterMatchCount === 1 ? "" : "es"}`
              : "Filter tasks"}
            aria-label="Filter tasks"
          >
            ▽
            {#if board.taskFilterActive}
              <span class="tb-badge pill">{filterMatchCount > 999 ? "999+" : filterMatchCount}</span>
            {/if}
          </button>
          <button
            type="button"
            bind:this={groupSortTrigger}
            class="tb-btn"
            onclick={() => (groupSortMenuOpen = !groupSortMenuOpen)}
            title="Group & sort"
            aria-label="Group and sort"
            aria-expanded={groupSortMenuOpen}
          >≡</button>
          <OptionMenu
            open={groupSortMenuOpen}
            trigger={groupSortTrigger}
            align="right"
            items={groupSortItems}
            onclose={() => (groupSortMenuOpen = false)}
            onpick={handleGroupSortPick}
          />
        </div>

        <!-- 2026-12 user ask: the capture bar is GONE as a standalone
             section — QuickAddTask now rides the SAME row as the group
             chips (borderless, transparent), next to the "current group
             header". The slim toolbar holds: capture (left) + filter &
             chips (right). -->

        <!-- SPRINT panel: lazy — mounted ONLY while open so the board
             never double-fetches sprint data (+page.svelte keeps the
             desktop instance, hidden on phones via .hide-mobile). -->
        {#if viewport.isMobile && mobilePanel === "sprint"}
          <div class="sprint-panel">
            <SprintStrip streamId={streamId} {board} {canManage} {sprintsDisabled} />
          </div>
        {/if}

        <!-- Slim list toolbar — filter input on the free LEFT side, the
             group/sort cluster right-aligned (2026-10: the filter bar
             stopped eating its own full row). V3 mobile: this row doubles
             as the ▽ filter panel — hidden unless open, sort chips retired. -->
        <!-- ADD panel: QuickAddTask stays MOUNTED (quickAddRef and the
             board's o/i keys keep working); display:contents on desktop. -->
        <div class="qa-panel" class:mobile-open={mobilePanel === "add"} class:head-hidden={headCollapsed}>
          <QuickAddTask
            bind:this={quickAddRef}
            streamId={streamId}
            {streamName}
            {users}
            onCreated={onQuickCreated}
            onCollapseToggle={(c) => {
              headCollapsed = c;
              localStorage.setItem("sprintflow.ui.headCollapsed", c ? "1" : "0");
            }}
          />
        </div>

        <!-- REDESIGN: the LESSON COMPOSER — visible in the Lessons view
             (classroom edition): name + class time + one button creates the
             lesson AND its meeting. The lecturer never sees tags/parents. -->
        {#if board.groupBy === "lesson" && board.classroomOn}
          <div class="lesson-composer" data-testid="lesson-composer">
            <input
              class="lc-name"
              placeholder="New lesson — e.g. Week 4: Momentum"
              bind:value={lessonName}
              onkeydown={(e) => {
                if (e.key === "Enter") void createLessonNow();
              }}
            />
            <input class="lc-when" type="datetime-local" bind:value={lessonWhen} title="Class time (optional)" />
            <button type="button" class="lc-create" disabled={lessonBusy || !lessonName.trim()} onclick={() => void createLessonNow()}>
              {lessonBusy ? "…" : "Create lesson"}
            </button>
          </div>
        {/if}

        <!-- Slim list toolbar — filter input on the free LEFT side, the
             group/sort cluster right-aligned (2026-10: the filter bar
             stopped eating its own full row). V3 mobile: this row doubles
             as the ▽ filter panel — hidden unless open, sort chips retired. -->
        <div class="list-toolbar" class:mobile-open={mobilePanel === "filter"} class:head-collapsed={headCollapsed}>
          <span class="board-mode" title="Keyboard mode — ? shows all shortcuts"></span>
        <!-- Task filter bar (2026-10): the omnibox operator vocabulary
             (status:/due:/sprint:/assignee:/…) scoped to this board. The
             pager strips' search icons drop group tokens in here and focus
             it (bind:this handle). -->
        <TaskFilterBar
          bind:this={filterBarRef}
          bind:query={board.taskFilterQuery}
          {users}
          sprints={board.sprints}
          mobileOpen={mobilePanel === "filter"}
          matchCount={board.taskFilterActive ? board.matchItems.length : board.filteredTopics.length}
          totalCount={board.taskPoolCount}
        />
        <!-- When the head is collapsed, a small chevron-down reopens the
             capture + filter rows (the hidden panel's own chevron is gone
             with it). -->
        {#if headCollapsed}
          <button
            type="button"
            class="tb-btn"
            onclick={() => (headCollapsed = false)}
            title="Show capture & filters"
            aria-label="Show capture and filters"
          >
            <span class="ph ph-caret-down"></span>
          </button>
        {/if}
        <div class="sort-cluster">
          <!-- Group switcher: Sprint | Status | Progress | Priority — Sprint
              is the initial default and EVERY choice is remembered -->
          <div class="group-cluster" role="group" aria-label="Group tasks by">
            {#if board.sprintsOn}
              <button
                class="mini-toggle group-chip"
                class:active={board.groupBy === "sprint"}
                onclick={() => board.handleGroupChange("sprint")}
                title="Group tasks by sprint — current sprint first, then planned and completed sprints; non-sprint items fall into Backlog / Completed / Cancelled"
              >Sprint</button>
            {/if}
            <button
              class="mini-toggle group-chip"
              class:active={board.groupBy === "status"}
              onclick={() => board.handleGroupChange("status")}
              title="Group tasks by status"
            >Status</button>
            <button
              class="mini-toggle group-chip"
              class:active={board.groupBy === "progress"}
              onclick={() => board.handleGroupChange("progress")}
              title="Group tasks by progress"
            >Progress</button>
            <button
              class="mini-toggle group-chip"
              class:active={board.groupBy === "priority"}
              onclick={() => board.handleGroupChange("priority")}
              title="Group tasks by priority"
            >Priority</button>
            <!-- ALWAYS visible in classroom orgs (2026-12-17 user ask):
                 the default group mode must be REACHABLE even with zero
                 lessons — the composer lives on that view and creates the
                 first one. Non-classroom orgs keep the old behavior
                 ("Groups" chip only once parent topics exist). -->
            {#if board.classroomOn || board.lessonTopicIds.length > 0}
              <button
                class="mini-toggle group-chip"
                class:active={board.groupBy === "lesson"}
                onclick={() => board.handleGroupChange("lesson")}
                title="Group topics under their parent — drag a card onto a group header or File under in the inspector"
              >{board.classroomOn ? "Lessons" : "Groups"}</button>
            {/if}
          </div>
          <Select
            value={sortConfig.option}
            controlled
            size="sm"
            ariaLabel="Sort tasks"
            title="Sort tasks"
            options={[
              { value: "hot", label: "Hot" },
              { value: "recent", label: "My Recent" },
              { value: "status", label: "Status" },
              { value: "updated", label: "Updated" },
              { value: "activity", label: "Activity" },
              { value: "progress", label: "Progress" },
            ]}
            onchange={(v) =>
              onSortChange(v as "hot" | "recent" | "status" | "updated" | "activity" | "progress")}
          />
          <button
            class="mini-toggle"
            onclick={onDirectionToggle}
            title={sortConfig.direction === "asc" ? "Ascending" : "Descending"}
          >
            {sortConfig.direction === "asc" ? "↑" : "↓"}
          </button>
          <button
            class="mini-toggle"
            class:active={board.selectionMode}
            onclick={board.toggleSelectionMode}
            title="Select multiple tasks to mark them in one go"
          >
            {board.selectionMode ? "✕" : "☑"}
          </button>
        </div>
        </div>
      </div>

      <div class="task-board">
      {#if board.pinnedTopics.length > 0}
        <div class="status-section pinned-section">
          <div class="section-header">
            <div class="section-title-wrapper">
              <span class="section-emoji">📌</span>
              <span class="section-name">Pinned</span>
              <span class="section-count">{board.pinnedTopics.length}</span>
              {#if unreadOf(board.pinnedTopics)}
                <span class="section-unread" title="Unread in this section">{unreadOf(board.pinnedTopics) > 99 ? "99+" : unreadOf(board.pinnedTopics)}</span>
              {/if}
            </div>
          </div>
          <div class="task-list">
            {#each board.pinnedTopics as topic, i (topic.id)}
              <div animate:flip={{ duration: 250 }} data-kb-row data-kb-index={i} class:kbsel={kbIndex === i}>
                <TaskCard
                  bind:this={cardRefs[topic.id]}
                  {topic}
                  {streamName}
                  {users}
                  sprints={board.sprints}
                  pinned
                  onPinToggle={board.handlePinToggle}
                  participants={participantsInfo[topic.id]?.participants || []}
                  messageCount={participantsInfo[topic.id]?.message_count || 0}
                  onUpdated={board.handleTopicUpdated}
                  onTagFilter={filterByTag}
                  onDropGroup={cardGroupDrop}
                  selectable={board.selectionMode}
                  selected={board.selectedIds.includes(topic.id)}
                  onSelect={board.handleSelect}
                />
              </div>
            {/each}
          </div>
        </div>
      {/if}

      {#if board.taskFilterActive}
        <!-- FILTER MODE: one server-backed Matches section (the whole
             stream is searched; results are page-numbered client-side) -->
        <div class="status-section" style="--status-color: var(--accent)">
          <div class="section-header">
            <div class="section-title-wrapper">
              <span class="section-emoji">🔍</span>
              <span class="section-name">Matches</span>
              <span class="section-count">{board.matchItems.length}</span>
              {#if board.matchLoading}
                <span class="pager-loading">searching…</span>
              {/if}
            </div>
          </div>
          <div class="task-list">
            {#each board.matchPageItems as topic (topic.id)}
              <div animate:flip={{ duration: 250 }} data-kb-row data-kb-index={board.kbTopics.indexOf(topic)} class:kbsel={kbIndex === board.kbTopics.indexOf(topic)}>
                <TaskCard
                  bind:this={cardRefs[topic.id]}
                  {topic}
                  {streamName}
                  {users}
                  sprints={board.sprints}
                  pinned={board.pinnedTopics.some((p) => p.id === topic.id)}
                  onPinToggle={board.handlePinToggle}
                  participants={participantsInfo[topic.id]?.participants || []}
                  messageCount={participantsInfo[topic.id]?.message_count || 0}
                  onUpdated={board.handleTopicUpdated}
                  onTagFilter={filterByTag}
                  onDropGroup={cardGroupDrop}
                  selectable={board.selectionMode}
                  selected={board.selectedIds.includes(topic.id)}
                  onSelect={board.handleSelect}
                />
              </div>
            {/each}
          </div>
          {#if board.matchPageCount > 1}
            <div class="group-pager">
              <span class="pager-nav">
                <button
                  class="pager-arrow"
                  title="Previous matches page"
                  aria-label="Previous matches page"
                  disabled={board.matchPage <= 1}
                  onclick={() => board.gotoMatchPage(board.matchPage - 1)}
                >‹</button>
                {#each pageList(board.matchPage, board.matchPageCount) as p, i (i)}
                  {#if p === "…"}
                    <span class="pager-ellipsis">…</span>
                  {:else}
                    <button
                      class="pager-num"
                      class:active={p === board.matchPage}
                      onclick={() => board.gotoMatchPage(p)}
                    >{p}</button>
                  {/if}
                {/each}
                <button
                  class="pager-arrow"
                  title="Next matches page"
                  aria-label="Next matches page"
                  disabled={board.matchPage >= board.matchPageCount}
                  onclick={() => board.gotoMatchPage(board.matchPage + 1)}
                >›</button>
              </span>
              <span class="pager-spacer"></span>
              <span class="pager-meta">{board.matchItems.length} match{board.matchItems.length === 1 ? "" : "es"}</span>
            </div>
          {/if}
        </div>
      {:else}
        <!-- ONE pager snippet for every section kind — sprint sections lost
             their pager in the 2026-12 header condense, which made tasks
             21+ of a loaded sprint UNREACHABLE (no page 2 to click) and
             left cross-page grouping looking like a vanished card. -->
        {#snippet groupPager(info: ReturnType<typeof board.groupPageInfo>, sectionId: string)}
          {#if info && info.loaded}
            {@const pageCount = Math.max(1, Math.ceil(info.total / board.groupPageSize))}
            <span class="pager-inline">
              {#if pageCount > 1}
                <span class="pager-nav">
                  <button
                    class="pager-arrow"
                    title="Previous page"
                    aria-label="Previous page"
                    disabled={info.loading || info.page <= 1}
                    onclick={() => board.loadGroupPage(sectionId, info.page - 1)}
                  >‹</button>
                  {#each board.groupPageList(sectionId) as p, i (i)}
                    {#if p === "…"}
                      <span class="pager-ellipsis">…</span>
                    {:else}
                      <button
                        class="pager-num"
                        class:active={p === info.page}
                        disabled={info.loading}
                        onclick={() => board.loadGroupPage(sectionId, p)}
                      >{p}</button>
                    {/if}
                  {/each}
                  <button
                    class="pager-arrow"
                    title="Next page"
                    aria-label="Next page"
                    disabled={info.loading || info.page >= pageCount}
                    onclick={() => board.loadGroupPage(sectionId, info.page + 1)}
                  >›</button>
                </span>
              {/if}
              <span class="pager-spacer"></span>
              <span class="pager-meta">
                {info.total} task{info.total === 1 ? "" : "s"}{pageCount > 1 ? ` · ${info.page}/${pageCount}` : ""}
              </span>
            </span>
          {/if}
        {/snippet}
        {#each board.groupedSections as section (section.id)}
          {@const info = board.groupPageInfo(section.id)}
          {@const collapsed = section.sprint ? board.collapsedGroups.has(section.id) : false}
          <!-- Per-person WIP warnings (2026-11, moved into the ⋯ menu
               2026-12): from the ALREADY-fetched stats rollup — assignees
               over the sprint's WIP limit, non-clickable -->
          {@const wip = section.sprint ? overWipAssignees(section.sprint.sprint_id) : []}
          <!-- Server rollup progress (sprint sections; the meta shows the
               percent and the tooltip keeps the true d/t) -->
          {@const prog = section.sprint ? board.sprintProgress(section.sprint.sprint_id) : { done: 0, total: 0, percent: 0 }}
          <!-- M2: the `lessons` pseudo-group is DATA-ONLY (it feeds the
               lesson headers via lessonById) — never rendered as a section.
               Its items also must not leak into lesson shells (they are the
               lesson topics themselves; lesson shells query parent=<id> so
               they can't appear there anyway). -->
          {#if section.id !== "lessons" && (section.topics.length > 0 || (section.subSections?.length ?? 0) > 0 || section.alwaysShow || collapsed || Boolean(section.lessonTopic))}
            <div class="status-section" style="--status-color: {section.color ?? 'var(--border-default)'}">
              <div
                class="section-header"
                class:drop-target={dropTargetFor(section.id) !== null}
                class:drop-hover={dragOverSection === section.id}
                role={dropTargetFor(section.id) ? "group" : undefined}
                aria-label={dropTargetFor(section.id) ? `Drop to file under ${section.label}` : undefined}
                ondragover={(e) => onSectionDragOver(e, section.id)}
                ondragleave={(e) => onSectionDragLeave(e, section.id)}
                ondrop={(e) => onSectionDrop(e, section.id)}
              >
                {#if section.sprint}
                  <!-- Condensed sprint header row (2026-12): the whole row
                       toggles the fold — closed sprints fold by default,
                       planned/active may be folded too. Inner controls
                       (▶ Start, ⋯ and its menu items) keep their own clicks,
                       so the toggle ignores clicks landing on a button. -->
                  <div
                    class="section-title-wrapper"
                    role="button"
                    tabindex="0"
                    aria-expanded={!collapsed}
                    aria-label={`${section.label} — ${collapsed ? "expand" : "collapse"}`}
                    onclick={(e) => toggleSprintSectionCollapsed(e, section.id)}
                    onkeydown={(e) => toggleSprintSectionKeydown(e, section.id)}
                  >
                    <span class="sprint-collapse-glyph" aria-hidden="true">{collapsed ? "▸" : "▾"}</span>
                    <span class="section-emoji">{section.emoji}</span>
                    <!-- The name tooltip carries goal + the full ISO window
                         (the old window span's contract) -->
                    <span
                      class="section-name"
                      title={section.sprint.goal
                        ? `${section.sprint.goal} — ${isoRangeTitle(section.sprint.starts_at, section.sprint.ends_at)}`
                        : isoRangeTitle(section.sprint.starts_at, section.sprint.ends_at)}
                    >{section.label}</span>
                    <!-- Condensed sprint meta (2026-12): status badge + live
                         progress only — the window, goal, WIP warnings and
                         scope doc live in the ⋯ menu below -->
                    <span class="sprint-badge {section.sprint.status}">{section.sprint.status}</span>
                    <span class="sprint-progress" title="{prog.done}/{prog.total} done">
                      <span class="sprint-progress-track">
                        <span class="sprint-progress-fill" style="width: {prog.percent}%"></span>
                      </span>
                      <span class="sprint-progress-meta">{prog.percent}%</span>
                    </span>
                    <!-- Sprint planning actions (2026-10): planned sprints
                         start from here; the ⋯ menu carries the info rows +
                         scope doc + edit / close -->
                    <span class="sprint-plan-actions">
                      {#if section.sprint.status === "planned"}
                        <button
                          type="button"
                          class="sprint-action primary"
                          disabled={board.planningBusy}
                          onclick={() => startPlannedSprint(section.sprint!.sprint_id)}
                          title="Start this sprint now"
                        >▶ Start</button>
                      {/if}
                      <span class="sprint-menu-wrap">
                        <button
                          type="button"
                          class="sprint-action"
                          onclick={() => toggleSprintMenu(section.sprint!.sprint_id)}
                          title="Sprint actions"
                        >⋯</button>
                        {#if menuSprintId === section.sprint.sprint_id}
                          <div class="sprint-menu" role="menu">
                            <!-- Info rows (2026-12 condense): the sprint
                                 window (+ Nd left while active) and the
                                 goal — non-clickable, muted, wrapped for
                                 long goals -->
                            <div class="sprint-menu-info">
                              <div>📅 {sprintRange(section.sprint)}{section.sprint.status === "active"
                                ? ` · ${sprintDaysLeft(section.sprint.ends_at)}d left`
                                : ""}</div>
                              {#if section.sprint.goal}
                                <div>🎯 {section.sprint.goal}</div>
                              {/if}
                            </div>
                            {#each wip as w (w.userId)}
                              <div class="sprint-menu-info wip" title="Over the WIP limit ({w.limit})">⚠ {w.name} — WIP {w.count}/{w.limit}</div>
                            {/each}
                            {#if section.sprint.doc_topic_id}
                              {@const du = board.sprintDocUnread(section.sprint.doc_topic_id)}
                              <!-- The menu item is now the ONLY route to the
                                   scope doc — its unread pill moves in with
                                   it (same pill as the sidebar's sprint rows) -->
                              <button
                                type="button"
                                role="menuitem"
                                onclick={() => goto(`/streams/${streamId}/topics/${section.sprint!.doc_topic_id}`)}
                                title={du.count > 0
                                  ? `Open the scope doc — ${du.count} unread message${du.count === 1 ? "" : "s"}${du.mention ? ", you were mentioned" : ""}`
                                  : "Open the auto-created scope doc"}
                              >
                                Open scope doc
                                {#if du.count > 0}
                                  <span class="scope-unread" class:mention={du.mention}>{du.count > 99 ? "99+" : du.count}</span>
                                {/if}
                              </button>
                            {/if}
                            <button role="menuitem" onclick={() => openSprintEdit(section.sprint!)}>Edit sprint…</button>
                            {#if section.sprint.status === "active"}
                              <button role="menuitem" onclick={() => closeActiveSprint(section.sprint!)}>Close sprint…</button>
                            {/if}
                          </div>
                        {/if}
                      </span>
                    </span>
                    <span class="section-count">{info ? info.total : section.topics.length}</span>
                    <!-- Sprint sections page too (2026-12-08 fix): 21+ tasks
                         in a sprint were unreachable without this -->
                    {@render groupPager(info, section.id)}
                  </div>
                {:else if section.lessonTopic}
                  <!-- REDESIGN: LESSON header — subject, class time, count,
                       and the ＋ that files an assignment straight under it. -->
                  <div class="section-title-wrapper">
                    <span class="section-emoji">{section.emoji}</span>
                    <span class="section-name">{section.label}</span>
                    <span class="lesson-when" title="Class time">
                      <i class="ph ph-calendar-blank"></i>
                      {board.lessonTimeOf(section.lessonTopic.id)
                        ? new Date(board.lessonTimeOf(section.lessonTopic.id)!).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" })
                        : "unscheduled"}
                    </span>
                    <span class="section-count">{info ? info.total : section.topics.length}</span>
                    <button
                      type="button"
                      class="lesson-add"
                      class:open={assignmentTarget === section.lessonTopic!.id}
                      onclick={() =>
                        assignmentTarget === section.lessonTopic!.id
                          ? closeAssignmentComposer()
                          : openAssignmentComposer(section.lessonTopic!.id)}
                      title="Add an assignment filed under this lesson"
                      aria-expanded={assignmentTarget === section.lessonTopic!.id}
                    >＋</button>
                    {@render groupPager(info, section.id)}
                  </div>
                {:else}
                  <!-- Non-sprint groups keep the plain header (emoji + name
                       + count + unread) + the inline pager cluster -->
                  <div class="section-title-wrapper">
                    <span class="section-emoji">{section.emoji}</span>
                    <span class="section-name">{section.label}</span>
                    <span class="section-count">{info ? info.total : section.topics.length}</span>
                    {@render groupPager(info, section.id)}
                    {#if info && info.loaded}
                        <button
                          type="button"
                          class="pager-search"
                          disabled={info.loading || !board.groupFilterTokens[section.id]}
                          onclick={() => filterByGroup(section.id)}
                          title={board.groupFilterTokens[section.id]
                            ? `Filter the board to this group — ${board.groupFilterTokens[section.id]}`
                            : "No filter token for this group"}
                          aria-label={`Filter the board to ${section.label}`}
                        >
                          <i class="ph ph-crosshair"></i>
                        </button>
                        {#if unreadOf(section.topics) > 0 || board.parsedTaskFilter.seen === "no"}
                          <button
                            type="button"
                            class="pager-unread"
                            class:active={board.parsedTaskFilter.seen === "no"}
                            aria-pressed={board.parsedTaskFilter.seen === "no"}
                            onclick={toggleUnreadFilter}
                            title={board.parsedTaskFilter.seen === "no"
                              ? "Showing unread tasks only — click to show all tasks"
                              : "Unread messages here — click to filter the board to unread tasks (seen:no)"}
                          >
                            <i class="ph ph-fire" aria-hidden="true"></i>
                            {unreadOf(section.topics) > 99 ? "99+" : unreadOf(section.topics)}
                          </button>
                        {/if}
                    {/if}
                  </div>
                {/if}
              </div>

              {#if !collapsed}
              {#if section.lessonTopic && assignmentTarget === section.lessonTopic.id}
                <!-- REDESIGN: the INLINE assignment composer — opens under
                     the lesson header, files in place, no native dialog.
                     Enter files · Esc cancels. -->
                <div class="assignment-composer" data-testid="assignment-composer">
                  <input
                    class="ac-name"
                    bind:this={assignmentNameRef}
                    bind:value={assignmentName}
                    placeholder="Assignment name — e.g. Problem set 3, due Friday"
                    disabled={assignmentBusy}
                    onkeydown={(e) => {
                      if (e.key === "Enter") void fileAssignment();
                      else if (e.key === "Escape") closeAssignmentComposer();
                    }}
                  />
                  <input
                    class="ac-due"
                    type="date"
                    bind:value={assignmentDue}
                    disabled={assignmentBusy}
                    title="Due date (optional)"
                  />
                  <button type="button" class="ac-file" disabled={assignmentBusy || !assignmentName.trim()} onclick={() => void fileAssignment()}>
                    {assignmentBusy ? "…" : "File"}
                  </button>
                  <button type="button" class="ac-cancel" onclick={closeAssignmentComposer} aria-label="Cancel">✕</button>
                </div>
              {/if}
              {#if section.subSections}
                {#each section.subSections as sub (sub.id)}
                  <div class="task-subgroup">
                    <div class="sub-header">
                      <span class="sub-emoji">{sub.emoji}</span>
                      <span class="sub-name">{sub.label}</span>
                      <span class="sub-count">{sub.topics.length}</span>
                      {#if unreadOf(sub.topics)}
                        <span class="section-unread" title="Unread in this group">{unreadOf(sub.topics) > 99 ? "99+" : unreadOf(sub.topics)}</span>
                      {/if}
                    </div>
                    <div class="task-list">
                      {#each nestTopics(sub.topics).flat as topic (topic.id)}
                        {@const subNesting = nestTopics(sub.topics)}
                        <div animate:flip={{ duration: 250 }} data-kb-row data-kb-index={board.kbTopics.indexOf(topic)} class:kbsel={kbIndex === board.kbTopics.indexOf(topic)}>
                          <TaskCard
                            bind:this={cardRefs[topic.id]}
                            {topic}
                            {streamName}
                            {users}
                            sprints={board.sprints}
                            pinned={board.pinnedTopics.some((p) => p.id === topic.id)}
                            onPinToggle={board.handlePinToggle}
                            participants={participantsInfo[topic.id]?.participants || []}
                            messageCount={participantsInfo[topic.id]?.message_count || 0}
                            onUpdated={board.handleTopicUpdated}
                  onTagFilter={filterByTag}
                  onDropGroup={cardGroupDrop}
                            groupMemberIds={[topic.id, ...subNesting.childrenOf(topic.id).map((c) => c.id)]}
                            selectable={board.selectionMode}
                            selected={board.selectedIds.includes(topic.id)}
                            onSelect={board.handleSelect}
                          />
                          {#if subNesting.hasChildren(topic.id)}
                            {@const nOpen = nestedIsOpen(section.id, topic.id, true)}
                            <div class="nested-group" data-testid="board-nested-group">
                              <button
                                type="button"
                                class="nested-toggle"
                                aria-expanded={nOpen}
                                onclick={() => toggleNested(section.id, topic.id, true)}
                              >
                                <span class="ph {nOpen ? 'ph-caret-down' : 'ph-caret-right'}"></span>
                                {nestedCountLabel(subNesting.childrenOf(topic.id).length)}
                              </button>
                              {#if nOpen}
                                <div class="nested-rows">
                                  {#each subNesting.childrenOf(topic.id) as child (child.id)}
                                    <div animate:flip={{ duration: 250 }} data-kb-row>
                                      <TaskCard
                                        bind:this={cardRefs[child.id]}
                                        topic={child}
                                        {streamName}
                                        {users}
                                        sprints={board.sprints}
                                        pinned={board.pinnedTopics.some((p) => p.id === child.id)}
                                        onPinToggle={board.handlePinToggle}
                                        participants={participantsInfo[child.id]?.participants || []}
                                        messageCount={participantsInfo[child.id]?.message_count || 0}
                                        onUpdated={board.handleTopicUpdated}
                                        onTagFilter={filterByTag}
                                        onDropGroup={cardGroupDrop}
                                        selectable={board.selectionMode}
                                        selected={board.selectedIds.includes(child.id)}
                                        onSelect={board.handleSelect}
                                      />
                                    </div>
                                  {/each}
                                </div>
                              {/if}
                            </div>
                          {/if}
                        </div>
                      {/each}
                    </div>
                  </div>
                {/each}
              {:else}
                <div class="task-list">
                  {#each nestTopics(section.topics).flat as topic (topic.id)}
                    {@const sectionNesting = nestTopics(section.topics)}
                    <div animate:flip={{ duration: 250 }} data-kb-row data-kb-index={board.kbTopics.indexOf(topic)} class:kbsel={kbIndex === board.kbTopics.indexOf(topic)}>
                      <TaskCard
                        bind:this={cardRefs[topic.id]}
                        {topic}
                        {streamName}
                        {users}
                        sprints={board.sprints}
                        pinned={board.pinnedTopics.some((p) => p.id === topic.id)}
                        onPinToggle={board.handlePinToggle}
                        participants={participantsInfo[topic.id]?.participants || []}
                        messageCount={participantsInfo[topic.id]?.message_count || 0}
                        onUpdated={board.handleTopicUpdated}
                  onTagFilter={filterByTag}
                  onDropGroup={cardGroupDrop}
                        groupMemberIds={[topic.id, ...sectionNesting.childrenOf(topic.id).map((c) => c.id)]}
                        selectable={board.selectionMode}
                        selected={board.selectedIds.includes(topic.id)}
                        onSelect={board.handleSelect}
                      />
                      {#if sectionNesting.hasChildren(topic.id)}
                        {@const nOpen = nestedIsOpen(section.id, topic.id, !board.groupBy.startsWith("sprint"))}
                        <div class="nested-group" class:nested-open={nOpen} data-testid="board-nested-group">
                          <button
                            type="button"
                            class="nested-toggle"
                            aria-expanded={nOpen}
                            onclick={() => toggleNested(section.id, topic.id, !board.groupBy.startsWith("sprint"))}
                          >
                            <span class="ph {nOpen ? 'ph-caret-down' : 'ph-caret-right'}"></span>
                            {nestedCountLabel(sectionNesting.childrenOf(topic.id).length)}
                          </button>
                          {#if nOpen}
                            <div class="nested-rows">
                              {#each sectionNesting.childrenOf(topic.id) as child (child.id)}
                                <div animate:flip={{ duration: 250 }} data-kb-row>
                                  <TaskCard
                                    bind:this={cardRefs[child.id]}
                                    topic={child}
                                    {streamName}
                                    {users}
                                    sprints={board.sprints}
                                    pinned={board.pinnedTopics.some((p) => p.id === child.id)}
                                    onPinToggle={board.handlePinToggle}
                                    participants={participantsInfo[child.id]?.participants || []}
                                    messageCount={participantsInfo[child.id]?.message_count || 0}
                                    onUpdated={board.handleTopicUpdated}
                                    onTagFilter={filterByTag}
                  onDropGroup={cardGroupDrop}
                                    selectable={board.selectionMode}
                                    selected={board.selectedIds.includes(child.id)}
                                    onSelect={board.handleSelect}
                                  />
                                </div>
                              {/each}
                            </div>
                          {/if}
                        </div>
                      {/if}
                    </div>
                  {/each}
                </div>
              {/if}
              {/if}

              {#if !collapsed && section.topics.length === 0 && (section.subSections?.length ?? 0) === 0}
                {#if info?.loading}
                  <div class="group-empty-hint">Loading tasks…</div>
                {:else if info?.loaded}
                  <!-- Always-shown sections (the current sprint) explain an
                       empty board instead of disappearing -->
                  <div class="group-empty-hint">
                    No tasks here yet — use ⚡ on a card (or the bulk ⚡ Sprint
                    button) to move work into this group.
                  </div>
                {/if}
              {/if}

              {#if collapsed}
                <!-- Folded sprint section (2026-12): closed sprints fold by
                     default, planned/active may be folded by hand — header
                     only + one muted hint. The total rides the group's own
                     server page (the fold is DOM-only, the fetch still runs) -->
                <div class="sprint-collapsed-hint">
                  ▸ {info?.total ?? 0} task{(info?.total ?? 0) === 1 ? "" : "s"} — click to expand
                </div>
              {/if}
            </div>
          {/if}
        {/each}
      {/if}
      </div>

      {#if board.taskFilterActive && board.matchItems.length === 0 && !board.matchLoading}
        <EmptyState
          icon={board.parsedTaskFilter.seen === "no" ? "🎉" : "🔍"}
          title={board.parsedTaskFilter.seen === "no" ? "All caught up" : "No tasks match the filters"}
          subtitle={board.parsedTaskFilter.seen === "no"
            ? "No unread tasks in this stream — clear the seen:no filter (chip ✕ or the bar's ✕) to show every task"
            : "Adjust or clear the filter bar above — status:, due:, sprint:, assignee: and free text all apply"}
        />
      {:else if !board.taskFilterActive && board.totalTopics === 0 && board.pinnedTopics.length === 0}
        <EmptyState
          icon="📋"
          title="No tasks found"
          subtitle="Type in the capture bar above and press Enter — add as many as you like, one per line"
        />
      {/if}
    </div>

{#if dragFlightId}
  <!-- Drag-out bar: the two "outside" moves, available in EVERY grouping
       (status/progress/priority sections are display-only, so without this
       bar a task could never leave its sprint/group in those modes). -->
  <div class="drag-out-bar" role="toolbar" aria-label="Drop to move the task out">
    <span class="drag-out-label">Drop outside:</span>
    {#if board.groupBy !== "sprint"}
      <button
        type="button"
        class="drag-out-chip"
        class:enabled={canDropOutsideSprint}
        class:hovered={outsideHover === "sprint"}
        ondragover={(e) => outsideDragOver("sprint", e)}
        ondragleave={() => (outsideHover = outsideHover === "sprint" ? null : outsideHover)}
        ondrop={(e) => outsideDrop("sprint", e)}
      >📥 Outside sprint</button>
    {/if}
    <button
      type="button"
      class="drag-out-chip"
      class:enabled={canDropOutsideGroup}
      class:hovered={outsideHover === "group"}
      ondragover={(e) => outsideDragOver("group", e)}
      ondragleave={() => (outsideHover = outsideHover === "group" ? null : outsideHover)}
      ondrop={(e) => outsideDrop("group", e)}
    >📄 Outside group</button>
  </div>
{/if}

{#if editSprint}
  <SprintEditModal sprint={editSprint} planning={board} onclose={() => (editSprint = null)} />
{/if}

<!-- REDESIGN: the inspector is DOCKED — a layout column beside the
     board, not a dialog. Selecting a card opens it here; the board stays
     live on the left. -->
{#if taskFullView.topicId}
  <TaskInspector topicId={taskFullView.topicId} {canManage} onclose={() => taskFullView.close()} />
{/if}
</div>

<style>
  /* The inspector column is the reusable TaskInspector component now —
     it owns its chrome, width choice box and mobile sheet. The board's
     only job is keeping the board column usable beside it. */

  /* Capture bar + sort toolbar scroll together and pin under the top.
     Frosted glass (2026-09-29): the theme's translucent deep tint +
     backdrop blur — rows scrolling beneath BLUR OUT instead of painting
     over (the board is stacking-contained below this bar). On classic
     themes --bg-deep is opaque, so this degrades to a solid bar. */
  .sticky-head {
    position: sticky;
    top: 0;
    z-index: 600;
    background: var(--bg-deep);
    margin: 0 -16px 6px;
    padding: 4px 16px 4px;
  }

  .sticky-head::before {
    content: "";
    position: absolute;
    inset: 0;
    z-index: -1;
    pointer-events: none;
    -webkit-backdrop-filter: blur(14px) saturate(1.15);
    backdrop-filter: blur(14px) saturate(1.15);
  }

  /* 2026-12: the capture input rides the toolbar row (qa-inline) — the
     standalone qa-panel wrapper is gone. Mobile keeps its own rules on
     .qa-inline instead. */
  .qa-panel { display: contents; }
  /* Head collapsed: hide the capture panel entirely (chevron toggle). */
  .qa-panel.head-hidden { display: none; }

  /* Slim toolbar above the sections */
  .list-toolbar {
    display: flex;
    align-items: center;
    gap: 8px;
    min-height: 30px;
    margin-bottom: 2px;
  }
  /* Collapsed head: only the group-chips row remains visible. */
  .list-toolbar.head-collapsed .qa-inline,
  .list-toolbar.head-collapsed :global(.task-filter-bar),
  .list-toolbar.head-collapsed .board-mode {
    display: none;
  }
  .list-toolbar.head-collapsed {
    justify-content: flex-end;
  }
  /* The capture input rides the toolbar row — borderless, transparent,
     no background rect (2026-12 user ask). */
  .qa-inline {
    flex: 1;
    min-width: 0;
  }
  .qa-inline :global(.quick-add) {
    background: transparent;
    border: none;
    box-shadow: none;
    padding: 2px 0;
  }
  .qa-inline :global(.quick-add::before) {
    display: none;
  }

  .board-mode {
    flex-shrink: 0;
  }

  .list-toolbar :global(.task-filter-bar) {
    flex: 1 1 auto;
    min-width: 160px;
    margin-bottom: 0;
  }

  .sort-cluster {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-shrink: 0;
    background: var(--bg-deep);
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
    padding: 2px 4px;
  }

  .sort-cluster :global(.sf-select) {
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 4px;
    padding: 0 6px;
    height: 26px;
    color: var(--text-primary);
    font-size: 10.5px;
    max-width: 96px;
  }

  .sort-cluster :global(.sf-select:focus-visible) {
    border-color: var(--accent);
  }

  .mini-toggle {
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 4px;
    padding: 4px 7px;
    color: var(--text-secondary);
    font-size: 10.5px;
    cursor: pointer;
    transition: all 0.15s;
  }

  .mini-toggle:hover {
    background: var(--bg-elevated);
    color: var(--text-primary);
  }

  .mini-toggle.active {
    background: var(--accent);
    border-color: var(--accent);
    color: white;
  }

  .group-cluster {
    display: inline-flex;
    align-items: center;
    gap: 0;
  }

  .group-cluster .group-chip {
    border-radius: 0;
    border-right-width: 0;
  }

  .group-cluster .group-chip:first-child {
    border-radius: 4px 0 0 4px;
  }

  .group-cluster .group-chip:last-child {
    border-radius: 0 4px 4px 0;
    border-right-width: 1px;
  }

  /* Task Dashboard */
  .task-dashboard {
    flex: 1;
    overflow-y: auto;
    padding: 0 16px 16px;
    /* RESPONSIVE (2026-12-18): the board column shrinks hard when the
       task inspector docks beside it (≈290–390px content-box) — the
       VIEWPORT cannot see that. It is its own query container so the
       toolbar + cards can collapse by the width they ACTUALLY have.
       Width comes from the flex row (never from content) — no loop. */
    container: taskdash / inline-size;
  }
  /* ── Lesson composer (Lessons view) ── */
  .lesson-composer {
    display: flex;
    align-items: center;
    gap: 8px;
    margin: 0 0 10px;
    padding: 8px 10px;
    border: 1px dashed var(--border-default);
    border-radius: 10px;
    background: var(--bg-surface);
  }
  .lc-name {
    flex: 1;
    min-width: 0;
    background: none;
    border: none;
    color: var(--text-primary);
    font-size: 12.5px;
    font-family: inherit;
  }
  .lc-name:focus {
    outline: none;
  }
  .lc-name::placeholder {
    color: var(--text-tertiary);
  }
  .lc-when {
    background: var(--bg-highlight);
    border: 1px solid var(--border-default);
    color: var(--text-primary);
    border-radius: 6px;
    padding: 4px 6px;
    font-size: 11px;
  }
  .lc-create {
    font-size: 11.5px;
    background: var(--bg-highlight);
    border: 1px solid var(--accent);
    color: var(--accent);
    border-radius: 6px;
    padding: 4px 10px;
    cursor: pointer;
  }
  .lc-create:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .lesson-add {
    background: none;
    border: 1px dashed var(--border-default);
    color: var(--text-secondary);
    border-radius: 6px;
    font-size: 12px;
    line-height: 1;
    padding: 2px 7px;
    cursor: pointer;
    margin-left: 4px;
  }
  .lesson-add:hover {
    color: var(--accent);
    border-color: var(--accent);
  }
  .lesson-add.open {
    color: var(--accent);
    border-color: var(--accent);
    border-style: solid;
  }
  /* ── Inline assignment composer (under the lesson header) ── */
  .assignment-composer {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 4px 0 10px 26px;
    padding: 6px 8px;
    border: 1px solid var(--border-subtle);
    border-radius: 8px;
    background: var(--bg-surface);
  }
  .ac-name {
    flex: 1;
    min-width: 0;
    background: none;
    border: none;
    color: var(--text-primary);
    font-size: 12px;
    font-family: inherit;
  }
  .ac-name:focus {
    outline: none;
  }
  .ac-name::placeholder {
    color: var(--text-tertiary);
  }
  .ac-due {
    background: var(--bg-highlight);
    border: 1px solid var(--border-default);
    color: var(--text-primary);
    border-radius: 6px;
    padding: 3px 6px;
    font-size: 11px;
  }
  .ac-file {
    font-size: 11.5px;
    background: var(--bg-highlight);
    border: 1px solid var(--accent);
    color: var(--accent);
    border-radius: 6px;
    padding: 4px 10px;
    cursor: pointer;
  }
  .ac-file:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .ac-cancel {
    background: none;
    border: none;
    color: var(--text-tertiary);
    cursor: pointer;
    font-size: 12px;
    padding: 2px 4px;
  }
  .ac-cancel:hover {
    color: var(--text-primary);
  }
  /* REDESIGN: when the inspector is docked, the tasks view is a two-pane
     row — board column (scrolls) + inspector column (own scroll). The
     wrapper must be a flex row; the board keeps flex:1 inside it. */
  .board-with-dock {
    display: flex;
    align-items: stretch;
    min-height: 0;
    flex: 1;
  }
  .board-with-dock .task-dashboard {
    flex: 1;
    min-width: 320px; /* the board shrinks but stays usable while the inspector grows */
  }

  .status-section {
    /* 2026-12 user ask: reduce vertical spacing — sections 14px → 8px;
       ONE divider line at each section's END (rows carry none) */
    margin-bottom: 8px;
    padding-bottom: 8px;
    border-bottom: 1px solid var(--border-subtle);
  }
  /* ── DRAG-TO-GROUP: headers are drop targets. Quiet until a drag is in
     flight; on hover the header glows with the section's status color and
     the label tells the user what the drop will do. ── */
  .section-header.drop-target {
    border-radius: 8px;
    transition: background 0.12s, box-shadow 0.12s;
  }
  .section-header.drop-hover {
    background: color-mix(in srgb, var(--accent) 12%, transparent);
    box-shadow: inset 0 0 0 1.5px var(--accent);
  }
  /* ── DRAG-OUT BAR: fixed strip while a card drag is in flight. Opaque
     popover surface (popups are never translucent), frost recipe rides
     --popover-tint; chips dim unless the dragged card can make that move. */
  .drag-out-bar {
    position: fixed;
    bottom: 18px;
    left: 50%;
    transform: translateX(-50%);
    z-index: 700;
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 12px;
    border-radius: 12px;
    border: 1px solid var(--border-default);
    background: var(--popover-tint, var(--bg-surface));
    box-shadow: 0 8px 28px rgb(0 0 0 / 0.3);
  }
  .drag-out-label {
    font-size: 11px;
    color: var(--text-tertiary);
    white-space: nowrap;
  }
  .drag-out-chip {
    font-family: inherit;
    font-size: 12px;
    color: var(--text-tertiary);
    background: none;
    border: 1px dashed var(--border-default);
    border-radius: 8px;
    padding: 5px 10px;
    cursor: default;
    opacity: 0.55;
    transition: background 0.12s, border-color 0.12s, opacity 0.12s;
  }
  .drag-out-chip.enabled {
    opacity: 1;
    color: var(--text-secondary);
    cursor: pointer;
  }
  .drag-out-chip.enabled.hovered {
    background: color-mix(in srgb, var(--accent) 14%, transparent);
    border-color: var(--accent);
    border-style: solid;
    color: var(--text-primary);
  }
  /* ── Nested topic groups inside sections (universal, 2026-12-07) ── */
  .nested-group {
    margin: 0 0 2px 22px;
  }
  .nested-toggle {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    background: none;
    border: none;
    color: var(--text-tertiary);
    font-size: 10.5px;
    cursor: pointer;
    padding: 1px 0;
    font-family: inherit;
  }
  .nested-toggle:hover {
    color: var(--text-secondary);
  }
  .nested-rows {
    margin: 2px 0 4px 10px;
    padding-left: 8px;
    border-left: 1px solid var(--border-subtle);
  }

  .task-board .status-section:last-child {
    margin-bottom: 0;
    border-bottom: none;
    padding-bottom: 0;
  }

  /* Flat board: rows sit directly on the page background; the board keeps
     its OWN stacking context below the sticky head. */
  .task-board {
    position: relative;
    z-index: 1;
  }

  .section-unread {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 18px;
    height: 16px;
    padding: 0 5px;
    border-radius: 8px;
    background: var(--accent);
    color: #fff;
    font-size: 10px;
    font-weight: 700;
    line-height: 1;
  }
  .section-header {
    display: flex;
    align-items: center;
    margin-bottom: 6px;
  }

  .section-title-wrapper {
    display: flex;
    align-items: center;
    gap: 8px;
    flex: 1;
    min-width: 0;
  }

  /* The pager cluster hugs the RIGHT EDGE of the header row */
  .pager-inline {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    margin-left: auto;
  }

  .section-emoji {
    font-size: 13px;
  }

  .section-name {
    font-size: 10px;
    font-weight: 600;
    color: var(--text-tertiary);
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }

  .section-count {
    background: var(--bg-highlight);
    color: var(--text-tertiary);
    padding: 2px 8px;
    border-radius: 999px;
    /* 2026-12: unified with the sprint header's meta size (was 9.5px) */
    font-size: 9px;
    font-weight: 600;
  }

  /* ── Sprint board meta in the section header ────────────────────────── */
  .sprint-badge {
    font-size: 8px;
    font-weight: var(--font-bold, 700);
    letter-spacing: 0.06em;
    text-transform: uppercase;
    border-radius: 4px;
    padding: 1px 6px;
    flex-shrink: 0;
  }
  .sprint-badge.active {
    color: #fff;
    background: var(--status-completed, #34d399);
  }
  .sprint-badge.planned {
    color: var(--tag-text-accent, var(--text-primary));
    background: var(--accent-dim, var(--bg-highlight));
  }
  .sprint-badge.closed {
    color: var(--text-tertiary);
    background: var(--bg-highlight);
  }
  .sprint-progress {
    display: inline-flex;
    align-items: center;
    gap: 5px;
  }
  .sprint-progress-track {
    /* 2026-12 condense: slimmer track (was 70px × 4px) */
    width: 56px;
    height: 3px;
    border-radius: 999px;
    background: var(--bg-highlight);
    overflow: hidden;
    display: inline-block;
  }
  .sprint-progress-fill {
    display: block;
    height: 100%;
    border-radius: 999px;
    background: var(--accent);
    transition: width 0.4s var(--ease-out-soft, ease-out);
  }
  .sprint-progress-meta {
    /* 2026-12: unified sprint-header meta size (was 9.5px) */
    font-size: 9px;
    color: var(--text-tertiary);
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  /* ── Folded sprint sections (2026-12) ── closed sprints render
     header-only by default; planned/active may be folded by hand. The
     row's ▸/▾ glyph + the muted hint carry the affordance. */
  .sprint-collapse-glyph {
    font-size: 8px;
    line-height: 1;
    color: var(--text-tertiary);
    flex-shrink: 0;
  }
  .sprint-collapsed-hint {
    font-size: 9.5px;
    color: var(--text-tertiary);
    padding: 1px 0 0;
    user-select: none;
  }
  /* scope-doc unread (2026-11): THE accent unread pill (one meaning, one
     look) — now rides the ⋯ menu's "Open scope doc" item (the menu is the
     only route to the scope doc after the 2026-12 condense) */
  .sprint-menu .scope-unread {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 15px;
    height: 14px;
    padding: 0 4px;
    border-radius: 999px;
    background: var(--accent);
    color: #fff;
    font-size: 9px;
    font-weight: 700;
    line-height: 1;
    margin-left: 1px;
  }
  .sprint-menu .scope-unread.mention {
    background: color-mix(in srgb, var(--accent) 88%, black);
    box-shadow: 0 0 6px color-mix(in srgb, var(--accent) 55%, transparent);
  }

  /* ── Sprint planning actions in the section header (2026-10) ─────── */
  .sprint-plan-actions {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    margin-left: 2px;
  }
  .sprint-action {
    background: transparent;
    border: 1px solid var(--border-default);
    border-radius: 4px;
    color: var(--text-secondary);
    font-size: 9.5px;
    font-weight: var(--font-medium, 500);
    padding: 2px 7px;
    cursor: pointer;
    transition: all 0.15s;
    white-space: nowrap;
  }
  .sprint-action:hover:not(:disabled) {
    background: var(--bg-highlight);
    color: var(--text-primary);
    border-color: var(--accent);
  }
  .sprint-action:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
  .sprint-action.primary {
    color: var(--accent);
    border-color: var(--accent);
  }
  .sprint-action.primary:hover:not(:disabled) {
    background: var(--accent);
    color: #fff;
  }
  .sprint-menu-wrap {
    position: relative;
    display: inline-flex;
  }
  .sprint-menu {
    position: absolute;
    top: calc(100% + 4px);
    right: 0;
    z-index: 700;
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    box-shadow: 0 8px 24px rgba(0, 0, 0, 0.25);
    padding: 4px;
    display: flex;
    flex-direction: column;
    min-width: 150px;
    max-width: 320px;
  }
  /* Sprint info rows in the ⋯ menu (2026-12 condense): the window + goal
     and the over-WIP warnings moved OUT of the section header into the
     menu — muted, non-interactive, wrapped for long goals. WIP rows keep
     the amber status color for the warning semantics. */
  .sprint-menu-info {
    font-size: 9.5px;
    font-weight: var(--font-medium, 500);
    color: var(--text-tertiary);
    padding: 4px 10px;
    cursor: default;
    word-break: break-word;
    user-select: none;
  }
  .sprint-menu-info.wip {
    color: var(--status-in-progress, #fb923c);
  }
  .sprint-menu button {
    background: transparent;
    border: none;
    color: var(--text-secondary);
    font-size: 10.5px;
    text-align: left;
    padding: 6px 10px;
    border-radius: 4px;
    cursor: pointer;
    white-space: nowrap;
  }
  .sprint-menu button:hover {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }

  /* Empty always-shown group / loading group */
  .group-empty-hint {
    font-size: 10.5px;
    color: var(--text-tertiary);
    background: var(--bg-highlight);
    border: 1px dashed var(--border-default);
    border-radius: 6px;
    padding: 8px 12px;
    margin-bottom: 10px;
  }

  /* Status sub-groups inside a sprint group (Sprint → Status → Tasks) */
  .task-subgroup {
    margin: 0 0 14px 12px;
    padding-left: 12px;
    border-left: 2px solid var(--border-subtle);
  }
  .sub-header {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 10px;
    color: var(--text-tertiary);
    margin: 6px 0 6px;
  }
  .sub-count {
    font-size: 9px;
    background: var(--bg-highlight);
    border-radius: 8px;
    padding: 0 5px;
  }

  /* keyboard-selected task card (quick keys) */
  .task-list > [data-kb-row].kbsel {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
    border-radius: 6px;
    background: var(--accent-dim, rgba(110, 86, 207, 0.08));
  }

  .task-list {
    display: flex;
    flex-direction: column;
    gap: 0;
  }

  .task-list > [data-kb-row]:last-child :global(.task-card) {
    border-bottom: none;
  }

  /* ── Featured pager strip (2026-10): search icon · pager navigator ·
      total · unread badge — one slim strip under every loaded group ── */
  /* Pager controls merged INTO the section header row (2026-12) — no
     separate strip/box. The match view keeps .group-pager for its own row. */
  .group-pager {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 3px 6px;
    margin-top: 5px;
    flex-wrap: wrap;
  }
  .pager-search {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 22px;
    height: 20px;
    flex-shrink: 0;
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 4px;
    color: var(--text-secondary);
    font-size: 11px;
    cursor: pointer;
    transition: all 0.15s;
  }
  .pager-search:hover:not(:disabled) {
    background: var(--bg-highlight);
    color: var(--accent);
    border-color: var(--accent);
  }
  .pager-search:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
  .pager-nav {
    display: inline-flex;
    align-items: center;
    gap: 3px;
  }
  .pager-num,
  .pager-arrow {
    min-width: 22px;
    height: 20px;
    padding: 0 6px;
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 4px;
    color: var(--text-secondary);
    font-size: 10px;
    font-variant-numeric: tabular-nums;
    cursor: pointer;
    transition: all 0.15s;
  }
  .pager-arrow {
    min-width: 20px;
    padding: 0 4px;
    font-size: 12px;
    line-height: 1;
  }
  .pager-num:hover:not(:disabled),
  .pager-arrow:hover:not(:disabled) {
    background: var(--bg-highlight);
    color: var(--text-primary);
    border-color: var(--accent);
  }
  .pager-num.active {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
  }
  .pager-num:disabled,
  .pager-arrow:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
  .pager-ellipsis {
    color: var(--text-tertiary);
    font-size: 10px;
    padding: 0 2px;
  }
  .pager-meta {
    color: var(--text-tertiary);
    font-size: 9.5px;
    white-space: nowrap;
    font-variant-numeric: tabular-nums;
  }
  .pager-spacer {
    flex: 1;
    min-width: 4px;
  }
  .pager-unread {
    display: inline-flex;
    align-items: center;
    gap: 3px;
    height: 18px;
    padding: 0 7px;
    flex-shrink: 0;
    border: 1px solid transparent;
    border-radius: 999px;
    background: var(--accent);
    color: #fff;
    font-size: 10px;
    font-weight: 700;
    line-height: 1;
    font-variant-numeric: tabular-nums;
    cursor: pointer;
    transition: all 0.15s;
  }
  .pager-unread i {
    font-size: 10px;
  }
  .pager-unread:hover {
    filter: brightness(1.12);
  }
  /* Active = the board is already sorted by unread (Hot) */
  .pager-unread.active {
    outline: 2px solid var(--accent);
    outline-offset: 1px;
  }
  .pager-loading {
    color: var(--text-tertiary);
    font-size: 9.5px;
    white-space: nowrap;
  }

  /* empty state now comes from the shared EmptyState component */

  @media (max-width: 767px) {
    .task-dashboard { padding: 0 10px calc(12px + var(--safe-bottom, 0px)); }
    .sticky-head { margin: 0 -10px 6px; padding: 4px 10px; }

    /* ── V3: ONE 40px toolbar row owns the whole desktop head ──────────
       [＋ add] [⚡ sprint] [▽ filter] [≡ group/sort]; the capture bar,
       sprint strip and filter bar slide open UNDER it (one at a time). */
    .board-toolbar {
      display: flex;
      align-items: center;
      gap: 8px;
      min-height: var(--tap-min, 40px);
    }
    .tb-btn {
      position: relative;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 4px;
      min-width: var(--tap-min, 40px);
      min-height: var(--tap-min, 40px);
      padding: 0 8px;
      background: var(--bg-surface);
      border: 1px solid var(--border-default);
      border-radius: 6px;
      color: var(--text-secondary);
      font-size: 15px;
      line-height: 1;
      cursor: pointer;
      flex-shrink: 0;
      transition: background 0.15s, border-color 0.15s, color 0.15s;
    }
    .tb-btn:hover { color: var(--text-primary); border-color: var(--border-focus, var(--accent)); }
    .tb-btn.active {
      background: var(--accent);
      border-color: var(--accent);
      color: #fff;
    }
    /* Filter is LIVE while its panel is closed — accent-tinted, same
       language as the readall button (it is not "pressed"). */
    .tb-btn.filter-on {
      color: var(--accent);
      border-color: color-mix(in srgb, var(--accent) 45%, transparent);
    }
    .tb-btn:last-of-type { margin-left: auto; }
    .tb-badge {
      font-size: 9.5px;
      font-weight: 700;
      line-height: 1;
      color: var(--accent);
      font-variant-numeric: tabular-nums;
    }
    .tb-btn.active .tb-badge { color: #fff; }
    .tb-badge.pill {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 16px;
      height: 14px;
      padding: 0 4px;
      border-radius: 999px;
      background: var(--accent);
      color: #fff;
    }

    /* Panels under the toolbar — hidden unless open. The capture input
       rides the toolbar row (qa-inline) at every width now. */
    .sprint-panel { margin: 4px -10px 0; }

    /* The desktop toolbar row IS the mobile filter panel: hidden unless
       the ▽ panel is open; the sort chips stay retired (≡ owns them). */
    .list-toolbar { display: none; }
    .list-toolbar.mobile-open { display: flex; }
    .sort-cluster { display: none; }

    /* Toolbar: the filter bar takes its own row; the group/sort cluster
       becomes ONE horizontally scrollable strip (never wraps, no visible
       scrollbar). The Select popover is top-layer, so scrolling this box
       can't clip it. */
    .list-toolbar { flex-wrap: wrap; }
    .list-toolbar :global(.task-filter-bar) { flex-basis: 100%; min-width: 0; }
    .sort-cluster {
      flex-wrap: nowrap;
      overflow-x: auto;
      scrollbar-width: none;
      -webkit-overflow-scrolling: touch;
      max-width: 100%;
      min-width: 0;
      padding: 4px;
    }
    .sort-cluster::-webkit-scrollbar { display: none; }
    .sort-cluster > * { flex-shrink: 0; }
    .mini-toggle {
      min-height: var(--tap-min, 40px);
      padding: 6px 12px;
      white-space: nowrap;
      font-size: 11.5px;
    }
    .sort-cluster :global(.sf-select) {
      height: var(--tap-min, 40px);
      max-width: 120px;
    }

    /* Section headers compact to ONE row: the condensed sprint meta keeps
       status + count while the progress bar folds away — the SprintStrip
       above the board carries progress and the ⋯ menu keeps window/goal/
       WIP/scope. Long names ellipsize instead of wrapping. */
    .section-header { min-width: 0; }
    .section-title-wrapper {
      flex: 1;
      flex-wrap: nowrap;
      min-width: 0;
    }
    .section-name {
      font-size: 11px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      min-width: 0;
      flex-shrink: 1;
    }
    .sprint-collapse-glyph,
    .section-emoji,
    .section-count,
    .sprint-badge,
    .sprint-plan-actions { flex-shrink: 0; }
    .sprint-progress { display: none; }

    /* Pager strips: 40px targets, one scrollable row. */
    .group-pager {
      flex-wrap: nowrap;
      overflow-x: auto;
      scrollbar-width: none;
      -webkit-overflow-scrolling: touch;
      padding: 4px 6px;
    }
    .group-pager::-webkit-scrollbar { display: none; }
    .group-pager > * { flex-shrink: 0; }
    .pager-search { width: var(--tap-min, 40px); height: var(--tap-min, 40px); }
    .pager-num,
    .pager-arrow { min-width: var(--tap-min, 40px); height: var(--tap-min, 40px); }
    .pager-unread { height: var(--tap-min, 40px); padding: 0 12px; }
    .pager-meta,
    .pager-loading { font-size: 11px; }

    /* Sub-groups + hints read at phone size. */
    .task-subgroup { margin-left: 4px; padding-left: 6px; }
    /* Sub-headers ("☀️ New 8 [17]") compact to a single ~24px row —
       smaller emoji/count, no wrapping. (Merging section header +
       subheader into one row isn't clean: a sprint section carries
       MULTIPLE status subgroups, so they stay stacked but slim.) */
    .sub-header {
      font-size: 11px;
      flex-wrap: nowrap;
      white-space: nowrap;
      min-height: 24px;
      margin: 4px 0;
    }
    .sub-emoji { font-size: 11px; }
    .sub-name {
      overflow: hidden;
      text-overflow: ellipsis;
      min-width: 0;
    }
    .sub-count { font-size: 9px; }
    .group-empty-hint { font-size: 12px; }

    /* Overlays stay on screen. */
    .sprint-menu { max-width: calc(100vw - 16px); }
  }

  /* ── NARROW-BOARD COLLAPSE (2026-12-18) — LAST in the sheet so it wins
     the cascade. Desktop band (≥768px viewport) where the inspector
     docks and the board column squeezes to ≈290–620px content-box:
     the toolbar WRAPS to a stable 2-row layout (filter owns row 1, the
     group/sort strip scrolls horizontally on row 2) instead of breaking
     into 3 jagged rows. Phones (≤767px) keep their own tested layout —
     these rules never fire there (viewport gate). */
  @container taskdash (max-width: 620px) {
    @media (min-width: 768px) {
      .list-toolbar {
        flex-wrap: wrap;
        row-gap: 4px;
      }
      .list-toolbar :global(.task-filter-bar) {
        flex: 1 1 100%;
        min-width: 0;
        order: -1;
      }
      .list-toolbar .sort-cluster {
        flex-wrap: nowrap;
        overflow-x: auto;
        scrollbar-width: none;
        -webkit-overflow-scrolling: touch;
        max-width: 100%;
        min-width: 0;
        margin-left: 0;
      }
      .list-toolbar .sort-cluster::-webkit-scrollbar { display: none; }
      .list-toolbar .sort-cluster > * { flex-shrink: 0; }
      /* the board-mode span is an empty spacer — drop it when tight */
      .list-toolbar .board-mode { display: none; }
      /* group headers stay ONE row: name ellipsizes instead of stacking
         ("SPRINT DEC 03 / DEC 10" wrapped to 3 lines before) */
      .section-title-wrapper { flex-wrap: nowrap; }
      .section-name {
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
        min-width: 0;
        flex-shrink: 1;
      }
    }
  }
</style>
