/**
 * sidebar-state.svelte.ts — reactive UI state for the sidebar (Svelte 5
 * runes class instances; `export let x = $state()` reassignment does not
 * cross module boundaries, so every piece of mutable UI state lives as a
 * `$state` field on one of these classes and the component consumes the
 * instances).
 *
 * Owns: tree open/accordion state, per-stream "see more" flags, group
 * collapse, stream sort + per-stream topic sort prefs (localStorage), the
 * collapsed-rail flag, the rail hover-flyout state machine and the
 * read-all busy map. Data (streams/topics/DMs) lives in
 * `sidebar-data.svelte.ts`; pure math in `sidebar-groups.ts`.
 */
import type { Stream, Topic } from "$lib/types";
import { getDesktopUiMode, type DesktopUiMode } from "$lib/utils/ui-mode.svelte";
import { getSessionUserId } from "$lib/services/session";
import {
	loadSortPreference,
	type SortConfig,
	sortTopics,
} from "$lib/utils/sorting";
import {
	GROUPS_COLLAPSED_BY_DEFAULT,
	MAX_BACKLOG_VISIBLE,
	MAX_COMPLETED_VISIBLE,
	MAX_VISIBLE_TOPICS,
	STREAM_SORTS,
	sortSidebarTopics,
	type SidebarGroupKey,
	type StreamSortKey,
	type TopicSortKey,
} from "./sidebar-groups";

/** null = the composite Priority default. */
export type StreamSortPref = SortConfig | null;

/** Per-group "see more" caps — the slice size below which a topic row can
 *  hide even inside an EXPANDED group. `undefined` = the group renders
 *  unbounded (no see-more toggle). Kept next to the reveal logic so the
 *  route-sync below lifts exactly the cap that hides the deep-linked row. */
const GROUP_SEE_MORE_CAPS: Record<SidebarGroupKey, number | undefined> = {
	// sprint task lists live in per-sprint subtrees (revealSprintTopic),
	// so the SPRINTS group itself carries no see-more cap
	sprints: undefined,
	// closed sprints render unbounded under their own expander (2026-10-25
	// user ask) — they're hidden by default, so no see-more cap
	"closed-sprints": undefined,
	// lesson assignment lists also live in per-lesson subtrees — no cap
	lessons: undefined,
	backlog: MAX_BACKLOG_VISIBLE,
	topics: MAX_COMPLETED_VISIBLE,
	completed: MAX_COMPLETED_VISIBLE,
	notes: MAX_COMPLETED_VISIBLE,
	cancelled: undefined,
	transcripts: undefined,
};

const STREAM_SORT_PREFS_KEY = "sprintflow.ui.sidebarStreamSorts";

function loadStreamSortPrefs(): Record<string, StreamSortPref> {
	try {
		const raw = localStorage.getItem(STREAM_SORT_PREFS_KEY);
		if (raw) {
			const parsed = JSON.parse(raw);
			if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
				return parsed as Record<string, StreamSortPref>;
			}
		}
	} catch (e) {
		console.warn("Failed to load sidebar stream sort prefs:", e);
	}
	return {};
}

function loadStreamSort(): StreamSortKey {
	try {
		const stored = localStorage.getItem("sprintflow.streamSort") as StreamSortKey | null;
		if (stored && STREAM_SORTS.some((s) => s.key === stored)) return stored;
	} catch {
		/* private mode — default below */
	}
	return "activity";
}

// ── sidebar rail docking (follows the desktop ui-density) ──
const SIDEBAR_COLLAPSED_KEY = "sprintflow.sidebarCollapsed";
const SIDEBAR_COLLAPSED_FOR_KEY = "sprintflow.sidebarCollapsedFor";

function storedSidebarCollapsed(): boolean | null {
	try {
		const raw = localStorage.getItem(SIDEBAR_COLLAPSED_KEY);
		if (raw === "1") return true;
		if (raw === "0") return false;
	} catch {
		/* private mode — default below */
	}
	return null;
}

function storedSidebarCollapsedFor(): string | null {
	try {
		return localStorage.getItem(SIDEBAR_COLLAPSED_FOR_KEY);
	} catch {
		return null;
	}
}

/** Rail default for a density: docked unless expert. */
function sidebarDefaultFor(mode: DesktopUiMode): boolean {
	return mode !== "expert";
}

