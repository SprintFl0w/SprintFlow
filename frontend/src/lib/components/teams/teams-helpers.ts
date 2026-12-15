/**
 * TeamManagement pure helpers — no runes, no I/O.
 *
 * Everything here is a plain function over plain data: response row
 * normalization (the team/user serializers are camelized on the wire),
 * member enrichment, role label/color maps and the manage-permission
 * predicate. The reactive state lives in `teams-state.svelte.ts`; the
 * fetch wiring stays there too.
 */
import type { Team, User } from "$lib/types";

/** A member row as the UI consumes it: enriched with user info. */
export interface TeamMemberRow {
	id: string;
	user_id: string;
	user_name: string;
	user_email: string;
	avatar_url: string | null;
	role: string;
	is_owner: boolean;
}

export type TeamWithMembers = Omit<Team, "members"> & {
	logo_url?: string | null;
	members: TeamMemberRow[];
};

/** The slice of the stored "user" localStorage blob the manager check needs. */
export interface StoredUser {
	id?: string;
	isSuperuser?: boolean;
	is_superuser?: boolean;
}

/**
 * Normalize one team row from `GET /api/teams` (the team serializer is
 * camelized — read both casings for the DM switch and the logo).
 */
export function normalizeTeamRow(t: any): Team {
	return {
		id: t.id,
		name: t.name,
		slug: t.slug,
		description: t.description,
		is_active: t.is_active,
		// the team serializer is camelized — read both casings
		allow_dms: t.allowDms ?? t.allow_dms ?? true,
		logo_url: t.logoUrl ?? t.logo_url ?? null,
		members: t.members || [],
		// the serializer also carries these (the old inline mapper dropped them)
		created_at: t.createdAt ?? t.created_at ?? "",
		updated_at: t.updatedAt ?? t.updated_at ?? "",
		member_count: t.memberCount ?? t.member_count ?? 0,
		owner_email: t.ownerEmail ?? t.owner_email ?? null,
	};
}

/**
 * Normalize the users payload of `GET /api/users/public`, which can be a
 * tuple `[items, total]` or an object `{items, total}`.
 */
export function normalizeUsersPayload(usersRaw: any): User[] {
	let usersArray: any[];
	if (Array.isArray(usersRaw)) {
		// Tuple format: [items_array, total]
		usersArray = usersRaw[0] || [];
	} else {
		// Object format: {items: [...], total: ...}
		usersArray = usersRaw.items || usersRaw || [];
	}
	return usersArray.map((u: any) => ({
		id: u.id || u.user_id || "unknown",
		email: u.email,
		name: u.name,
		avatar_url: u.avatarUrl ?? u.avatar_url ?? null,
		is_active: u.isActive,
		is_superuser: u.isSuperuser,
	})) as User[];
}

/**
 * Enrich raw membership rows with user info from the loaded users list.
 * Backend membership rows are camelCase: `{id, userId, name, email,
 * role, isOwner}` — `userId` (not `user_id`) carries the actual user UUID.
 */
export function enrichMembers(team: Team, allUsers: User[]): TeamMemberRow[] {
	return (team.members || []).map((m: any) => {
		const actualUserId = m.userId || m.user_id;
		const user = allUsers.find((u) => u.id === String(actualUserId));
		return {
			id: String(m.id), // Membership ID
			user_id: String(actualUserId), // Actual user UUID (from 'userId' field)
			user_name: m.name || user?.name || "Unknown",
			user_email: m.email || user?.email || "Unknown",
			// the membership rows carry no avatar — enrich from the users list
			avatar_url: user?.avatar_url ?? null,
			role: m.role || "MEMBER",
			is_owner: Boolean(m.isOwner ?? m.is_owner),
		};
	});
}

/**
 * Candidate users for the multi-add picker: humans, active, not already
 * members, filtered by the picker query (name or email, case-insensitive).
 */
export function addableUsers(
	allUsers: User[],
	memberUserIds: Set<string>,
	query: string,
): User[] {
	const q = query.trim().toLowerCase();
	return allUsers
		.filter((u) => u.is_active !== false && !(u as any).is_bot && !memberUserIds.has(String(u.id)))
		.filter((u) => {
			if (!q) return true;
			return (
				(u.name || "").toLowerCase().includes(q) ||
				(u.email || "").toLowerCase().includes(q)
			);
		});
}

/**
 * Superuser, team owner, or team ADMIN — the people who manage a team
 * (and may set its logo / flip the DM switch; PATCH /api/teams/{id} is
 * guarded by `requires_team_admin` server-side).
 */
export function isTeamManager(
	me: StoredUser | null,
	team: TeamWithMembers,
	myId: string | null,
): boolean {
	if (me?.isSuperuser || me?.is_superuser) return true;
	const mine = (team.members || []).find((m) => String(m.user_id) === String(myId));
	return !!mine && (mine.is_owner || mine.role === "ADMIN");
}

export function roleLabel(role: string): string {
	const labels: Record<string, string> = {
		admin: "Admin",
		member: "Member",
	};
	return labels[role] || role;
}

export function roleColor(role: string): string {
	const colors: Record<string, string> = {
		admin: "#FB923C",
		member: "#60A5FA",
	};
	return colors[role] || "#888";
}
