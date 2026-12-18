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
import { bumpTopicListCache } from "./_topics";
import {
	API_BASE,
	fetchAllPages,
	fetchPage,
	fetchWithAuth,
	refreshAuthToken,
} from "./_client";
import type { OffsetPage } from "./_client";

// perf(2026-10): the participants rollup is the heaviest poll in the app
// (TopicHeader on mount + debounce per message.created, the task board,
// TaskFullView…). Coalesce every caller within a 4s window onto one request
// — matching the topicsApi.getAll pattern — so a burst of messages can't fan
// out into one aggregate query per component.
// perf(2026-10-25): 60s window — TopicHeader remounts per SPA topic
// navigation and the 4s window didn't cover multi-second nav legs, so each
// leg re-ran the aggregate query. REQUIREMENT: every WS-event-driven
// reload bumps first (bumpParticipantsCache) — the topic page's
// message-activity debounce, the panel's membership events; mutations
// bump through bumpMembershipViewCache. Without a bump the reload is
// swallowed and the rollup goes stale.
const PARTICIPANTS_TTL_MS = 60_000;
const participantsCache = new Map<string, { at: number; promise: Promise<TopicParticipantsResponse> }>();

/** Drop the coalesced participants rollup(s) — call before any
 *  event-driven refetch, and after membership mutations. */
export function bumpParticipantsCache(streamId?: string) {
	if (streamId === undefined) participantsCache.clear();
	else participantsCache.delete(streamId);
}

// perf(2026-10-21 boot-burst fix): sidebar-data + stream-statuses both pull
// the full stream list at boot and the stream layout probes getById before
// rendering — coalesce each onto ONE shared promise per 4s window (the
// getParticipants shape). Rejections evict their entry so error behavior is
// unchanged; stream mutations invalidate through bumpStreamCache().
const STREAM_TTL_MS = 4000;
const streamsByIdCache = new Map<string, { at: number; promise: Promise<Stream> }>();
/** Session-level owner ids (getStreamOwner) — one fetch per stream per session. */
const streamOwnerCache = new Map<string, string | null>();
/** Session-level moderation rights (canModerateStream) — same one-fetch
 *  contract as the owner cache; moderation grants change rarely. */
const streamModerationCache = new Map<string, boolean>();
let streamsAllEntry: { at: number; promise: Promise<Stream[]> } | null = null;

/** Invalidate the coalesced stream caches (call after stream mutations —
 *  create/update/delete, join/leave, pin/mute, read-state). The shared
 *  getAll entry spans every stream, so any bump drops it; with a streamId
 *  only that id's getById entry goes. NOTE: stream update/delete currently
 *  live outside this module (admin/routes) — call bumpStreamCache() there. */
export function bumpStreamCache(streamId?: string) {
	streamsAllEntry = null;
	if (streamId === undefined) {
		streamsByIdCache.clear();
		streamModerationCache.clear();
	} else {
		streamsByIdCache.delete(streamId);
		streamModerationCache.delete(streamId);
	}
}

