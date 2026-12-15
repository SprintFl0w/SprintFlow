import type {
	Attachment,
	FeatureFlags,
	Message,
	MessageReaction,
	Notification,
	NotificationList,
	ReactionAggregate,
	SprintStats,
	SprintSummary,
	Stream,
	StreamActivityItem,
	StreamLibraryItem,
	Team,
	TeamCreate,
	TeamMember,
	TeamMemberModify,
	TeamMemberUpdate,
	TeamUpdate,
	Topic,
	TopicParticipantsResponse,
	User,
} from "$lib/types";
import { wsService } from "$lib/services/websocket";
import type { UploadProgressSink } from "$lib/utils/upload-transport";
import { uploadWithProgress } from "$lib/utils/upload-transport";
import type { UploadCapabilities } from "$lib/utils/upload-limits";
import { API_BASE, fetchAllPages, fetchPage, fetchWithAuth, refreshAuthToken } from "./_client";
import type { OffsetPage } from "./_client";
import type { TopicReadReceipts } from "./_streams";

function normalizeDueDate(value: unknown): unknown {
	if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)) {
		return `${value}T12:00:00Z`;
	}
	return value;
}

// perf(2026-09): the stream page boots 2+ components that all want the
// stream's complete topic list (Sidebar tree + task dashboard + sprint doc
// view). Coalesce them onto one request, and serve a fresh result for a few
// seconds so navigation bursts don't re-fetch. Mutating topic operations go
// through dedicated methods below — they call bumpTopicListCache() so the
// next getAll is never stale.
const TOPICS_LIST_TTL_MS = 4000;
const topicsListCache = new Map<
	string,
	{ at: number; promise: Promise<Topic[]> }
>();

// perf(2026-10-21 boot-burst fix): a synchronized page open fired ~40
// requests, many of them duplicates (detail panels + access probes + the
// topic page, board group pages, pins, sprints). Every read below shares
// ONE in-flight promise per key within a 4s TTL — the getParticipants
// shape: the promise is stored alongside the cache entry so concurrent
// callers coalesce onto a single request, and a rejected fetch evicts its
// entry so error behavior never changes.
const TOPIC_CACHE_TTL_MS = 4000;
// perf(2026-10-25): sprint views refetch per TopicHeader/SprintDocDashboard
// mount (every SPA topic navigation) — a 60s window kills that, PROVIDED
// every WS-event-driven reload bumps first (bumpSprintCaches). Mutations
// already bump.
const SHELL_TTL_MS = 60_000;
/** Single-topic fetch (topicsApi.getById) — TopicDetailsPanel,
 *  UserListPanel, TaskFullView, ReadingRoom, access probes + the topic
 *  page all want the same row at boot. */
const topicByIdCache = new Map<string, { at: number; promise: Promise<Topic> }>();
/** Board group pages (topicsApi.getGroupPage) — keyed by normalized query. */
const groupPageCache = new Map<
	string,
	{ at: number; promise: Promise<OffsetPage<Topic>> }
>();
/** Sprint rollups: per-stream list + current, per-sprint stats
 *  (stream-board-state.ts fetches one stats row per sprint). */
const sprintsListCache = new Map<
	string,
	{ at: number; promise: Promise<SprintSummary[]> }
>();
const sprintsCurrentCache = new Map<
	string,
	{ at: number; promise: Promise<SprintStats | null> }
>();
const sprintByIdCache = new Map<
	string,
	{ at: number; promise: Promise<SprintStats | null> }
>();
/** Stream-wide pinned bar (pinsApi.forStream) — key `${streamId}|${topicId}`. */
const pinnedItemsCache = new Map<
	string,
	{ at: number; promise: Promise<StreamPinnedItem[]> }
>();
/** Stream pin list (topicsApi.listPins — board + lobby). Keyed by streamId. */
const streamPinsCache = new Map<
	string,
	{ at: number; promise: Promise<unknown[]> }
>();
/** Read-state rollup (topicsApi.unreadSummary — board doc badges + others).
 *  Key `""` is the all-streams variant (includes every per-stream topic). */
const unreadSummaryCache = new Map<
	string,
	{ at: number; promise: Promise<Record<string, { unread_count: number; has_mention: boolean }>> }
>();

/** Drop the coalesced stream-pin-list entries after a pin/unpin mutation —
 *  just one stream when it's known, everything when the mutation only
 *  carries a pin id. */
function bumpStreamPinsCache(streamId?: string) {
	if (streamId === undefined) {
		streamPinsCache.clear();
		return;
	}
	streamPinsCache.delete(streamId);
}

/** Clear the coalesced sprint caches. Sprint mutations (and topic
 *  mutations that move the rollup counters) must call this — a bare sprint
 *  id can't be scoped to its stream, so sprintByIdCache is all-or-nothing;
 *  the 60s window keeps the post-mutation refetch to one request per
 *  consumer. WS-event-driven reloads (sprint.started/closed/updated,
 *  topic.sprint_changed) MUST bump first or their refetch is swallowed by
 *  the window. A known streamId scopes the keyed caches to that stream. */
export function bumpSprintCaches(streamId?: string) {
	if (streamId === undefined) {
		sprintsListCache.clear();
		sprintsCurrentCache.clear();
	} else {
		sprintsListCache.delete(streamId);
		sprintsCurrentCache.delete(streamId);
	}
	sprintByIdCache.clear();
}

/** Invalidate the coalesced topic caches (call after topic mutations).
 *  No streamId = clear EVERY variant (a mutation without stream context,
 *  e.g. markRead, must not leave per-stream keys stale). With a streamId,
 *  only that stream's keys (both includeTranscripts variants) go. The
 *  getById + board group-page caches ride the same path (2026-10-21
 *  boot-burst fix): one bump clears every cached view of the mutation. */
export function bumpTopicListCache(streamId?: string) {
	for (const key of [...topicsListCache.keys()]) {
		if (streamId === undefined || key === streamId || key.startsWith(`${streamId}|`)) {
			topicsListCache.delete(key);
		}
	}
	topicByIdCache.clear();
	for (const key of [...groupPageCache.keys()]) {
		if (streamId === undefined || key.startsWith(`${streamId}|`)) {
			groupPageCache.delete(key);
		}
	}
	// The unread rollup rides the same path: a read-state change in one
	// stream invalidates that stream's summary AND the all-streams one.
	if (streamId === undefined) {
		unreadSummaryCache.clear();
	} else {
		unreadSummaryCache.delete(streamId);
		unreadSummaryCache.delete("");
	}
}

