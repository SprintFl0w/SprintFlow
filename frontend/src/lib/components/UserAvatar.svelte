<!--
	UserAvatar.svelte — the ONE component for rendering a person's identity
	circle. Shows the user's uploaded avatar (/api/media/… — cookie-authed
	<img>) whenever one exists, and falls back to the initials chip with the
	standard accent treatment everywhere else.

	Every surface that displays a person (chat messages, DM rows, pickers,
	admin tables, call rosters, notification actors) renders through this so
	a new avatar shows up everywhere at once — do NOT hand-roll
	`name.charAt(0).toUpperCase()` circles anymore.

	Usage:
		<UserAvatar name={user.name} avatarUrl={user.avatar_url} size={36} />

		Additive options:
		<UserAvatar colorKey={user.id} … />            deterministic chip color
		                                               (utils/identity.ts — unique
		                                               hue per UUID, name-keyed
		                                               when no id is available)
		<UserAvatar presence="online" … />             bottom-right presence dot
		<UserAvatar …><span class="you">you</span>{/…} badge overlay (snippet child)
		<UserAvatar profileUser={user} … />            CLICK → user profile card
		                                               (2026-12): the avatar becomes
		                                               a button opening the shared
		                                               card (mounted once in the
		                                               dashboard layout). Pass the
		                                               whole user object so the card
		                                               gets id + fields.
-->
<script lang="ts">
	import AnimatedImage from "$lib/components/AnimatedImage.svelte";
	import { isAnimatedMediaUrl } from "$lib/utils/animated-media";
	import { avatarColor, initialsOf } from "$lib/utils/identity";
	import { profileCard } from "$lib/components/user/user-profile-card.svelte";

	interface Props {
		/** Display name — drives the initials fallback + alt/title text. */
		name?: string | null;
		/** Email fallback when no name exists (initials/title). */
		email?: string | null;
		/** Uploaded avatar URL (nullable — renders initials when absent). */
		avatarUrl?: string | null;
		/** Square edge length in px (default 32). */
		size?: number;
		/** Hover/aria label; defaults to the name. */
		title?: string;
		/** Stable key (user id) for the deterministic fallback chip color. */
		colorKey?: string | null;
		/** Presence dot in the bottom-right corner. */
		presence?: "online" | "away" | "offline" | null;
		/** Overlay badge (top-right) — e.g. a "you" chip. */
		badge?: import("svelte").Snippet;
		/** User profile card (2026-12): pass the user object to make this
		 *  avatar a profile-card trigger. The card itself is mounted ONCE in
		 *  the dashboard layout — this only wires the click. */
		profileUser?: {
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
		} | null;
		/** Surface context for the card's actions (streamId/topicId/composer). */
		profileCtx?: Record<string, unknown>;
	}

	let { name, email = null, avatarUrl = null, size = 32, title, colorKey = null, presence = null, badge, profileUser = null, profileCtx = undefined }: Props = $props();

	const initials = $derived(initialsOf(name, email));
	const label = $derived(name || email || "User");
	/* A 404'd avatar file (deleted / stale URL) must never render as a
	   broken-image box — fall back to the initials chip. */
	let avatarBroken = $state(false);
	const showImage = $derived(!!avatarUrl && !avatarBroken);
	$effect(() => {
		// reset when the URL itself changes (new upload)
		void avatarUrl;
		avatarBroken = false;
	});
	/* Unique color per person: keyed by UUID when the caller has one, else
	   by name/email (deterministic, still unique per person) — never a flat
	   shared accent. Same hue rule as the stream icon tiles. */
	const resolvedColorKey = $derived(colorKey ?? name ?? email ?? null);
	const chipColor = $derived(resolvedColorKey ? avatarColor(resolvedColorKey) : "var(--accent)");
	/* The wrapper (presence dot / badge overlay) exists only when needed —
	   bare call sites keep the exact flat markup they always had. */
	const overlaid = $derived(presence != null || badge != null);

	/** Profile-card trigger (2026-12): when profileUser is set the whole
	 *  avatar becomes a button opening the shared card. */
	const clickable = $derived(!!profileUser?.id);
	function openProfile(e: MouseEvent): void {
		if (!profileUser?.id) return;
		void profileCard.open(
			profileUser as Parameters<typeof profileCard.open>[0],
			e.currentTarget as HTMLElement,
			(profileCtx ?? {}) as Parameters<typeof profileCard.open>[2],
		);
	}