export const streamsApi = {
	/** perf(2026-10-21 boot-burst fix): the two boot callers (sidebar-data,
	 *  stream-statuses) shared one burst per page open — module-level
	 *  in-flight + 4s TTL, ONE request for every concurrent caller. */
	async getAll(): Promise<Stream[]> {
		if (streamsAllEntry && Date.now() - streamsAllEntry.at < STREAM_TTL_MS) {
			return streamsAllEntry.promise;
		}
		const promise = (async () => {
			try {
				// /streams is a paginated endpoint — fetch all pages so the sidebar
				// and pickers never see a truncated stream list. perf(2026-10-25):
				// 500/page — one round trip covers most workspaces (the old
				// 200/page fired a second request in the same boot burst); rows
				// are ~600B, gzip-carried.
				return await fetchAllPages<Stream>("/streams", { pageSize: 500 });
			} catch (e) {
				console.error("Streams API error:", e);
				throw e;
			}
		})();
		streamsAllEntry = { at: Date.now(), promise };
		promise.catch(() => {
			// don't cache failures — evict unless a newer entry replaced us
			if (streamsAllEntry?.promise === promise) streamsAllEntry = null;
		});
		return promise;
	},

	async create(
		name: string,
		description: string,
		icon: string = "💬",
	): Promise<Stream> {
		const response = await fetchWithAuth(`${API_BASE}/streams`, {
			method: "POST",
			body: JSON.stringify({ name, description, icon }),
		});
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to create stream: ${error}`);
		}
		const stream = await response.json();
		// A new stream must not be missing from the coalesced list
		// (2026-10-21 boot-burst fix).
		bumpStreamCache();
		return stream;
	},

	/** perf(2026-10-21 boot-burst fix): the stream layout probes this before
	 *  rendering and several panels re-fetch it — shared in-flight promise
	 *  per id, 4s TTL, cleared by bumpStreamCache on mutations. */
	async getById(id: string): Promise<Stream> {
		const cached = streamsByIdCache.get(id);
		if (cached && Date.now() - cached.at < STREAM_TTL_MS) return cached.promise;
		const promise = (async () => {
			const response = await fetchWithAuth(`${API_BASE}/streams/${id}`);
			if (!response.ok) throw new Error("Failed to fetch stream");
			return response.json() as Promise<Stream>;
		})();
		const entry = { at: Date.now(), promise };
		streamsByIdCache.set(id, entry);
		promise.catch(() => {
			// don't cache failures — evict unless a newer entry replaced us
			if (streamsByIdCache.get(id) === entry) streamsByIdCache.delete(id);
		});
		return promise;
	},

	/** Session-level owner id for the OWNER role badge (perf 2026-10-25):
	 *  ChatBox remounts on every SPA topic navigation, and the 4s getById
	 *  TTL didn't cover multi-second nav legs — one /streams/{id} per leg.
	 *  Owner changes are rare; a reload refreshes the badge. */
	async getStreamOwner(id: string): Promise<string | null> {
		if (streamOwnerCache.has(id)) return streamOwnerCache.get(id) ?? null;
		const stream = await this.getById(id);
		const owner = stream.owner_id ?? null;
		streamOwnerCache.set(id, owner);
		return owner;
	},

	/** Session-level moderation rights (2026-12): can the CALLER moderate
	 *  this stream (owner / superuser / team admin of an assigned team)?
	 *  The server stamps `can_moderate` on the stream payload — the client
	 *  never derives roles itself. Rides the same one-fetch-per-session
	 *  contract as getStreamOwner. */
	async canModerateStream(id: string): Promise<boolean> {
		if (streamModerationCache.has(id)) return streamModerationCache.get(id) ?? false;
		try {
			const stream = await this.getById(id);
			const can = Boolean(stream.can_moderate);
			streamModerationCache.set(id, can);
			return can;
		} catch {
			return false;
		}
	},

	/** Read-all (2026-10): mark EVERY topic in a stream read for the caller.
	 *  Server advances the read watermarks in bulk (never backwards), bumps
	 *  the lobby high-water mark and broadcasts `stream.read_all` on the
	 *  caller's personal channel so their other tabs clear the same badges. */
	async markAllRead(streamId: string): Promise<{ topics_read: number } | null> {
		try {
			const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/read-all`, {
				method: "POST",
				body: JSON.stringify({}),
			});
			if (!response.ok) return null;
			const res = await response.json();
			// Every topic's unread_count changed — the coalesced topics-list
			// cache must not serve the pre-read snapshot afterwards. Stream
			// rows carry their own unread rollup — bump those too
			// (2026-10-21 boot-burst fix).
			bumpTopicListCache();
			bumpStreamCache(streamId);
			return res;
		} catch (e) {
			console.error("markAllRead failed:", e);
			return null;
		}
	},

	// (perf note: getParticipants coalesces callers within a TTL window —
	// the cache constants live above the object literal, module level)

	async getParticipants(
		streamId: string,
	): Promise<TopicParticipantsResponse> {
		const cached = participantsCache.get(streamId);
		if (cached && Date.now() - cached.at < PARTICIPANTS_TTL_MS) return cached.promise;
		const promise = (async () => {
			const response = await fetchWithAuth(
				`${API_BASE}/streams/${streamId}/participants`,
			);
			if (!response.ok) throw new Error("Failed to fetch participants");
			return response.json() as Promise<TopicParticipantsResponse>;
		})();
		participantsCache.set(streamId, { at: Date.now(), promise });
		promise.catch(() => participantsCache.delete(streamId));
		return promise;
	},

	// ── F7: stream lobby activity feed ──────────────────────────────────
	/**
	 * Merged cross-topic activity feed (messages + TaskActivity transitions).
	 * Advanced Alchemy params only: pageSize/currentPage — never search/limit/offset.
	 */
	async getActivity(
		streamId: string,
		opts: {
			pageSize?: number;
			currentPage?: number;
			topicId?: string | null;
			types?: string | null;
			/** Opt-in: include meeting-transcript topic activity (default off). */
			includeTranscripts?: boolean;
		} = {},
	): Promise<OffsetPage<StreamActivityItem>> {
		const params = new URLSearchParams({
			pageSize: String(opts.pageSize ?? 50),
			currentPage: String(opts.currentPage ?? 1),
		});
		if (opts.topicId) params.set("topicId", opts.topicId);
		if (opts.types) params.set("types", opts.types);
		if (opts.includeTranscripts) params.set("includeTranscripts", "true");
		const response = await fetchWithAuth(
			`${API_BASE}/streams/${streamId}/activity?${params.toString()}`,
		);
		if (!response.ok) throw new Error(`Activity feed failed: ${response.status}`);
		return response.json();
	},

	/** F7 v2: the caller's lobby high-water mark (null until first visit). */
	/** F7 v3: fetch the stream's (lobby) global-chat topic, if present. */
	async getLobbyTopic(streamId: string): Promise<Topic | null> {
		try {
			const response = await fetchWithAuth(
				`${API_BASE}/streams/${streamId}/lobby-topic`,
			);
			if (!response.ok) return null;
			const topic = (await response.json()) as Topic | null;
			return topic ?? null;
		} catch {
			return null;
		}
	},

	async getLobbyRead(streamId: string): Promise<{ last_seen_at: string | null }> {
		try {
			const response = await fetchWithAuth(
				`${API_BASE}/streams/${streamId}/lobby-read`,
			);
			if (!response.ok) return { last_seen_at: null };
			return response.json();
		} catch {
			return { last_seen_at: null };
		}
	},

	/** F7 v2: mark the lobby read up to now (called after a short dwell).
	 *
	 * perf(2026-10-25): 30s per-stream dedupe — a lobby remount (remembered
	 * view flip) or effect re-arm used to fire a SECOND mark 2.5s after the
	 * first; re-marking seconds later advances last_seen to ~now again,
	 * which is a no-op for the "new since your last visit" math. */
	async markLobbyRead(streamId: string): Promise<void> {
		const now = Date.now();
		const last = lobbyReadRecent.get(streamId);
		if (last !== undefined && now - last < LOBBY_READ_DEDUPE_MS) return;
		lobbyReadRecent.set(streamId, now);
		if (lobbyReadRecent.size > 64) {
			for (const [sid, at] of lobbyReadRecent) {
				if (now - at >= LOBBY_READ_DEDUPE_MS) lobbyReadRecent.delete(sid);
			}
		}
		try {
			await fetchWithAuth(`${API_BASE}/streams/${streamId}/lobby-read`, {
				method: "POST",
			});
		} catch {
			/* best-effort — unread state is cosmetic */
		}
	},

	// ── Stream overhaul: per-user sidebar pins ──────────────────────────
	async getPinnedStreams(): Promise<string[]> {
		try {
			const response = await fetchWithAuth(`${API_BASE}/streams/pinned`);
			if (!response.ok) return [];
			const data = await response.json();
			return data.stream_ids ?? [];
		} catch {
			return [];
		}
	},

	async pinStream(streamId: string): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/pin`, {
			method: "POST",
		});
		const ok = response.ok;
		// is_pinned lives on the cached Stream rows (2026-10-21).
		if (ok) bumpStreamCache(streamId);
		return ok;
	},

	async unpinStream(streamId: string): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/pin`, {
			method: "DELETE",
		});
		const ok = response.ok;
		if (ok) bumpStreamCache(streamId);
		return ok;
	},

	// ── Personal stream mute (2026-10) ──────────────────────────────────
	// Muting HIDES a stream from the caller's sidebar (personal, never
	// global). Muted streams stay searchable — the sidebar filter surfaces
	// them with an unmute control — and directly URL-openable.
	async getMutedStreams(): Promise<string[]> {
		try {
			const response = await fetchWithAuth(`${API_BASE}/streams/muted`);
			if (!response.ok) return [];
			const data = await response.json();
			return data.stream_ids ?? [];
		} catch {
			return [];
		}
	},

	async muteStream(streamId: string): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/mute`, {
			method: "POST",
		});
		const ok = response.ok;
		// is_muted lives on the cached Stream rows (2026-10-21).
		if (ok) bumpStreamCache(streamId);
		return ok;
	},

	async unmuteStream(streamId: string): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/mute`, {
			method: "DELETE",
		});
		const ok = response.ok;
		if (ok) bumpStreamCache(streamId);
		return ok;
	},
};

