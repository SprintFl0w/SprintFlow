/**
 * All mutable UI state for UserListPanel (right sidebar): the users/teams
 * lists, stream membership + subscriber payload, invite picker, and the
 * activities feed. One instance per panel; effects and per-action wiring
 * stay in the component, methods here only fetch and mutate their own
 * fields. streamId is passed explicitly to every stream-scoped method so
 * no hidden prop-sync effects are needed.
 */
import {
	authApi,
	streamsApi,
	streamSubscriptionsApi,
	type StreamSubscribersResponse,
	type StreamSubscriptionState,
} from "$lib/services/api";
import type { StreamActivityItem, User } from "$lib/types";

export class UserListState {
	// participants roster state (plain users tab)
	users = $state<User[]>([]);
	teams = $state<{ id: string; name: string; slug?: string }[]>([]);
	loading = $state(false);

	// stream membership state
	subState = $state<StreamSubscriptionState | null>(null);
	subscribers = $state<StreamSubscribersResponse | null>(null);
	streamLoading = $state(false);
	busy = $state(false);
	errorMsg = $state("");

	// invite picker
	showInvite = $state(false);
	inviteResult = $state<string>("");

	// tabbed dock: Topic | Users | Activities
	fullViewId = $state<string | null>(null);
	feed = $state<StreamActivityItem[]>([]);
	feedLoading = $state(false);

	// live subscriber-list refresh when someone joins/leaves via WebSocket
	// (plain guard — never rendered, no reactivity needed)
	wsHooked = false;

	async loadUsers() {
		try {
			this.loading = true;
			const response = await authApi.getAllUsers();
			this.users = Array.isArray(response) ? response : [];
		} catch (e) {
			console.error("Failed to load users:", e);
		} finally {
			this.loading = false;
		}
	}

	async loadTeams() {
		try {
			// perf(2026-10-25 boot-burst): ride the SAME coalesced /teams loader
			// the mention autocomplete uses — the panel used to fire its own
			// page walk in the same boot burst (duplicate request).
			const { fetchTeams } = await import("$lib/utils/mentions");
			this.teams = await fetchTeams();
		} catch (e) {
			// teams list is best-effort (some roles cannot list teams)
			console.warn("[UserListPanel] Failed to load teams:", e);
			this.teams = [];
		}
	}

	async loadStreamState(streamId: string) {
		try {
			this.streamLoading = true;
			this.errorMsg = "";
			const [state, subs] = await Promise.all([
				streamSubscriptionsApi.myState(streamId),
				streamSubscriptionsApi.subscribers(streamId),
			]);
			this.subState = state;
			this.subscribers = subs;
		} catch (e) {
			console.error("[UserListPanel] Failed to load stream membership:", e);
			this.subState = null;
			this.subscribers = null;
		} finally {
			this.streamLoading = false;
		}
	}

	async joinStream(streamId: string) {
		if (this.busy) return;
		this.busy = true;
		this.errorMsg = "";
		try {
			await streamSubscriptionsApi.join(streamId);
			await this.loadStreamState(streamId);
		} catch (e: any) {
			this.errorMsg = e?.message ?? "Failed to join stream";
		} finally {
			this.busy = false;
		}
	}

	async leaveStream(streamId: string) {
		if (this.busy) return;
		this.busy = true;
		this.errorMsg = "";
		try {
			await streamSubscriptionsApi.leave(streamId);
			await this.loadStreamState(streamId);
		} catch (e: any) {
			this.errorMsg = e?.message ?? "Failed to leave stream";
		} finally {
			this.busy = false;
		}
	}

	toggleInvite() {
		this.showInvite = !this.showInvite;
		this.inviteResult = "";
	}

	async sendInvites(streamId: string, userIds: string[], teamIds: string[]) {
		if (this.busy) return;
		if (!userIds.length && !teamIds.length) return;
		this.busy = true;
		this.errorMsg = "";
		try {
			const result = await streamSubscriptionsApi.invite(streamId, teamIds, userIds);
			const users_ = result.users.filter((u) => u.status === "invited").length;
			const already = result.users.filter((u) => u.status === "already_member").length;
			const teams_ = result.teams.filter((t) => t.status === "invited").length;
			const members = result.teams.reduce((acc, t) => acc + (t.members_subscribed ?? 0), 0);
			const parts = [
				users_ ? `${users_} user${users_ > 1 ? "s" : ""} invited` : "",
				already ? `${already} already member${already > 1 ? "s" : ""}` : "",
				teams_ ? `${teams_} team${teams_ > 1 ? "s" : ""} assigned (+${members} member${members === 1 ? "" : "s"} subscribed)` : "",
			].filter(Boolean);
			this.inviteResult = parts.length ? parts.join(" · ") : "Nothing to invite";
			await this.loadStreamState(streamId);
		} catch (e: any) {
			this.errorMsg = e?.message ?? "Failed to invite";
		} finally {
			this.busy = false;
		}
	}

	async removeSubscriber(streamId: string, userId: string) {
		if (this.busy) return;
		this.busy = true;
		try {
			await streamSubscriptionsApi.removeSubscriber(streamId, userId);
			await this.loadStreamState(streamId);
		} catch (e: any) {
			// 404 = the row's subscription was already gone server-side (stale
			// roster payload) — the desired end-state IS the row dropping, so
			// re-sync instead of showing an error the user reads as "nothing
			// happened". Real refusals (403) still surface their message.
			if (e?.status === 404) {
				// bypass the coalesced roster cache — it holds the exact stale
				// payload that produced the dead row
				await streamSubscriptionsApi.freshSubscribers(streamId);
				await this.loadStreamState(streamId);
			} else {
				this.errorMsg = e?.message ?? "Failed to remove member";
			}
		} finally {
			this.busy = false;
		}
	}

	/** Load the stream activity feed (activities tab open / stream change). */
	loadFeed(streamId: string) {
		this.feedLoading = true;
		streamsApi
			.getActivity(streamId, { pageSize: 30 })
			.then((res) => (this.feed = res.items ?? []))
			.catch(() => (this.feed = []))
			.finally(() => (this.feedLoading = false));
	}
}
