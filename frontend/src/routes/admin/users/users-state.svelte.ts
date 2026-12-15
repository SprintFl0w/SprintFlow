import { getApiUrl } from "$lib/api/config";
import { confirmDialog } from "$lib/services/dialogs.svelte";
import {
	adminHeaders,
	apiErrorMessage,
	filterUsers,
	initialTeamIdsFor,
	normalizeRawTeam,
	normalizeRawUser,
	type AdminUser,
	type FilterState,
	type TeamInfo,
	type UserFormState,
} from "./users-helpers";

/**
 * Reactive state + API mutations for the admin Users page. A $state class
 * (Svelte 5 runes work in .svelte.ts modules); the page owns one instance
 * and the edit modal receives it read-only.
 */
export class UsersState {
	users = $state<AdminUser[]>([]);
	loading = $state(true);
	error = $state("");
	showCreateModal = $state(false);
	editingUser = $state<AdminUser | null>(null);
	/** Available teams for assignment. */
	allTeams = $state<TeamInfo[]>([]);
	/** teams list must be loaded before editing assignments */
	teamsLoading = $state(true);
	filters = $state<FilterState>({
		status: "all",
		role: "all",
		search: "",
	});

	/** Live token getter — the page reads the prop through a closure. */
	#token: () => string;

	constructor(token: () => string) {
		this.#token = token;
	}

	get filteredUsers(): AdminUser[] {
		return filterUsers(this.users, this.filters);
	}

	async loadUsers() {
		this.loading = true;
		this.error = "";
		try {
			// /admin/users is paginated (default page size 25) — fetch all pages
			// so the admin table isn't silently truncated.
			const { fetchAllPages } = await import("$lib/services/api");
			const rawUsers = await fetchAllPages<any>("/admin/users", {
				pageSize: 100,
			});

			this.users = rawUsers.map(normalizeRawUser);
		} catch (e: any) {
			console.error("Failed to load users:", e);
			this.error = e.message || "Failed to load users";
		} finally {
			this.loading = false;
		}
	}

