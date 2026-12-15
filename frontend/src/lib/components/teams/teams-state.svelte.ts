/**
 * TeamManagement reactive state — Svelte 5 runes module (class fields).
 *
 * One instance per page mount, owned by `TeamManagement.svelte`. All
 * mutable page state lives here as `$state` class fields so components
 * read/write `store.field` with full rune reactivity.
 *
 * Preserved behaviors (do not drift):
 *  - Team DM switch: saved on change via `teamsApi.setAllowDms` (PATCH
 *    /api/teams/{id}, camelCase `allowDms`); `allowDmsDraft` is a MIRRORED
 *    checkbox state so a failed save snaps the switch back to the SERVER
 *    value (a one-way `checked={…}` cannot rewrite the DOM).
 *  - Member removal sends the wire key `userName` = the member's EMAIL —
 *    `TeamMemberModify` is a CamelizedBaseStruct; `user_name` 400s.
 *  - The admin's current team selection survives reloads (add/remove
 *    member and role changes re-run `loadData()`); fall back to the first
 *    team only when nothing is selected or it no longer exists.
 */
import { getApiUrl } from "$lib/api/config";
import { teamsApi, mediaApi, moderationApi, type RejoinRequestRow } from "$lib/services/api";
import { dmPolicy } from "$lib/services/dm-policy.svelte";
import { confirmDialog, promptDialog } from "$lib/services/dialogs.svelte";
import { getSessionUserId } from "$lib/services/session";
import type { Team, User } from "$lib/types";
import {
	addableUsers,
	enrichMembers,
	isTeamManager,
	normalizeTeamRow,
	normalizeUsersPayload,
	type TeamWithMembers,
} from "./teams-helpers";

export class TeamsState {
	loading = $state(true);
	error = $state("");
	notice = $state("");
	teams = $state<Team[]>([]);
	allUsers = $state<User[]>([]);
	selectedTeamId = $state<string | null>(null);
	showCreateTeam = $state(false);
	showAddMember = $state(false);
	// multi-select add — pick many users, add them all in one request
	pickedUserIds = $state<Record<string, boolean>>({});
	pickerQuery = $state("");
	addingMembers = $state(false);
	selectedTeam = $state<TeamWithMembers | null>(null);
	// team logo upload
	uploadingLogo = $state(false);
	/** Picked file waiting in the crop editor (rect/circle, ≤ 512px out). */
	pendingLogoCrop = $state<File | null>(null);
	/** Team DM switch — saved on change (PATCH /api/teams/{id}, camelCase). */
	savingDms = $state(false);
	// Mirrored checkbox state: on a failed save the SERVER value must snap the
	// switch back, which a one-way `checked={…}` cannot do (the expression's
	// value never changed, so Svelte would not rewrite the DOM).
	allowDmsDraft = $state(true);

	// ── Moderation (2026-12) ────────────────────────────────────────────
	// D3: kick = rejoin-approval flow. The kicked user may file a request;
	// team admins/owners approve (re-add at MEMBER) or deny it here.
	rejoinRequests = $state<RejoinRequestRow[]>([]);
	loadingRejoin = $state(false);

