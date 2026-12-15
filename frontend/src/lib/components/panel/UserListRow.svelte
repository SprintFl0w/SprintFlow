<script lang="ts">
	/**
	 * ONE one-line user row, shared by the grouped stream roster and the
	 * plain users list: avatar + live presence dot, name, identity chips
	 * (you / roles), and the hover/focus action cluster (meeting / DM /
	 * remove) at the row's right edge. The name owns the row width; chips
	 * drop to a tight second line — the 240px rail has no room inline.
	 */
	import AnimatedImage from "$lib/components/AnimatedImage.svelte";
	import RoleBadges from "$lib/components/RoleBadges.svelte";
	import ModerateUserMenu from "$lib/components/ModerateUserMenu.svelte";
	import { isAnimatedMediaUrl } from "$lib/utils/animated-media";
	import { presenceStore } from "$lib/services/presence.svelte";
	import type { User } from "$lib/types";
	import { profileCard } from "$lib/components/user/user-profile-card.svelte";
	import { getAvatarColor, getInitials, hasRoleBadge, offlineDurationLabel, presenceLabel, userTitle } from "./userlist-helpers";

	interface Props {
		userId: string;
		name?: string | null;
		email?: string | null;
		avatarUrl?: string | null;
		isSuperuser?: boolean;
		/** Inactive account — dimmed, never shows actions. */
		inactive?: boolean;
		currentUser?: User | null;
		/** Stream OWNER/ADMIN badge context (null on the plain users list). */
		ownerId?: string | null;
		teamAdminIds?: string[] | null;
		/** can_manage AND a direct subscription row — remove is offered only
		 *  for DIRECT subscribers (team-reached members have none). */
		showRemove?: boolean;
		/** Moderation (2026-12): caller may moderate this stream — shows the
		 *  Moderate menu (warn/mute/remove; ban when canBan). */
		showModerate?: boolean;
		canBan?: boolean;
		streamId?: string | null;
		busy?: boolean;
		dmAllowed?: boolean;
		callsAvailable?: boolean;
		unknownLabel?: string;
		onDm: (userId: string) => void;
		onCall: (userId: string) => void;
		onRemove?: (userId: string) => void;
	}

	let {
		userId,
		name = null,
		email = null,
		avatarUrl = null,
		isSuperuser = false,
		inactive = false,
		currentUser = null,
		ownerId = null,
		teamAdminIds = null,
		showRemove = false,
		showModerate = false,
		canBan = false,
		streamId = null,
		busy = false,
		dmAllowed = false,
		callsAvailable = false,
		unknownLabel = "Unknown",
		onDm,
		onCall,
		onRemove,
	}: Props = $props();
	let mobileActionsOpen = $state(false);

	const displayName = $derived(name || email || unknownLabel);
	const presence = $derived(presenceStore.statusFor(userId));
	// "Offline · N days" hover label (2026-11 user ask): the raw last_seen
	// stamp from the presence snapshot turns into a human duration. Read
	// inside $derived so a hydration/refill re-renders the labels.
	const offlineLabel = $derived(
		presence === "offline"
			? offlineDurationLabel(presenceStore.lastSeenAgoMs(userId))
			: presenceLabel(presence),
	);
	/** Full row hover title: identity + the offline duration. */
	const rowTitle = $derived.by(() => {
		const identity = userTitle(name, email) || unknownLabel;
		if (presence === "offline") return `${identity} — ${offlineLabel}`;
		return identity;
	});
</script>

