<script lang="ts">
	/**
	 * SidebarDmSection — DIRECT MESSAGES section: policy notice, thread
	 * rows (avatar, name, unread badge, live-call glyph), the Sprinty
	 * compose button and the inline refusal line.
	 *
	 * Styles are scoped here (Svelte parent rules never reach child
	 * markup). DM policy affordances read the shared dmPolicy store
	 * directly; unread badges render via UnreadBadge (the shared pill).
	 */
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import { callStore } from "$lib/services/calls.svelte";
	import { dmPolicy } from "$lib/services/dm-policy.svelte";
	import { presenceStore } from "$lib/services/presence.svelte";
	import type { DirectMessageThread } from "$lib/services/api";
	import { offlineDurationLabel, presenceLabel } from "$lib/components/panel/userlist-helpers";
	import { formatUnreadCount } from "./sidebar-groups";
	import UnreadBadge from "./UnreadBadge.svelte";

	interface Props {
		dmThreads: DirectMessageThread[];
		currentTopicId?: string | undefined;
		dmError: string;
		onMessageSprinty: () => void;
		onNoteToSelf: () => void;
	}

	let { dmThreads, currentTopicId, dmError, onMessageSprinty, onNoteToSelf }: Props = $props();

	/** Hover label for the presence dot — same language as the roster
	 *  ("Active" / "Away" / "Offline · N days"). */
	function presenceTitle(dm: DirectMessageThread): string {
		const name = dm.other_user_name || dm.other_user_email || "This user";
		const status = presenceStore.statusFor(dm.other_user_id);
		const label =
			status === "offline"
				? offlineDurationLabel(presenceStore.lastSeenAgoMs(dm.other_user_id))
				: presenceLabel(status);
		return `${name} — ${label}`;
	}
</script>