function loadSidebarCollapsed(): boolean {
	const explicit = storedSidebarCollapsed();
	const mode = getDesktopUiMode();
	if (explicit === null) return sidebarDefaultFor(mode);
	// an explicit toggle is honored only while its mode still applies
	return storedSidebarCollapsedFor() === mode ? explicit : sidebarDefaultFor(mode);
}

function loadSidebarCollapsedFor(): string {
	return storedSidebarCollapsedFor() ?? getDesktopUiMode();
}

// ── sidebar width (desktop, expanded): draggable 264→512, persisted ──
export const SIDEBAR_MIN_WIDTH = 264;
export const SIDEBAR_MAX_WIDTH = 512;
const SIDEBAR_WIDTH_KEY = "sprintflow.sidebarWidth";

function loadSidebarWidth(): number {
	try {
		const raw = Number(localStorage.getItem(SIDEBAR_WIDTH_KEY));
		if (Number.isFinite(raw) && raw > 0) {
			return Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, Math.round(raw)));
		}
	} catch {
		/* private mode — default below */
	}
	return SIDEBAR_MIN_WIDTH;
}

// ── rail hover flyout — JS state machine, NOT CSS :hover ──
// The pure-CSS hover flyout was unusable: the panel sits 6px right of the
// rail, so moving the pointer across the gap dropped `.rail-wrap:hover`,
// which instantly removed pointer-events and the panel faded before the
// cursor could reach it; leaving the rail also killed it with no grace.
// Contract now:
//   • hover the rail → flyout opens (tiny intent delay so drive-by mouse
//     crossings of the 56px strip don't flash a 280px panel)
//   • leave → it LINGERS ~2.5s before fading, and re-entering rail/panel
//     cancels the dismiss — the linger is also what makes the rail→panel
//     gap crossing reliable
//   • click a STREAM chip → jump to that stream AND keep the popout open:
//     the popout switches to that stream's tree (solo-expand) instead of
//     closing — `keepFlyoutOnNav` shields exactly ONE navigation from the
//     path-change closer below. DM/admin chips still close it (direct jump).
//   • expanding to the pinned sidebar stays on the rail-head/rail-user
//     buttons
const FLYOUT_OPEN_DELAY_MS = 150;
const FLYOUT_LINGER_MS = 2500;

/**
 * SidebarUiState — every toggle/flag the sidebar markup reads. One
 * instance per mounted Sidebar.
 */
export class SidebarUiState {
	// ── streams section ──
	searchQuery = $state("");
	filteredStreams = $state<Stream[]>([]);
	showStreamFilter = $state(false);
	showMoreStreams = $state(false);
	showCreateStream = $state(false);

	// ── per-stream tree flags ──
	// "See more" overflow WITHIN an expanded group (backlog/completed caps)
	showMoreCompleted = $state<Record<string, boolean>>({});
	showMoreBacklog = $state<Record<string, boolean>>({});
	// NOTES group overflow (draft note topics)
	showMoreNotes = $state<Record<string, boolean>>({});
	// 💬 TOPICS group overflow (simple chat topics, 2026-11)
	showMoreSimple = $state<Record<string, boolean>>({});
	// Sprints "See more" — PER STREAM (was one shared flag: expanding the
	// archive in one tree expanded it in every other open tree too)
	showAllSprints = $state<Record<string, boolean>>({});

	// ── per-sprint subtrees (2026-10-30) ──
	// Every sprint row (active / planned / closed) expands to its own task
	// list, and each sprint folds its COMPLETED tasks under a caption
	// INSIDE the sprint. All four maps key `${streamId}:${sprintId}` —
	// keyed per STREAM (not global): two open trees must not share state.
	/** Sprint task-list expansion; default = active sprint open, others folded. */
	expandedSprints = $state<Record<string, boolean>>({});
	/** The sprint's folded COMPLETED caption; default folded. */
	sprintDoneOpen = $state<Record<string, boolean>>({});
	/** "See more" beyond MAX_VISIBLE_TOPICS unfinished tasks in one sprint. */
	showMoreSprintTasks = $state<Record<string, boolean>>({});
	/** "See more" beyond MAX_COMPLETED_VISIBLE completed tasks in one sprint. */
	showMoreSprintDone = $state<Record<string, boolean>>({});

	// ── group collapse ──
	collapsedGroups = $state<Record<string, boolean>>({});

	// ── per-stream accordion (F4) ──
	treeUserState = $state<Record<string, boolean>>({});