	async loadTeams() {
		this.teamsLoading = true;
		try {
			const res = await fetch(getApiUrl("/teams?pageSize=100"), {
				headers: adminHeaders(this.#token()),
			});
			if (res.ok) {
				const data = await res.json();
				// Backend returns camelCase: id, name, slug, description, isOwner, etc.
				this.allTeams = (data.items || data).map(normalizeRawTeam);
			}
		} catch (e: any) {
			console.error("Failed to load teams:", e);
		} finally {
			this.teamsLoading = false;
		}
	}

	openCreateModal() {
		this.showCreateModal = true;
	}

	/**
	 * Modal open — edit mode. The pre-checked team set comes from the teams
	 * list, so make sure it is loaded before opening (clicking Edit while the
	 * page is still booting would otherwise pre-check nothing and saving
	 * would wipe memberships).
	 */
	async openEditModal(u: AdminUser) {
		if (this.teamsLoading) await this.loadTeams();
		this.editingUser = u;
	}

	closeModal() {
		this.showCreateModal = false;
		this.editingUser = null;
	}

	/**
	 * Create or update from the edit modal's form, then sync the checked
	 * teams via the dedicated replace-membership endpoint. Validation and API
	 * errors land in `error` (rendered inside the modal).
	 */
	async submitForm(form: UserFormState) {
		if (!form.email.trim()) {
			this.error = "Email is required";
			return;
		}
		if (!form.username.trim()) {
			this.error = "Username is required";
			return;
		}
		if (!this.editingUser && !form.password) {
			this.error = "Password is required for new users";
			return;
		}

		this.error = "";
		const isEdit = !!this.editingUser;

		try {
			const headers = adminHeaders(this.#token(), true);

			let url: string;
			let method: string;
			let body: any;

			if (isEdit) {
				// Update existing user via admin endpoint
				const userId = this.editingUser!.id;
				url = getApiUrl(`/admin/users/${userId}`);
				method = "PATCH";
				body = {
					name: form.name.trim() || null,
					username: form.username.trim() || null,
					isActive: form.isActive,
					isSuperuser: form.isSuperuser,
				};
				// Only include password if it was entered
				if (form.password) {
					body.password = form.password;
				}
			} else {
				// Create new user via accounts endpoint
				url = getApiUrl("/users");
				method = "POST";
				body = {
					email: form.email.trim(),
					username: form.username.trim(),
					name: form.name.trim() || null,
					password: form.password,
					isActive: form.isActive,
					isSuperuser: form.isSuperuser,
				};
			}

			const res = await fetch(url, {
				method,
				headers,
				body: JSON.stringify(body),
			});

			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				throw new Error(apiErrorMessage(data, "Operation failed"));
			}

			// Multi-team assignment (bulk): sync the checked teams via the
			// dedicated replace-membership endpoint. Runs after the user
			// create/update; team data in the table comes from the teams
			// list, so a failure here must still surface to the admin.
			const saved = await res.json().catch(() => ({}));
			const targetId = isEdit ? this.editingUser!.id : saved.id;
			if (targetId) {
				const teamRes = await fetch(getApiUrl(`/admin/users/${targetId}/teams`), {
					method: "PUT",
					headers,
					body: JSON.stringify({ teamIds: form.teamIds }),
				});
				if (!teamRes.ok) {
					const terr = await teamRes.json().catch(() => ({}));
					throw new Error(apiErrorMessage(terr, "User saved but team assignment failed"));
				}
			}

			await this.loadUsers();
			await this.loadTeams();
			this.closeModal();
		} catch (e: any) {
			console.error("User operation failed:", e);
			this.error = e.message || "Operation failed";
		}
	}

	async toggleActive(u: AdminUser) {
		try {
			const res = await fetch(getApiUrl(`/admin/users/${u.id}`), {
				method: "PATCH",
				headers: adminHeaders(this.#token(), true),
				body: JSON.stringify({ isActive: !u.isActive }),
			});

			if (!res.ok) {
				throw new Error("Failed to update user");
			}

			await this.loadUsers();
		} catch (e: any) {
			console.error("Failed to toggle active status:", e);
		}
	}

	async toggleSuperuser(u: AdminUser) {
		try {
			const res = await fetch(getApiUrl(`/admin/users/${u.id}`), {
				method: "PATCH",
				headers: adminHeaders(this.#token(), true),
				body: JSON.stringify({ isSuperuser: !u.isSuperuser }),
			});

			if (!res.ok) {
				throw new Error("Failed to update user");
			}

			await this.loadUsers();
		} catch (e: any) {
			console.error("Failed to toggle superuser status:", e);
		}
	}

	/** Confirm + delete — the confirm UI is the shared dialog service. */
	async askDelete(user: AdminUser, currentUserId?: string | null): Promise<void> {
		const ok = await confirmDialog({
			title: "Delete user",
			message: `Are you sure you want to delete ${user.name || user.email}? This action cannot be undone. All data associated with this user will be removed.`,
			confirmText: "Delete User",
			danger: true,
		});
		if (!ok) return;

		// Prevent deleting yourself
		if (user.id === currentUserId) {
			this.error = "Cannot delete your own account";
			return;
		}

		try {
			const res = await fetch(getApiUrl(`/admin/users/${user.id}`), {
				method: "DELETE",
				headers: adminHeaders(this.#token()),
			});

			if (!res.ok) {
				const data = await res.json().catch(() => ({}));
				throw new Error(apiErrorMessage(data, "Failed to delete user"));
			}

			await this.loadUsers();
		} catch (e: any) {
			console.error("Failed to delete user:", e);
			this.error = e.message || "Failed to delete user";
		}
	}
}

/** One store instance per mounted page. */
export function createUsersState(token: () => string): UsersState {
	return new UsersState(token);
}