<div class="user-item" class:inactive={inactive} title={rowTitle}>
	<div class="user-avatar-wrap" role="button" tabindex="0" title="View profile" onclick={(e) => profileCard.open({ id: userId, name, email, avatar_url: avatarUrl } as any, e.currentTarget as HTMLElement)} onkeydown={(e) => e.key === "Enter" && profileCard.open({ id: userId, name, email, avatar_url: avatarUrl } as any, e.currentTarget as HTMLElement)}>
		{#if avatarUrl}
			<!-- AnimatedImage honors the motion prefs (freeze avatars / pause
			     between loops) — a raw <img> here made the whole roster animate
			     nonstop and ignore the avatar setting (2026-10). -->
			<AnimatedImage
				mode="avatar"
				src={avatarUrl}
				alt={name || email || ''}
				title={name || email || ''}
				likelyAnimated={isAnimatedMediaUrl(avatarUrl)}
				size={24}
				style="width: 24px; height: 24px;"
			/>
		{:else}
			<div class="user-avatar" style="background: {getAvatarColor(name || email || '')}">
				{getInitials(name || email || '')}
			</div>
		{/if}
		<span
			class="presence-dot presence-{presence}"
			title={offlineLabel}
		></span>
	</div>
	<div class="user-main">
		<span class="user-name" title={userTitle(name, email) || unknownLabel}>{displayName}</span>
		{#if userId === currentUser?.id || hasRoleBadge(userId, isSuperuser, ownerId, teamAdminIds)}
			<div class="user-sub">
				{#if userId === currentUser?.id}
					<span class="you-chip">you</span>
				{/if}
				<RoleBadges
					userId={userId}
					isSuperuser={!!isSuperuser}
					streamOwnerId={ownerId}
					teamAdminIds={teamAdminIds}
				/>
			</div>
		{/if}
	</div>
	{#if userId !== currentUser?.id && !inactive && (dmAllowed || showRemove || (showModerate && streamId))}
		<!-- Both DM actions open (or create) the DM thread with this user, so
		     they are hidden — not disabled-to-a-403 — while a DM policy blocks
		     the caller. Buttons live in a hover/focus cluster at the row's
		     right edge. -->
		<button
			class="mobile-actions-toggle"
			aria-label="Actions for {name || email || unknownLabel}"
			aria-expanded={mobileActionsOpen}
			onclick={() => (mobileActionsOpen = !mobileActionsOpen)}
		><span class="ph ph-dots-three-vertical" aria-hidden="true"></span></button>
		<div class="user-actions" class:mobile-open={mobileActionsOpen}>
			{#if dmAllowed && callsAvailable}
				<button
					class="call-btn meeting"
					title="Meeting (camera + screen share)"
					aria-label="Start a meeting with {name || email}"
					onclick={() => onCall(userId)}
				><span class="ph ph-video-camera"></span></button>
			{/if}
			{#if dmAllowed}
				<button
					class="dm-btn"
					title="Open direct message"
					aria-label="Open direct message with {name || email}"
					onclick={() => onDm(userId)}
				><span class="ph ph-chat-circle"></span></button>
			{/if}
			{#if showModerate && streamId && userId !== ownerId}
				<!-- Moderate menu: hidden for the owner row (locals can never
				     moderate the owner — the server refuses anyway). -->
				<ModerateUserMenu
					{userId}
					userName={name || email || unknownLabel}
					streamId={streamId}
					{canBan}
				/>
			{/if}
			{#if showRemove}
				<button
					class="remove-btn"
					title="Remove from stream"
					aria-label="Remove {name || email} from stream"
					disabled={busy}
					onclick={() => onRemove?.(userId)}
				><span class="ph ph-x"></span></button>
			{/if}
		</div>
	{/if}
</div>

<style>
	.user-item {
		position: relative;
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 4px 12px;
		min-height: 32px;
		transition: background 0.12s;
	}

	.user-item:hover {
		background: var(--bg-elevated);
	}

	/* Disabled accounts quiet down instead of carrying a chip — the
	   presence dot already carries live status. Full contrast on hover. */
	.user-item.inactive {
		opacity: 0.45;
	}
	.user-item.inactive:hover {
		opacity: 0.8;
	}

	.user-avatar {
		width: 24px;
		height: 24px;
		border-radius: 50%;
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 9px;
		font-weight: 600;
		color: white;
		flex-shrink: 0;
	}

	.user-avatar-img {
		object-fit: cover;
	}

	.user-avatar-wrap {
		position: relative;
		flex-shrink: 0;
	}

	.presence-dot {
		position: absolute;
		right: -2px;
		bottom: -2px;
		width: 8px;
		height: 8px;
		border-radius: var(--rounded-full);
		border: 2px solid var(--bg-deep);
		background: var(--text-tertiary);
	}

	.presence-online {
		background: var(--status-completed);
	}

	.presence-away {
		background: var(--status-in-progress);
	}

	.presence-offline {
		background: var(--text-tertiary);
	}

	/* Name first and widest; chips trail it and never push it around.
	   The name ellipsizes only when the row itself runs out of width —
	   the hover tooltip always carries the full identity. */
	.user-main {
		flex: 1;
		min-width: 0;
		/* two tight lines: name on top, identity chips (you / roles)
		   underneath — the 240px rail has no room for them inline */
		display: flex;
		flex-direction: column;
		justify-content: center;
		gap: 1px;
	}

	.user-sub {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		min-width: 0;
		line-height: 1.1;
	}

	.user-name {
		flex: 0 1 auto;
		min-width: 0;
		font-size: 12px;
		font-weight: 500;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.you-chip {
		flex-shrink: 0;
		font-size: 8.5px;
		font-weight: 700;
		text-transform: uppercase;
		letter-spacing: 0.4px;
		color: var(--text-tertiary);
		border: 1px solid var(--border-subtle);
		border-radius: 4px;
		padding: 0 3px;
		line-height: 1.4;
	}

	/* Identity chips stay put after the name, never wrap to a 2nd line */
	.user-main :global(.role-badges) {
		flex-shrink: 0;
		flex-wrap: nowrap;
	}

	/* Hover/focus cluster overlays the row's right edge — it reserves NO
	   layout width, so the name always gets the full row and the buttons
	   fade in over the row's tail on demand (with a fade so nothing
	   underneath reads through). */
	.user-actions {
		position: absolute;
		right: 5px;
		top: 50%;
		transform: translateY(-50%);
		display: flex;
		align-items: center;
		gap: 1px;
		flex-shrink: 0;
		padding-left: 16px;
		opacity: 0;
		pointer-events: none;
		transition: opacity 0.12s;
	}
	.mobile-actions-toggle { display: none; }

	.user-item:hover .user-actions,
	.user-item:focus-within .user-actions {
		opacity: 1;
		pointer-events: auto;
		background: linear-gradient(to right, transparent, var(--bg-elevated) 14px);
		border-radius: 5px;
	}

	.call-btn,
	.dm-btn,
	.remove-btn {
		width: 22px;
		height: 22px;
		display: flex;
		align-items: center;
		justify-content: center;
		padding: 0;
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		cursor: pointer;
		font-size: 13px;
		border-radius: 5px;
		transition: all 0.15s;
	}

	.call-btn.meeting:hover {
		background: color-mix(in srgb, var(--accent) 16%, transparent);
		color: var(--accent);
	}

	.dm-btn:hover {
		background: var(--bg-highlight);
		color: var(--accent);
	}

	.remove-btn:hover:not(:disabled) {
		color: #f87171;
		background: #f8717115;
	}

	.remove-btn:disabled {
		opacity: 0.4;
		cursor: not-allowed;
	}

	@media (max-width: 767px) {
		.user-item { flex-wrap: wrap; }
		.user-name { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.mobile-actions-toggle {
			display: inline-flex;
			align-items: center;
			justify-content: center;
			width: 40px;
			height: 40px;
			flex-shrink: 0;
			border: 0;
			border-radius: 5px;
			background: transparent;
			color: var(--text-secondary);
			font-size: 16px;
		}
		.mobile-actions-toggle[aria-expanded="true"] { background: var(--bg-highlight); }
		.user-actions {
			display: none;
			position: static;
			transform: none;
			padding-left: 0;
			opacity: 1;
			pointer-events: auto;
			flex-basis: 100%;
			justify-content: flex-end;
		}
		.user-actions.mobile-open { display: flex; }
		.call-btn, .dm-btn, .remove-btn { width: 40px; height: 40px; }
	}
</style>
