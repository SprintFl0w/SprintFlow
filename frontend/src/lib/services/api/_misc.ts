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

export const authApi = {
	async getCurrentUser(): Promise<User> {
		const response = await fetchWithAuth(`${API_BASE}/me`);
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to fetch current user: ${error}`);
		}
		return response.json();
	},

	/**
	 * Self-service profile edit — PATCH /api/me (AccountProfileUpdate).
	 *
	 * The body rides the `ProfileUpdate` struct: `name` / `username` / `phone`
	 * (single-word keys, so camelCase == snake_case on the wire — casing is
	 * moot here, unlike the multi-word camelCase response fields). The
	 * response is the same camelized `User` struct /api/me GET returns
	 * (`avatarUrl`, `isSuperuser`, …) — callers mirror it into the session.
	 */
	async updateProfile(patch: {
		name?: string | null;
		username?: string | null;
		phone?: string | null;
		/** Custom profile fields (user profile cards) — camelCase key: the
		 * struct is a CamelizedBaseStruct, snake_case would silently no-op. */
		profileFields?: { label: string; value: string }[];
	}): Promise<User> {
		const response = await fetchWithAuth(`${API_BASE}/me`, {
			method: "PATCH",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify(patch),
		});
		if (!response.ok) {
			const body = await response.json().catch(() => ({}));
			throw new Error(body?.detail || body?.title || `Profile update failed (${response.status})`);
		}
		return response.json();
	},

	getAllUsers,
};

/** Workspace users coalescing — the right panel + DM peer resolution can
 *  both want this in one boot: one request per 4s window, shared in-flight
 *  promise. (The mention autocomplete's paginated /users/public walk is a
 *  separate coalesced shape and stays its own single request.) */
const ALL_USERS_TTL_MS = 4000;
let allUsersCache: { at: number; promise: Promise<User[]> } | null = null;

async function getAllUsers(): Promise<User[]> {
	const cached = allUsersCache;
	if (cached && Date.now() - cached.at < ALL_USERS_TTL_MS) return cached.promise;
	const promise = (async () => {
		const response = await fetchWithAuth(`${API_BASE}/users/public`);
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to fetch users: ${error}`);
		}
		const data = await response.json();

		// /users/public is a camelized struct — mirror avatarUrl onto the
		// snake_case key the User type (and every avatar renderer) reads.
		// profileFields rides BOTH casings the same way (user profile cards).
		const withAvatar = (u: any) => ({
			...u,
			avatar_url: u.avatarUrl ?? u.avatar_url ?? null,
			profile_fields: u.profileFields ?? u.profile_fields ?? null,
		});

		// Handle tuple response [users_array, total_count]
		if (Array.isArray(data) && data.length === 2 && Array.isArray(data[0])) {
			return data[0].map(withAvatar);
		}

		// Handle pagination response or direct array
		if (Array.isArray(data)) {
			return data.map(withAvatar);
		}
		return (data.items || data.results || []).map(withAvatar);
	})();
	const entry = { at: Date.now(), promise };
	allUsersCache = entry;
	promise.catch(() => {
		if (allUsersCache === entry) allUsersCache = null;
	});
	return promise;
}

