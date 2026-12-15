/**
 * sidebar-data.svelte.ts — the sidebar's data controller.
 *
 * Owns ALL server-shaped reactive state (streams, per-stream topic lists,
 * DM threads, sprint archives, current user, socket presence) plus every
 * operation on it: loading, optimistic pin/mute/read-all patches, unread
 * badge math and the WebSocket event handlers (stream/topic/DM/sprint
 * events on the single omni socket).
 *
 * The component (Sidebar.svelte) creates ONE instance, wires its
 * prop-dependent callbacks through `SidebarDataDeps`, and renders from
 * the instance's `$state` fields. Pure display math lives in
 * `sidebar-groups.ts`; UI toggles in `sidebar-state.svelte.ts`.
 */
import { goto } from "$app/navigation";
import { IS_MOBILE, getApiUrl } from "$lib/api/config";
import { dmsApi, notesApi, streamsApi, topicsApi, bumpSprintCaches, bumpStreamCache } from "$lib/services/api";
import type { DirectMessageThread, SelfNote } from "$lib/services/api";
import { callStore, type LiveCall } from "$lib/services/calls.svelte";
import { dmPolicy } from "$lib/services/dm-policy.svelte";
import { presenceStore } from "$lib/services/presence.svelte";
import { getSessionUser, hydrateSessionUser } from "$lib/services/session";
import { topicListStore } from "$lib/stores/topic-list-store";
import { joinLiveCall } from "$lib/services/call-join";
import type { SprintSummary, Stream, Topic, User } from "$lib/types";
import {
	DM_HOST_STREAM_SLUG,
	activeSidebarTopics,
	cancelledSidebarTopics,
	completedSidebarTopics,
	lessonAssignments,
	lessonSidebarTopics,
	noteTopics,
	payloadIsTask,
	simpleTopics,
	sprintCompletedTopics,
	sprintSidebarTopics,
	transcriptTopics,
	unfiledSidebarTopics,
	type SidebarGroupKey,
	groupParentIds,
} from "./sidebar-groups";
import type { SidebarUiState } from "./sidebar-state.svelte";

export interface SidebarDataDeps {
	/** Live getters/callbacks built in the component (props, page, ui state). */
	currentStreamId: () => string | null;
	/** The topic the user is actively looking at right now (topic page or lobby). */
	activeViewingTopicId: () => string | null;
	/** Per-stream topic sort (composite default vs explicit pref). */
	applyStreamSort: (streamId: string, topics: Topic[]) => Topic[];
	/** Inline DM refusal line (ui state owns the message + auto-clear). */
	showDmError: (message: string) => void;
	/** Search-filter state (stream.updated/deleted mirror into its results). */
	ui: SidebarUiState;
}

/**
 * SidebarData — one instance per mounted Sidebar.
 */
export class SidebarData {
	streams = $state<Stream[]>([]);
	dmThreads = $state<DirectMessageThread[]>([]);
	/** The caller's self-note threads ("Note to self" sections, DM mode). */
	selfNotes = $state<SelfNote[]>([]);
	topicsByStream = $state<Record<string, Topic[]>>({});
	sortedTopicsByStream = $state<Record<string, Topic[]>>({});
	currentUser = $state<User | null>(null);
	loaded = $state(false);
	/** Presence of THIS tab's realtime connection — honest Online/Offline in
	 *  the user bar instead of a hardcoded label (F7). */
	wsOnline = $state(true);
	needsRefetch = $state(false);
	// The stream's full sprint archive (active first) — mockup-09 style sidebar
	// tree. PER STREAM: a single global list made every expanded tree render the
	// CURRENT stream's sprint archive under the wrong stream.
	sprintsByStream = $state<Record<string, SprintSummary[]>>({});

	// ── Unread-only lens (2026-10 — same filter as the board's unread
	// badge): ON = the sidebar tree's topic groups keep only rows the
	// caller has unread messages in. PER STREAM (2026-10 fix): the 🔥
	// toggle lives in each open tree's sort row — one global flag made
	// every expanded stream flip together (states "bound and screwed"),
	// so the lens is keyed by stream id now.
	unreadOnlyByStream = $state<Record<string, boolean>>({});

	/** This stream's unread-only lens state (the 🔥 toggle beside the
	 *  sort combo). */
	streamUnreadOnly(streamId: string): boolean {
		return this.unreadOnlyByStream[streamId] === true;
	}

	/** Flip ONE stream's unread-only lens. Pure client-side: the sidebar
	 *  already holds every topic with live unread counts (WS-maintained),
	 *  so no refetch is needed. */
	toggleSidebarUnread(streamId: string): void {
		this.unreadOnlyByStream[streamId] = !this.unreadOnlyByStream[streamId];
	}

	/** The lens applied to one grouped list (no-op when this stream's lens is off). */
	private lensTopics(streamId: string, list: Topic[]): Topic[] {
		return this.unreadOnlyByStream[streamId] === true
			? list.filter((t) => (t.unread_count ?? 0) > 0 || !!t.has_mention)
			: list;
	}

	/** Prop-dependent callbacks, assigned once at construction. */
	private deps: SidebarDataDeps;

	// streams whose topic lists were fetched at least once (a stream with
	// zero topics is still "loaded" — never refetched on every boot)
	private topicsLoadedStreams = new Set<string>();
	// perf(topic-visit 2026-10-22): a 1400-topic stream walks 14 pages per
	// loadTopics call — and the stream-changed effect + needsRefetch flags +
	// markForRefetch callers can each fire it per visit (the markRead cache
	// bump evicts the api coalescer mid-walk, so overlapping triggers
	// RE-WALK instead of sharing). One walk in flight + one trailing walk
	// per 4s window per stream; the tree stays honest in between via the
	// WS patch handlers (topic.read/updated/deleted).
	private topicsLoadInflight = new Map<string, Promise<void>>();
	private topicsLoadedAt = new Map<string, number>();
	private topicsLoadDirty = new Set<string>();
	private topicsLoadTimers = new Map<string, ReturnType<typeof setTimeout>>();
	private static readonly TOPICS_LOAD_MIN_INTERVAL_MS = 4000;
	/** The omni socket reconnects per topic SPA navigation (the path embeds
	 *  topic:{id}) — a `connected` event this soon after a fresh walk cannot
	 *  have missed anything, so it doesn't schedule a catch-up walk. */
	private static readonly RECONNECT_CATCHUP_MIN_MS = 15_000;
	// sprint fetches in flight per stream (the open-trees effect re-runs often)
	private sprintsInFlight = new Set<string>();
	// cached Sprinty bot user id (resolved once per sidebar mount)
	private sprintyUserId: string | null = null;

	constructor(deps: SidebarDataDeps) {
		this.deps = deps;
	}

	// ── loading ──────────────────────────────────────────────────────────

	async loadCurrentUser(): Promise<void> {
		// perf(2026-09): reuse the session cache instead of a second /api/me —
		// the dashboard layout hydrates the same profile during boot, so this
		// used to duplicate the request on every page load.
		try {
			const stored = getSessionUser();
			// only trust the cache when it actually carries a profile (id + name)
			if (stored?.id && stored?.name) {
				this.currentUser = stored as User;
				return;
			}
			const token = localStorage.getItem("token");
			this.currentUser = token
				? ((await hydrateSessionUser(token)) as User | null)
				: null;
		} catch (e) {
			console.error("Failed to load current user:", e);
			this.currentUser = null;
		}
	}