	// ── stream sort + per-stream topic sort ──
	streamSort = $state<StreamSortKey>(loadStreamSort());
	streamSortPrefs = $state<Record<string, StreamSortPref>>(loadStreamSortPrefs());

	// ── collapsed rail (F5) ──
	// DEFAULT follows the desktop ui-density (Settings → Appearance):
	// compact/minimal dock the sidebar to its rail — more rows on screen is
	// the whole point of those densities — expert keeps the full tree. An
	// explicit toggle always wins and is remembered TOGETHER WITH the mode
	// it was made under (`sidebarCollapsedFor`): switching density re-docks
	// to the new mode's default, toggling inside a mode sticks until the
	// next density switch.
	sidebarCollapsed = $state<boolean>(loadSidebarCollapsed());
	sidebarCollapsedFor = $state<string>(loadSidebarCollapsedFor());

	// ── sidebar width (desktop expanded): the drag handle writes here live;
	//    persistence happens on pointer-up (persistSidebarWidth) ──
	sidebarWidth = $state<number>(loadSidebarWidth());

	resizeSidebar(px: number): void {
		this.sidebarWidth = Math.min(SIDEBAR_MAX_WIDTH, Math.max(SIDEBAR_MIN_WIDTH, Math.round(px)));
	}

	persistSidebarWidth(): void {
		try {
			localStorage.setItem(SIDEBAR_WIDTH_KEY, String(this.sidebarWidth));
		} catch {
			/* private mode — in-memory only */
		}
	}

	resetSidebarWidth(): void {
		this.resizeSidebar(SIDEBAR_MIN_WIDTH);
		this.persistSidebarWidth();
	}

	// ── rail flyout ──
	flyoutOpen = $state(false);
	/** One-shot shield for the path-change flyout closer in Sidebar.svelte:
	 *  a rail STREAM chip navigates AND keeps the popout open (it switches
	 *  to that stream's tree) — the chip sets this before its goto and the
	 *  closer consumes it for that one navigation. */
	keepFlyoutOnNav = $state(false);
	private flyoutOpenTimer: ReturnType<typeof setTimeout> | undefined = undefined;
	private flyoutCloseTimer: ReturnType<typeof setTimeout> | undefined = undefined;

	// ── read-all per stream (2026-10) ──
	readAllBusy = $state<Record<string, boolean>>({});

	// ── inline DM refusal line (no toast system here) ──
	dmError = $state("");

	toggleAllSprints(streamId: string): void {
		this.showAllSprints = { ...this.showAllSprints, [streamId]: !this.showAllSprints[streamId] };
	}

	// ── per-sprint subtree state (2026-10-30) ─────────────────────────────
	// Every sprint row expands to its own task list and folds its completed
	// tasks under a COMPLETED caption INSIDE the sprint.

	/** Sprint task list open? Default: the ACTIVE sprint expands (parity
	 *  with the old always-nested active tasks); planned/closed fold. */
	sprintExpanded(streamId: string, sprintId: string, defaultOpen: boolean): boolean {
		const v = this.expandedSprints[`${streamId}:${sprintId}`];
		return v ?? defaultOpen;
	}

	toggleSprint(streamId: string, sprintId: string, defaultOpen: boolean): void {
		this.expandedSprints = {
			...this.expandedSprints,
			[`${streamId}:${sprintId}`]: !this.sprintExpanded(streamId, sprintId, defaultOpen),
		};
	}

	sprintCompletedOpen(streamId: string, sprintId: string): boolean {
		return this.sprintDoneOpen[`${streamId}:${sprintId}`] ?? false;
	}

	toggleSprintDone(streamId: string, sprintId: string): void {
		this.sprintDoneOpen = {
			...this.sprintDoneOpen,
			[`${streamId}:${sprintId}`]: !this.sprintCompletedOpen(streamId, sprintId),
		};
	}

	toggleMoreSprintTasks(streamId: string, sprintId: string): void {
		const key = `${streamId}:${sprintId}`;
		this.showMoreSprintTasks = { ...this.showMoreSprintTasks, [key]: !this.showMoreSprintTasks[key] };
	}

	toggleMoreSprintDone(streamId: string, sprintId: string): void {
		const key = `${streamId}:${sprintId}`;
		this.showMoreSprintDone = { ...this.showMoreSprintDone, [key]: !this.showMoreSprintDone[key] };
	}