export const teamsApi = {
	async getAll(): Promise<Team[]> {
		try {
			const response = await fetchWithAuth(`${API_BASE}/admin/teams`);
			if (!response.ok) {
				const error = await response.text();
				throw new Error(`Failed to fetch teams: ${response.status} ${error}`);
			}
			const data = await response.json();
			return data.items || data.results || [];
		} catch (e) {
			console.error("Teams API error:", e);
			throw e;
		}
	},

	async getById(teamId: string): Promise<Team> {
		const response = await fetchWithAuth(`${API_BASE}/admin/teams/${teamId}`);
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to fetch team: ${error}`);
		}
		return response.json();
	},

	async create(data: TeamCreate): Promise<Team> {
		const response = await fetchWithAuth(`${API_BASE}/admin/teams`, {
			method: "POST",
			body: JSON.stringify(data),
		});
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to create team: ${error}`);
		}
		return response.json();
	},

	async update(teamId: string, data: TeamUpdate): Promise<Team> {
		const response = await fetchWithAuth(`${API_BASE}/admin/teams/${teamId}`, {
			method: "PATCH",
			body: JSON.stringify(data),
		});
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to update team: ${error}`);
		}
		return response.json();
	},

	/**
	 * Team DM switch (`team.allowDms`) — off blocks this team's members from
	 * opening or continuing ANY one-to-one thread, in both directions.
	 * ⚠️ Sent to the TEAM endpoint (`PATCH /api/teams/{id}`, guard
	 * `requires_team_admin`: team admin, owner or superuser) with the
	 * camelCase key its `TeamUpdate` struct expects — NOT the admin path
	 * above, which is superuser-only and snake_case.
	 */
	async setAllowDms(
		teamId: string,
		allowDms: boolean,
	): Promise<{ allowDms?: boolean; allow_dms?: boolean }> {
		const response = await fetchWithAuth(`${API_BASE}/teams/${teamId}`, {
			method: "PATCH",
			body: JSON.stringify({ allowDms }),
		});
		if (!response.ok) {
			const body = await response
				.json()
				.catch(() => ({}) as Record<string, string>);
			throw new Error(
				body.detail || body.title || "Failed to update the team's DM setting",
			);
		}
		return response.json();
	},

	async delete(teamId: string): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/admin/teams/${teamId}`, {
			method: "DELETE",
		});
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to delete team: ${error}`);
		}
	},

	async addMember(teamId: string, user_name: string): Promise<Team> {
		const response = await fetchWithAuth(
			`${API_BASE}/teams/${teamId}/members`,
			{
				method: "POST",
				body: JSON.stringify({ user_name }),
			},
		);
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to add member: ${error}`);
		}
		return response.json();
	},

	/** Add multiple members to a team in one request (team admin/owner). */
	async addMembersBatch(
		teamId: string,
		userIds: string[],
	): Promise<{ added: string[]; already_member: string[]; unknown: string[]; team: Team }> {
		const response = await fetchWithAuth(
			`${API_BASE}/teams/${teamId}/members/batch`,
			{
				method: "POST",
				body: JSON.stringify({ userIds }),
			},
		);
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to add members: ${error}`);
		}
		return response.json();
	},
	async removeMember(teamId: string, user_name: string): Promise<Team> {
		const response = await fetchWithAuth(
			`${API_BASE}/teams/${teamId}/members`,
			{
				method: "DELETE",
				// TeamMemberModify is a CamelizedBaseStruct → wire key `userName`
				body: JSON.stringify({ userName: user_name }),
			},
		);
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to remove member: ${error}`);
		}
		return response.json();
	},

	async updateMemberRole(
		teamId: string,
		user_id: string,
		role: TeamMemberUpdate["role"],
	): Promise<any> {
		const response = await fetchWithAuth(
			`${API_BASE}/teams/${teamId}/members/${user_id}`,
			{
				method: "PATCH",
				body: JSON.stringify({ role }),
			},
		);
		if (!response.ok) {
			const error = await response.text();
			throw new Error(`Failed to update member role: ${error}`);
		}
		return response.json();
	},
};

// ── Dashboard home ───────────────────────────────────────────────────
// Data for the /dashboard home surface (Ask Sprinty hero, My Work,
// stats rail, admin pulse). CASING MIX: /topics rows are plain snake_case
// structs, but DashboardStats / ActivityLogEntry / ActiveCall are
// CamelizedBaseStructs → camelCase on the wire — read BOTH casings
// defensively for those (the Recent-activity "Invalid Date" bug shipped
// exactly this way).

export interface SprintySession {
	id: string;
	topic_id: string;
	requester_id: string;
	title: string | null;
	created_at: string | null;
	updated_at: string | null;
	last_message_at: string | null;
	/** Resume support: when an older session was re-opened (divider +
	 *  agent-memory extension point). Null = never resumed. */
	resumed_at: string | null;
	start_message_id: string | null;
	/** True for the session the NEXT message continues (activity-based). */
	is_current?: boolean;
}