	async loadStreams(): Promise<void> {
		try {
			this.streams = (await streamsApi.getAll()).filter(
				(s) =>
					s.slug !== DM_HOST_STREAM_SLUG &&
					// archived streams (is_active=false) stay out of the sidebar —
					// they are closed work surfaces, not navigation targets
					s.is_active !== false,
			);

			// perf(2026-10 boot burst): ONLY the currently-open stream's topic
			// list loads eagerly — the old loop fired one GET /topics?stream_id=
			// (10.8 kB each) for EVERY visible stream at boot. Every other tree
			// pulls its list lazily when EXPANDED (the open-trees effect in
			// Sidebar.svelte hooks the same loader into the expand path).
			// DM lifecycle (2026-11): the hidden host stream is filtered OUT of
			// `streams` above — it must not be walked either (opening a DM used
			// to pagination-walk everyone's threads into an invisible tree).
			const currentStreamId = this.deps.currentStreamId();
			if (
				currentStreamId &&
				!this.topicsLoadedStreams.has(currentStreamId) &&
				this.isVisibleStream(currentStreamId)
			) {
				await this.loadTopics(currentStreamId);
			}
		} catch (e) {
			console.error("Failed to load streams:", e);
			this.streams = [];
			this.topicsByStream = {};
		} finally {
			this.loaded = true;
		}
	}

	/** True once this stream's topic tree has been fetched this session (or a
	 *  fetch is in flight) — the "stream changed" + open-trees effects skip
	 *  re-walking cached trees (updates ride the WS patch handlers + the
	 *  needsRefetch path instead). A FAILED walk counts as not-loaded, so
	 *  the next trigger retries it. */
	hasTopics(streamId: string): boolean {
		return (
			this.topicsLoadedStreams.has(streamId) || this.topicsLoadInflight.has(streamId)
		);
	}

	/** True when the sidebar actually renders this stream. The hidden DM
	 *  host stream (and archived streams) are filtered out of `streams` —
	 *  their trees must never be walked (a DM open used to pagination-walk
	 *  everyone's threads into an invisible tree, 2026-10-25). */
	isVisibleStream(streamId: string | null | undefined): boolean {
		if (!streamId) return false;
		return this.streams.some((s) => s.id === streamId);
	}

	async loadTopics(streamId: string): Promise<void> {
		const inflight = this.topicsLoadInflight.get(streamId);
		if (inflight) {
			// a trigger landed mid-walk — honor it with ONE trailing refresh
			this.topicsLoadDirty.add(streamId);
			return inflight;
		}
		const elapsed = Date.now() - (this.topicsLoadedAt.get(streamId) ?? 0);
		if (elapsed < SidebarData.TOPICS_LOAD_MIN_INTERVAL_MS) {
			// inside the freshness window: mark dirty + one trailing walk
			this.topicsLoadDirty.add(streamId);
			if (!this.topicsLoadTimers.has(streamId)) {
				const wait = SidebarData.TOPICS_LOAD_MIN_INTERVAL_MS - elapsed;
				this.topicsLoadTimers.set(
					streamId,
					setTimeout(() => {
						this.topicsLoadTimers.delete(streamId);
						if (this.topicsLoadDirty.delete(streamId)) void this.loadTopics(streamId);
					}, wait),
				);
			}
			return Promise.resolve();
		}
		const promise = (async () => {
			await this.doLoadTopics(streamId);
		})().finally(() => {
			this.topicsLoadInflight.delete(streamId);
			this.topicsLoadedAt.set(streamId, Date.now());
			// a trigger landed during the walk — one trailing refresh honors it
			if (this.topicsLoadDirty.delete(streamId)) void this.loadTopics(streamId);
		});
		this.topicsLoadInflight.set(streamId, promise);
		return promise;
	}

	private async doLoadTopics(streamId: string): Promise<void> {
		try {
			// Transcript docs ride along (opt-in variant) so the TRANSCRIPTS
			// group can list them; every TASK group filters them back out
			// (isNonTaskTopic) — the board and the task rollups never see them.
			// Draft NOTE topics ride along the same way (includeNotes) for the
			// tree's NOTES group — the board never sees them either. Simple
			// chat topics ride along too (includeSimple, Stream Options
			// 2026-11) for the tree's 💬 TOPICS group — same single coalesced
			// call, never a second request (boot-budget rule).
			const fetchStartedAt = Date.now();
			const fetched = await topicsApi.getAll(streamId, {
				includeTranscripts: true,
				includeNotes: true,
				includeSimple: true,
			});
			// A refetch can race a mutation: the response may be an older
			// snapshot than what the topic.updated WS handler already applied
			// (stale coalesced cache, in-flight fetch started before the
			// PATCH committed). Never roll a row back to an older updated_at —
			// keep the fresher in-memory copy. This is what made sidebar
			// progress badges "only update after two clicks".
			const prev = this.topicsByStream[streamId];
			const topics = prev?.length
				? fetched.map((t) => {
						const old = prev.find((p) => p.id === t.id);
						if (!old) return t;
						// Unread state is event-fed locally: a fetch snapshot that
						// started before the latest local unread mutation loses.
						const local = (old as Topic & { __unreadAt?: number }).__unreadAt;
						const unread = local && local > fetchStartedAt
							? { unread_count: old.unread_count, has_mention: old.has_mention }
							: {};
						const newer =
							String(old.updated_at ?? "") > String(t.updated_at ?? "") ? old : t;
						return { ...newer, ...unread };
					})
				: fetched;
			this.topicsLoadedStreams.add(streamId);
			this.topicsByStream[streamId] = topics;
			this.sortedTopicsByStream[streamId] = this.deps.applyStreamSort(streamId, topics);
		} catch (e) {
			console.error("Failed to load topics:", e);
			this.topicsByStream[streamId] = [];
			this.sortedTopicsByStream[streamId] = [];
		}
	}

	// One DM walk in flight + one trailing refresh (the loadTopics pattern):
	// every trigger (boot, dm.created, dm.hidden, the 400ms dm.message
	// debounce, sf-dm-list-changed) shares ONE request, and a trigger
	// landing mid-walk is honored by exactly one more. Without this, two
	// overlapping loadDms could land out of order and the OLDER snapshot
	// would win.
	private dmsLoadInflight: Promise<void> | null = null;
	private dmsLoadDirty = false;

	async loadDms(): Promise<void> {
		if (this.dmsLoadInflight) {
			this.dmsLoadDirty = true;
			return this.dmsLoadInflight;
		}
		const run = (async () => {
			// Watermark base (see patchDm): a snapshot whose server SELECT
			// happened before a local unread mutation must not roll that
			// badge back. The WS `dm.message` handler patches +1 instantly;
			// the debounced refetch races it (its snapshot may predate the
			// message) and used to silently WIPE the fresh badge.
			const fetchStartedAt = Date.now();
			try {
				const res = await dmsApi.list();
				this.dmThreads = res.items.map((incoming) => {
					const local = this.dmThreads.find((d) => d.topic_id === incoming.topic_id);
					if (!local) return incoming;
					const localAt = (local as DirectMessageThread & { __unreadAt?: number }).__unreadAt;
					return localAt && localAt > fetchStartedAt
						? { ...incoming, unread_count: local.unread_count, has_mention: local.has_mention }
						: incoming;
				});
				// the list carries the caller's policy — learn it from this request
				// instead of a second round trip (see dm-policy.svelte.ts)
				dmPolicy.apply(res.policy);
			} catch (e) {
				// KEEP the current rows: one transient failure (network blip,
				// 401 refresh) must not wipe the section — and every unread
				// badge with it — until the next successful load.
				console.error("Failed to load direct messages:", e);
			}
		})();
		this.dmsLoadInflight = run.finally(() => {
			this.dmsLoadInflight = null;
			// a trigger landed during the walk — one trailing refresh honors it
			if (this.dmsLoadDirty) {
				this.dmsLoadDirty = false;
				void this.loadDms();
			}
		});
		return this.dmsLoadInflight;
	}