	/** Reveal one row inside a sprint's subtree (route-sync): expand the
	 *  sprint — and its COMPLETED fold when the row is a completed task —
	 *  and lift the see-more cap that would hide it. Idempotent. */
	revealSprintTopic(streamId: string, sprintId: string, index: number, inCompleted = false): void {
		const key = `${streamId}:${sprintId}`;
		if (!this.expandedSprints[key]) this.expandedSprints = { ...this.expandedSprints, [key]: true };
		if (inCompleted) {
			if (!this.sprintDoneOpen[key]) this.sprintDoneOpen = { ...this.sprintDoneOpen, [key]: true };
			if (index >= MAX_COMPLETED_VISIBLE && !this.showMoreSprintDone[key])
				this.showMoreSprintDone = { ...this.showMoreSprintDone, [key]: true };
		} else if (index >= MAX_VISIBLE_TOPICS && !this.showMoreSprintTasks[key]) {
			this.showMoreSprintTasks = { ...this.showMoreSprintTasks, [key]: true };
		}
	}

	groupCollapsed(streamId: string, group: SidebarGroupKey): boolean {
		const v = this.collapsedGroups[`${streamId}:${group}`];
		return v ?? GROUPS_COLLAPSED_BY_DEFAULT.includes(group);
	}

	toggleGroup(streamId: string, group: SidebarGroupKey): void {
		// Materialize the effective value so the first click on a
		// default-collapsed group expands it (undefined == collapsed).
		this.collapsedGroups[`${streamId}:${group}`] = !this.groupCollapsed(streamId, group);
	}

	/** Effective accordion state: the chevron's USER INTENT wins over the
	 *  defaults (active stream + live-call streams open). The defaults are
	 *  passed in because they depend on the component's props/data. */
	treeOpen(streamId: string, isCurrent: boolean, hasLiveCall: boolean): boolean {
		const user = this.treeUserState[streamId];
		if (user !== undefined) return user;
		return isCurrent || hasLiveCall;
	}

	/** Route-wins tree open (deep-link sync): a navigation that lands on a
	 *  topic must SHOW that topic's tree even if the user collapsed it
	 *  earlier this session — the manual intent still wins afterwards (the
	 *  user can collapse again). */
	forceTreeOpen(streamId: string): void {
		if (this.treeUserState[streamId]) return;
		this.treeUserState = { ...this.treeUserState, [streamId]: true };
	}

	/** Reveal one topic row inside a group: expand the group (route wins
	 *  over the default collapse AND a stale manual collapse) and lift the
	 *  group's see-more cap when the row sits beyond the visible slice.
	 *  Idempotent — the route-sync effect re-runs on every data refresh. */
	revealTopicRow(streamId: string, group: SidebarGroupKey, index: number): void {
		this.collapsedGroups[`${streamId}:${group}`] = false;
		const cap = GROUP_SEE_MORE_CAPS[group];
		if (cap !== undefined && index >= cap) {
			switch (group) {
				// sprint rows are revealed via revealSprintTopic (per-sprint
				// keys) — no stream-level flag anymore
				case "sprints":
				case "closed-sprints":
					break;
				case "backlog":
					if (!this.showMoreBacklog[streamId]) this.showMoreBacklog = { ...this.showMoreBacklog, [streamId]: true };
					break;
				case "topics":
					if (!this.showMoreSimple[streamId]) this.showMoreSimple = { ...this.showMoreSimple, [streamId]: true };
					break;
				case "completed":
					if (!this.showMoreCompleted[streamId]) this.showMoreCompleted = { ...this.showMoreCompleted, [streamId]: true };
					break;
				case "notes":
					if (!this.showMoreNotes[streamId]) this.showMoreNotes = { ...this.showMoreNotes, [streamId]: true };
					break;
				default:
					break; // cancelled/transcripts render unbounded
			}
		}
	}

	toggleStreamExpanded(streamId: string, isCurrent: boolean, hasLiveCall: boolean): void {
		this.treeUserState = {
			...this.treeUserState,
			[streamId]: !this.treeOpen(streamId, isCurrent, hasLiveCall),
		};
	}

	/**
	 * Solo-expand (2026-10 user ask): clicking a stream NAME opens that
	 * stream's topic tree and COLLAPSES every other stream's — one open
	 * accordion at a time. Materializes `false` only for trees that are
	 * actually open right now (default-open current/live-call trees
	 * included), so collapsed-by-default streams keep no sticky intent.
	 * `openIds` = the effective open set from the component.
	 */
	soloExpand(streamId: string, openIds: Iterable<string>): void {
		const next: Record<string, boolean> = { ...this.treeUserState, [streamId]: true };
		for (const sid of openIds) {
			if (sid !== streamId) next[sid] = false;
		}
		this.treeUserState = next;
	}