/**
 * The stream's reading-room shelf (docs/ATTACHMENTS.md §2): file uploads are
 * attachment rows wrapped in a `StreamLibraryItem` (review status, position),
 * links are external URLs. Files ride their own upload endpoint; the shelf is
 * no more readable than the stream it belongs to (server-enforced).
 */
export interface LibraryUploadOutcome {
	/** The shelf item the server created, or null when nothing landed. */
	item: StreamLibraryItem | null;
	ok: boolean;
	/** Server refusal or network reason; null on success. */
	reason: string | null;
	/** HTTP status; 0 = the request never got an answer. */
	status: number;
	/** Retry could help (network/5xx) — vs. a refusal that cannot change. */
	retryable: boolean;
	aborted: boolean;
}

export const libraryApi = {
	async list(streamId: string): Promise<StreamLibraryItem[]> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/library`);
		if (!response.ok) return [];
		return response.json();
	},

	async uploadFile(
		streamId: string,
		file: File,
		meta?: { title?: string; description?: string },
	): Promise<StreamLibraryItem | null> {
		const outcome = await libraryApi.uploadFileDetailed(streamId, file, meta);
		return outcome.item;
	},

	/**
	 * The same shelf upload on the progress transport (ATT-017): real bytes
	 * while it runs, an abort that actually cancels, and the server's refusal
	 * reported back instead of vanishing into `null`. The endpoint and its
	 * contract are untouched — `POST /api/streams/{id}/library/files`, one
	 * multipart part, query-owned metadata. A 401 gets the same one-shot
	 * refresh every authed upload performs.
	 */
	async uploadFileDetailed(
		streamId: string,
		file: File,
		meta?: { title?: string; description?: string },
		context?: { onProgress?: UploadProgressSink; signal?: AbortSignal },
	): Promise<LibraryUploadOutcome> {
		const params = new URLSearchParams();
		if (meta?.title) params.set("title", meta.title);
		if (meta?.description) params.set("description", meta.description);
		const url = `${API_BASE}/streams/${streamId}/library/files${params.size > 0 ? `?${params.toString()}` : ""}`;
		const form = new FormData();
		form.append("file", file);

		const attempt = (token: string | null) =>
			uploadWithProgress({
				url,
				form,
				onProgress: context?.onProgress,
				signal: context?.signal,
				headers: token ? { Authorization: `Bearer ${token}` } : {},
			});

		const currentToken =
			typeof localStorage === "undefined" ? null : localStorage.getItem("token");
		let result = await attempt(currentToken);
		if (result.status === 401) {
			const fresh = await refreshAuthToken();
			if (fresh) result = await attempt(fresh);
		}
		const item =
			result.ok && result.data && typeof result.data === "object"
				? (result.data as StreamLibraryItem)
				: null;
		return {
			item,
			ok: result.ok && item !== null,
			reason: result.ok ? null : result.reason,
			status: result.status,
			retryable: result.retryable,
			aborted: result.aborted,
		};
	},

	async addLink(
		streamId: string,
		payload: { url: string; title?: string; description?: string },
	): Promise<StreamLibraryItem | null> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/library/links`, {
			method: "POST",
			body: JSON.stringify(payload),
		});
		if (!response.ok) return null;
		return response.json();
	},

	async updateItem(
		streamId: string,
		itemId: string,
		payload: { title?: string; description?: string | null; review_status?: string },
	): Promise<StreamLibraryItem | null> {
		const response = await fetchWithAuth(
			`${API_BASE}/streams/${streamId}/library/${itemId}`,
			{ method: "PATCH", body: JSON.stringify(payload) },
		);
		if (!response.ok) return null;
		return response.json();
	},

	async removeItem(streamId: string, itemId: string): Promise<boolean> {
		const response = await fetchWithAuth(
			`${API_BASE}/streams/${streamId}/library/${itemId}`,
			{ method: "DELETE" },
		);
		return response.ok;
	},

	/** Every file SHARED in the stream (chat uploads across its topics,
	 *  task file lists, description files) — the reading room's shared-files
	 *  shelf. Rows are attachment-shaped and carry the sharing topic. */
	async listSharedFiles(streamId: string): Promise<SharedFileRow[]> {
		const response = await fetchWithAuth(`${API_BASE}/streams/${streamId}/shared-files`);
		if (!response.ok) return [];
		return response.json();
	},
};