	async loadSelfNotes(): Promise<void> {
		try {
			this.selfNotes = await notesApi.listSelf();
		} catch (e) {
			console.error("Failed to load self-notes:", e);
			this.selfNotes = [];
		}
	}

	/** "Note to Self" — add one more private note thread, then open it. */
	async createSelfNote(subject?: string): Promise<void> {
		try {
			const created = await notesApi.createSelf(subject);
			await this.loadSelfNotes();
			await goto(`/streams/${created.stream_id}/topics/${created.topic_id}`);
		} catch (e: any) {
			console.error("Failed to create the self-note:", e);
			this.deps.showDmError(e?.message || "Could not create the note.");
		}
	}

	// Every OPEN tree (the active stream, a manually expanded chevron, a
	// live-call stream) gets its own sprint archive; opening a tree later picks
	// it up reactively. Cached per stream — WS sprint events refetch the
	// affected stream explicitly.
	async loadSprints(streamId: string): Promise<void> {
		if (this.sprintsInFlight.has(streamId)) return;
		this.sprintsInFlight.add(streamId);
		try {
			const list = await topicsApi.listSprints(streamId);
			this.sprintsByStream = { ...this.sprintsByStream, [streamId]: list };
		} catch (e) {
			console.error("Failed to load sprints:", e);
			this.sprintsByStream = { ...this.sprintsByStream, [streamId]: [] };
		} finally {
			this.sprintsInFlight.delete(streamId);
		}
	}

	// ── DM actions ───────────────────────────────────────────────────────

	async startDmFromBot(): Promise<void> {
		try {
			// an existing Sprinty thread just opens it — no new DM churn
			const existing = this.dmThreads.find((d) => d.is_bot);
			if (existing) {
				await this.loadDms();
				goto(`/streams/${existing.stream_id}/topics/${existing.topic_id}`);
				return;
			}
			if (!this.sprintyUserId) {
				const token = localStorage.getItem("token");
				const res = await fetch(IS_MOBILE ? getApiUrl("/bots") : "/api/bots", {
					headers: token ? { Authorization: `Bearer ${token}` } : {},
				});
				if (res.ok) {
					const data = await res.json();
					this.sprintyUserId =
						data.bots?.find((b: { key?: string }) => b.key === "sprinty")?.user_id ??
						data.bots?.[0]?.user_id ??
						null;
				}
			}
			if (this.sprintyUserId) await this.startDm(this.sprintyUserId);
		} catch (e) {
			console.error("Failed to start Sprinty DM:", e);
		}
	}

	async startDm(otherUserId: string): Promise<void> {
		try {
			const result = await dmsApi.open(otherUserId);
			await this.loadDms();
			goto(`/streams/${result.stream_id}/topics/${result.topic_id}`);
		} catch (e: any) {
			console.error("Failed to open DM:", e);
			// a 403 is a policy refusal — show WHY (the server's reason) and
			// re-read the policy so the affordances disappear with it
			if (e?.status === 403) {
				this.deps.showDmError(e.message || "Direct messages are disabled.");
				void dmPolicy.refresh();
			} else {
				this.deps.showDmError(e?.message || "Failed to open direct message");
			}
		}
	}

	// ── topic/DM patching ────────────────────────────────────────────────

	// ── Hot-sort interaction hold (2026-10) ──
	// Re-sorting the moment a topic changes yanks rows out from under the
	// cursor ("clicked progress → the row jumped to the top and I lost
	// track"). Local unread/progress mutations still update DATA instantly,
	// but the ORDER freezes while the user interacts and re-applies once,
	// animated, after the hold lapses. Any click anywhere refreshes the
	// hold (Sidebar.svelte document listener).
	private sortHoldUntil = 0;
	private sortHoldTimer: ReturnType<typeof setTimeout> | null = null;

	holdSort(ms = 2500): void {
		this.sortHoldUntil = Date.now() + ms;
		if (this.sortHoldTimer) clearTimeout(this.sortHoldTimer);
		this.sortHoldTimer = setTimeout(() => {
			this.sortHoldTimer = null;
			// one animated re-sort when the interaction window closes
			for (const sid of Object.keys(this.sortedTopicsByStream)) this.resortStream(sid);
		}, ms + 60);
	}

	/** Apply the stream sort, or — while the interaction hold is active —
	 *  keep the CURRENT displayed order (data is already fresh). */
	private applySorted(streamId: string, next: Topic[]): void {
		if (Date.now() < this.sortHoldUntil && this.sortedTopicsByStream[streamId]) {
			const rank = new Map(this.sortedTopicsByStream[streamId].map((t, i) => [t.id, i]));
			next = [...next].sort(
				(a, b) => (rank.get(a.id) ?? Number.MAX_SAFE_INTEGER) - (rank.get(b.id) ?? Number.MAX_SAFE_INTEGER),
			);
		} else {
			next = this.deps.applyStreamSort(streamId, next);
		}
		this.sortedTopicsByStream[streamId] = next;
	}

	patchTopic(streamId: string, topicId: string, patch: Partial<Topic>): void {
		const list = this.topicsByStream[streamId];
		if (!list) return;
		const index = list.findIndex((t) => t.id === topicId);
		if (index < 0) return;
		const before = list[index];
		const next = [...list];
		// Local unread mutations carry a watermark: a loadTopics fetch that
		// STARTED before this moment must not roll the badge back to its
		// (older) snapshot — the "cleared unread reappears" bug class.
		const stamp =
			patch.unread_count !== undefined || patch.has_mention !== undefined
				? { __unreadAt: Date.now() } as Partial<Topic>
				: {};
		next[index] = { ...next[index], ...patch, ...stamp };
		this.topicsByStream[streamId] = next;
		this.applySorted(streamId, next);
		void before; // stream ROW badge recomputes from the live list (streamBadgeUnread)
	}

	patchDm(topicId: string, patch: Partial<DirectMessageThread>): void {
		// Local unread mutations carry a watermark (SAME contract as patchTopic):
		// a loadDms snapshot that STARTED before this moment must not roll the
		// badge back to its older count — the "DM unread count sometimes does
		// not show" bug was exactly this rollback (the debounced authoritative
		// refetch overwrote the live +1 with an older snapshot).
		const stamp =
			patch.unread_count !== undefined || patch.has_mention !== undefined
				? ({ __unreadAt: Date.now() } as Partial<DirectMessageThread>)
				: {};
		this.dmThreads = this.dmThreads.map((d) =>
			d.topic_id === topicId ? { ...d, ...patch, ...stamp } : d,
		);
	}