/** Sprinty conversation sessions — agent memory + DM chat grouping. */
export const sprintyApi = {
	/** A topic's sessions, newest first (the chat's session dividers). */
	async sessions(topicId: string, all = false): Promise<SprintySession[]> {
		const params = new URLSearchParams({ topic_id: topicId });
		if (all) params.set("all", "1");
		const response = await fetchWithAuth(
			`${API_BASE}/bots/sprinty/sessions?${params.toString()}`,
		);
		if (!response.ok) return []; // sessions are cosmetic — never break chat
		const data = await response.json();
		return data.sessions ?? [];
	},

	/** Force-start a fresh Sprinty session in a topic ("New session"). */
	async newSession(topicId: string, title?: string): Promise<SprintySession | null> {
		const response = await fetchWithAuth(`${API_BASE}/bots/sprinty/sessions`, {
			method: "POST",
			body: JSON.stringify({ topic_id: topicId, ...(title ? { title } : {}) }),
		});
		if (!response.ok) return null;
		const data = await response.json();
		return data.session ?? null;
	},

	/** Resume an older session — the next message continues THAT conversation. */
	async resume(sessionId: string): Promise<SprintySession | null> {
		const response = await fetchWithAuth(`${API_BASE}/bots/sprinty/sessions/${sessionId}/resume`, {
			method: "POST",
		});
		if (!response.ok) return null;
		const data = await response.json();
		return data.session ?? null;
	},

	/** Rename a session (its divider label). */
	async rename(sessionId: string, title: string): Promise<boolean> {
		const response = await fetchWithAuth(`${API_BASE}/bots/sprinty/sessions/${sessionId}`, {
			method: "PATCH",
			body: JSON.stringify({ title }),
		});
		return response.ok;
	},
};

