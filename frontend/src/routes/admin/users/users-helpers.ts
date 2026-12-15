/**
 * Pure helpers for the admin Users page — no Svelte imports, no fetching.
 * The payload shapes below mirror the camelCase admin wire format the
 * backend returns (with snake_case fallbacks for older rows).
 */

export interface TeamMembership {
	userId: string;
	name?: string | null;
}

export interface TeamInfo {
	teamId: string;
	teamName: string;
	isOwner: boolean;
	role: string;
	logoUrl?: string | null;
	members?: TeamMembership[];
}

export interface AdminUser {
	id: string;
	email: string;
	username: string | null;
	name: string | null;
	phone: string | null;
	avatarUrl?: string | null;
	isActive: boolean;
	isSuperuser: boolean;
	isVerified: boolean;
	createdAt: string;
	updatedAt: string;
	loginCount: number;
	teams?: TeamInfo[];
}

export interface FilterState {
	status: "all" | "active" | "inactive";
	role: "all" | "superuser" | "regular";
	search: string;
}

/** Form state for the create/edit modal. */
export interface UserFormState {
	email: string;
	username: string;
	name: string;
	password: string;
	isActive: boolean;
	isSuperuser: boolean;
	/** Selected team IDs for the multi-team assignment picker. */
	teamIds: string[];
}

/** Defaults for the create-user form (matches the old openCreateModal reset). */
export function emptyForm(): UserFormState {
	return {
		email: "",
		username: "",
		name: "",
		password: "",
		isActive: true,
		isSuperuser: false,
		teamIds: [],
	};
}

/**
 * One-time form snapshot for the edit modal. Callers mount the modal fresh
 * per open ({#if showCreateModal || editingUser}), so reading the user +
 * teams list ONCE here reproduces the old openEditModal prefill /
 * openCreateModal reset without a reactive read inside a $state initializer.
 */
export function buildInitialForm(u: AdminUser | null, allTeams: TeamInfo[]): UserFormState {
	if (!u) return emptyForm();
	return {
		email: u.email,
		username: u.username || "",
		name: u.name || "",
		password: "",
		isActive: u.isActive,
		isSuperuser: u.isSuperuser,
		teamIds: initialTeamIdsFor(u, allTeams),
	};
}

/** Authorization headers, with JSON content type for request bodies. */
export function adminHeaders(token: string, json = false): Record<string, string> {
	const headers: Record<string, string> = {
		Authorization: `Bearer ${token}`,
	};
	if (json) headers["Content-Type"] = "application/json";
	return headers;
}

/**
 * Error message extraction — Litestar puts the human-readable reason in the
 * body's `title`, most admin endpoints use `detail`.
 */
export function apiErrorMessage(data: any, fallback: string): string {
	return data?.detail || data?.title || data?.message || fallback;
}

/**
 * Normalize a raw /admin/users row into the AdminUser shape the UI reads.
 * Backend returns camelCase: teams with teamId, teamName, isOwner.
 */
export function normalizeRawUser(u: any): AdminUser {
	const teams = (u.teams || []).map((t: any) => ({
		teamId: t.teamId || t.team_id,
		teamName: t.teamName || t.team_name,
		isOwner: t.isOwner ?? t.is_owner ?? false,
		role: t.role || "member",
	}));

	return {
		id: u.id,
		email: u.email,
		username: u.username || null,
		name: u.name || null,
		phone: u.phone || null,
		avatarUrl: u.avatarUrl ?? u.avatar_url ?? null,
		isActive: u.isActive ?? u.is_active ?? false,
		isSuperuser: u.isSuperuser ?? u.is_superuser ?? false,
		isVerified: u.isVerified ?? u.is_verified ?? false,
		createdAt: u.createdAt || u.created_at || "",
		updatedAt: u.updatedAt || u.updated_at || "",
		loginCount: u.loginCount ?? u.login_count ?? 0,
		teams,
	};
}

/** Normalize a raw /teams row (camelCase, embedded membership rows). */
export function normalizeRawTeam(t: any): TeamInfo {
	return {
		teamId: t.id,
		teamName: t.name,
		isOwner: t.isOwner ?? t.is_owner ?? false,
		role: t.role || "member",
		// uploaded team logo — shown on chips + the assignment picker
		logoUrl: t.logoUrl ?? t.logo_url ?? null,
		// membership rows come embedded in the teams response — they power the
		// Teams column so both admin pages stay in sync
		members: (t.members || []).map((m: any) => ({
			userId: m.userId || m.user_id,
			name: m.name,
		})),
	};
}

/** Teams the user belongs to — derived from the embedded team members. */
export function teamsOfUser(userId: string, allTeams: TeamInfo[]): TeamInfo[] {
	return allTeams.filter((t) => (t.members ?? []).some((m) => m.userId === userId));
}

/**
 * Initial checked team ids for the edit modal. ⚠️ GET /admin/users (LIST)
 * returns AdminUserSummary — it has NO `teams` field, so `u.teams` is always
 * undefined there; fall back to the same embedded-membership rows in the
 * teams list that power the table's Teams column, so the modal always opens
 * with the user's real memberships.
 */
export function initialTeamIdsFor(u: AdminUser, allTeams: TeamInfo[]): string[] {
	return u.teams?.length
		? u.teams.map((t) => t.teamId)
		: teamsOfUser(u.id, allTeams).map((t) => t.teamId);
}

/** Teams matching the assignment picker's search box. */
export function pickableTeams(allTeams: TeamInfo[], query: string): TeamInfo[] {
	const q = query.trim().toLowerCase();
	if (!q) return allTeams;
	return allTeams.filter((t) => t.teamName.toLowerCase().includes(q));
}

export function formatDate(dateStr: string): string {
	const date = new Date(dateStr);
	return date.toLocaleDateString("en-US", {
		year: "numeric",
		month: "short",
		day: "numeric",
	});
}

/** Client-side status/role/search filtering of the users table. */
export function filterUsers(users: AdminUser[], filters: FilterState): AdminUser[] {
	return users.filter((u) => {
		// Status filter
		if (filters.status === "active" && !u.isActive) return false;
		if (filters.status === "inactive" && u.isActive) return false;

		// Role filter
		if (filters.role === "superuser" && !u.isSuperuser) return false;
		if (filters.role === "regular" && u.isSuperuser) return false;

		// Search filter
		if (filters.search.trim()) {
			const query = filters.search.toLowerCase();
			const match =
				u.email.toLowerCase().includes(query) ||
				(u.username && u.username.toLowerCase().includes(query)) ||
				(u.name && u.name.toLowerCase().includes(query));
			if (!match) return false;
		}

		return true;
	});
}