	/** Clear the unread badge wherever this topic is loaded (open = read). */
	clearUnread(topicId: string): void {
		for (const streamId of Object.keys(this.topicsByStream)) {
			const topic = this.topicsByStream[streamId]?.find((t) => t.id === topicId);
			if (topic && ((topic.unread_count ?? 0) > 0 || topic.has_mention)) {
				this.patchTopic(streamId, topicId, { unread_count: 0, has_mention: false });
			}
		}
		// DM rows live outside the stream topic lists
		const dm = this.dmThreads.find((d) => d.topic_id === topicId);
		if (dm && ((dm.unread_count ?? 0) > 0 || dm.has_mention)) {
			this.patchDm(topicId, { unread_count: 0, has_mention: false });
		}
	}

	lobbyTopic(streamId: string): Topic | null {
		return this.topicsByStream[streamId]?.find((t) => t.topic_type === "lobby") ?? null;
	}

	/** A sprint scope doc's unread (the badge ON the sprint rows, 2026-11
	 *  user ask — sprint topics never showed unread). The doc is a real
	 *  chat thread (`topic_type: "doc"`) that rides the stream's loaded
	 *  topic list, already decorated with the same unread rollup as every
	 *  row and kept live by the WS handlers above — so this lookup is
	 *  reactive through `topicsByStream` with zero extra requests. */
	docUnreadFor(streamId: string, docTopicId: string | undefined): { count: number; mention: boolean } {
		if (!docTopicId) return { count: 0, mention: false };
		const doc = this.topicsByStream[streamId]?.find((t) => t.id === docTopicId);
		return { count: doc?.unread_count ?? 0, mention: !!doc?.has_mention };
	}

	/** Re-run the per-stream sort after a preference change. */
	resortStream(streamId: string): void {
		if (this.topicsByStream[streamId]) {
			this.sortedTopicsByStream[streamId] = this.deps.applyStreamSort(
				streamId,
				this.topicsByStream[streamId],
			);
		}
	}

	// ── unread badges (F0 room-list parity in the sidebar) ───────────────
	// `message.created` arrives for the open stream AND every subscribed
	// stream on the single omni socket (see omni-path.ts). The same event is
	// published to topic:{id} AND stream:{id} — dedupe by message id.
	private recentBadgeMessageIds = new Set<string>();
	private static readonly BADGE_DEDUPE_LIMIT = 300;

	private rememberBadgeMessage(messageId: string | undefined): boolean {
		if (!messageId) return true; // no id → cannot dedupe, treat as new
		if (this.recentBadgeMessageIds.has(messageId)) return false;
		this.recentBadgeMessageIds.add(messageId);
		if (this.recentBadgeMessageIds.size > SidebarData.BADGE_DEDUPE_LIMIT) {
			let drop = this.recentBadgeMessageIds.size - SidebarData.BADGE_DEDUPE_LIMIT + 50;
			for (const id of this.recentBadgeMessageIds) {
				if (drop-- <= 0) break;
				this.recentBadgeMessageIds.delete(id);
			}
		}
		return true;
	}

	private currentUserId(): string | null {
		try {
			const raw = localStorage.getItem("user");
			if (!raw) return null;
			return JSON.parse(raw)?.id ?? null;
		} catch {
			return null;
		}
	}

	// Mirrors the backend read-state heuristic: unread content containing
	// "@<username>" or "@<name>" raises the mention flag.
	private contentMentionsMe(content: string | undefined): boolean {
		if (!content) return false;
		const needles = [this.currentUser?.username, this.currentUser?.name]
			.filter((n): n is string => Boolean(n))
			.map((n) => `@${n}`.toLowerCase());
		if (needles.length === 0) return false;
		const lowered = content.toLowerCase();
		return needles.some((n) => lowered.includes(n));
	}

	handleBadgeMessageCreated(data: any): void {
		if (!data?.topic_id) return;
		if (!this.rememberBadgeMessage(data.message_id ?? data.message?.id)) return;

		// My own messages never raise my badges.
		const me = this.currentUserId();
		if (me && data.sender_id === me) return;

		// Resolve the stream list holding this topic (the event usually
		// carries stream_id; fall back to scanning loaded lists).
		let streamId: string | null = data.stream_id ?? null;
		if (!streamId) {
			for (const sid of Object.keys(this.topicsByStream)) {
				if (this.topicsByStream[sid]?.some((t) => t.id === data.topic_id)) {
					streamId = sid;
					break;
				}
			}
		}
		if (!streamId) return;

		// Actively looking at this exact topic, tab visible → the topic page /
		// lobby marks it read; mirror that instead of counting.
		if (
			data.topic_id === this.deps.activeViewingTopicId() &&
			typeof document !== "undefined" &&
			document.visibilityState === "visible"
		) {
			this.patchTopic(streamId, data.topic_id, { unread_count: 0, has_mention: false });
			return;
		}

		const topic = this.topicsByStream[streamId]?.find((t) => t.id === data.topic_id);
		if (!topic) {
			// Topics not loaded → bump the server-side stream rollup so the row
			// badge still moves (stream overhaul: per-stream unread counts).
			this.bumpStreamCounters(streamId, { unread: 1 });
			return;
		}
		this.patchTopic(streamId, data.topic_id, {
			unread_count: (topic.unread_count ?? 0) + 1,
			has_mention: (topic.has_mention ?? false) || this.contentMentionsMe(data.content),
		});
	}

	// ── pin / mute / read-all ────────────────────────────────────────────

	// ── per-user sidebar pins (stream overhaul) ─────────────────────────────
	async toggleStreamPin(streamId: string): Promise<void> {
		const stream = this.streams.find((s) => s.id === streamId);
		if (!stream) return;
		const next = !stream.is_pinned;
		stream.is_pinned = next; // optimistic
		const ok = next
			? await streamsApi.pinStream(streamId)
			: await streamsApi.unpinStream(streamId);
		if (!ok) stream.is_pinned = !next; // revert on failure
	}

	streamPinTitle(streamId: string): string {
		const stream = this.streams.find((s) => s.id === streamId);
		return stream?.is_pinned ? "Unpin from sidebar" : "Pin to sidebar";
	}

	// ── personal stream mute (2026-10) ──────────────────────────────────────
	// Muting HIDES a stream from THIS user's sidebar (personal — never global,
	// never an access change). The stream stays searchable: with the filter
	// open, muted streams match by name/description and carry the unmute
	// control, so nothing is ever lost — it is just out of the way.

	// This tab's own toggles make the personal-channel echo events redundant
	// (the optimistic state already IS the server state) — and a slow-delivered
	// echo must never override a NEWER local action (mute → unmute within the
	// delivery lag would otherwise flip the row back). 1.5s of suppression.
	private localMuteToggleAt = new Map<string, number>();
	private static readonly MUTE_ECHO_SUPPRESS_MS = 1500;

	noteLocalMuteToggle(streamId: string): void {
		this.localMuteToggleAt.set(streamId, Date.now());
	}

	muteEchoIsSuppressed(streamId: string): boolean {
		const at = this.localMuteToggleAt.get(streamId);
		return at !== undefined && Date.now() - at < SidebarData.MUTE_ECHO_SUPPRESS_MS;
	}

	async toggleStreamMute(streamId: string): Promise<void> {
		const stream = this.streams.find((s) => s.id === streamId);
		if (!stream) return;
		const next = !stream.is_muted;
		stream.is_muted = next; // optimistic (row drops out of the plain list at once)
		this.noteLocalMuteToggle(streamId);
		const ok = next
			? await streamsApi.muteStream(streamId)
			: await streamsApi.unmuteStream(streamId);
		if (!ok) {
			stream.is_muted = !next; // revert on failure
			this.noteLocalMuteToggle(streamId);
		}
	}

