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
import type { OffsetPage } from "./_client";

export interface AdminSettings {
	allowDms: boolean;
	/** EFFECTIVE enterprise feature flags (env pins included on read). */
	features?: Partial<FeatureFlags>;
	/** Workspace edition template — 'vanilla' | 'default' | 'enterprise'. */
	template?: string;
	/** Org-wide sprint gate. `disabled: true` turns sprints off for EVERY
	 *  stream (dominates per-stream switches; bulk-mirrors their rows). */
	sprints?: { disabled?: boolean };
}

/** Result of POST /api/admin/sprints/close-all. */
export interface CloseAllSprintsResult {
	closed: number;
	skipped: number;
	carried: number;
	planned_remaining: number;
	streams: string[];
	sprints: { sprint_id: string; name: string; stream_id: string; completed: number; carried: number }[];
	errors: { sprint_id: string; name: string; reason: string }[];
}

export const adminSettingsApi = {
	/** Current org-wide settings (403 for non-superusers). */
	async get(): Promise<AdminSettings> {
		const response = await fetchWithAuth(`${API_BASE}/admin/settings`);
		if (!response.ok) throw new Error("Failed to load admin settings");
		return response.json();
	},

	/** Update org-wide settings; returns the stored values.
	 *  Partial on purpose — omitted keys stay unchanged server-side.
	 *  `template` is applied FIRST; explicit `features`/`sprints` in the
	 *  same patch win over the preset. */
	async update(patch: Partial<AdminSettings>): Promise<AdminSettings> {
		const response = await fetchWithAuth(`${API_BASE}/admin/settings`, {
			method: "PATCH",
			body: JSON.stringify(patch),
		});
		if (!response.ok) {
			const body = await response
				.json()
				.catch(() => ({}) as Record<string, string>);
			throw new Error(body.title || body.detail || "Failed to save settings");
		}
		return response.json();
	},
};

export const adminSprintsApi = {
	/** Close every active sprint org-wide (superuser action).
	 *  Per-sprint close semantics: checked-in tasks auto-done, points paid,
	 *  unfinished tasks carry to the next planned sprint — or the backlog
	 *  when that stream has sprints disabled. Nothing is activated. */
	async closeAll(): Promise<CloseAllSprintsResult> {
		const response = await fetchWithAuth(`${API_BASE}/admin/sprints/close-all`, {
			method: "POST",
		});
		if (!response.ok) {
			const body = await response
				.json()
				.catch(() => ({}) as Record<string, string>);
			throw new Error(body.title || body.detail || "Failed to close sprints");
		}
		return response.json();
	},
};

// ── Stream subscriptions ─────────────────────────────────────────────
// Membership layer: join/leave, subscriber list, invite teams/users.

export interface SprintyBot {
	/** The bot's live user-account id (this is what DMs target). */
	user_id?: string;
	id?: string;
	name?: string | null;
	slug?: string | null;
	is_bot?: boolean;
}

export interface AdminDashboardStats {
	total_users: number;
	active_users: number;
	verified_users: number;
	total_teams: number;
	new_users_today: number;
	new_users_week: number;
	events_today: number;
}

export interface AdminActivityEntry {
	id: string;
	action: string;
	// snake_case copies (plain struct path — absent on the camelized wire)
	created_at?: string;
	actor_email?: string | null;
	target_label?: string | null;
	// camelCase copies — ActivityLogEntry is a CamelizedBaseStruct on the wire
	createdAt?: string;
	actorEmail?: string | null;
	targetLabel?: string | null;
}

/** One task of mine inside a sprint (dashboard sprint preview). */
export interface DashboardSprintTask {
	topic_id: string;
	task_id?: string | null;
	subject: string;
	status: string;
	priority: string;
	due_date?: string | null;
	/** 2026-11 sprint check-in batch: this task's status semantic is
	 *  checked-in (the assignee already acknowledged it). */
	checked_in?: boolean;
}