// perf(2026-10): the open topic marks read on EVERY message.created and every
// (re)mount — bursts of events produced duplicate identical marks. The server
// keeps authority (idempotent single-statement upsert); this map just skips
// re-sending an identical mark within a short window.
const MARK_READ_DEDUPE_MS = 2000;
const markReadRecent = new Map<string, number>();

/** Natural dimensions of an image File, used to reserve the exact chat
 *  preview box before the image decodes (kills the scroll jump when an
 *  image renders). SVG is skipped — its intrinsic size is meaningless. */async function imageDimensions(file: File): Promise<{ width: number; height: number } | null> {
	if (!file.type.startsWith("image/") || file.type === "image/svg+xml") return null;
	try {
		if (typeof createImageBitmap === "function") {
			const bmp = await createImageBitmap(file);
			const dims = { width: bmp.width, height: bmp.height };
			bmp.close();
			return dims;
		}
	} catch {
		// fall through to the <img> probe (decode failures, unsupported types)
	}
	return new Promise((resolve) => {
		const url = URL.createObjectURL(file);
		const probe = new Image();
		probe.onload = () => {
			URL.revokeObjectURL(url);
			resolve({ width: probe.naturalWidth, height: probe.naturalHeight });
		};
		probe.onerror = () => {
			URL.revokeObjectURL(url);
			resolve(null);
		};
		probe.src = url;
	});
}

/**
 * Options every attachment upload may carry (ATT-010/011): who owns the row,
 * a live byte counter, and a cancellation signal.
 */
export interface AttachmentUploadOptions {
	streamId?: string;
	topicId?: string;
	/** Bytes acknowledged by the server, live. */
	onProgress?: UploadProgressSink;
	/** Cancels this upload mid-flight. */
	signal?: AbortSignal;
	/** Client-measured length of an AUDIO upload in ms (voice notes) —
	 *  the server has no audio probe, so the recorder's clock feeds the
	 *  row's duration_ms (clamped/ignored for non-audio server-side). */
	durationMs?: number;
}

export interface AttachmentUploadOutcome {
	/** The row the server stored, or null when nothing landed. */
	attachment: Attachment | null;
	ok: boolean;
	/** Server refusal or network reason; null on success. */
	reason: string | null;
	/** HTTP status; 0 = the request never got an answer. */
	status: number;
	/** Retry could help (network/5xx) — vs. a refusal that cannot change. */
	retryable: boolean;
	aborted: boolean;
}

/**
 * One file → one row, on the progress transport (ATT-010).
 *
 * The endpoint contract is untouched: owner and dimensions ride as QUERY params
 * (a form field would land inside the `dict[str, UploadFile]` body and fail
 * validation), the browser owns the multipart boundary, and a 401 gets the same
 * one-shot token refresh `fetchWithAuth` performs before it counts as a failure.
 */
async function uploadOneAttachment(
	file: File,
	options: AttachmentUploadOptions,
): Promise<AttachmentUploadOutcome> {
	const params = new URLSearchParams();
	if (options.topicId) params.set("topic_id", options.topicId);
	else if (options.streamId) params.set("stream_id", options.streamId);
	// width/height (the backend stores them) let the chat reserve the exact
	// image box before decode — no layout shift, no scroll jump.
	const dims = await imageDimensions(file);
	if (dims) {
		params.set("width", String(dims.width));
		params.set("height", String(dims.height));
	}
	// Voice notes: the recorder measured the length — hand it over so the
	// receiver's player shows the right duration without decoding the blob
	// (MediaRecorder WebM metadata is unreliable — Chrome reports Infinity).
	if (options.durationMs && options.durationMs > 0) {
		params.set("duration_ms", String(Math.round(options.durationMs)));
	}
	const url = `${API_BASE}/attachments${params.size > 0 ? `?${params.toString()}` : ""}`;
	const form = new FormData();
	form.append("file", file);

	const attempt = (token: string | null) =>
		uploadWithProgress({
			url,
			form,
			onProgress: options.onProgress,
			signal: options.signal,
			headers: token ? { Authorization: `Bearer ${token}` } : {},
		});

	const currentToken =
		typeof localStorage === "undefined" ? null : localStorage.getItem("token");
	let result = await attempt(currentToken);
	if (result.status === 401) {
		const fresh = await refreshAuthToken();
		if (fresh) result = await attempt(fresh);
	}
	const row =
		result.ok && result.data && typeof result.data === "object"
			? (result.data as Attachment)
			: null;
	return {
		attachment: row,
		ok: result.ok && row !== null,
		reason: result.ok ? null : result.reason,
		status: result.status,
		retryable: result.retryable,
		aborted: result.aborted,
	};
}

/**
 * TaskActivity row from GET /api/topics/{id}/activity (newest first).
 */
export interface TopicActivityRow {
	id: string;
	topic_id: string;
	user_id: string | null;
	activity_type: string;
	field_changed: string | null;
	old_value: string | null;
	new_value: string | null;
	message_id: string | null;
	created_at: string;
}