/** One row of the reading room's "shared files" shelf — attachment-shaped
 *  (opens through the same auth'd blob viewer) plus where it was shared. */
export interface SharedFileRow {
	id: string;
	filename: string;
	mime_type: string;
	preview_kind: string;
	size_bytes: number;
	raw_url: string;
	uploader_id: string;
	uploader_name?: string | null;
	topic_id?: string | null;
	topic_subject?: string | null;
	/** task | doc | lobby | transcript | stream (description files) */
	topic_type?: string | null;
	created_at?: string | null;
}

/**
 * Fetch an attachment's bytes with auth headers and hand back a local blob —
 * the viewer's ONLY safe way to show `<img>`/`<embed>`/text content, because
 * element loads cannot carry an Authorization header.
 */
export async function fetchAttachmentBlob(attachmentId: string): Promise<Blob | null> {
	try {
		const response = await fetchWithAuth(`${API_BASE}/attachments/${attachmentId}/raw`);
		if (!response.ok) return null;
		return await response.blob();
	} catch {
		return null;
	}
}

/** Pinned messages within a topic — Tier 1. */
export interface StreamSubscriptionState {
	stream_id: string;
	is_public: boolean;
	is_subscribed: boolean;
	is_participant: boolean;
	can_join: boolean;
	can_manage: boolean;
	team_ids: string[];
	is_muted: boolean;
	subscription_id?: string | null;
}