	streamMuteTitle(streamId: string): string {
		const stream = this.streams.find((s) => s.id === streamId);
		return stream?.is_muted
			? "Unmute — show in my sidebar again"
			: "Mute — hide from my sidebar (still searchable)";
	}

	/** Stream-level unread rollup for the collapsed rail: sum of loaded topic
	 * unread counts (+ mention flag). Streams whose topics are not loaded carry
	 * no unread badge — never a fake number.
	 * The LOBBY counts (2026-10 user request): opening the lobby marks its
	 * topic read (StreamLobby → markRead) and stream Read-all advances it,
	 * so lobby unread always clears — counting it no longer badges a stream
	 * forever. TRANSCRIPTS stay skipped: call artifacts with no mark-read
	 * path at all (backend NON_READ_TOPIC_TYPES) — they would never clear. */
	streamUnread(streamId: string): { count: number; mention: boolean } {
		let count = 0;
		let mention = false;
		for (const t of this.topicsByStream[streamId] ?? []) {
			if (t.topic_type === "transcript") continue;
			const n = t.unread_count ?? 0;
			if (n > 0) {
				count += n;
				if (t.has_mention) mention = true;
			}
		}
		return { count, mention };
	}

	/** Stream ROW badges (stream overhaul): unread messages + open tasks.
	 * Loaded topic lists are live-accurate (WS-updated); the server rollup
	 * (`unread_count` / `incomplete_task_count`) covers streams whose topics
	 * were never fetched — the badge is never a stale topic total again. */
	streamBadgeUnread(streamId: string): { count: number; mention: boolean } {
		if (this.topicsByStream[streamId]) return this.streamUnread(streamId);
		const s = this.streams.find((st) => st.id === streamId);
		return { count: s?.unread_count ?? 0, mention: false };
	}

	streamOpenTasks(streamId: string): number {
		const list = this.topicsByStream[streamId];
		if (list) return activeSidebarTopics(list).length;
		const s = this.streams.find((st) => st.id === streamId);
		return s?.incomplete_task_count ?? 0;
	}

	/** Nudge a stream's server-side rollup counters (loaded lists recompute
	 * from their topics instead — this is only for unloaded streams). */
	bumpStreamCounters(
		streamId: string | null | undefined,
		patch: { unread?: number; tasks?: number },
	): void {
		if (!streamId || this.topicsByStream[streamId]) return;
		const stream = this.streams.find((st) => st.id === streamId);
		if (!stream) return;
		if (patch.unread) {
			stream.unread_count = Math.max(0, (stream.unread_count ?? 0) + patch.unread);
		}
		if (patch.tasks) {
			stream.incomplete_task_count = Math.max(
				0,
				(stream.incomplete_task_count ?? 0) + patch.tasks,
			);
		}
	}

	/** Read-all: clear every local badge for a stream (optimistic — the server
	 * also broadcasts `stream.read_all` to OTHER tabs, which mirrors here). */
	clearStreamUnreadLocally(streamId: string): void {
		const list = this.topicsByStream[streamId];
		if (list) {
			const stamp = Date.now();
			this.topicsByStream[streamId] = list.map((t) =>
				(t.unread_count ?? 0) > 0 || t.has_mention
					? ({ ...t, unread_count: 0, has_mention: false, __unreadAt: stamp } as Topic)
					: t,
			);
			this.sortedTopicsByStream[streamId] = this.deps.applyStreamSort(streamId, this.topicsByStream[streamId]);
		}
		// unloaded streams carry the server rollup on the stream row itself
		const stream = this.streams.find((s) => s.id === streamId);
		if (stream && (stream.unread_count ?? 0) > 0) {
			stream.unread_count = 0;
		}
	}

	// ── live calls (sidebar discoverability) ─────────────────────────────
	// "Where are meetings happening?" must answer from the sidebar alone:
	// stream rows carry a joinable live badge (lobby + topic calls), the
	// collapsed rail keeps its live dot, and topic/DM rows show a mode-aware
	// glyph. All of them include the room THIS tab is on (callStore's my-view
	// list drops it — the store's allKnown list re-adds it).

	/** A stream with a live topic call auto-expands its topic tree so every
	 * member sees the blinking call icon on the related topic row (collapses
	 * again when the call ends — reactive via callStore.liveCalls).
	 * ⚠️ Must NOT depend on the stream's topic list being loaded: lazy
	 * sidebar trees (perf 2026-10) only fetch on expand, and the auto-open
	 * has to answer BEFORE that first fetch. `callStore.streamLiveCalls` is
	 * keyed by the call payload's stream binding, so it answers for any
	 * stream; the topic scan stays as the payload-less fallback. */
	streamHasLiveCall(streamId: string): boolean {
		if (callStore.streamLiveCalls(streamId).some((c) => !!c.topicId)) return true;
		return (this.topicsByStream[streamId] ?? []).some((t) => callStore.isTopicCallLive(t.id));
	}

	/** Live calls in a stream (topics first, lobby last, own room included). */
	streamLiveCalls(streamId: string): LiveCall[] {
		return callStore.streamLiveCalls(streamId);
	}

	/** One click from any page → in the meeting (joinLiveCall navigates). */
	joinStreamLiveCall(streamId: string): void {
		const call = this.streamLiveCalls(streamId)[0];
		if (call) void joinLiveCall(call);
	}

	// ── sprint archive accessors ─────────────────────────────────────────

	streamSprints(streamId: string): SprintSummary[] {
		return this.sprintsByStream[streamId] ?? [];
	}

	activeSprintFor(streamId: string): SprintSummary | null {
		return this.streamSprints(streamId).find((s) => s.status === "active") ?? null;
	}

	// ── grouped topic lists (pure helpers over the loaded lists) ─────────

	sidebarTopicsFor(streamId: string): Topic[] {
		return this.sortedTopicsByStream[streamId] ?? [];
	}

	activeSidebarTopicsFor(streamId: string): Topic[] {
		return activeSidebarTopics(this.sortedTopicsByStream[streamId]);
	}

	cancelledSidebarTopicsFor(streamId: string): Topic[] {
		return this.lensTopics(streamId, cancelledSidebarTopics(this.sortedTopicsByStream[streamId]));
	}

	completedSidebarTopicsFor(streamId: string): Topic[] {
		// 2026-10-30: a sprint's completed tasks fold INSIDE their sprint —
		// the stream-level COMPLETED group keeps only non-sprint work.
		const known = new Set(this.streamSprints(streamId).map((s) => s.sprint_id));
		return this.lensTopics(
			streamId,
			completedSidebarTopics(this.sortedTopicsByStream[streamId]).filter(
				(t) => !t.sprint_id || !known.has(t.sprint_id),
			),
		);
	}

	/** ONE sprint's unfinished tasks — the sprint row's expandable list
	 *  (2026-10-30: planned/closed sprints expand too, not just the active
	 *  one). Lens-aware so the unread-only view filters the subtree too. */
	sprintTasksFor(streamId: string, sprintId: string): Topic[] {
		return this.lensTopics(
			streamId,
			sprintSidebarTopics(this.sortedTopicsByStream[streamId], sprintId),
		);
	}