	// ---------------------------------------------------------------- data
	async loadData(): Promise<void> {
		this.loading = true;
		this.error = "";
		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = {};
			if (token) headers["Authorization"] = `Bearer ${token}`;

			// Load teams from public endpoint
			const teamsRes = await fetch(getApiUrl("/teams?pageSize=100"), { headers });
			const usersRes = await fetch(getApiUrl("/users/public?pageSize=1000"), { headers });

			if (teamsRes.ok && usersRes.ok) {
				const teamsData = await teamsRes.json();
				const usersRaw = await usersRes.json();

				// Teams: always object with items
				this.teams = ((teamsData.items || teamsData) as any[]).map(normalizeTeamRow);
				this.allUsers = normalizeUsersPayload(usersRaw);

				// Keep the admin's current selection across reloads — add/remove
				// member and role changes all re-run loadData(), and resetting to
				// teams[0] every time made the page "reset to the first team
				// after update". Fall back to the first team only when nothing is
				// selected or the selected team no longer exists.
				if (this.teams.length > 0) {
					if (!this.selectedTeamId || !this.teams.some((t) => t.id === this.selectedTeamId)) {
						this.selectedTeamId = this.teams[0].id;
					}
				} else {
					this.selectedTeamId = null;
				}

				// Always refresh selectedTeam after loading data
				if (this.selectedTeamId) {
					this.selectedTeam = this.getSelectedTeam();
				}
			} else {
				throw new Error("Failed to load data");
			}
		} catch (e: any) {
			console.error("Load error:", e);
			this.error = e.message || "Failed to load team management data";
		} finally {
			this.loading = false;
		}
	}

	/** Re-derive the selected team (after data loads or selection changes). */
	refreshSelected(): void {
		if (this.selectedTeamId) {
			this.selectedTeam = this.getSelectedTeam();
		}
	}

	getSelectedTeam(): TeamWithMembers | null {
		if (!this.selectedTeamId) return null;
		const team = this.teams.find((t) => t.id === this.selectedTeamId);
		if (!team) return null;
		// Enrich members with user info from allUsers
		return {
			...team,
			members: enrichMembers(team, this.allUsers),
		} as TeamWithMembers;
	}

	// ------------------------------------------------------- member picking
	getAddableUsers(): User[] {
		const memberIds = new Set((this.selectedTeam?.members || []).map((m) => String(m.user_id)));
		return addableUsers(this.allUsers, memberIds, this.pickerQuery);
	}

	getPickedCount(): number {
		return Object.values(this.pickedUserIds).filter(Boolean).length;
	}

	togglePicked(userId: string, checked: boolean): void {
		this.pickedUserIds = { ...this.pickedUserIds, [userId]: checked };
	}

	async addMembers(): Promise<void> {
		const teamId = this.selectedTeamId;
		if (!teamId) return;
		const userIds = Object.entries(this.pickedUserIds)
			.filter(([, v]) => v)
			.map(([k]) => k);
		if (!userIds.length) return;

		this.addingMembers = true;
		this.error = "";
		this.notice = "";
		try {
			const result = await teamsApi.addMembersBatch(teamId, userIds);
			const added = result.added?.length ?? 0;
			const already = result.already_member?.length ?? 0;
			const unknown = result.unknown?.length ?? 0;
			const parts = [
				added ? `${added} member${added > 1 ? "s" : ""} added` : "",
				already ? `${already} already in team` : "",
				unknown ? `${unknown} unknown` : "",
			].filter(Boolean);
			this.notice = parts.join(" · ") || "Nothing to add";
			this.pickedUserIds = {};
			await this.loadData();
			setTimeout(() => (this.notice = ""), 3000);
		} catch (e: any) {
			console.error("Error adding members:", e);
			this.error = e.message || "Failed to add members";
		} finally {
			this.addingMembers = false;
		}
	}

	// ---------------------------------------------------------------- logo
	/** Superuser, team owner, or team ADMIN — the people who manage a team. */
	canManageTeam(team: TeamWithMembers | null): boolean {
		if (!team) return false;
		try {
			const raw = localStorage.getItem("user");
			const me = raw ? JSON.parse(raw) : null;
			return isTeamManager(me, team, me?.id ?? getSessionUserId());
		} catch {
			return false;
		}
	}

	/** Superuser, team owner, or team ADMIN may set the logo. */
	canManageLogo(team: TeamWithMembers | null): boolean {
		return this.canManageTeam(team);
	}

	/** A file picked for the logo: images detour through the crop editor
	 *  (rect default, circle available; leaves it auto-resized ≤ 512px). */
	async pickLogoFile(file: File): Promise<void> {
		if (!this.selectedTeamId) return;
		if (file.type.startsWith("image/")) {
			this.pendingLogoCrop = file;
			return;
		}
		await this.uploadLogoFile(file);
	}

	async uploadLogoFile(file: File): Promise<void> {
		const teamId = this.selectedTeamId;
		if (!teamId) return;
		this.uploadingLogo = true;
		this.error = "";
		this.notice = "";
		try {
			const { url } = await mediaApi.uploadTeamLogo(teamId, file);
			this.teams = this.teams.map((t) => (t.id === teamId ? { ...t, logo_url: url } : t));
			if (this.selectedTeam && this.selectedTeam.id === teamId) {
				this.selectedTeam = { ...this.selectedTeam, logo_url: url };
			}
			this.notice = "Team logo updated";
			setTimeout(() => (this.notice = ""), 3000);
		} catch (e: any) {
			this.error = e?.message || "Failed to upload team logo";
		} finally {
			this.uploadingLogo = false;
		}
	}

	async removeLogo(): Promise<void> {
		const teamId = this.selectedTeamId;
		if (!teamId) return;
		try {
			await mediaApi.deleteTeamLogo(teamId);
			this.teams = this.teams.map((t) => (t.id === teamId ? { ...t, logo_url: null } : t));
			if (this.selectedTeam && this.selectedTeam.id === teamId) {
				this.selectedTeam = { ...this.selectedTeam, logo_url: null };
			}
		} catch (e: any) {
			this.error = e?.message || "Failed to remove team logo";
		}
	}

	// ------------------------------------------------------ team messaging
	/** Team DM switch — the click's own `checked` value is passed in so the
	 *  mirrored draft and the save never disagree (bind:checked + the
	 *  snap-back below share it). */
	async toggleAllowDms(next: boolean): Promise<void> {
		const team = this.selectedTeam;
		if (!team || this.savingDms) return;
		this.allowDmsDraft = next;
		this.savingDms = true;
		this.error = "";
		this.notice = "";
		try {
			await teamsApi.setAllowDms(team.id, next);
			this.teams = this.teams.map((t) => (t.id === team.id ? { ...t, allow_dms: next } : t));
			if (this.selectedTeam && this.selectedTeam.id === team.id) {
				this.selectedTeam = { ...this.selectedTeam, allow_dms: next };
			}
			this.notice = next
				? "Direct messages enabled for this team"
				: "Direct messages disabled for this team's members";
			setTimeout(() => (this.notice = ""), 3000);
			// the caller may BE one of those members — re-read our own affordances
			void dmPolicy.refresh();
		} catch (e: any) {
			this.error = e?.message || "Failed to update the team's DM setting";
			this.allowDmsDraft = team.allow_dms ?? true;
		} finally {
			this.savingDms = false;
		}
	}

	// ------------------------------------------------------ member actions
	async removeMember(member: { user_id: string; user_name: string }): Promise<void> {
		const teamId = this.selectedTeamId;
		if (!teamId || !member.user_id) return;

		if (
			!(await confirmDialog({
				title: "Remove member",
				message: `Remove ${member.user_name} from this team?`,
				confirmText: "Remove",
				danger: true,
			}))
		)
			return;

		try {
			const token = localStorage.getItem("token");
			const headers: Record<string, string> = {
				"Content-Type": "application/json",
			};
			if (token) headers["Authorization"] = `Bearer ${token}`;

			const user = this.allUsers.find((u) => u.id === member.user_id);
			if (!user) return;

			const res = await fetch(getApiUrl(`/teams/${teamId}/members`), {
				method: "DELETE",
				headers,
				body: JSON.stringify({
					// ⚠️ TeamMemberModify is a CamelizedBaseStruct — the wire
					// key is `userName`. `user_name` 400s ("Object missing
					// required field userName") so removal silently failed
					// while adding (which sends userName) worked.
					userName: user.email,
				}),
			});

			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				throw new Error(data.detail || "Failed to remove member");
			}

			await this.loadData();
		} catch (e: any) {
			this.error = e.message || "Failed to remove member";
		}
	}

	async changeRole(member: { user_id: string }, newRole: string): Promise<void> {
		const teamId = this.selectedTeamId;
		if (!teamId || !member.user_id) return;

		// Convert to uppercase to match backend enum (MEMBER, ADMIN)
		const role = newRole.toUpperCase();
		const userId = String(member.user_id);

		try {
			// Moderation endpoint (2026-12): enforces the D2 rule — a team
			// admin cannot demote another admin; the server's 403 detail
			// ("Only the team owner can demote an admin…") surfaces here.
			await moderationApi.changeRole(teamId, userId, role === "ADMIN" ? "ADMIN" : "MEMBER");
			await this.loadData();
		} catch (e: any) {
			this.error = e?.message || "Failed to update role";
		}
	}

	// ── moderation (D3 rejoin flow) ─────────────────────────────────────

	/** Kick = remove WITH a rejoin-approval path (D3): the member is removed
	 *  now and may request to come back; admins decide from this page. */
	async kickMember(member: { user_id: string; user_name: string }): Promise<void> {
		const teamId = this.selectedTeamId;
		if (!teamId || !member.user_id) return;

		const reason = await promptDialog({
			title: `Kick ${member.user_name}`,
			message: "They are removed now and may request to rejoin; you approve or deny here.",
			placeholder: "Reason (optional)",
		});
		if (reason === null) return;

		try {
			await moderationApi.kickFromTeam(teamId, member.user_id, reason || undefined);
			await this.loadData();
			await this.loadRejoinRequests();
		} catch (e: any) {
			this.error = e?.message || "Failed to kick member";
		}
	}

	async loadRejoinRequests(): Promise<void> {
		const teamId = this.selectedTeamId;
		if (!teamId) {
			this.rejoinRequests = [];
			return;
		}
		this.loadingRejoin = true;
		try {
			const res = await moderationApi.listRejoinRequests(teamId);
			this.rejoinRequests = res.requests;
		} catch {
			this.rejoinRequests = [];
		} finally {
			this.loadingRejoin = false;
		}
	}

	async decideRejoin(requestId: string, approve: boolean): Promise<void> {
		const teamId = this.selectedTeamId;
		if (!teamId) return;
		try {
			await moderationApi.decideRejoin(teamId, requestId, approve);
			await this.loadData();
			await this.loadRejoinRequests();
		} catch (e: any) {
			this.error = e?.message || "Failed to decide the rejoin request";
		}
	}
}