export interface StreamSubscriber {
	subscription_id: string;
	user_id: string;
	name?: string | null;
	email?: string | null;
	avatar_url?: string | null;
	/** Powers the SUPERUSER role badge in the subscriber list. */
	is_superuser?: boolean;
	is_muted: boolean;
	created_at?: string | null;
}

/** One member of a team assigned to the stream (grouped roster). */
export interface StreamTeamMember {
	user_id: string;
	name?: string | null;
	email?: string | null;
	avatar_url?: string | null;
	is_superuser?: boolean;
	is_bot?: boolean;
	/** Team role: "admin" | "member" (from TeamRoles.value). */
	role?: string | null;
}

export interface StreamSubscribersResponse {
	stream_id: string;
	is_public: boolean;
	/** Stream creator — powers the OWNER role badge. */
	owner_id?: string | null;
	/** User ids holding the ADMIN role on any team assigned to this stream. */
	team_admin_ids?: string[];
	subscribers: StreamSubscriber[];
	subscriber_count: number;
	participant_count: number;
	teams: {
		id: string;
		name: string;
		slug: string;
		/** Active members of the assigned team (grouped user list). */
		members?: StreamTeamMember[];
	}[];
}

/** One person's read state on a topic (admin read receipts). */
export interface TopicReadReceipt {
	user_id: string;
	name?: string | null;
	avatar_url?: string | null;
	role: "reporter" | "assignee" | "member";
	/** unread = never opened · catching_up = opened but behind · read = caught up */
	status: "unread" | "catching_up" | "read";
	unread_count: number;
	last_read_message_id?: string | null;
	last_read_at?: string | null;
}