/** One sprint preview row of GET /api/sprints/mine (plain dict — snake_case). */
export interface DashboardSprint {
	sprint_id: string;
	name: string;
	status: "active" | "planned" | "closed" | string;
	starts_at: string;
	ends_at: string;
	stream_id: string;
	stream_name?: string | null;
	doc_topic_id?: string | null;
	total: number;
	completed: number;
	percent: number;
	my_tasks: DashboardSprintTask[];
	my_tasks_total: number;
	/** 2026-11 sprint check-in batch: my not-completed-not-checked-in count
	 *  in this sprint — the per-sprint "Check in all (N)" target set size. */
	my_unchecked_count?: number;
}

export interface DashboardActiveCall {
	room: string;
	participant_count?: number;
	ended_by?: string | null;
	// snake_case copies (plain struct path)
	topic_id?: string | null;
	stream_id?: string | null;
	stream_name?: string | null;
	is_dm?: boolean;
	// camelCase copies — ActiveCall is a CamelizedBaseStruct on the wire
	topicId?: string | null;
	streamId?: string | null;
	label?: string | null;
	streamName?: string | null;
	isDm?: boolean;
	participantCount?: number;
}

/** Bots list coalescing — one GET /api/bots per TTL window. */
const BOTS_TTL_MS = 60_000;
let botsCache: { at: number; promise: Promise<SprintyBot[]> } | null = null;

/** My-sprints in-flight dedup — interval-driven read, concurrent callers only. */
let mySprintsInflight: { key: string; promise: Promise<DashboardSprint[]> } | null = null;

export const dashboardApi = {
	/** Every system bot (Sprinty) with live user ids.
	 *
	 * perf(2026-10-25 boot-burst): ChatBox's mention merge, mentions.ts's
	 * fetchBots and the omnibox all want this list in one boot — one request
	 * per TTL window, shared in-flight promise (the entry holds the promise,
	 * so concurrent first callers coalesce). Failures evict. Bots
	 * effectively never change mid-session; the old mentions.ts cache was
	 * session-long anyway. */
	async bots(): Promise<SprintyBot[]> {
		const cached = botsCache;
		if (cached && Date.now() - cached.at < BOTS_TTL_MS) return cached.promise;
		const promise = (async () => {
			const response = await fetchWithAuth(`${API_BASE}/bots`);
			if (!response.ok) throw new Error(`Failed to fetch bots: ${response.status}`);
			const data = await response.json();
			return (data.bots ?? []) as SprintyBot[];
		})();
		const entry = { at: Date.now(), promise };
		botsCache = entry;
		promise.catch(() => {
			// don't cache failures — evict unless a newer entry replaced us
			if (botsCache === entry) botsCache = null;
		});
		return promise;
	},

	/** All topics assigned to me across every stream (My Work widget). */
	async myTopics(userId: string): Promise<Topic[]> {
		return fetchAllPages<Topic>("/topics", {
			pageSize: 100,
			extra: { assignee_id: userId, exclude_lobby: "true" },
		});
	},

	/**
	 * Sprint previews for the dashboard widget (GET /api/sprints/mine).
	 * Superusers get EVERY sprint with `view: "all"` (the server default);
	 * regular users always get only the sprints holding their assigned
	 * tasks — the server clamps `view` for them either way.
	 *
	 * perf(2026-10-25): in-flight dedup ONLY (no TTL) — the widget
	 * reconciles every 60s on purpose, so only CONCURRENT boot callers
	 * share one request.
	 */
	async mySprints(view?: "all" | "mine"): Promise<DashboardSprint[]> {
		const key = view ?? "mine";
		if (mySprintsInflight?.key === key) return mySprintsInflight.promise;
		const promise = (async () => {
			const qs = view ? `?view=${view}` : "";
			const response = await fetchWithAuth(`${API_BASE}/sprints/mine${qs}`);
			if (!response.ok) throw new Error(`sprints/mine ${response.status}`);
			const data = await response.json();
			return (data.sprints as DashboardSprint[]) ?? [];
		})();
		mySprintsInflight = { key, promise };
		promise.catch(() => {
			if (mySprintsInflight?.promise === promise) mySprintsInflight = null;
		});
		return promise;
	},

	/** Admin system statistics (superuser only). */
	async adminStats(): Promise<AdminDashboardStats> {
		const response = await fetchWithAuth(`${API_BASE}/admin/dashboard/stats`);
		if (!response.ok) throw new Error(`admin stats ${response.status}`);
		return response.json();
	},

	/** Admin recent activity — audit-log entries (superuser only). */
	async adminActivity(limit = 10, hours = 24): Promise<AdminActivityEntry[]> {
		const params = new URLSearchParams({ limit: String(limit), hours: String(hours) });
		const response = await fetchWithAuth(
			`${API_BASE}/admin/dashboard/activity?${params.toString()}`,
		);
		if (!response.ok) throw new Error(`admin activity ${response.status}`);
		const data = await response.json();
		return data.activities ?? [];
	},

	/** Live calls. `view=all` is superuser-only (others are silently clamped). */
	async activeCalls(view?: "all"): Promise<DashboardActiveCall[]> {
		const url = view ? `${API_BASE}/calls/active?view=${view}` : `${API_BASE}/calls/active`;
		const response = await fetchWithAuth(url);
		if (!response.ok) throw new Error(`calls/active ${response.status}`);
		const data = await response.json();
		return Array.isArray(data) ? data : (data.items ?? []);
	},
};