export const topicsApi = {
	/** Complete topic list (server-paginated, all pages). Transcript docs
	 * are excluded server-side unless `includeTranscripts` is set. Draft
	 * note topics are excluded unless `includeNotes` is set (the sidebar's
	 * NOTES group is the one consumer that opts in). Simple (non-task
	 * chat) topics are excluded unless `includeSimple` is set (the
	 * sidebar's 💬 TOPICS group opts in — rides the same coalesced call,
	 * never a second request). */
	async getAll(
		streamId?: string,
		opts: {
			includeTranscripts?: boolean;
			includeNotes?: boolean;
			includeSimple?: boolean;
		} = {},
	): Promise<Topic[]> {
		const key = `${streamId ?? ""}|${opts.includeTranscripts ? "t" : ""}${opts.includeNotes ? "n" : ""}${opts.includeSimple ? "s" : ""}`;
		const cached = topicsListCache.get(key);
		if (cached && Date.now() - cached.at < TOPICS_LIST_TTL_MS) {
			return cached.promise;
		}
		const promise = (async () => {
			try {
				// perf(2026-10-25): pageSize 1000 — the sidebar tree + mention
				// pickers want the COMPLETE list, and the backend honors the
				// full page in one flat ~45ms query (192KB for 189 topics,
				// gzip-carried). The old 100-per-page walk cost one round trip
				// per 100 topics — 9-14 sequential RTTs on production-scale
				// streams, i.e. the single largest chunk of the boot burst.
				// fetchAllPages still walks further pages past 1000 topics.
				return await fetchAllPages<Topic>("/topics", {
					pageSize: 1000,
					extra: {
						...(streamId ? { stream_id: streamId } : {}),
						...(opts.includeTranscripts ? { include_transcripts: "true" } : {}),
						...(opts.includeNotes ? { include_notes: "true" } : {}),
						...(opts.includeSimple ? { include_simple: "true" } : {}),
					},
				});
			} catch (e) {
				console.error("Topics API error:", e);
				topicsListCache.delete(key); // don't cache failures
				throw e;
			}
		})();
		topicsListCache.set(key, { at: Date.now(), promise });
		return promise;
	},

	/** One page of topics for infinite scroll / paging UIs. */
	async getPage(
		streamId: string | undefined,
		page: number,
		pageSize = 50,
		opts: { excludeLobby?: boolean; includeTranscripts?: boolean } = {},
	): Promise<OffsetPage<Topic>> {
		const extra: Record<string, string> = streamId
			? { stream_id: streamId }
			: {};
		// F7 v3: the (lobby) chat topic is not a task — task lists skip it.
		if (opts.excludeLobby) extra.exclude_lobby = "true";
		if (opts.includeTranscripts) extra.include_transcripts = "true";
		return fetchPage<Topic>("/topics", {
			page,
			pageSize,
			extra,
		});
	},

	/**
	 * One page of a TASK-BOARD GROUP (per-group pagination, 2026-10).
	 * The backend filters scope each group to its own slice of the stream:
	 * `sprintId` is a sprint id or the literal "none" (backlog), `statuses`
	 * / `progress` are comma-separated multi-values, `ids` fetches an
	 * explicit topic set (the pinned section), and `orderBy`/`sortOrder`
	 * map the board's toolbar sort onto server ordering. `unread=true`
	 * keeps only the caller's unread topics — filtered BEFORE pagination,
	 * so group pages, page numbers and totals stay honest (2026-10, the
	 * pager strip's unread badge).
	 *
	 * perf(2026-10-21 boot-burst fix): the board fires one page request per
	 * column per boot — identical queries within 4s share one request via a
	 * normalized key (sorted params + sorted repeated ids). Invalidated
	 * through bumpTopicListCache like every other topic view.
	 */
	async getGroupPage(
		streamId: string,
		page: number,
		pageSize: number,
		opts: {
			sprintId?: string | null;
			/** Lesson uuid or the literal "none" (unfiled) — parent_topic_id. */
			parentTopicId?: string | null;
			/** Alias for parentTopicId — the board's GroupQuery spreads here. */
			parent_topic_id?: string;
			statuses?: string[];
			priorities?: string[];
			progress?: string[];
			ids?: string[];
			excludeLobby?: boolean;
			/** Scope docs are sprint attachments, not list items (2026-12-08):
			 *  the board's group pages opt out so a hub doc never renders as
			 *  a droppable card inside its sprint. The pinned-section fetch
			 *  must NOT set this — pinned docs resolve through it. */
			excludeDocs?: boolean;
			unread?: boolean;
			orderBy?: string;
			sortOrder?: "asc" | "desc";
		} = {},
	): Promise<OffsetPage<Topic>> {
		const extra: Record<string, string | string[]> = { stream_id: streamId };
		if (opts.sprintId) extra.sprint_id = opts.sprintId; // uuid or "none"
		const parentRaw = opts.parentTopicId ?? opts.parent_topic_id;
		if (parentRaw) extra.parent_topic_id = parentRaw; // uuid or "none"
		if (opts.statuses?.length) extra.status = opts.statuses.join(",");
		if (opts.priorities?.length) extra.priority = opts.priorities.join(",");
		if (opts.progress?.length) extra.progress = opts.progress.join(",");
		// ids ride as REPEATED params — the framework's id_filter collection
		// reads list params (a CSV blob would fail UUID validation).
		if (opts.ids?.length) extra.ids = opts.ids;
		if (opts.excludeLobby) extra.exclude_lobby = "true";
		if (opts.excludeDocs) extra.exclude_docs = "true";
		if (opts.unread) extra.unread = "true";
		if (opts.orderBy) extra.orderBy = opts.orderBy;
		if (opts.sortOrder) extra.sortOrder = opts.sortOrder;
		// Normalized cache key: callers that build opts differently (same
		// effective query) must land on ONE request, so params are sorted
		// and repeated ids are order-insensitive.
		const key = `${streamId}|p${page}|n${pageSize}|${Object.keys(extra)
			.sort()
			.map((k) => {
				const v = extra[k];
				return `${k}=${Array.isArray(v) ? [...v].sort().join(",") : v}`;
			})
			.join("&")}`;
		const cached = groupPageCache.get(key);
		if (cached && Date.now() - cached.at < TOPIC_CACHE_TTL_MS) return cached.promise;
		const promise = fetchPage<Topic>("/topics", { page, pageSize, extra });
		const entry = { at: Date.now(), promise };
		groupPageCache.set(key, entry);
		promise.catch(() => {
			// don't cache failures — evict unless a newer entry replaced us
			if (groupPageCache.get(key) === entry) groupPageCache.delete(key);
		});
		return promise;
	},

	async create(
		streamId: string,
		subject: string,
		extra: {
			priority?: string;
			assignee_id?: string | null;
			due_date?: string | null;
			content?: string;
			tags?: string[];
			/** "simple" = non-task chat topic (Stream Options 2026-11). */
			topic_type?: string;
			/** Classroom lessons-as-tasks: parent topic id — a subtask/assignment. */
			parent_topic_id?: string | null;
		} = {},
	): Promise<Topic> {
		const response = await fetchWithAuth(`${API_BASE}/topics`, {
			method: "POST",
			body: JSON.stringify({
				stream_id: streamId,
				subject,
				...Object.fromEntries(
					Object.entries(extra)
						.filter(([, v]) => v !== undefined)
						.map(([k, v]) => [k, k === "due_date" ? normalizeDueDate(v) : v]),
				),
			}),
		});
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to create topic: ${error}`);
		}
		const topic = await response.json();
		bumpTopicListCache(streamId);
		// A fresh topic may auto-land in the active sprint server-side —
		// its rollup counters move too (2026-10-21 invalidation contract).
		bumpSprintCaches();
		return topic;
	},

	async remove(id: string): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/topics/${id}`, {
			method: "DELETE",
		});
		if (!response.ok) throw new Error(`Failed to delete topic ${id}`);
		bumpTopicListCache();
		// The topic leaves its sprint's rollups and may hold pins.
		bumpSprintCaches();
		pinsApi.invalidateForStream();
	},

	/** perf(2026-10-21 boot-burst fix): TopicDetailsPanel, UserListPanel,
	 *  TaskFullView, ReadingRoom, the access probes and the topic page all
	 *  fetch the same topic at boot — one request per id per 4s window,
	 *  shared in-flight promise. Cleared by bumpTopicListCache on any
	 *  topic mutation; failures are never cached. */
	async getById(id: string): Promise<Topic> {
		const cached = topicByIdCache.get(id);
		if (cached && Date.now() - cached.at < TOPIC_CACHE_TTL_MS) return cached.promise;
		const promise = (async () => {
			const response = await fetchWithAuth(`${API_BASE}/topics/${id}`);
			if (!response.ok) throw new Error("Failed to fetch topic");
			return response.json() as Promise<Topic>;
		})();
		const entry = { at: Date.now(), promise };
		topicByIdCache.set(id, entry);
		promise.catch(() => {
			// don't cache failures — evict unless a newer entry replaced us
			if (topicByIdCache.get(id) === entry) topicByIdCache.delete(id);
		});
		return promise;
	},

	/** Activity log for one topic (TaskActivity rows, newest first). */
	async activity(topicId: string): Promise<TopicActivityRow[]> {
		const response = await fetchWithAuth(`${API_BASE}/topics/${topicId}/activity`);
		if (!response.ok) throw new Error("Failed to fetch topic activity");
		return response.json();
	},

	async updateStatus(id: string, status: Topic["status"]): Promise<Topic> {
		const response = await fetchWithAuth(`${API_BASE}/topics/${id}/status`, {
			method: "PATCH",
			body: JSON.stringify({ status }),
		});
		if (!response.ok) throw new Error("Failed to update topic status");
		const topic = await response.json();
		bumpTopicListCache();
		// Status moves shift sprint rollups + pinned-topic chips.
		bumpSprintCaches();
		pinsApi.invalidateForStream();
		return topic;
	},

	async update(id: string, patch: Partial<Topic>): Promise<Topic> {
		const response = await fetchWithAuth(`${API_BASE}/topics/${id}`, {
			method: "PATCH",
			body: JSON.stringify({
				...patch,
				...(patch.due_date !== undefined
					? { due_date: normalizeDueDate(patch.due_date) }
					: {}),
			}),
		});
		if (!response.ok) throw new Error("Failed to update topic");
		const topic = await response.json();
		bumpTopicListCache();
		// A generic patch can move subject/status/sprint — rollups + pins.
		bumpSprintCaches();
		pinsApi.invalidateForStream();
		return topic;
	},

	async updateDescription(id: string, content: string, attachmentIds?: string[]): Promise<Topic> {
		const response = await fetchWithAuth(
			`${API_BASE}/topics/${id}/description`,
			{
				method: "PATCH",
				// attachmentIds: detached uploads staged by the description
				// composer — claimed onto the description's first message.
				body: JSON.stringify({
					content,
					...(attachmentIds && attachmentIds.length > 0 ? { attachment_ids: attachmentIds } : {}),
				}),
			},
		);
		if (!response.ok) throw new Error("Failed to update description");
		const topic = await response.json();
		bumpTopicListCache();
		return topic;
	},
	// ── F0: read-state / unread ────────────────────────────────────────
	// (perf note: markRead dedupes identical marks — constants live above
	// the object literal with the other module-level caches)
	async markRead(topicId: string, lastReadMessageId?: string): Promise<void> {
		try {
			const key = `${topicId}|${lastReadMessageId ?? ""}`;
			const last = markReadRecent.get(key);
			if (last !== undefined && Date.now() - last < MARK_READ_DEDUPE_MS) return;
			markReadRecent.set(key, Date.now());
			if (markReadRecent.size > 256) {
				for (const [k, at] of markReadRecent) {
					if (Date.now() - at >= MARK_READ_DEDUPE_MS) markReadRecent.delete(k);
				}
			}
			const readBody = JSON.stringify(
				lastReadMessageId ? { last_read_message_id: lastReadMessageId } : {},
			);
			const response = await fetchWithAuth(`${API_BASE}/topics/${topicId}/read`, {
				method: "POST",
				body: readBody,
			});
			if (!response.ok) {
				// The >>watermark FK can refuse a read that outruns the send
				// request's commit (message.created fans out before the
				// before_send autocommit) — one short retry; the row is
				// visible by then (the backend retries too).
				await new Promise((r) => setTimeout(r, 150));
				await fetchWithAuth(`${API_BASE}/topics/${topicId}/read`, {
					method: "POST",
					body: readBody,
				});
			}
			// Read-state changes every cached list's unread_count — a later
			// loadTopics must not serve the pre-read snapshot (sidebar badge
			// rollback: "clears, then reappears on the next click").
			bumpTopicListCache();
		} catch (e) {
			console.error("markRead failed:", e);
		}
	},

	async unreadSummary(streamId?: string): Promise<Record<string, { unread_count: number; has_mention: boolean }>> {
		// perf(flood fix 2026-10-22): this was an UNCACHED boot read — any
		// reactive re-fire of its callers (the board's doc-unread recompute)
		// turned it into a 40k-request storm. Same in-flight + 4s TTL shape
		// as the other boot reads; bumpTopicListCache (read-state + topic
		// mutations) drops entries. Failures evict and propagate.
		const key = streamId ?? "";
		const cached = unreadSummaryCache.get(key);
		if (cached && Date.now() - cached.at < TOPIC_CACHE_TTL_MS) return cached.promise;
		const promise = (async () => {
			const url = streamId
				? `${API_BASE}/topics/unread?stream_id=${streamId}`
				: `${API_BASE}/topics/unread`;
			const response = await fetchWithAuth(url);
			if (!response.ok) throw new Error(`unreadSummary failed: ${response.status}`);
			const data = await response.json();
			return (data.topics ?? {}) as Record<string, { unread_count: number; has_mention: boolean }>;
		})();
		const entry = { at: Date.now(), promise };
		unreadSummaryCache.set(key, entry);
		promise.catch(() => {
			// don't cache failures — evict unless a newer entry replaced us
			if (unreadSummaryCache.get(key) === entry) unreadSummaryCache.delete(key);
		});
		return promise;
	},

	/** Admin read receipts for ONE topic (superuser / stream owner; DMs are
	 *  refused server-side). Rows: who, role, status unread|catching_up|read,
	 *  last_read_at. */
	async readReceipts(topicId: string): Promise<TopicReadReceipts | null> {
		try {
			const response = await fetchWithAuth(`${API_BASE}/topics/${topicId}/read-receipts`);
			if (!response.ok) return null;
			return (await response.json()) as TopicReadReceipts;
		} catch (e) {
			console.error("readReceipts failed:", e);
			return null;
		}
	},

	/** The caller's last-visit timestamp per topic (User's Recent board sort).
	 *  Only topics the caller actually opened carry a row. */
	async visitedMap(streamId: string): Promise<Record<string, string>> {
		try {
			const response = await fetchWithAuth(
				`${API_BASE}/topics/visited?stream_id=${streamId}`,
			);
			if (!response.ok) return {};
			const data = await response.json();
			return data.topics ?? {};
		} catch (e) {
			console.error("visitedMap failed:", e);
			return {};
		}
	},

	// ── F2: topic presence ─────────────────────────────────────────────
	async presence(topicIds: string[]): Promise<Record<string, { viewers: Array<{ user_id: string; name: string; email?: string | null }>; count: number }>> {
		try {
			if (topicIds.length === 0) return {};
			const response = await fetchWithAuth(
				`${API_BASE}/topics/presence?ids=${topicIds.join(",")}`,
			);
			if (!response.ok) return {};
			const data = await response.json();
			return data.topics ?? {};
		} catch (e) {
			console.error("presence failed:", e);
			return {};
		}
	},

	// ── F3: stream pins ────────────────────────────────────────────────
	async listPins(streamId: string): Promise<unknown[]> {
		// perf(flood fix 2026-10-22): was an UNCACHED boot read (board +
		// lobby both pull it) — the reactive re-fire loop sent 63k of these
		// in 26s. Coalesced like the rest of the boot set; pin/unpin bumps.
		const cached = streamPinsCache.get(streamId);
		if (cached && Date.now() - cached.at < TOPIC_CACHE_TTL_MS) return cached.promise;
		const promise = (async () => {
			const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/pins`);
			if (!response.ok) throw new Error(`Failed to fetch pins: ${response.status}`);
			return (await response.json()) as unknown[];
		})();
		const entry = { at: Date.now(), promise };
		streamPinsCache.set(streamId, entry);
		promise.catch(() => {
			// don't cache failures — evict unless a newer entry replaced us
			if (streamPinsCache.get(streamId) === entry) streamPinsCache.delete(streamId);
		});
		return promise;
	},

	async pin(streamId: string, target: { topic_id?: string; message_id?: string; label?: string }): Promise<unknown | null> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/pins`, {
			method: "POST",
			body: JSON.stringify(target),
		});
		if (!response.ok) return null;
		// (2026-10-21 boot-burst fix) the pinned bar is coalesced — a new
		// pin must not be invisible for the TTL window.
		pinsApi.invalidateForStream(streamId);
		// the board/lobby pin LIST is coalesced too — same visibility rule
		bumpStreamPinsCache(streamId);
		return response.json();
	},

	async unpin(pinId: string): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/pins/${pinId}`, {
			method: "DELETE",
		});
		const ok = response.ok;
		// A bare pin id carries no stream — drop every coalesced entry.
		if (ok) {
			pinsApi.invalidateForStream();
			bumpStreamPinsCache();
		}
		return ok;
	},

	// ── F5: docs ───────────────────────────────────────────────────────
	async listDocs(streamId: string, includeTranscripts = false): Promise<Topic[]> {
		// include_transcripts (reading room): the same list carries the
		// stream's meeting transcripts — split by topic_type client-side.
		const qs = includeTranscripts ? "?include_transcripts=true" : "";
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/docs${qs}`);
		if (!response.ok) return [];
		return response.json();
	},

	async docRefs(docId: string): Promise<{ refs: Array<Record<string, unknown>>; by_status: Record<string, Array<Record<string, unknown>>> }> {
		const response = await fetchWithAuth(`${API_BASE}/docs/${docId}/refs`);
		if (!response.ok) return { refs: [], by_status: {} };
		return response.json();
	},

	// ── F6: sprints ────────────────────────────────────────────────────
	/** perf(2026-10-21 boot-burst fix): four uncached call sites across the
	 *  app all pulled the sprint list in one boot burst — one request per
	 *  stream per 4s window now. Cleared by bumpSprintCaches on mutations. */
	async listSprints(streamId: string): Promise<SprintSummary[]> {
		const cached = sprintsListCache.get(streamId);
		if (cached && Date.now() - cached.at < SHELL_TTL_MS) return cached.promise;
		const promise = (async () => {
			const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/sprints`);
			if (!response.ok) return [];
			const data = await response.json();
			return (data.sprints as SprintSummary[]) ?? [];
		})();
		const entry = { at: Date.now(), promise };
		sprintsListCache.set(streamId, entry);
		promise.catch(() => {
			if (sprintsListCache.get(streamId) === entry) sprintsListCache.delete(streamId);
		});
		return promise;
	},

	/** perf(2026-10-21 boot-burst fix): coalesced per stream — shared
	 *  in-flight promise, 4s TTL, cleared by bumpSprintCaches. */
	async currentSprint(streamId: string): Promise<SprintStats | null> {
		const cached = sprintsCurrentCache.get(streamId);
		if (cached && Date.now() - cached.at < SHELL_TTL_MS) return cached.promise;
		const promise = (async () => {
			const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/sprints/current`);
			if (!response.ok) return null;
			const data = await response.json();
			return (data.sprint as SprintStats) ?? null;
		})();
		const entry = { at: Date.now(), promise };
		sprintsCurrentCache.set(streamId, entry);
		promise.catch(() => {
			if (sprintsCurrentCache.get(streamId) === entry) sprintsCurrentCache.delete(streamId);
		});
		return promise;
	},

	/** perf(2026-10-21 boot-burst fix): stream-board-state.ts fetches one
	 *  stats rollup per sprint at boot — shared in-flight promise per
	 *  sprint id, 4s TTL, cleared by bumpSprintCaches on mutations. */
	async sprintStats(sprintId: string): Promise<SprintStats | null> {
		const cached = sprintByIdCache.get(sprintId);
		if (cached && Date.now() - cached.at < SHELL_TTL_MS) return cached.promise;
		const promise = (async () => {
			const response = await fetchWithAuth(`${API_BASE}/sprints/${sprintId}`);
			if (!response.ok) return null;
			return response.json() as Promise<SprintStats>;
		})();
		const entry = { at: Date.now(), promise };
		sprintByIdCache.set(sprintId, entry);
		promise.catch(() => {
			if (sprintByIdCache.get(sprintId) === entry) sprintByIdCache.delete(sprintId);
		});
		return promise;
	},

	async extendSprint(sprintId: string, endsAt: string): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/sprints/${sprintId}`, {
			method: "PATCH",
			body: JSON.stringify({ ends_at: endsAt }),
		});
		const ok = response.ok;
		if (ok) bumpSprintCaches();
		return ok;
	},

	/** Sprint automation (2026-11) — flip the stream's sprint switches from
	 *  the sprint bar. Stream-level, so the settings survive sprint
	 *  rollovers. Returns both current values; bumps the coalesced sprint
	 *  caches so the next currentSprint() read sees the new state. */
	async setSprintAutomation(
		streamId: string,
		patch: {
			auto_add_tasks?: boolean;
			auto_done_checked_in?: boolean;
			wip_limit?: number | null;
			sprints_disabled?: boolean;
		},
	): Promise<{
		auto_add_tasks: boolean;
		auto_done_checked_in: boolean;
		wip_limit: number | null;
		sprints_disabled: boolean;
	} | null> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/sprints/automation`, {
			method: "PATCH",
			body: JSON.stringify(patch),
		});
		if (!response.ok) return null;
		bumpSprintCaches();
		return response.json();
	},

	/** Check-in-all (2026-11): move EVERY unchecked task of mine in the
	 *  sprint to the stream's checked-in status (progress 100%) in one
	 *  request — the self-serve counterpart to Sprinty's closing ask. */
	async checkinAll(sprintId: string): Promise<{ updated: string[]; already: number } | null> {
		const response = await fetchWithAuth(`${API_BASE}/sprints/${sprintId}/check-in-all`, {
			method: "POST",
		});
		if (!response.ok) return null;
		bumpSprintCaches();
		return response.json();
	},

	/** Sprint report (2026-11) — per-topic + per-assignee rollup. `format`
	 *  "csv" streams a download; "json" (default) returns the full report. */
	async sprintReport(sprintId: string, format: "json" | "csv" = "json"): Promise<Record<string, unknown> | null> {
		const response = await fetchWithAuth(`${API_BASE}/sprints/${sprintId}/report${format === "csv" ? "?format=csv" : ""}`);
		if (!response.ok) return null;
		if (format === "csv") return { csv: await response.text() };
		return response.json();
	},

	/** The sprint's ICS calendar (window + due dates), fetched with the
	 *  caller's auth — the `?token=` URL variant exists for calendar apps. */
	async sprintIcs(sprintId: string): Promise<string | null> {
		const response = await fetchWithAuth(`${API_BASE}/sprints/${sprintId}/calendar.ics`);
		if (!response.ok) return null;
		return response.text();
	},

	/** Authenticated ICS calendar URL for a sprint's window + due dates —
	 *  calendar clients fetch it with `?token=` (no headers possible). */
	sprintCalendarUrl(sprintId: string, token: string): string {
		return `${API_BASE}/sprints/${sprintId}/calendar.ics?token=${encodeURIComponent(token)}`;
	},

	/** F4: upload a file detached (claim later via message create). Raw fetch —
	 * the browser must set the multipart boundary, so no JSON content-type.
	 * stream_id goes as a query param: form fields would land inside the
	 * dict[str, UploadFile] body and fail validation.
	 *
	 * ATT-010/011 kept the endpoint and the contract (a row, or null) and moved
	 * the wire onto the progress transport: the same POST now reports bytes
	 * moved, honours an abort, keeps the server's refusal, and survives an
	 * expired access token the way every other authed call does. */
	async uploadAttachment(
		file: File,
		streamId?: string,
		topicId?: string,
		options?: AttachmentUploadOptions,
	): Promise<Attachment | null> {
		const outcome = await uploadOneAttachment(file, { ...options, streamId, topicId });
		return outcome.attachment;
	},

	/**
	 * The same upload with the outcome kept: which row (if any) exists, what the
	 * server said when there is none, and whether trying again could ever help.
	 * Compositers show this instead of losing every failure into a `null`.
	 */
	async uploadAttachmentDetailed(
		file: File,
		options: AttachmentUploadOptions = {},
	): Promise<AttachmentUploadOutcome> {
		return uploadOneAttachment(file, options);
	},

	/**
	 * What the server accepts (ATT-012): the size cap the client mirrors, now
	 * asked instead of guessed. Null when the server could not answer, in which
	 * case the mirrored default still applies.
	 */
	async attachmentCapabilities(): Promise<UploadCapabilities | null> {
		try {
			const response = await fetchWithAuth(`${API_BASE}/attachments/capabilities`);
			if (!response.ok) return null;
			return (await response.json()) as UploadCapabilities;
		} catch {
			return null;
		}
	},

	/**
	 * Delete staged uploads that never became a message (ATT-015). The server
	 * only ever removes the caller's OWN unclaimed rows, so this cannot destroy a
	 * file somebody already sent. Returns how many rows went.
	 */
	async purgeAttachmentDrafts(attachmentIds: string[]): Promise<number> {
		if (attachmentIds.length === 0) return 0;
		try {
			const response = await fetchWithAuth(`${API_BASE}/attachments/purge-drafts`, {
				method: "POST",
				body: JSON.stringify({ ids: attachmentIds }),
			});
			if (!response.ok) return 0;
			const payload = (await response.json()) as { deleted?: number };
			return payload.deleted ?? 0;
		} catch {
			return 0;
		}
	},

	/** Attach a file to the TASK itself (its detail-panel file list) —
	 * bound to topic_id, independent of any message in the thread. */
	async uploadTopicAttachment(file: File, topicId: string): Promise<Attachment | null> {
		return this.uploadAttachment(file, undefined, topicId);
	},

	/** The task's own file list (detail panel). 404 → empty for strangers. */
	async listTopicAttachments(topicId: string): Promise<Attachment[]> {
		try {
			const response = await fetchWithAuth(`${API_BASE}/topics/${topicId}/attachments`);
			if (!response.ok) return [];
			return await response.json();
		} catch {
			return [];
		}
	},

	/**
	 * Hand the caller's OWN staged uploads to a task on save (ATT-019).
	 * The create/edit-task dialog stages exactly like the composers — files
	 * ride on the stream because the task may not exist yet; this re-owns
	 * them onto the task the user just saved, so an abandoned draft cannot
	 * leave stream-level rows behind (docs/ATTACHMENTS.md §5.3). Only the
	 * caller's own rows that nothing has claimed move.
	 *
	 * `ids` are the rows the task ACTUALLY took, so the caller can tell a
	 * partial claim from a total one. A request that never got an answer is
	 * `null` — the caller must not guess, or a teardown purge could delete
	 * rows the task already owns.
	 */
	async claimTopicAttachments(
		attachmentIds: string[],
		topicId: string,
	): Promise<{ claimed: number; ids: string[] } | null> {
		if (attachmentIds.length === 0) return { claimed: 0, ids: [] };
		try {
			const response = await fetchWithAuth(`${API_BASE}/attachments/claim`, {
				method: "POST",
				body: JSON.stringify({ ids: attachmentIds, topic_id: topicId }),
			});
			const payload = response.ok
				? ((await response.json().catch(() => null)) as {
						claimed?: number;
						ids?: string[];
					} | null)
				: null;
			const ids = payload && Array.isArray(payload.ids) ? payload.ids : [];
			return { claimed: payload?.claimed ?? ids.length, ids };
		} catch {
			return null;
		}
	},

	/** Remove an attachment (uploader or superuser server-side). */
	async deleteAttachment(attachmentId: string): Promise<boolean> {
		try {
			const response = await fetchWithAuth(`${API_BASE}/attachments/${attachmentId}`, {
				method: "DELETE",
			});
			return response.ok;
		} catch {
			return false;
		}
	},

	/** Edit a message body (PUT broadcasts message.edited to all clients). */
	async startSprint(streamId: string, name: string, endsAt: string): Promise<SprintStats | null> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/sprints`, {
			method: "POST",
			body: JSON.stringify({
				name,
				starts_at: new Date().toISOString(),
				ends_at: endsAt,
			}),
		});
		if (!response.ok) return null;
		// (2026-10-21 boot-burst fix) the sprint caches are coalesced — a
		// new sprint must not be invisible for the TTL window.
		bumpSprintCaches();
		return response.json();
	},

	// ── Sprint planning (2026-10): manage the NEXT sprints ─────────────

	/** PLAN an upcoming sprint (status=planned; hub doc unpinned). */
	async planSprint(
		streamId: string,
		name: string,
		startsAt: string,
		endsAt: string,
		goal?: string | null,
	): Promise<SprintStats | null> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/sprints/planned`, {
			method: "POST",
			body: JSON.stringify({
				name,
				starts_at: startsAt,
				ends_at: endsAt,
				goal: goal?.trim() || null,
			}),
		});
		if (!response.ok) return null;
		bumpSprintCaches();
		return response.json();
	},

	/** Edit a planned/active sprint's identity (name, goal, window). */
	async editSprint(
		sprintId: string,
		patch: { name?: string; goal?: string | null; starts_at?: string; ends_at?: string },
	): Promise<SprintStats | null> {
		const response = await fetchWithAuth(`${API_BASE}/sprints/${sprintId}`, {
			method: "PATCH",
			body: JSON.stringify(patch),
		});
		if (!response.ok) return null;
		bumpSprintCaches();
		return response.json();
	},

	/** START a planned sprint now (refused while another sprint is active). */
	async activateSprint(sprintId: string): Promise<SprintStats | null> {
		const response = await fetchWithAuth(`${API_BASE}/sprints/${sprintId}`, {
			method: "PATCH",
			body: JSON.stringify({ status: "active" }),
		});
		if (!response.ok) return null;
		bumpSprintCaches();
		return response.json();
	},

	/** Delete a planned (or closed) sprint — its tasks fall back to the backlog. */
	async deleteSprint(sprintId: string): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/sprints/${sprintId}`, {
			method: "DELETE",
		});
		const ok = response.ok;
		if (ok) bumpSprintCaches();
		return ok;
	},

	async closeSprint(sprintId: string, nextSprintId?: string | null): Promise<Record<string, unknown> | null> {
		const response = await fetchWithAuth(`${API_BASE}/sprints/${sprintId}`, {
			method: "PATCH",
			body: JSON.stringify({ status: "closed", next_sprint_id: nextSprintId ?? null }),
		});
		if (!response.ok) return null;
		bumpSprintCaches();
		return response.json();
	},

	async assignTopicToSprint(topicId: string, sprintId: string | null): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/topics/${topicId}/sprint`, {
			method: "POST",
			body: JSON.stringify({ sprint_id: sprintId }),
		});
		// Sprint membership lives in the cached list rows — a stale cache
		// would roll the sidebar grouping back on the next loadTopics. The
		// move also shifts both sprints' rollup counters (2026-10-21).
		if (response.ok) {
			bumpTopicListCache();
			bumpSprintCaches();
		}
		return response.ok;
	},

	/** F7 v3 perf: move many topics in/out of a sprint in ONE request. */
	async bulkAssignSprint(
		topicIds: string[],
		sprintId: string | null,
	): Promise<{ topic_id: string; sprint_id: string | null }[]> {
		const response = await fetchWithAuth(`${API_BASE}/topics/bulk-sprint`, {
			method: "POST",
			body: JSON.stringify({ topic_ids: topicIds, sprint_id: sprintId }),
		});
		if (response.ok) {
			bumpTopicListCache();
			bumpSprintCaches();
		}
		if (!response.ok) throw new Error(`Bulk sprint assign failed: ${response.status}`);
		const data = (await response.json()) as {
			updated: { topic_id: string; sprint_id: string | null }[];
		};
		return data.updated ?? [];
	},

	/** Full-text subject search (expression tsvector + substring fallback).
	 * `streamId` scopes the matches to one stream (the board's filter mode
	 * and the omnibox's in-stream default both use it). `opts.excludeLobby`
	 * drops the stream's chat lobby topic — the board filter sends it so a
	 * group's search token narrows to exactly that board group. */
	async search(
		q: string,
		limit = 20,
		streamId?: string,
		opts: { excludeLobby?: boolean; excludeDocs?: boolean } = {},
	): Promise<Topic[]> {
		const params = new URLSearchParams({ q, limit: String(limit) });
		if (streamId) params.set("stream_id", streamId);
		if (opts.excludeLobby) params.set("exclude_lobby", "true");
		if (opts.excludeDocs) params.set("exclude_docs", "true");
		const response = await fetchWithAuth(`${API_BASE}/topics/search?${params.toString()}`);
		if (!response.ok) throw new Error(`Topic search failed: ${response.status}`);
		return response.json();
	},

};