/** Voice→task transcript actions (meeting-transcript docs + CC toggle). */
export const transcriptsApi = {
	/** Turn transcription ON/OFF for a meeting place (sprint topic / DM). */
	async toggle(topicId: string, enabled: boolean): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/transcripts/toggle`, {
			method: "POST",
			body: JSON.stringify({ topic_id: topicId, enabled }),
		});
		if (!response.ok) throw new Error(`Transcription toggle failed (${response.status})`);
	},

	/** Summarize a transcript doc now (posts the summary into the thread). */
	async summarize(topicId: string): Promise<{ status: string; message_id?: string | null }> {
		const response = await fetchWithAuth(`${API_BASE}/transcripts/${topicId}/summarize`, {
			method: "POST",
		});
		if (!response.ok) throw new Error(`Summarize failed (${response.status})`);
		return response.json();
	},

	/** Convert the transcript's action items into real task topics. */
	async actionItems(
		topicId: string,
	): Promise<{ status: string; created: Array<{ id: string; subject: string }> }> {
		const response = await fetchWithAuth(`${API_BASE}/transcripts/${topicId}/action-items`, {
			method: "POST",
		});
		if (!response.ok) throw new Error(`Action-item conversion failed (${response.status})`);
		return response.json();
	},

	/** Convert the transcript doc into a task topic (board-visible). */
	async convert(topicId: string): Promise<{ topic_id: string; topic_type: string }> {
		const response = await fetchWithAuth(`${API_BASE}/transcripts/${topicId}/convert`, {
			method: "POST",
		});
		if (!response.ok) throw new Error(`Conversion failed (${response.status})`);
		return response.json();
	},

	/**
	 * Set the meeting place's transcription language (Whisper code — ''
	 * resets to the default whisper-large-v3/English; 'my' routes to the
	 * BuzzASR/burmese fine-tune). Persisted on the topic; the sf-transcriber
	 * worker's state check and the recording pipeline both read it.
	 */
	async setLanguage(topicId: string, language: string): Promise<{ stt_model: string }> {
		const response = await fetchWithAuth(`${API_BASE}/transcripts/language`, {
			method: "POST",
			body: JSON.stringify({ topic_id: topicId, language }),
		});
		if (!response.ok) {
			let detail = `Language change failed (${response.status})`;
			try {
				const data = await response.json();
				if (data?.detail) detail = data.detail;
			} catch {
				/* keep default */
			}
			throw new Error(detail);
		}
		return response.json();
	},
};

/** Finished meeting recordings → stored + queued for transcription. */
export const recordingsApi = {
	/**
	 * Upload a stopped MediaRecorder blob (mp4 preferred, webm fallback).
	 * The backend stores it as a topic-bound attachment and queues the SAQ
	 * `voice_transcribe_recording` job (ffmpeg → WAV → audio.cpp →
	 * transcript doc → summary).
	 */
	async upload(
		file: File,
		meta: { topicId: string; room: string; durationS: number; language: string },
	): Promise<{ attachment_id: string; status: string }> {
		const body = new FormData();
		body.append("file", file);
		const params = new URLSearchParams({
			topic_id: meta.topicId,
			room: meta.room,
			duration_s: String(Math.max(0, Math.floor(meta.durationS))),
			language: meta.language || "",
		});
		const response = await fetchWithAuth(`${API_BASE}/transcripts/recordings?${params}`, {
			method: "POST",
			body,
		});
		if (!response.ok) {
			let detail = `Recording upload failed (${response.status})`;
			try {
				const data = await response.json();
				if (data?.detail) detail = data.detail;
			} catch {
				/* keep default */
			}
			throw new Error(detail);
		}
		return response.json();
	},
};

/**
 * Media uploads — user avatar, team logo, stream logo (and their removal).
 * Multipart POSTs; the server content-sniffs every upload (avatars:
 * PNG/JPEG/GIF/WEBP/SVG, logos: PNG/SVG — ≤ 10 MB pre-resize, auto-downscaled
 * to ≤ 512px server-side) and returns `{url}`. Callers should pass files
 * through ImageCropModal first: it crops (circle/rect) and downscales
 * (avatar ≤ 512, chat ≤ 2048) so big photos never hit the wire at full size.
 */
export const mediaApi = {
	async uploadAvatar(file: File): Promise<{ url: string }> {
		return mediaUpload(`${API_BASE}/media/avatar`, file);
	},
	async deleteAvatar(): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/media/avatar`, { method: "DELETE" });
		if (!response.ok) throw new Error(`Failed to remove avatar (${response.status})`);
	},
	async uploadTeamLogo(teamId: string, file: File): Promise<{ url: string }> {
		return mediaUpload(`${API_BASE}/media/teams/${teamId}/logo`, file);
	},
	async deleteTeamLogo(teamId: string): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/media/teams/${teamId}/logo`, { method: "DELETE" });
		if (!response.ok) throw new Error(`Failed to remove team logo (${response.status})`);
	},
	async uploadStreamLogo(streamId: string, file: File): Promise<{ url: string }> {
		return mediaUpload(`${API_BASE}/media/streams/${streamId}/logo`, file);
	},
	async deleteStreamLogo(streamId: string): Promise<void> {
		const response = await fetchWithAuth(`${API_BASE}/media/streams/${streamId}/logo`, { method: "DELETE" });
		if (!response.ok) throw new Error(`Failed to remove stream logo (${response.status})`);
	},
};

async function mediaUpload(url: string, file: File): Promise<{ url: string }> {
	const body = new FormData();
	body.append("file", file);
	const response = await fetchWithAuth(url, { method: "POST", body });
	if (!response.ok) {
		let detail = `Upload failed (${response.status})`;
		try {
			const data = await response.json();
			if (data?.detail) detail = data.detail;
		} catch {
			/* keep default */
		}
		throw new Error(detail);
	}
	return response.json();
}

/**
 * User presence snapshot (online / away / offline).
 * Live updates arrive via `presence.updated` on the omni socket — this
 * hydrates the initial map at boot.
 */
export const presenceApi = {
	async get(ids?: string[]): Promise<{
		statuses: Record<string, string>;
		/** Raw last_seen stamps (ISO) per user — "offline for N days" labels. */
		last_seen?: Record<string, string | null>;
		as_of?: string;
	}> {
		const qs = ids?.length ? `?ids=${ids.join(",")}` : "";
		const response = await fetchWithAuth(`${API_BASE}/presence${qs}`);
		if (!response.ok) throw new Error(`presence ${response.status}`);
		return response.json();
	},
};

// ── Feature flags (EnterpriseFlow) ───────────────────────────────────────

export const featuresApi = {
	/** Effective enterprise flags (server is the enforcement authority). */
	async get(): Promise<FeatureFlags> {
		const response = await fetchWithAuth(`${API_BASE}/features`);
		if (!response.ok) throw new Error(`features ${response.status}`);
		return response.json();
	},
};

