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
import { API_BASE, fetchAllPages, fetchPage, fetchWithAuth } from "./_client";
import type { OffsetPage } from "./_client";

export const messagesApi = {
	async updateMessage(messageId: string, content: string): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/messages/${messageId}`, {
			method: "PUT",
			body: JSON.stringify({ content }),
		});
		return response.ok;
	},

	/** Delete own message (soft delete; broadcasts message.deleted). */
	async deleteMessage(messageId: string): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/messages/${messageId}`, {
			method: "DELETE",
		});
		return response.ok;
	},

	/**
	 * Move a message to another topic (POST /messages/{id}/move — snake_case
	 * body per the topics/messages wire contract). Returns the updated
	 * MessageResponse; the backend broadcasts `message.moved` on BOTH topics'
	 * channels (+ the stream channels for non-DMs).
	 */
	async moveMessage(messageId: string, topicId: string): Promise<Message> {
		const response = await fetchWithAuth(`${API_BASE}/messages/${messageId}/move`, {
			method: "POST",
			body: JSON.stringify({ topic_id: topicId }),
		});
		if (!response.ok) throw new Error(`Failed to move message (${response.status})`);
		return response.json() as Promise<Message>;
	},

	/**
	 * Newest page of a topic's messages. The backend orders newest-first so
	 * chat can start at the latest message and page backwards with
	 * `getOlderMessages` (`createdBefore` cursor).
	 *
	 * perf(2026-10-25): in-flight + short-TTL coalescing keyed by
	 * topic|pageSize — ChatBox remounts per SPA topic navigation, and the
	 * OUTGOING instance's boot effect re-fires on the topicId prop flip
	 * just before the incoming one mounts (two identical newest-page
	 * fetches ~35ms apart, each with its own store so per-store guards
	 * can't see each other). Live updates ride WS upserts; mutations patch
	 * locally — nothing needs a fresher list inside the window.
	 */
	async getByTopic(topicId: string, pageSize = 50): Promise<OffsetPage<Message>> {
		const key = `${topicId}|${pageSize}`;
		const cached = newestPageCache.get(key);
		if (cached && Date.now() - cached.at < NEWEST_PAGE_TTL_MS) return cached.promise;
		const promise = (async () => {
			const response = await fetchWithAuth(
				`${API_BASE}/messages/topics/${topicId}?pageSize=${pageSize}`,
			);
			if (!response.ok) throw new Error("Failed to fetch messages");
			const data = (await response.json()) as Partial<OffsetPage<Message>> & {
				results?: Message[];
			};
			return {
				items: data.items ?? data.results ?? [],
				limit: data.limit ?? pageSize,
				offset: data.offset ?? 0,
				total: data.total ?? 0,
			} as OffsetPage<Message>;
		})();
		const entry = { at: Date.now(), promise };
		newestPageCache.set(key, entry);
		promise.catch(() => {
			if (newestPageCache.get(key) === entry) newestPageCache.delete(key);
		});
		return promise;
	},

	/** Older messages before a cursor (ISO timestamp), newest-first. */
	async getOlderMessages(
		topicId: string,
		createdBefore: string,
		pageSize = 50,
	): Promise<OffsetPage<Message>> {
		const params = new URLSearchParams({
			pageSize: String(pageSize),
			createdBefore,
		});
		const response = await fetchWithAuth(
			`${API_BASE}/messages/topics/${topicId}?${params.toString()}`,
		);
		if (!response.ok) throw new Error("Failed to fetch older messages");
		const data = (await response.json()) as Partial<OffsetPage<Message>> & {
			results?: Message[];
		};
		return {
			items: data.items ?? data.results ?? [],
			limit: data.limit ?? pageSize,
			offset: data.offset ?? 0,
			total: data.total ?? 0,
		};
	},

	async create(
		topicId: string,
		content: string,
		is_first_message: boolean = false,
		stream_id?: string,  // Optional stream_id from client
		attachment_ids: string[] = [],  // F4: claim detached uploads
		context_stream_id?: string | null,  // Sprinty asked-from scope (never stored)
		meta?: Record<string, unknown> | null,  // share-event announcements (2026-10-27)
	): Promise<Message> {
		const response = await fetchWithAuth(
			`${API_BASE}/messages/topics/${topicId}`,
			{
				method: "POST",
				body: JSON.stringify({ content, is_first_message, stream_id, attachment_ids, context_stream_id: context_stream_id ?? null, meta: meta ?? null }),
			},
		);
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to create message: ${error}`);
		}
		return response.json();
	},
};

/**
 * Message reactions (message_reaction REST surface).
 * add/remove return the message's full updated reaction set, and the
 * backend broadcasts reaction.added/removed with the same shape — callers
 * can swap `reactions` into the local message without refetching.
 */
export const reactionsApi = {
	async add(messageId: string, emoji: string): Promise<Message> {
		const response = await fetchWithAuth(
			`${API_BASE}/messages/${messageId}/reactions`,
			{ method: "POST", body: JSON.stringify({ emoji }) },
		);
		if (!response.ok) throw new Error(`Failed to react: ${response.status}`);
		return response.json();
	},

	async remove(messageId: string, emoji: string): Promise<Message> {
		const response = await fetchWithAuth(
			`${API_BASE}/messages/${messageId}/reactions?emoji=${encodeURIComponent(emoji)}`,
			{ method: "DELETE" },
		);
		if (!response.ok) throw new Error(`Failed to unreact: ${response.status}`);
		return response.json();
	},

	async list(messageId: string): Promise<{ message_id: string; reactions: MessageReaction[]; aggregated: ReactionAggregate[] }> {
		const response = await fetchWithAuth(
			`${API_BASE}/messages/${messageId}/reactions`,
		);
		if (!response.ok) throw new Error(`Failed to list reactions: ${response.status}`);
		return response.json();
	},
};

/** Saved items (per-user message bookmarks) — Tier 1. */
export interface SavedItem {
	id: string;
	message_id: string;
	topic_id: string;
	topic_subject: string;
	topic_type: string;
	stream_id: string;
	stream_name: string;
	sender_id: string;
	sender_name: string;
	content: string;
	created_at: string;
	saved_at: string | null;
}

/** Saved-items coalescing — the boot burst has two surfaces wanting the
 *  list (ChatPinsStore.loadSaved + any saved-shelf remount), and ChatBox
 *  remounts per SPA topic navigation (a fresh pinsStore each time), so the
 *  window must outlive multi-second navigation legs: one request per 60s,
 *  shared in-flight promise. Mutations evict; realtime message.saved /
 *  message.unsaved events patch the marker map locally. */
/** Newest-page coalescing (getByTopic) — one request per topic|pageSize
 *  per 4s window; ChatBox remounts per SPA nav and both the outgoing and
 *  incoming instances fire their boot load. */
const NEWEST_PAGE_TTL_MS = 4000;
const newestPageCache = new Map<string, { at: number; promise: Promise<OffsetPage<Message>> }>();

const SAVED_TTL_MS = 60_000;
let savedListCache: { at: number; promise: Promise<{ items: SavedItem[]; total: number }> } | null = null;

export const savedApi = {
	async list(limit = 50, offset = 0): Promise<{ items: SavedItem[]; total: number }> {
		// only the unpaginated default shape is shared — explicit paging is
		// caller-specific and stays uncached
		if (limit === 200 && offset === 0) {
			const cached = savedListCache;
			if (cached && Date.now() - cached.at < SAVED_TTL_MS) return cached.promise;
			const promise = (async () => {
				const response = await fetchWithAuth(
					`${API_BASE}/messages/saved?limit=${limit}&offset=${offset}`,
				);
				if (!response.ok) throw new Error(`Failed to fetch saved items: ${response.status}`);
				return response.json() as Promise<{ items: SavedItem[]; total: number }>;
			})();
			const entry = { at: Date.now(), promise };
			savedListCache = entry;
			promise.catch(() => {
				if (savedListCache === entry) savedListCache = null;
			});
			return promise;
		}
		const response = await fetchWithAuth(
			`${API_BASE}/messages/saved?limit=${limit}&offset=${offset}`,
		);
		if (!response.ok) throw new Error(`Failed to fetch saved items: ${response.status}`);
		return response.json();
	},

	/** Saved messages scoped to ONE stream (the reading room's saves shelf). */
	async listForStream(
		streamId: string,
		limit = 100,
		offset = 0,
	): Promise<{ items: SavedItem[]; total: number }> {
		const response = await fetchWithAuth(
			`${API_BASE}/streams/${streamId}/saved?limit=${limit}&offset=${offset}`,
		);
		if (!response.ok) throw new Error(`Failed to fetch stream saves: ${response.status}`);
		return response.json();
	},

	async add(messageId: string): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/messages/${messageId}/saved`, {
			method: "POST",
		});
		if (!response.ok) throw new Error(`Failed to save message: ${response.status}`);
		savedListCache = null; // the list must reflect the new bookmark
	},

	async remove(messageId: string): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/messages/${messageId}/saved`, {
			method: "DELETE",
		});
		if (!response.ok) throw new Error(`Failed to unsave message: ${response.status}`);
		savedListCache = null; // the list must reflect the removed bookmark
	},
};

/**
 * Reading-room shelf: files and links attached to a stream, plus review
 * status. Files upload straight onto the shelf (attachment kind="library").
 */
export interface MessageSearchItem {
	id: string;
	topic_id: string;
	topic_subject: string;
	topic_type?: string;
	stream_id: string;
	stream_name: string;
	sender_id: string;
	sender_name: string | null;
	content: string;
	is_first_message: boolean;
	created_at: string;
	snippet: string;
}

export interface MessageSearchResult {
	items: MessageSearchItem[];
	total: number;
	limit: number;
	offset: number;
	query: string;
}

export const searchApi = {
	/**
	 * Full-text message search. Operators inside q: `from:me|@name`,
	 * `in:<stream>`, `topic:<subject>`, `has:link|file`; everything else is
	 * free text (quoted phrases, OR, -exclusions).
	 */
	async messages(
		q: string,
		opts: { streamId?: string; topicId?: string; before?: string; after?: string; has?: string; limit?: number; offset?: number } = {},
	): Promise<MessageSearchResult> {
		const params = new URLSearchParams({ q });
		if (opts.streamId) params.set("stream_id", opts.streamId);
		if (opts.topicId) params.set("topic_id", opts.topicId);
		if (opts.before) params.set("before", opts.before);
		if (opts.after) params.set("after", opts.after);
		if (opts.has) params.set("has", opts.has);
		if (opts.limit) params.set("limit", String(opts.limit));
		if (opts.offset) params.set("offset", String(opts.offset));
		const response = await fetchWithAuth(`${API_BASE}/messages/search?${params.toString()}`);
		if (!response.ok) throw new Error(`Search failed: ${response.status}`);
		return response.json();
	},
};