	/** ONE sprint's completed tasks — the folded COMPLETED subtree inside
	 *  it (never in the stream-level COMPLETED group). */
	sprintCompletedFor(streamId: string, sprintId: string): Topic[] {
		return this.lensTopics(
			streamId,
			sprintCompletedTopics(this.sortedTopicsByStream[streamId], sprintId),
		);
	}

	/** LESSONS / GROUPS — topics that act as group containers. Universal
	 *  (2026-12-07): #lesson-tagged topics PLUS any topic referenced as a
	 *  parent — grouping is not classroom-only. Reads the already-loaded
	 *  topic list — zero extra requests (the docUnread pattern). */
	groupParentsFor(streamId: string): Topic[] {
		const source = this.topicsByStream[streamId] ?? [];
		const ids = groupParentIds(source, lessonSidebarTopics(source).map((l) => l.id));
		const byId = new Map(source.map((t) => [t.id, t] as const));
		return ids.map((id) => byId.get(id)).filter((t): t is Topic => !!t);
	}

	/** ONE lesson's assignments — its children by parent_topic_id.
	 *  EXCLUSIVE containers (2026-12-07 user mandate): an item appears in
	 *  exactly ONE place — if it is in a sprint it renders in SPRINTS
	 *  (nested under its parent there when the parent is too), never
	 *  duplicated under the group. Only sprint-less assignments stay here. */
	lessonAssignmentsFor(streamId: string, lessonId: string): Topic[] {
		return lessonAssignments(this.topicsByStream[streamId], lessonId).filter(
			(t) => !t.sprint_id,
		);
	}

	backlogSidebarTopicsFor(streamId: string): Topic[] {
		// Grouping is EXCLUSIVE (2026-12-07 user mandate): a topic filed
		// under a group shows ONLY under that group — the flat list
		// carries unfiled topics only. The exclusion set = ALL group
		// parents (tagged lessons + referenced parents), so this holds on
		// every edition, not just classroom.
		// ⚠ The raw list, NOT sortedTopicsByStream (2026-12-08): it mirrors
		// the server walk order (created_at DESC — newest first) and the
		// tree renders only its first MAX_BACKLOG_VISIBLE rows. Sorting it
		// here would bury freshly created tasks under every unread row
		// (Hot order) — see applyTopicUpdate's head-insert for the live
		// counterpart of this invariant.
		const parentIds = this.groupParentsFor(streamId).map((g) => g.id);
		return this.lensTopics(
			streamId,
			unfiledSidebarTopics(this.topicsByStream[streamId], parentIds),
		);
	}

	transcriptTopicsFor(streamId: string): Topic[] {
		return this.lensTopics(streamId, transcriptTopics(this.topicsByStream[streamId]));
	}

	/** Draft note topics of one stream — the tree's NOTES group. */
	noteTopicsFor(streamId: string): Topic[] {
		return this.lensTopics(streamId, noteTopics(this.sortedTopicsByStream[streamId]));
	}

	/** Simple (non-task chat) topics of one stream — the tree's 💬 TOPICS
	 *  group (Stream Options 2026-11). */
	simpleTopicsFor(streamId: string): Topic[] {
		return this.lensTopics(streamId, simpleTopics(this.sortedTopicsByStream[streamId]));
	}

	/** Which sidebar group holds a topic (and at what index) — the route-sync
	 *  reveal in the component expands exactly what hides the deep-linked
	 *  row. Reads the grouped lists reactively, so a caller's effect re-runs
	 *  when the stream's topics land. Sprint topics of a NON-active sprint
	 *  live in the sprint's own expandable subtree (2026-10-30), so they
	 *  locate too — with `sprintId` set and the caller revealing through
	 *  `ui.revealSprintTopic` (which also opens the COMPLETED fold when
	 *  `inCompleted`). */
	locateTopicInGroups(
		streamId: string,
		topicId: string,
	): { group: SidebarGroupKey; index: number; sprintId?: string; inCompleted?: boolean } | null {
		const activeId = this.activeSprintFor(streamId)?.sprint_id;
	/** One locate probe: [group, list, sprintId?, inCompleted?] — sprint
	 *  probes carry their sprint key so the caller reveals the right subtree. */
	type LocateCheck = readonly [SidebarGroupKey, () => Topic[], string?, boolean?];
	const checks: LocateCheck[] = [
			// the ACTIVE sprint's list first (its rows render expanded)
			...(activeId
				? [["sprints", () => this.sprintTasksFor(streamId, activeId), activeId, false] as const]
				: []),
			// every other sprint's own subtree (planned/closed)
			...this.streamSprints(streamId)
				.filter((s) => s.sprint_id !== activeId)
				.map(
					(s) =>
						[
							"sprints",
							() => this.sprintTasksFor(streamId, s.sprint_id),
							s.sprint_id,
							false,
						] as const,
				),
			// each sprint's folded COMPLETED subtree
			...this.streamSprints(streamId).map(
				(s) =>
					[
						"sprints",
						() => this.sprintCompletedFor(streamId, s.sprint_id),
						s.sprint_id,
						true,
					] as const,
			),
			["backlog", () => this.backlogSidebarTopicsFor(streamId)],
			["topics", () => this.simpleTopicsFor(streamId)],
			["completed", () => this.completedSidebarTopicsFor(streamId)],
			["notes", () => this.noteTopicsFor(streamId)],
			["cancelled", () => this.cancelledSidebarTopicsFor(streamId)],
			["transcripts", () => this.transcriptTopicsFor(streamId)],
		];
		for (const [group, list, sprintId, inCompleted] of checks) {
			const index = list().findIndex((t) => t.id === topicId);
			if (index >= 0) return sprintId ? { group, index, sprintId, inCompleted } : { group, index };
		}
		return null;
	}

	// ── WebSocket listeners (registered once per sidebar mount) ──────────

