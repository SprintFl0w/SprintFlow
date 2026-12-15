/**
 * Moderation API — the three-tier moderation surface (2026-12).
 *
 * Stream scope: owner + assigned-team admins (D1) warn/mute/remove members;
 * bans are stream-owner/SU only (structure). Team scope: admin/owner kick
 * (D3 rejoin-approval flow) and change roles (D2 — only the owner demotes
 * an admin). Org scope: superuser suspend/reinstate + the audit log.
 *
 * Wire casing: moderation request bodies are camelCase (admin house style);
 * stream-scoped list payloads return snake_case rows.
 */
import { API_BASE, fetchWithAuth } from "./_client";

export interface ModerationRestriction {
	user_id: string;
	user_name?: string | null;
	can_post: boolean;
	muted_until?: string | null;
	dm_blocked: boolean;
	reason?: string | null;
	imposed_at?: string | null;
}

export interface ModerationBan {
	user_id: string;
	user_name?: string | null;
	reason?: string | null;
	created_at?: string | null;
}

export interface RejoinRequestRow {
	id: string;
	user_id: string;
	user_name?: string | null;
	message?: string | null;
	status: "pending" | "approved" | "denied" | string;
	requested_at?: string | null;
}

async function post<T>(path: string, body: unknown): Promise<T> {
	const res = await fetchWithAuth(`${API_BASE}${path}`, {
		method: "POST",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify(body),
	});
	if (!res.ok) {
		const detail = await res.json().catch(() => null);
		throw new Error(detail?.detail ?? `Moderation request failed (${res.status})`);
	}
	return (await res.json()) as T;
}

async function del<T>(path: string): Promise<T> {
	const res = await fetchWithAuth(`${API_BASE}${path}`, { method: "DELETE" });
	if (!res.ok) {
		const detail = await res.json().catch(() => null);
		throw new Error(detail?.detail ?? `Moderation request failed (${res.status})`);
	}
	return (await res.json()) as T;
}

export const moderationApi = {
	// ── stream scope ─────────────────────────────────────────────────
	async warnInStream(streamId: string, userId: string, reason?: string) {
		return post<{ id: string }>(`/api/streams/${streamId}/moderation/warn`, {
			user_id: userId,
			scope_type: "stream",
			scope_id: streamId,
			reason,
		});
	},

	async restrict(streamId: string, userId: string, opts: { muteMinutes?: number | null; blockDm?: boolean; reason?: string } = {}) {
		return post<RestrictResponse>(`/api/streams/${streamId}/moderation/restrictions`, {
			user_id: userId,
			mute_minutes: opts.muteMinutes ?? null,
			block_dm: opts.blockDm ?? false,
			reason: opts.reason,
		});
	},

	async liftRestriction(streamId: string, userId: string) {
		return del<{ lifted: boolean }>(`/api/streams/${streamId}/moderation/restrictions/${userId}`);
	},

	async ban(streamId: string, userId: string, reason?: string) {
		return post<{ user_id: string }>(`/api/streams/${streamId}/moderation/bans`, { user_id: userId, reason });
	},

	async unban(streamId: string, userId: string) {
		return del<{ unbanned: boolean }>(`/api/streams/${streamId}/moderation/bans/${userId}`);
	},

	async removeSubscriber(streamId: string, userId: string) {
		return post<{ removed: boolean }>(`/api/streams/${streamId}/moderation/remove/${userId}`, {});
	},

	async listRestrictions(streamId: string): Promise<{ restrictions: ModerationRestriction[] }> {
		const res = await fetchWithAuth(`${API_BASE}/api/streams/${streamId}/moderation/restrictions`);
		if (!res.ok) return { restrictions: [] };
		return (await res.json()) as { restrictions: ModerationRestriction[] };
	},

	async listBans(streamId: string): Promise<{ bans: ModerationBan[] }> {
		const res = await fetchWithAuth(`${API_BASE}/api/streams/${streamId}/moderation/bans`);
		if (!res.ok) return { bans: [] };
		return (await res.json()) as { bans: ModerationBan[] };
	},

	// ── team scope ───────────────────────────────────────────────────
	async kickFromTeam(teamId: string, userId: string, reason?: string) {
		return post<{ kicked: boolean }>(`/api/teams/${teamId}/moderation/kick`, { user_id: userId, reason });
	},

	async changeRole(teamId: string, userId: string, role: "ADMIN" | "MEMBER") {
		return post<{ role: string }>(`/api/teams/${teamId}/moderation/role/${userId}`, { role });
	},

	async listRejoinRequests(teamId: string, includeDecided = false): Promise<{ requests: RejoinRequestRow[] }> {
		const res = await fetchWithAuth(
			`${API_BASE}/api/teams/${teamId}/moderation/rejoin-requests?include_decided=${includeDecided}`,
		);
		if (!res.ok) return { requests: [] };
		return (await res.json()) as { requests: RejoinRequestRow[] };
	},

	async decideRejoin(teamId: string, requestId: string, approve: boolean, note?: string) {
		return post<{ status: string }>(
			`/api/teams/${teamId}/moderation/rejoin-requests/${requestId}`,
			{ approve, note },
		);
	},

	async requestRejoin(teamId: string, message?: string) {
		return post<{ status: string }>(`/api/teams/${teamId}/rejoin-requests`, { message });
	},

	// ── org scope (superuser) ────────────────────────────────────────
	async suspend(userId: string, reason?: string) {
		return post<{ is_active: boolean }>(`/api/admin/moderation/suspend/${userId}`, { reason });
	},

	async reinstate(userId: string) {
		return post<{ is_active: boolean }>(`/api/admin/moderation/reinstate/${userId}`, {});
	},
};

interface RestrictResponse {
	user_id: string;
	stream_id: string;
	can_post: boolean;
	muted_until?: string | null;
	dm_blocked: boolean;
	reason?: string | null;
}