// ── Agent settings (Sprinty model config + tool governance) ──────────

/** camelCase on the wire — the backend struct is a CamelizedBaseStruct. */
export interface SprintyAgentSettings {
	enabled: boolean;
	provider: string;
	baseUrl: string;
	model: string;
	temperature: number;
	maxIterations: number;
	allowedTools: string[];
	deniedTools: string[];
	/** Danger zone (2026-11) — external web / browser / scheduling switches. */
	webAccess: "off" | "read" | "full";
	webAllowedDomains: string[];
	webDeniedDomains: string[];
	webAllowPrivateAddresses: boolean;
	webMaxResponseChars: number;
	webTimeoutS: number;
	allowBrowser: boolean;
	browserBin: string;
	browserAllowedCommands: string[];
	allowScheduling: boolean;
	/** Skill packs currently injected into the prompt (derived). */
	activeSkills: string[];
	hasApiKey: boolean;
	apiKeyHint: string | null;
	source: "database" | "environment";
}

export interface AgentToolInfo {
	name: string;
	description: string;
	admin_only: boolean;
}

export interface AgentSkillInfo {
	name: string;
	title: string;
	description: string;
	requires: string;
	active: boolean;
}

export const adminAgentApi = {
	/** Effective Sprinty model configuration (api_key masked). */
	async getSprinty(): Promise<SprintyAgentSettings> {
		const response = await fetchWithAuth(`${API_BASE}/admin/agent/sprinty`);
		if (!response.ok) throw new Error("Failed to load agent settings");
		return response.json();
	},

	/** Partial update — omitted keys stay; api_key: null clears to env. */
	async updateSprinty(patch: Record<string, unknown>): Promise<SprintyAgentSettings> {
		const response = await fetchWithAuth(`${API_BASE}/admin/agent/sprinty`, {
			method: "PATCH",
			body: JSON.stringify(patch),
		});
		if (!response.ok) {
			const body = await response.json().catch(() => ({}) as Record<string, string>);
			throw new Error(body.title || body.detail || "Failed to save agent settings");
		}
		return response.json();
	},

	/** Every agent tool with its description (governance checklist). */
	async toolCatalog(): Promise<AgentToolInfo[]> {
		const response = await fetchWithAuth(`${API_BASE}/admin/agent/tools`);
		if (!response.ok) throw new Error("Failed to load tool catalog");
		return response.json();
	},

	/** Installed skill packs + which are currently active. */
	async skillCatalog(): Promise<AgentSkillInfo[]> {
		const response = await fetchWithAuth(`${API_BASE}/admin/agent/skills`);
		if (!response.ok) throw new Error("Failed to load skill catalog");
		return response.json();
	},
};