	/** Toggle one tree fully CLOSED (name click on an already-open stream). */
	collapseStream(streamId: string): void {
		this.treeUserState = { ...this.treeUserState, [streamId]: false };
	}

	toggleMoreStreams(): void {
		this.showMoreStreams = !this.showMoreStreams;
	}

	toggleMoreCompleted(streamId: string): void {
		this.showMoreCompleted = {
			...this.showMoreCompleted,
			[streamId]: !this.showMoreCompleted[streamId],
		};
	}

	toggleMoreNotes(streamId: string): void {
		this.showMoreNotes = {
			...this.showMoreNotes,
			[streamId]: !this.showMoreNotes[streamId],
		};
	}

	toggleMoreSimple(streamId: string): void {
		this.showMoreSimple = {
			...this.showMoreSimple,
			[streamId]: !this.showMoreSimple[streamId],
		};
	}

	toggleMoreBacklog(streamId: string): void {
		this.showMoreBacklog = {
			...this.showMoreBacklog,
			[streamId]: !this.showMoreBacklog[streamId],
		};
	}

	setSidebarCollapsed(collapsed: boolean): void {
		this.sidebarCollapsed = collapsed;
		try {
			localStorage.setItem(SIDEBAR_COLLAPSED_KEY, collapsed ? "1" : "0");
			localStorage.setItem(SIDEBAR_COLLAPSED_FOR_KEY, getDesktopUiMode());
		} catch {
			/* private mode — in-memory only */
		}
	}

	/** Re-dock to a density's rail default when the mode CHANGES. An
	 *  explicit toggle made under the NEW mode is honored (its stamp
	 *  matches); see the collapsed-rail field comment. */
	applyUiModeDefault(mode: DesktopUiMode): void {
		if (this.sidebarCollapsedFor === mode) return;
		this.setSidebarCollapsed(sidebarDefaultFor(mode));
	}

	setStreamSort(key: StreamSortKey): void {
		this.streamSort = key;
		localStorage.setItem("sprintflow.streamSort", key);
	}

	// ── per-stream topic sort (rendered inside each expanded stream tree) ──
	// The segmented control is honest about the effective order: while the user
	// has never explicitly sorted a stream, the composite "Hot" order from
	// sortSidebarTopics() is what actually renders (unread → updated →
	// activity), so "Hot" shows as the active segment. `null` pref = the Hot
	// composite for that stream; a
	// SortConfig = the user's explicit choice for THAT stream only.

	/** A stream's own preference; without one, what the sidebar used to share
	 *  with the board (its stored config, or the Priority composite). */
	streamSortPrefFor(streamId: string): StreamSortPref {
		const own = this.streamSortPrefs[streamId];
		if (own !== undefined) return own;
		return localStorage.getItem("topic-sort-preference") === null
			? null
			: loadSortPreference();
	}

	activeTopicSortFor(streamId: string): TopicSortKey {
		const pref = this.streamSortPrefFor(streamId);
		return pref ? (pref.option as TopicSortKey) : "priority";
	}

	streamSortDirVisible(streamId: string): boolean {
		return this.streamSortPrefFor(streamId) !== null;
	}

	/** Sort a stream's topics by THAT stream's preference. */
	applyStreamSort(streamId: string, topics: Topic[]): Topic[] {
		const pref = this.streamSortPrefFor(streamId);
		return pref
			? sortTopics(topics, pref, { userId: getSessionUserId() })
			: sortSidebarTopics(topics);
	}

	private saveStreamSortPrefs(): void {
		try {
			localStorage.setItem(STREAM_SORT_PREFS_KEY, JSON.stringify(this.streamSortPrefs));
		} catch (e) {
			console.warn("Failed to save sidebar stream sort prefs:", e);
		}
	}

	changeSort(streamId: string, option: TopicSortKey): void {
		// "priority" (rendered "Hot") is the sidebar's built-in composite order
		// (unread → last updated → activity → name); picking it clears THIS stream's
		// explicit preference. Any other option is stored per stream and never
		// writes the board's shared key again (that coupling was the binding bug).
		if (option === "priority") {
			this.streamSortPrefs = { ...this.streamSortPrefs, [streamId]: null };
		} else {
			const direction = this.streamSortPrefFor(streamId)?.direction ?? loadSortPreference().direction;
			this.streamSortPrefs = { ...this.streamSortPrefs, [streamId]: { option, direction } };
		}
		this.saveStreamSortPrefs();
	}