	async setupWebSocketListeners(): Promise<void> {
		const { wsService } = await import("$lib/services/websocket");

		console.log("[Sidebar] Setting up WebSocket listeners");
		this.wsOnline = wsService.isConnected();

		// User presence (Online / Away / Offline): start idle detection +
		// presence.updated listeners and hydrate the boot snapshot.
		presenceStore.start();
		void presenceStore.hydrate();

		// ── listeners ──────────────────────────────────────────────────────

		// Listen for new streams — refetch the stream list (cheap, infrequent)
		wsService.on("stream.created", (data) => {
			console.log("[Sidebar] Received stream.created:", data);
			// ⚠️ bump BEFORE the refetch (2026-12 user report: "stream creations
			// are not shown in realtime"). The creator's tab navigates to the new
			// stream the moment the POST returns, and that page boot fires its own
			// GET /api/streams — so when `stream.created` lands a few hundred ms
			// later, streamsApi.getAll() was still inside its 4s TTL and served
			// the CACHED pre-create list: the event was consumed with zero
			// refetches and the row never appeared (repro:
			// stream-create-realtime-e2e.tmp.mjs, phase A "0 refetch(es)").
			// Dropping the coalesced entry first forces a real network GET.
			bumpStreamCache();
			this.loadStreams();
		});

		// Renamed/re-described elsewhere — patch the row in place (the pre-canon
		// {"event_type": "stream_updated"} payload was never dispatched).
		wsService.on("stream.updated", (data: any) => {
			if (!data?.stream_id) return;
			console.log("[Sidebar] Received stream.updated:", data);
			const apply = (s: Stream) =>
				s.id === data.stream_id
					? {
							...s,
							name: data.name ?? s.name,
							description: data.description ?? s.description,
						}
					: s;
			this.streams = this.streams.map(apply);
			this.deps.ui.filteredStreams = this.deps.ui.filteredStreams.map(apply);
		});

		// Deleted — drop the row everywhere (it was a ghost link until reload).
		wsService.on("stream.deleted", (data: any) => {
			if (!data?.stream_id) return;
			console.log("[Sidebar] Received stream.deleted:", data);
			this.streams = this.streams.filter((s) => s.id !== data.stream_id);
			this.deps.ui.filteredStreams = this.deps.ui.filteredStreams.filter((s) => s.id !== data.stream_id);
			if (this.deps.currentStreamId() === data.stream_id) {
				goto("/dashboard");
			}
		});

		// Sprint dates extended — the archive row's "Xd left" meta is derived
		// from ends_at; refetch instead of showing a stale countdown.
		// perf(2026-10-25): bump the 60s sprint cache first — an un-bumped
		// reload inside the window would be swallowed by the coalescer.
		wsService.on("sprint.updated", (data: any) => {
			if (data.stream_id === this.deps.currentStreamId()) {
				bumpSprintCaches(data.stream_id);
				this.loadSprints(this.deps.currentStreamId()!);
			}
		});

		// DM traffic on my personal channel (dm.message is the dedicated
		// side-channel — message.created for DMs never leaves topic:{id}).
		let dmRefreshTimer: ReturnType<typeof setTimeout> | null = null;
		wsService.on("dm.message", (data: any) => {
			if (!data?.topic_id) return;
			const me = this.currentUserId();
			if (!me || data.sender_id !== me) {
				const dm = this.dmThreads.find((d) => d.topic_id === data.topic_id);
				if (dm) {
					this.patchDm(data.topic_id, {
						unread_count: (dm.unread_count ?? 0) + 1,
						has_mention:
							(dm.has_mention ?? false) || this.contentMentionsMe(data.content_preview),
					});
				}
			}
			// Reorder (most-recent-first) + authoritative counts; debounced so
			// multi-line bursts cause one fetch. The refetch also self-corrects
			// the optimistic badge against the server's read-state.
			if (dmRefreshTimer) clearTimeout(dmRefreshTimer);
			dmRefreshTimer = setTimeout(() => {
				dmRefreshTimer = null;
				void this.loadDms();
			}, 400);
		});

		// Socket (re)connected — catch up on anything missed while offline
		// (unread counts for the open stream, integration topics created in
		// the gap, …). Read-only refetch: cannot feed the connect→refresh loop.
		// perf(topic-visit 2026-10-22): the BOOT connect lands ~100ms after
		// the initial walk — nothing can have been missed in that gap, and
		// honoring it scheduled a whole second pagination walk per visit.
		// Only reconnects after the freshness window actually catch up.
		// perf(2026-10-25): 15s window (was 4s) — the omni socket currently
		// RECONNECTS on every topic SPA navigation (the path embeds
		// topic:{id}), so each ~6s-apart nav leg passed the old 4s window
		// and re-walked the stream's whole topic list. A reconnect that
		// close to a fresh walk cannot have missed anything; true offline
		// catch-up implies a longer gap.
		wsService.on("connected", () => {
			this.wsOnline = true;
			const sid = this.deps.currentStreamId();
			if (!sid) return;
			// the hidden DM host stream has no sidebar tree to catch up
			if (!this.isVisibleStream(sid)) return;
			const elapsed = Date.now() - (this.topicsLoadedAt.get(sid) ?? 0);
			if (elapsed < SidebarData.RECONNECT_CATCHUP_MIN_MS) return;
			if (this.topicsLoadInflight.has(sid)) return;
			void this.loadTopics(sid);
		});

		// My personal channel: a self-note thread was just added (the "Note
		// to Self" button in another tab, or the POST side-effect itself —
		// the refresh is debounced against loadSelfNotes' own call).
		wsService.on("note.created", () => {
			void this.loadSelfNotes();
		});

		wsService.on("disconnected", () => {
			this.wsOnline = false;
		});

		// Realtime unread badges for loaded topics (open stream + DM-free).
		wsService.on("message.created", (data: any) => {
			this.handleBadgeMessageCreated(data);
		});

		// I was just invited/assigned to a stream (arrives on my personal
		// user/{id} channel from the invite endpoint) — refresh so the new
		// stream shows up immediately without a reload.
		wsService.on("stream.subscription_added", (data) => {
			console.log("[Sidebar] Received stream.subscription_added:", data);
			this.loadStreams();
		});

		// Another session of mine pinned/unpinned a stream — mirror it so every
		// tab's sidebar ordering agrees (personal user:{id} channel event).
		wsService.on("stream.pinned", (data: any) => {
			const stream = this.streams.find((s) => s.id === data?.stream_id);
			if (stream) stream.is_pinned = true;
		});
		wsService.on("stream.unpinned", (data: any) => {
			const stream = this.streams.find((s) => s.id === data?.stream_id);
			if (stream) stream.is_pinned = false;
		});

		// Another session of mine muted/unmuted a stream — mirror it (personal
		// user:{id} channel event). Muting drops the row from THIS sidebar too;
		// the stream stays reachable through the filter/search. Echoes of THIS
		// tab's own recent toggles are suppressed: the optimistic state already
		// matches the server, and a lagging event must not out-vote a newer
		// local action.
		wsService.on("stream.muted", (data: any) => {
			if (!data?.stream_id || this.muteEchoIsSuppressed(data.stream_id)) return;
			const stream = this.streams.find((s) => s.id === data.stream_id);
			if (stream) stream.is_muted = true;
		});
		wsService.on("stream.unmuted", (data: any) => {
			if (!data?.stream_id || this.muteEchoIsSuppressed(data.stream_id)) return;
			const stream = this.streams.find((s) => s.id === data.stream_id);
			if (stream) stream.is_muted = false;
		});

		// DM list changed for me (a thread I opened or someone opened with me)
		wsService.on("dm.created", () => {
			this.loadDms();
		});

		// A DM thread left MY sidebar (2026-11): I closed it (reopens on the
		// next message) or deleted it for me. Drop the row locally — the
		// actor's own tab navigates away on its own.
		wsService.on("dm.hidden", (data: any) => {
			if (!data?.topic_id) return;
			console.log("[Sidebar] Received dm.hidden:", data.topic_id);
			this.dmThreads = this.dmThreads.filter((d) => d.topic_id !== data.topic_id);
		});

		// The whole conversation was deleted for everyone — both sides drop
		// the row here; the open thread view handles topic.deleted itself.
		wsService.on("dm.deleted", (data: any) => {
			if (!data?.topic_id) return;
			console.log("[Sidebar] Received dm.deleted:", data.topic_id);
			this.dmThreads = this.dmThreads.filter((d) => d.topic_id !== data.topic_id);
		});

		// Listen for new topics — upsert from payload, fall back to debounced refetch
		wsService.on("topic.created", (data: any) => {
			console.log("[Sidebar] Received topic.created:", data);
			if (data.topic?.id) {
				this.applyTopicUpdate(data.topic);
				// Streams whose topic list is not loaded still show the
				// open-tasks badge — keep it honest (integration topics arrive
				// for any subscribed stream via the omni socket).
				if (payloadIsTask(data.topic)) {
					this.bumpStreamCounters(data.topic.stream_id ?? data.stream_id, { tasks: 1 });
				}
			} else if (data.stream_id) {
				this.bumpStreamCounters(data.stream_id, { tasks: 1 });
				topicListStore.markForRefetch(data.stream_id);
			}
		});

		// Topic deleted elsewhere — drop the row (and its unread badge) without
		// a reload; ghost links lingered before this event existed.
		wsService.on("topic.deleted", (data: any) => {
			console.log("[Sidebar] Received topic.deleted:", data);
			const remove = (streamId: string) => {
				const list = this.topicsByStream[streamId];
				if (!list) {
					// Unloaded stream — still decrement the open-tasks rollup
					if (payloadIsTask(data)) {
						this.bumpStreamCounters(streamId, { tasks: -1 });
					}
					return;
				}
				const gone = list.find((t) => t.id === data.topic_id);
				const next = list.filter((t) => t.id !== data.topic_id);
				if (next.length === list.length) return;
				this.topicsByStream[streamId] = next;
				this.sortedTopicsByStream[streamId] = this.deps.applyStreamSort(streamId, next);
				void gone; // loaded lists recompute from topics — no counter bump needed
			};
			if (data.stream_id) {
				remove(data.stream_id);
			} else {
				for (const sid of Object.keys(this.topicsByStream)) remove(sid);
			}
		});

		// Listen for topic updates — upsert from payload, fall back to debounced refetch
		wsService.on("topic.updated", (data: any) => {
			console.log("[Sidebar] Received topic.updated:", data);
			if (data.topic?.id) {
				this.applyTopicUpdate(data.topic);
			} else if (data.stream_id) {
				topicListStore.markForRefetch(data.stream_id);
			}
		});

		// Listen for topic status changes — same handling
		wsService.on("topic.status_changed", (data: any) => {
			console.log("[Sidebar] Received topic.status_changed:", data);
			if (data.topic?.id) {
				this.applyTopicUpdate(data.topic);
			} else if (data.stream_id) {
				topicListStore.markForRefetch(data.stream_id);
			}
		});

		// Read-all from ANOTHER tab/surface of mine — clear the same badges here
		// without a refetch (the actor's own tab already cleared optimistically).
		wsService.on("stream.read_all", (data: any) => {
			if (!data?.stream_id) return;
			console.log("[Sidebar] Received stream.read_all:", data);
			this.clearStreamUnreadLocally(data.stream_id);
		});

		// I read a topic (this tab, another tab, another session) — the server
		// publishes `topic.read` on MY personal channel at the read-state write.
		// Clear that topic's badge everywhere it shows: loaded topic lists and
		// DM threads patch exactly; streams whose topics were never loaded only
		// carry the server rollup, which cannot be attributed per-topic — a
		// debounced refetch recomputes it honestly.
		let topicReadStreamsTimer: ReturnType<typeof setTimeout> | null = null;
		wsService.on("topic.read", (data: any) => {
			if (!data?.topic_id) return;
			const streamId: string | null = data.stream_id ?? null;
			if (streamId && this.topicsByStream[streamId]) {
				this.patchTopic(streamId, data.topic_id, { unread_count: 0, has_mention: false });
			}
			const dm = this.dmThreads.find((d) => d.topic_id === data.topic_id);
			if (dm && ((dm.unread_count ?? 0) > 0 || dm.has_mention)) {
				this.patchDm(data.topic_id, { unread_count: 0, has_mention: false });
			}
			if (streamId && !this.topicsByStream[streamId]) {
				if (topicReadStreamsTimer) clearTimeout(topicReadStreamsTimer);
				topicReadStreamsTimer = setTimeout(() => {
					topicReadStreamsTimer = null;
					void this.loadStreams();
				}, 800);
			}
		});

		// F7 v3: topic moved between projects — refetch both streams' lists
		wsService.on("topic.moved", (data: any) => {
			for (const sid of [data.old_stream_id, data.new_stream_id]) {
				if (sid) topicListStore.markForRefetch(sid);
			}
		});

		// Sprint lifecycle — refetch the sprint archive for the open stream
		// (bump first — see the sprint.updated note above). PLANNED and
		// DELETED ride the same path: a sprint planned from the board (or
		// another tab) must appear in the tree without a reload, and a
		// deleted sprint's row must vanish — both events carry stream_id.
		const sprintArchiveChanged = (data: any) => {
			if (data?.stream_id === this.deps.currentStreamId()) {
				bumpSprintCaches(data.stream_id);
				this.loadSprints(this.deps.currentStreamId()!);
			}
		};
		wsService.on("sprint.started", sprintArchiveChanged);
		wsService.on("sprint.planned", sprintArchiveChanged);
		wsService.on("sprint.deleted", sprintArchiveChanged);
		wsService.on("sprint.closed", sprintArchiveChanged);
		wsService.on("sprint.updated", sprintArchiveChanged);

		// Sprint membership changes — patch the topic's sprint_id so markers move
		wsService.on("topic.sprint_changed", (data: any) => {
			if (data.topic_id) {
				this.applyTopicUpdate({
					id: data.topic_id,
					stream_id: data.stream_id,
					sprint_id: data.sprint_id ?? null,
				});
			}
		});
	}