export interface TopicReadReceipts {
	topic_id: string;
	subject?: string | null;
	receipts: TopicReadReceipt[];
	read_count: number;
	total: number;
}

/** One member's read progress over a stream's task topics (admin). */
export interface StreamReadStatusMember {
	user_id: string;
	name?: string | null;
	avatar_url?: string | null;
	read_count: number;
	total: number;
	/** Unread across ALL the stream's task topics (may exceed the listed set). */
	unread_count_all: number;
	unread_topic_ids: string[];
}

export interface StreamReadStatus {
	stream_id: string;
	stream_name?: string | null;
	topics: { id: string; subject: string; topic_type?: string | null }[];
	members: StreamReadStatusMember[];
	unread_by_topic: Record<string, string[]>;
}

export interface StreamInviteResult {
	stream_id: string;
	invited_by: string;
	users: { user_id: string; name?: string; status: string }[];
	teams: {
		team_id: string;
		name?: string;
		status: string;
		members_subscribed?: number;
	}[];
}

export interface MyStreamSubscription {
	stream_id: string;
	is_muted: boolean;
	subscription_id: string;
	created_at?: string | null;
}

export interface MyStreamSubscriptionsResponse {
	streams: MyStreamSubscription[];
	count: number;
}

/** Membership-view coalescing (2026-10-25 boot-burst): UserListPanel,
 *  TopicHeader and the ChatBox panels can all want the same stream's
 *  roster in one boot — one request per stream per 4s window, shared
 *  in-flight promise. Mutations (join/leave/invite/remove) evict. */
/** Lobby mark-read dedupe — re-marks within 30s advance last_seen to ~now
 *  again (a no-op for "new since last visit"), so they're skipped. */
const LOBBY_READ_DEDUPE_MS = 30_000;
const lobbyReadRecent = new Map<string, number>();

const SUB_VIEW_TTL_MS = 4000;
const subStateCache = new Map<string, { at: number; promise: Promise<StreamSubscriptionState> }>();
const subSubscribersCache = new Map<string, { at: number; promise: Promise<StreamSubscribersResponse> }>();

/** Drop the coalesced membership views (subscription state + roster) AND
 *  the participants rollup — membership changes move all three. Exported
 *  for the WS handlers' event-driven refetches (UserListPanel). */
export function bumpMembershipViewCache(streamId?: string) {
	bumpParticipantsCache(streamId);
	if (streamId === undefined) {
		subStateCache.clear();
		subSubscribersCache.clear();
		return;
	}
	subStateCache.delete(streamId);
	subSubscribersCache.delete(streamId);
}