	toggleSortDirection(streamId: string): void {
		const pref = this.streamSortPrefFor(streamId);
		if (!pref) return; // the composite priority order has no direction
		this.streamSortPrefs = {
			...this.streamSortPrefs,
			[streamId]: { ...pref, direction: pref.direction === "asc" ? "desc" : "asc" },
		};
		this.saveStreamSortPrefs();
	}

	// ── flyout state machine ──

	private clearFlyoutTimers(): void {
		if (this.flyoutOpenTimer !== undefined) {
			clearTimeout(this.flyoutOpenTimer);
			this.flyoutOpenTimer = undefined;
		}
		if (this.flyoutCloseTimer !== undefined) {
			clearTimeout(this.flyoutCloseTimer);
			this.flyoutCloseTimer = undefined;
		}
	}

	/** Pointer entered the rail: cancel any pending dismiss, then open after a
	 * short intent delay (skipped when already open). */
	scheduleFlyoutOpen(): void {
		this.clearFlyoutTimers();
		if (this.flyoutOpen) return;
		this.flyoutOpenTimer = setTimeout(() => {
			this.flyoutOpenTimer = undefined;
			this.flyoutOpen = true;
		}, FLYOUT_OPEN_DELAY_MS);
	}

	/** Pointer entered the flyout itself: keep it open, cancel pending dismiss
	 * (covers the 6px rail→panel gap crossing). */
	keepFlyoutOpen(): void {
		this.clearFlyoutTimers();
		this.flyoutOpen = true;
	}

	/** Pointer left rail/panel: start the linger countdown. */
	scheduleFlyoutClose(): void {
		this.clearFlyoutTimers();
		this.flyoutCloseTimer = setTimeout(() => {
			this.flyoutCloseTimer = undefined;
			this.flyoutOpen = false;
		}, FLYOUT_LINGER_MS);
	}

	closeFlyoutNow(): void {
		this.clearFlyoutTimers();
		this.flyoutOpen = false;
	}

	/** CLICK on the rail-head logo / user bar → back to the pinned, non-hover
	 * sidebar. Rail CHIPS never come here — they are direct links that jump to
	 * their item and just close the flyout. */
	expandFromRail(): void {
		this.closeFlyoutNow();
		this.setSidebarCollapsed(false);
	}

	/** Flyout item activated → the <a href> does the navigating; this drops the
	 * panel IMMEDIATELY. Capture phase so inner handlers can't swallow it. */
	onFlyoutClickCapture(event: MouseEvent): void {
		const target = event.target as HTMLElement | null;
		if (target?.closest("a[href]")) this.closeFlyoutNow();
	}

	/** Click anywhere outside rail+flyout dismisses instantly — the linger must
	 * never leave a pointer-events panel blocking the app underneath. */
	onWindowPointerDown(event: PointerEvent, rootEl: HTMLElement | null): void {
		if (!this.flyoutOpen) return;
		const target = event.target as HTMLElement | null;
		if (target && rootEl?.contains(target) && target.closest(".rail-wrap")) return;
		this.closeFlyoutNow();
	}

	onWindowKeydown(event: KeyboardEvent): void {
		if (!this.flyoutOpen || event.key !== "Escape") return;
		// Escape inside a flyout form control means "clear that control", not
		// "close the panel" (the filter input handles its own Escape).
		const t = event.target as HTMLElement | null;
		if (
			t &&
			(t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT" || t.isContentEditable)
		) {
			return;
		}
		this.closeFlyoutNow();
	}

	/** Inline refusal line under the DM list — clears itself after 5s. */
	showDmError(message: string): void {
		this.dmError = message;
		setTimeout(() => (this.dmError = ""), 5000);
	}

	setReadAllBusy(streamId: string, busy: boolean): void {
		this.readAllBusy = { ...this.readAllBusy, [streamId]: busy };
	}

	/** Filter the stream list by name/description into filteredStreams. */
	applySearch(query: string, streams: Stream[]): void {
		if (!query.trim()) {
			this.filteredStreams = streams;
			return;
		}
		const q = query.toLowerCase();
		this.filteredStreams = streams.filter(
			(s) =>
				s.name.toLowerCase().includes(q) ||
				(s.description ?? "").toLowerCase().includes(q),
		);
	}
}
