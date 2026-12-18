/**
 * user-profile-card.svelte.ts — the ONE store behind the user profile
 * card popover (2026-12 user profile cards).
 *
 * ANY surface that shows a person (chat rows, lobby feed, DM threads,
 * rosters) can call `openProfileCard(user, anchorEl, ctx)` — the card
 * mounts ONCE per surface (the surface renders <UserProfileCard />) and
 * positions itself against the clicked avatar/name. Actions that need
 * surface context (the composer for Mention, the stream for Invite /
 * Call / Nudge) ride `ctx`, so the same card works in chat, lobby and
 * DM variants without prop drilling.
 *
 * Data resolution: surfaces pass the user they already hold (the message
 * sender, the row's actor). For trigger-delegated clicks (data-user-id)
 * `resolveUser` looks the id up in the coalesced /users/public cache
 * (authApi.getAllUsers) — profile fields included since the cards feature.
 */

import { authApi } from "$lib/services/api/_misc";
import { API_BASE, fetchWithAuth } from "$lib/services/api/_client";
import { browser } from "$app/environment";
import type { ComposerTextInput } from "$lib/utils/composer-input";
export interface ProfileCardUser {
	id: string;
	name?: string | null;
	email?: string | null;
	username?: string | null;
	avatar_url?: string | null;
	avatarUrl?: string | null;
	profile_fields?: { label: string; value: string }[] | null;
	profileFields?: { label: string; value: string }[] | null;
	is_bot?: boolean;
	joined_at?: string | null;
}

/** Surface context the actions need. All optional — actions without their
 *  requirement disable themselves (e.g. Mention without a composer). */
export interface ProfileCardContext {
	/** The stream the surface belongs to (Invite / Nudge target context). */
	streamId?: string | null;
	/** The DM thread's topic (Call uses it to join the private room). */
	topicId?: string | null;
	/** Resolve the surface's composer input (CM adapter) — Mention inserts into it. */
	composer?: () => ComposerTextInput | null;
}

export interface ProfileCardState {
	open: boolean;
	user: ProfileCardUser | null;
	/** Fixed-position anchor (the clicked element's rect). */
	x: number;
	y: number;
	/** Which side of the anchor the card grew from (flip logic). */
	ctx: ProfileCardContext;
}

const state = $state<ProfileCardState>({
	open: false,
	user: null,
	x: 0,
	y: 0,
	ctx: {},
});

let closeTimer: ReturnType<typeof setTimeout> | null = null;

function anchorFrom(el: HTMLElement | null): { x: number; y: number } {
	if (!el || !browser) return { x: window.innerWidth / 2, y: window.innerHeight / 3 };
	const r = el.getBoundingClientRect();
	return { x: r.left + r.width / 2, y: r.bottom + 6 };
}

/** Hydrate one user's public summary (profile fields included) by EMAIL —
 * the boot-time getAllUsers cache only carries the server's first page
 * (default limit 50) and is NOT refreshed by the card, so big workspaces
 * never resolve through it. One pageSize=1000 request covers ≤1000 users
 * (the same bound the mention list uses). */
export async function fetchPublicUserByEmail(
	email: string,
	wantId?: string,
): Promise<ProfileCardUser | null> {
	try {
		const res = await fetchWithAuth(`${API_BASE}/users/public?pageSize=1000`);
		if (!res.ok) return null;
		const data = await res.json();
		const items: any[] = Array.isArray(data) ? data : (data.items ?? data.results ?? []);
		// Matched by id first, falling back to email — lobby/activity actors
		// serialize WITHOUT an email.
		const hit =
			items.find((u) => wantId && String(u.id) === wantId) ??
			items.find((u) => (u.email ?? "").toLowerCase() === email.toLowerCase());
		return hit ? { ...hit, profile_fields: hit.profileFields ?? hit.profile_fields ?? null } : null;
	} catch {
		return null;
	}
}

export const profileCard = {
	get state(): ProfileCardState {
		return state;
	},

	open(user: ProfileCardUser, anchor: HTMLElement | null, ctx: ProfileCardContext = {}): void {
		if (closeTimer) {
			clearTimeout(closeTimer);
			closeTimer = null;
		}
		state.user = user;
		state.ctx = ctx;
		const pos = anchorFrom(anchor);
		state.x = pos.x;
		state.y = pos.y;
		state.open = true;
		// Senders serialize from MessageResponse.sender — no profileFields
		// there. Hydrate the FULL record from the public-user endpoint
		// (matched by id; lobby actors serialize without email) — the
		// patch lands through the same mutation path as open() itself.
		if (user?.id && fieldsOf(user).length === 0 && !user.is_bot) {
			const wantId = user.id;
			void fetchPublicUserByEmail(user.email ?? "", wantId).then((fresh) => {
				if (fresh && state.open && state.user?.id === wantId && fieldsOf(fresh).length > 0) {
					this.patchUser(fresh);
				}
			});
		}
	},

	/** Delegated-trigger variant: resolve the user by id from the coalesced
	 *  users cache, then open. Falls back to a minimal stub so the card
	 *  still shows identity from the data attributes. */
	async openById(
		userId: string,
		anchor: HTMLElement | null,
		ctx: ProfileCardContext = {},
		hint?: { name?: string | null; email?: string | null },
	): Promise<void> {
		let user: ProfileCardUser | null = null;
		try {
			const users = await authApi.getAllUsers();
			user = (users.find((u) => u.id === userId) as ProfileCardUser | undefined) ?? null;
		} catch {
			/* cache failed — fall back to the hint */
		}
		if (!user) {
			user = { id: userId, name: hint?.name ?? null, email: hint?.email ?? null };
		}
		this.open(user, anchor, ctx);
	},

	close(): void {
		state.open = false;
		state.user = null;
		state.ctx = {};
	},

	/** Delayed close for outside-clicks (clicking the card must not
	 *  instantly close it — the card stops propagation instead). */
	closeSoon(): void {
		if (closeTimer) clearTimeout(closeTimer);
		closeTimer = setTimeout(() => {
			state.open = false;
			state.user = null;
		}, 120);
	},

	/** Merge freshly-edited custom fields into the open card (own profile). */
	patchFields(fields: { label: string; value: string }[]): void {
		if (state.user) state.user = { ...state.user, profile_fields: fields };
	},

	/** Merge a freshly-hydrated full record into the open card — stub-opened
	 *  cards (mention badges, data-user-id triggers) gain the real name,
	 *  avatar AND fields without a second render path. */
	patchUser(fresh: ProfileCardUser): void {
		if (state.user && state.user.id === fresh.id) {
			state.user = {
				...fresh,
				profile_fields: fieldsOf(fresh).length > 0 ? fieldsOf(fresh) : state.user.profile_fields ?? null,
			};
		}
	},
};

/** Normalized field list — reads both wire casings. */
export function fieldsOf(user: ProfileCardUser | null): { label: string; value: string }[] {
	if (!user) return [];
	const raw = user.profile_fields ?? user.profileFields ?? null;
	return Array.isArray(raw) ? raw.filter((f) => f && f.label) : [];
}
