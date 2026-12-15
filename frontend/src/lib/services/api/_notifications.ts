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
import { API_BASE, fetchWithAuth } from "./_client";

export const notificationsApi = {
	async list(unreadOnly = false, limit = 30): Promise<NotificationList> {
		const response = await fetchWithAuth(
			`${API_BASE}/notifications?unreadOnly=${unreadOnly ? "true" : "false"}&limit=${limit}`,
		);
		if (!response.ok) throw new Error("Failed to fetch notifications");
		return response.json();
	},

	async unreadCount(): Promise<number> {
		const response = await fetchWithAuth(
			`${API_BASE}/notifications/unread-count`,
		);
		if (!response.ok) throw new Error("Failed to fetch notification count");
		const data = await response.json();
		return data.unread_count ?? 0;
	},

	async markRead(id: string): Promise<void> {
		const response = await fetchWithAuth(
			`${API_BASE}/notifications/${id}/read`,
			{ method: "POST" },
		);
		if (!response.ok) throw new Error("Failed to mark notification read");
	},

	async markAllRead(): Promise<void> {
		const response = await fetchWithAuth(
			`${API_BASE}/notifications/read-all`,
			{ method: "POST" },
		);
		if (!response.ok) throw new Error("Failed to mark all read");
	},

	/** Send a sample mention notification through the real pipeline. */
	async testMention(targetUserId?: string): Promise<{ created: number }> {
		const response = await fetchWithAuth(`${API_BASE}/notifications/test/mention`, {
			method: "POST",
			body: JSON.stringify(targetUserId ? { target_user_id: targetUserId } : {}),
		});
		if (!response.ok) throw new Error("Failed to send test mention");
		return response.json();
	},

	/** Send a sample task-assignment notification (type topic_assigned). */
	async testTaskAssignment(
		targetUserId?: string,
	): Promise<{ created: number }> {
		const response = await fetchWithAuth(
			`${API_BASE}/notifications/test/task-assignment`,
			{
				method: "POST",
				body: JSON.stringify(
					targetUserId ? { target_user_id: targetUserId } : {},
				),
			},
		);
		if (!response.ok) throw new Error("Failed to send test task-assignment");
		return response.json();
	},
};

// ── Direct messages ──────────────────────────────────────────────────
// Private one-to-one threads (topic_type 'dm'). `open` find-or-creates the
// canonical thread between two users; `list` returns the caller's threads
// with the other participant's display info.