<!-- Direct Messages: private one-to-one threads (only participants see them) -->
<div class="sidebar-section dm-section">
	<div class="section-header">
		<span class="section-title">DIRECT MESSAGES</span>
	</div>
	<div class="dm-list">
		{#if !dmPolicy.allowed}
			<!-- Policy: reading stays open, only starting/posting is refused,
			     so the list stays clickable and this line explains the missing
			     compose affordance instead of leaving a dead button behind. -->
			<div class="dm-notice" role="status">
				<span class="ph ph-lock-simple" aria-hidden="true"></span>
				<span>{dmPolicy.reason || "Direct messages are disabled."}</span>
			</div>
		{/if}
		{#if dmThreads.length === 0}
			<div class="empty-state">No conversations yet</div>
		{:else}
			{#each dmThreads as dm (dm.topic_id)}
				<a
					href="/streams/{dm.stream_id}/topics/{dm.topic_id}"
					class="dm-link {currentTopicId === dm.topic_id ? 'active' : ''}"
					aria-current={currentTopicId === dm.topic_id ? "page" : undefined}
				>
					<div class="dm-item">
						<!-- Live presence dot from the user list — the same
						     Online/Away/Offline indicator the roster carries. Bots
						     are always offline, so they skip the dot. -->
						<div class="dm-avatar-wrap" title={presenceTitle(dm)}>
							<UserAvatar name={dm.other_user_name || dm.other_user_email} avatarUrl={dm.other_user_avatar_url} size={22} colorKey={dm.other_user_id} profileUser={{ id: dm.other_user_id, name: dm.other_user_name, email: dm.other_user_email, avatar_url: dm.other_user_avatar_url, is_bot: dm.is_bot }} />
							{#if !dm.is_bot}
								<span
									class="presence-dot presence-{presenceStore.statusFor(dm.other_user_id)}"
									title={presenceTitle(dm)}
								></span>
							{/if}
						</div>
						<span class="dm-name">
							{dm.other_user_name || dm.other_user_email || "Direct message"}
							{#if dm.is_bot}<span class="dm-bot-badge">BOT</span>{/if}
						</span>
						{#if (dm.unread_count ?? 0) > 0}
							<UnreadBadge
								text={formatUnreadCount(dm.unread_count)}
								mention={dm.has_mention}
								title="Unread messages{dm.has_mention ? ' — you were mentioned' : ''}"
							/>
						{/if}
						{#if callStore.isTopicCallLive(dm.topic_id)}
							<!-- mode-aware: meetings show the camera glyph, voice
							     calls the phone — with the headcount in the tooltip.
							     STEADY when this tab is the one in the call (a pulse
							     reads as an incoming ring). -->
							<span
								class="call-live-blink ph {callStore.topicCallIcon(dm.topic_id)}"
								class:steady={callStore.isOwnRoom(`sf-topic-${dm.topic_id}`)}
								title={callStore.topicCallTitle(dm.topic_id)}
							></span>
						{/if}
					</div>
				</a>
			{/each}
		{/if}
		{#if dmPolicy.allowed}
			<button class="dm-sprinty-btn" onclick={onMessageSprinty}>
				<span class="ph ph-chat-circle-dots"></span> Message Sprinty
			</button>
			<!-- Note to Self — DM-mode notes: adds one more private note
			     thread ("section"); the sidebar's NOTES section lists them. -->
			<button class="dm-sprinty-btn dm-selfnote-btn" onclick={onNoteToSelf}>
				<span class="ph ph-note-pencil"></span> Note to Self
			</button>
		{/if}
		{#if dmError}
			<div class="dm-refused" role="alert">{dmError}</div>
		{/if}
	</div>
</div>

<style>
	.sidebar-section {
		margin-bottom: 4px;
	}

	.section-header {
		padding: 6px 12px 3px;
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
	}

	.section-title {
		font-size: 11px;
		font-weight: var(--font-semibold);
		color: var(--text-tertiary);
		letter-spacing: 0.06em;
		text-transform: uppercase;
	}

	.empty-state {
		padding: 10px 12px;
		font-size: 11.5px;
		color: var(--text-tertiary);
	}

	/* ── Direct messages section ── */
	.dm-list {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}
	.dm-link {
		display: block;
		border-radius: 6px;
		text-decoration: none;
		transition: background 0.15s;
	}
	.dm-link:hover {
		background: var(--bg-highlight);
	}
	/* ACTIVE thread — the "you are here" state (2026-10-30): same accent
	   family as the active stream group + topic rows (accent tint + an
	   inset 2px accent bar — .dm-item has no reserved border, so the bar
	   rides an inset box-shadow along the rounded link). Distinct from
	   hover so the open conversation reads at a glance even after the
	   arrival ping fades. */
	.dm-link.active {
		background: color-mix(in srgb, var(--accent) 9%, transparent);
		box-shadow: inset 2px 0 0 var(--accent);
	}
	.dm-item {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 6px 8px 6px 12px;
	}
	.dm-item :global(.unread-badge) {
		margin-left: auto;
	}
	/* Avatar + live presence dot — the user list's indicator, reused:
	   offset outside the avatar's corner with a sidebar-colored ring. */
	.dm-avatar-wrap {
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
	.dm-name {
		font-size: 12px;
		color: var(--text-primary);
		display: inline-flex;
		align-items: center;
		gap: 6px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.dm-bot-badge {
		font-size: 8px;
		padding: 1px 4px;
		border-radius: 4px;
		background: var(--accent-dim);
		color: var(--accent);
		font-weight: 600;
		letter-spacing: 0.4px;
	}
	.dm-sprinty-btn {
		margin: 6px 10px 0 12px;
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 11.5px;
		padding: 5px 10px;
		border-radius: 6px;
		border: 1px dashed var(--border-default);
		background: transparent;
		color: var(--text-secondary);
		cursor: pointer;
		transition: all 0.15s;
	}
	.dm-sprinty-btn:hover {
		border-color: var(--accent);
		color: var(--accent);
	}
	/* Note to Self — sits directly below Message Sprinty; the note hue
	   keeps the pair visually related but distinct. */
	.dm-selfnote-btn {
		margin-top: 6px;
	}
	.dm-selfnote-btn:hover {
		border-color: var(--status-completed, var(--accent));
		color: var(--status-completed, var(--accent));
	}
	/* DM policy: the muted reason above the list (reading stays open) and the
	   inline refusal line under it — same quiet language as .empty-state. */
	.dm-notice {
		display: flex;
		align-items: flex-start;
		gap: 6px;
		padding: 5px 8px 5px 12px;
		font-size: 10.5px;
		line-height: 1.45;
		color: var(--text-tertiary);
	}
	.dm-notice .ph {
		font-size: 11px;
		margin-top: 1px;
		flex-shrink: 0;
	}
	.dm-refused {
		margin: 6px 10px 0 12px;
		font-size: 10.5px;
		line-height: 1.45;
		color: var(--status-blocked);
	}

	/* ── Blinking call indicator (see UnreadBadge/SidebarTopicRow for the
	   badge pill): a DM call is live — mode-aware glyph. `.steady` = the
	   room THIS tab is on: the user answered, so the glyph stays lit
	   without the incoming-ring pulse. ── */
	.call-live-blink {
		font-size: 12px;
		color: var(--accent);
		flex-shrink: 0;
		animation: call-blink-pulse 1.3s ease-in-out infinite;
	}

	.call-live-blink.steady {
		animation: none;
	}

	@keyframes call-blink-pulse {
		0%,
		100% {
			opacity: 1;
			box-shadow: 0 0 4px color-mix(in srgb, var(--accent) 40%, transparent);
		}
		50% {
			opacity: 0.3;
			box-shadow: 0 0 9px color-mix(in srgb, var(--accent) 75%, transparent);
		}
	}
</style>
