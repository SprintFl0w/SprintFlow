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
import { API_BASE, fetchAllPages, fetchWithAuth } from "./_client";

export interface DirectMessageThread {
	topic_id: string;
	stream_id: string;
	other_user_id: string;
	other_user_name?: string | null;
	other_user_email?: string | null;
	/** Uploaded avatar of the peer (snake_case — raw dict from the DM service). */
	other_user_avatar_url?: string | null;
	is_bot: boolean;
	/** F0: chat-style unread badge (own messages never count). */
	unread_count?: number;
	has_mention?: boolean;
	last_activity_at?: string | null;
	created_at?: string | null;
}

/**
 * The caller's direct-message policy — the SAME decision the server's write
 * endpoints enforce (`GET /api/dms/policy`), so the UI hides the affordances
 * instead of letting people walk into a 403. Only OPENING a thread and
 * POSTING are refused; reading an existing thread is never revoked, so this
 * answers "may I use DMs", not "may I read what I already have".
 */
export interface DmPolicy {
	allowed: boolean;
	reason: string | null;
	/** Which knob refused (null when allowed). */
	source: "global" | "team" | "peer_team" | null;
}

/** In-flight GET /api/dms — concurrent boot callers share one request. */
let dmsListInflight: Promise<{
	items: DirectMessageThread[];
	count: number;
	policy: DmPolicy;
}> | null = null;

export const dmsApi = {
	/** The caller's DM threads, newest activity first.
	 *
	 * perf(2026-10-25 boot-burst): the sidebar's loadDms AND the topic
	 * header's DM peer resolution fire this in the same boot burst —
	 * concurrent callers now share ONE request. In-flight promise only, no
	 * TTL: the WS-driven refetches after dm.created/dm.message must always
	 * reach the server for authoritative unread counts. */
	async list(): Promise<{
		items: DirectMessageThread[];
		count: number;
		policy: DmPolicy;
	}> {
		if (!dmsListInflight) {
			const promise = (async () => {
				const response = await fetchWithAuth(`${API_BASE}/dms`);
				if (!response.ok) throw new Error("Failed to fetch direct messages");
				return (await response.json()) as {
					items: DirectMessageThread[];
					count: number;
					policy: DmPolicy;
				};
			})();
			dmsListInflight = promise.finally(() => {
				dmsListInflight = null;
			});
		}
		return dmsListInflight;
	},

	/** The caller's DM policy (no threads — for views that show no list). */
	async policy(): Promise<DmPolicy> {
		const response = await fetchWithAuth(`${API_BASE}/dms/policy`);
		if (!response.ok) throw new Error("Failed to fetch direct-message policy");
		return response.json();
	},

	/** Open (find-or-create) the DM thread with another user. */
	async open(
		otherUserId: string,
	): Promise<{
		topic_id: string;
		stream_id: string;
		created: boolean;
		other_user_id?: string;
	}> {
		const response = await fetchWithAuth(
			`${API_BASE}/dms/${otherUserId}`,
			{ method: "POST" },
		);
		if (!response.ok) {
			// Litestar renders the human-readable refusal in `title`
			// (`{status, title, detail}`), so read it before the generic
			// `detail` ("Forbidden") — that is what tells the user WHICH
			// switch blocked them.
			const body = await response
				.json()
				.catch(() => ({}) as Record<string, string>);
			const error = new Error(
				body.title || body.detail || "Failed to open direct message",
			);
			(error as Error & { status?: number }).status = response.status;
			throw error;
		}
		const result = await response.json();
		if (result?.created === false && typeof document !== "undefined") {
			// Opening an EXISTING pair cleared the caller's close/delete
			// tombstones server-side — tell the sidebar its DM list changed
			// so a hidden thread reappears without a reload.
			document.dispatchEvent(new CustomEvent("sf-dm-list-changed"));
		}
		return result;
	},

	/** Close the thread for ME — hides it in my sidebar until anyone posts
	 *  into it again (Slack-style). The peer is unaffected. */
	async close(topicId: string): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/dms/${topicId}/close`, {
			method: "POST",
		});
		if (!response.ok) {
			const body = await response.json().catch(() => ({}) as Record<string, string>);
			throw new Error(body.title || body.detail || "Failed to close the conversation");
		}
	},

	/** One activity-feed row (same wire shape as the stream lobby feed). */
	async activity(
		topicId: string,
	): Promise<{
		items: Array<{
			id: string;
			type: string;
			topic_id: string;
			topic_subject: string;
			topic_status: string | null;
			topic_type: string;
			actor: { id: string; name: string | null; username: string | null; avatar_url: string | null; is_bot: boolean } | null;
			content: string | null;
			is_first_message: boolean;
			attachments: Array<Record<string, unknown>>;
			field_changed: string | null;
			old_value: string | null;
			new_value: string | null;
			created_at: string | null;
		}>;
		total: number;
	}> {
		const response = await fetchWithAuth(`${API_BASE}/dms/${topicId}/activity?pageSize=40`);
		if (!response.ok) throw new Error("Failed to fetch the conversation activity");
		return response.json();
	},

	/**
	 * Delete a whole conversation.
	 * - `mode: "all"` — hard delete for BOTH participants (messages gone).
	 * - `mode: "me"`  — sticky hide for me only; the peer keeps their copy.
	 */
	async remove(topicId: string, mode: "me" | "all" = "all"): Promise<void> {
		const response = await fetchWithAuth(
			`${API_BASE}/dms/${topicId}?mode=${encodeURIComponent(mode)}`,
			{ method: "DELETE" },
		);
		if (!response.ok) {
			const body = await response.json().catch(() => ({}) as Record<string, string>);
			throw new Error(body.title || body.detail || "Failed to delete the conversation");
		}
	},
};

// ── Admin settings (org-wide messaging policy) ───────────────────────
// Superuser-only. ⚠️ BOTH directions are camelCase — `AdminSettings` and
// `AdminSettingsUpdate` are `CamelizedBaseStruct`s, so a snake_case
// `allow_dms` body is silently dropped (the switch would look saved and
// stay off/on). Values live in `system_setting`, not the environment.