</script>

{#snippet avatarInner()}
	{#if overlaid}
		<span class="user-avatar-wrap" style="width: {size}px; height: {size}px;">
			{#if avatarUrl && !avatarBroken}
				<!-- AnimatedImage honors the motion prefs (freeze avatars / pause
				     between loops) for every avatar surface at once. -->
				<AnimatedImage
					mode="avatar"
					src={avatarUrl}
					alt={label}
					title={title ?? label}
					likelyAnimated={isAnimatedMediaUrl(avatarUrl)}
					{size}
					class="user-avatar-pic"
					style="width: 100%; height: 100%;"
					onerror={() => (avatarBroken = true)}
				/>
			{:else}
				<span
					class="user-avatar-fallback"
					style="width: 100%; height: 100%; font-size: {Math.max(9, Math.round(size * 0.38))}px; background: {chipColor};"
					title={title ?? label}
					aria-label={label}
				>
					{initials}
				</span>
			{/if}
			{#if presence}
				<span class="user-avatar-presence {presence}" title={presence}></span>
			{/if}
			{#if badge}
				<span class="user-avatar-badge">{@render badge()}</span>
			{/if}
		</span>
	{:else if avatarUrl && !avatarBroken}
		<AnimatedImage
			mode="avatar"
			src={avatarUrl}
			alt={label}
			title={title ?? label}
			likelyAnimated={isAnimatedMediaUrl(avatarUrl)}
			{size}
			class="user-avatar-pic"
			style="width: {size}px; height: {size}px;"
			onerror={() => (avatarBroken = true)}
		/>
	{:else}
		<span
			class="user-avatar-fallback"
			style="width: {size}px; height: {size}px; font-size: {Math.max(9, Math.round(size * 0.38))}px; background: {chipColor};"
			title={title ?? label}
			aria-label={label}
		>
			{initials}
		</span>
	{/if}
{/snippet}

{#if clickable}
	<button type="button" class="avatar-profile-btn" title="View profile" onclick={openProfile}>
		{@render avatarInner()}
	</button>
{:else}
	{@render avatarInner()}
{/if}

<style>
	.user-avatar-pic,
	.user-avatar-fallback {
		border-radius: var(--rounded-full);
		flex-shrink: 0;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		overflow: hidden;
	}

	.user-avatar-pic {
		object-fit: cover;
		background: var(--bg-elevated);
	}

	.user-avatar-fallback {
		background: var(--accent);
		color: white;
		font-weight: var(--font-semibold);
		letter-spacing: 0.02em;
		user-select: none;
	}

	/* ── overlay wrapper (only rendered when presence/badge is set) ── */
	.user-avatar-wrap {
		position: relative;
		display: inline-flex;
		flex-shrink: 0;
	}

	.user-avatar-presence {
		position: absolute;
		right: -1px;
		bottom: -1px;
		width: 32%;
		height: 32%;
		min-width: 8px;
		min-height: 8px;
		border-radius: 50%;
		border: 2px solid var(--bg-surface);
		pointer-events: none;
	}

	.user-avatar-presence.online {
		background: var(--status-completed);
	}

	.user-avatar-presence.away {
		background: var(--status-new);
	}

	.user-avatar-presence.offline {
		background: var(--text-tertiary);
	}

	.user-avatar-badge {
		position: absolute;
		top: -6px;
		right: -10px;
		pointer-events: none;
	}

	/* Profile-card trigger (2026-12): reset browser chrome to the bare
	   avatar — same treatment ChatBox used inline. */
	button.avatar-profile-btn {
		background: none;
		border: none;
		padding: 0;
		margin: 0;
		cursor: pointer;
		display: block;
		line-height: 0;
		border-radius: var(--rounded-full);
	}
</style>