export const streamSubscriptionsApi = {
	/** Join a stream — membership (subscription) is created automatically. */
	async join(streamId: string): Promise<{ success: boolean; created: boolean }> {
		const response = await fetchWithAuth(
			`${API_BASE}/streams/${streamId}/join`,
			{ method: "POST" },
		);
		if (!response.ok) {
			const detail = await response.text();
			throw new Error(`Failed to join stream: ${detail}`);
		}
		// subscription_count lives on the cached Stream rows (2026-10-21).
		bumpStreamCache(streamId);
		bumpMembershipViewCache(streamId);
		return response.json();
	},

	/** Leave a stream — removes the current user's subscription. */
	async leave(streamId: string): Promise<{ success: boolean; removed: boolean }> {
		const response = await fetchWithAuth(
			`${API_BASE}/streams/${streamId}/leave`,
			{ method: "POST" },
		);
		if (!response.ok) throw new Error("Failed to leave stream");
		bumpStreamCache(streamId);
		bumpMembershipViewCache(streamId);
		return response.json();
	},

	/** The current user's state on a stream (coalesced — see above). */
	async myState(streamId: string): Promise<StreamSubscriptionState> {
		const cached = subStateCache.get(streamId);
		if (cached && Date.now() - cached.at < SUB_VIEW_TTL_MS) return cached.promise;
		const promise = (async () => {
			const response = await fetchWithAuth(
				`${API_BASE}/streams/${streamId}/subscription`,
			);
			if (!response.ok) throw new Error("Failed to fetch subscription state");
			return response.json() as Promise<StreamSubscriptionState>;
		})();
		const entry = { at: Date.now(), promise };
		subStateCache.set(streamId, entry);
		promise.catch(() => {
			if (subStateCache.get(streamId) === entry) subStateCache.delete(streamId);
		});
		return promise;
	},

	/** Admin read matrix for a stream: who read which task topic (or not).
	 *  Superuser-only server-side; null on refusal. */
	async readStatus(streamId: string): Promise<StreamReadStatus | null> {
		try {
			const response = await fetchWithAuth(
				`${API_BASE}/admin/streams/${streamId}/read-status`,
			);
			if (!response.ok) return null;
			return (await response.json()) as StreamReadStatus;
		} catch (e) {
			console.error("readStatus failed:", e);
			return null;
		}
	},

	/** Every stream the current user subscribes to (for realtime fan-out). */
	async mySubscriptions(): Promise<MyStreamSubscriptionsResponse> {
		const response = await fetchWithAuth(
			`${API_BASE}/streams/subscriptions/mine`,
		);
		if (!response.ok) throw new Error("Failed to fetch my subscriptions");
		return response.json();
	},

	/** All subscribers + assigned teams for a stream (coalesced — see above). */
	async subscribers(streamId: string): Promise<StreamSubscribersResponse> {
		const cached = subSubscribersCache.get(streamId);
		if (cached && Date.now() - cached.at < SUB_VIEW_TTL_MS) return cached.promise;
		return this.freshSubscribers(streamId);
	},

	/** subscribers() with the cache EVICTED first — the stale-row re-sync
	 *  path (X on a row whose subscription is already gone) must see server
	 *  truth, not the payload that fed the stale row. */
	async freshSubscribers(streamId: string): Promise<StreamSubscribersResponse> {
		const promise = (async () => {
			const response = await fetchWithAuth(
				`${API_BASE}/streams/${streamId}/subscribers`,
			);
			if (!response.ok) throw new Error("Failed to fetch subscribers");
			return response.json() as Promise<StreamSubscribersResponse>;
		})();
		const entry = { at: Date.now(), promise };
		subSubscribersCache.set(streamId, entry);
		promise.catch(() => {
			if (subSubscribersCache.get(streamId) === entry) subSubscribersCache.delete(streamId);
		});
		return promise;
	},

	/** Invite teams and/or users (they are subscribed automatically). */
	async invite(
		streamId: string,
		teamIds: string[],
		userIds: string[],
	): Promise<StreamInviteResult> {
		const response = await fetchWithAuth(
			`${API_BASE}/streams/${streamId}/subscriptions`,
			{
				method: "POST",
				body: JSON.stringify({
					team_ids: teamIds.length ? teamIds : null,
					user_ids: userIds.length ? userIds : null,
				}),
			},
		);
		if (!response.ok) {
			const detail = await response.text();
			throw new Error(`Failed to invite: ${detail}`);
		}
		bumpStreamCache(streamId);
		bumpMembershipViewCache(streamId);
		return response.json();
	},

	/** Remove a user's subscription (owner/superuser/participant). */
	async removeSubscriber(
		streamId: string,
		userId: string,
	): Promise<{ success: boolean }> {
		const response = await fetchWithAuth(
			`${API_BASE}/streams/${streamId}/subscriptions/${userId}`,
			{ method: "DELETE" },
		);
		if (!response.ok) {
			// status rides the error so callers can special-case 404
			// ("User was not subscribed" — a stale roster row) from 403.
			const err = new Error("Failed to remove subscriber") as Error & { status?: number };
			err.status = response.status;
			throw err;
		}
		bumpStreamCache(streamId);
		bumpMembershipViewCache(streamId);
		return response.json();
	},
};