export interface TopicPin {
	message_id: string;
	content: string;
	sender_name: string;
	created_at: string;
	pinned_by: string | null;
	pinned_at: string | null;
}

/**
 * One entry of the STREAM-WIDE pinned bar (`GET /streams/{id}/pinned-items`).
 *
 * The server merges both pin stores — `StreamPin` (topics/docs pinned from the
 * board, messages pinned in the lobby) and `PinnedMessage` (the banner inside
 * a topic) — so ONE bar can render on every topic of the stream. `source` says
 * which store an entry came from, which is also what decides how it is unpinned
 * (`pin_id` → the stream endpoint, a plain message pin → the message one).
 */
export interface StreamPinnedItem {
	id: string;
	pin_id: string | null;
	source: "stream" | "topic";
	kind: "topic" | "doc" | "message" | null;
	message_id: string | null;
	topic_id: string | null;
	/** Subject of the topic the pin lives in / points at (chip + navigation). */
	topic_subject: string | null;
	label: string | null;
	content?: string | null;
	sender_name?: string | null;
	status?: string | null;
	position?: number | null;
	pinned_by?: string | null;
	pinned_at?: string | null;
	created_at?: string | null;
}

export const pinsApi = {
	async list(topicId: string): Promise<{ items: TopicPin[] }> {
		const response = await fetchWithAuth(`${API_BASE}/messages/topics/${topicId}/pins`);
		if (!response.ok) throw new Error(`Failed to fetch pins: ${response.status}`);
		return response.json();
	},

	/**
	 * Everything pinned in the stream — the bar shown on every topic.
	 * `topicId` is required inside the hidden DM container (all DMs share one
	 * stream, so without it the server drops the message half entirely).
	 *
	 * perf(2026-10-21 boot-burst fix): every opened topic of a stream pulls
	 * this bar at boot — one request per `${streamId}|${topicId}` key per 4s
	 * window, shared in-flight promise. Mutations call invalidateForStream.
	 */
	async forStream(streamId: string, topicId?: string | null): Promise<StreamPinnedItem[]> {
		const key = `${streamId}|${topicId ?? ""}`;
		const cached = pinnedItemsCache.get(key);
		if (cached && Date.now() - cached.at < TOPIC_CACHE_TTL_MS) return cached.promise;
		const promise = (async () => {
			const qs = topicId ? `?topic_id=${topicId}` : "";
			const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/pinned-items${qs}`);
			if (!response.ok) throw new Error(`Failed to fetch pinned items: ${response.status}`);
			return response.json() as Promise<StreamPinnedItem[]>;
		})();
		const entry = { at: Date.now(), promise };
		pinnedItemsCache.set(key, entry);
		promise.catch(() => {
			// don't cache failures — evict unless a newer entry replaced us
			if (pinnedItemsCache.get(key) === entry) pinnedItemsCache.delete(key);
		});
		return promise;
	},

	/** Drop the coalesced pinned-items entries after a pin/unpin mutation —
	 *  just one stream when it's known, everything when the mutation only
	 *  carries a message/pin id (the bar merges message pins stream-wide). */
	invalidateForStream(streamId?: string) {
		for (const key of [...pinnedItemsCache.keys()]) {
			if (streamId === undefined || key === streamId || key.startsWith(`${streamId}|`)) {
				pinnedItemsCache.delete(key);
			}
		}
	},

	async pin(messageId: string): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/messages/${messageId}/pin`, {
			method: "POST",
		});
		if (!response.ok) throw new Error(`Failed to pin message: ${response.status}`);
		// A bare message id has no stream context — clear all (2026-10-21).
		this.invalidateForStream();
	},

	async unpin(messageId: string): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/messages/${messageId}/pin`, {
			method: "DELETE",
		});
		if (!response.ok) throw new Error(`Failed to unpin message: ${response.status}`);
		this.invalidateForStream();
	},
};

/** Topic relations (blocks / blocked_by / relates_to / duplicates) — Tier 1. */
export interface TopicRelationEntry {
	id: string;
	relation: "blocks" | "blocked_by" | "relates_to" | "duplicates";
	topic: {
		id: string;
		subject: string;
		status: string | null;
		priority: string | null;
		/** progress + stream_id power the sidebar-style composite badge and
		 *  the SPA navigation on relation rows (2026-10 user ask). */
		progress?: string | null;
		stream_id?: string | null;
	};
}

export interface TopicRelations {
	outgoing: TopicRelationEntry[];
	incoming: TopicRelationEntry[];
}

export const RELATION_LABELS: Record<string, string> = {
	blocks: "blocks",
	blocked_by: "blocked by",
	relates_to: "relates to",
	duplicates: "duplicates",
};

export const relationsApi = {
	async list(topicId: string): Promise<TopicRelations> {
		const response = await fetchWithAuth(`${API_BASE}/topics/${topicId}/relations`);
		if (!response.ok) throw new Error(`Failed to fetch relations: ${response.status}`);
		return response.json();
	},

	async add(
		topicId: string,
		targetId: string,
		relation: string,
	): Promise<TopicRelationEntry> {
		const response = await fetchWithAuth(`${API_BASE}/topics/${topicId}/relations`, {
			method: "POST",
			body: JSON.stringify({ target_id: targetId, relation }),
		});
		if (!response.ok) throw new Error(`Failed to add relation: ${response.status}`);
		return response.json();
	},

	async remove(topicId: string, relationId: string): Promise<void> {
		const response = await fetchWithAuth(
			`${API_BASE}/topics/${topicId}/relations/${relationId}`,
			{ method: "DELETE" },
		);
		if (!response.ok) throw new Error(`Failed to remove relation: ${response.status}`);
	},
};

/** Message full-text search result row (Zulip/Discord-style operators in q). */