	// Apply a single topic update from the event payload (no list refetch)
	private applyTopicUpdate(topic: any): void {
		if (!topic?.id) return;
		// Self-note rows (the sidebar's NOTES section) live OUTSIDE
		// `topicsByStream` — the hidden DM host stream is filtered out of the
		// stream list, so a rename's topic.updated echo must patch the row
		// list directly or the left menu keeps the old name until a page
		// refresh (QA 2026-10-24). The payload is authoritative server state;
		// rows without a subject change are left untouched.
		if (typeof topic.subject === "string" && topic.subject) {
			this.patchSelfNote(String(topic.id), { subject: topic.subject });
		}
		if (!topic.stream_id) return;
		const list = this.topicsByStream[topic.stream_id];
		if (!list) return; // topics for that stream not loaded — nothing to update
		const index = list.findIndex((t) => t.id === topic.id);
		let next: Topic[];
		if (index >= 0) {
			next = [...list];
			next[index] = { ...next[index], ...topic };
		} else {
			// New topic — HEAD-insert, do NOT append (2026-12-08 fix). The
			// raw list mirrors the server walk order (created_at DESC, newest
			// first) and the BACKLOG group renders only its first
			// MAX_BACKLOG_VISIBLE rows. Appending put every WS-created task at
			// the END of the list — past the visible window — so a task made
			// via /task (or any surface) never showed in the sidebar until a
			// full reload re-walked it ("creating tasks is not realtime").
			// Head-inserting keeps the live row exactly where the next reload
			// would place it (newest first), inside the visible window.
			next = [topic, ...list];
		}
		this.topicsByStream[topic.stream_id] = next;
		this.applySorted(topic.stream_id, next);
	}

	/** Patch ONE self-note row in place (the sidebar's NOTES section, DM
	 *  mode). No-op for unknown rows — a NEW self-note arrives via the
	 *  `note.created` handler's refetch, not this patch path. */
	private patchSelfNote(topicId: string, patch: Partial<SelfNote>): void {
		if (!this.selfNotes.some((n) => n.topic_id === topicId)) return;
		this.selfNotes = this.selfNotes.map((n) =>
			n.topic_id === topicId ? { ...n, ...patch } : n,
		);
	}
}
