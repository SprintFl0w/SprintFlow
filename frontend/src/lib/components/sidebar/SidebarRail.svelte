<script lang="ts">
	/**
	 * SidebarRail — the collapsed rail mode (F5): 56px icon strip with
	 * direct-jump chips (streams, DMs, admin) and the hover flyout that
	 * carries the full navigation tree via the same `body` snippet the
	 * expanded sidebar renders.
	 *
	 * The flyout is a JS state machine (ui.flyoutOpen — NOT CSS :hover):
	 * see sidebar-state.svelte.ts for the linger/gap-crossing contract.
	 * Styles are scoped here; the `.sidebar.rail-mode` container rule and
	 * the frost ::before carrier stay in Sidebar.svelte (they belong to
	 * the `.sidebar` element itself).
	 */
	import { flip } from "svelte/animate";
	import { cubicOut } from "svelte/easing";
	import type { Snippet } from "svelte";
	import { page } from "$app/state";
	import sprintflowLogo from "$lib/assets/Sprintflow.png";
	import { callStore } from "$lib/services/calls.svelte";
	import type { DirectMessageThread } from "$lib/services/api";
	import AnimatedImage from "$lib/components/AnimatedImage.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import { isAnimatedMediaUrl } from "$lib/utils/animated-media";
	import { streamIconClass } from "$lib/utils/stream-icon";
	import type { Stream, User } from "$lib/types";
	import { chipStyle, formatUnreadCount, streamInitials, streamIsPrivate } from "./sidebar-groups";
	import { REORDER_MS } from "./sidebar-wayfinding";
	import type { SidebarUiState } from "./sidebar-state.svelte";

	interface Props {
		/** Full stream list (only its length gates the separator). */
		streams: Stream[];
		/** Wayfinding-ordered list; muted streams never render as chips. */
		sortedStreams: Stream[];
		dmThreads: DirectMessageThread[];
		currentUser: User | null;
		currentStreamId?: string | undefined;
		currentTopicId?: string | undefined;
		wsOnline: boolean;
		/** Shared sidebar UI state (flyout machine + collapse flag). */
		ui: SidebarUiState;
		/** Stream unread rollup for the rail dot (loaded topics only). */
		unreadFor: (streamId: string) => { count: number; mention: boolean };
		/** The full sidebar body, rendered inside the hover flyout. */
		body: Snippet;
		/** Rail-head logo / rail-user click → back to the pinned sidebar. */
		onExpand: () => void;
		/** STREAM chip click (2026-12): navigate to the stream AND switch the
		 *  popout to it — the popout stays open, the stream's tree solo-expands
		 *  (Sidebar.activateStreamFromRail). DM/admin chips keep their direct
		 *  jump + close. */
		onActivateStream: (streamId: string) => void;
	}

	let {
		streams,
		sortedStreams,
		dmThreads,
		currentUser,
		currentStreamId,
		currentTopicId,
		wsOnline,
		ui,
		unreadFor,
		body,
		onExpand,
		onActivateStream,
	}: Props = $props();
</script>

<!-- ── Collapsed rail (F5): 56px icon strip, hover flyout carries the
     full navigation tree via the same sidebarBody snippet ── -->
<div class="rail-head">
	<button
		type="button"
		class="rail-head-btn"
		onclick={onExpand}
		title="Expand sidebar"
		aria-label="Expand sidebar"
	>
		<img class="org-logo" src={sprintflowLogo} alt="SprintFlow" />
		<span class="rail-head-chevron ph ph-caret-right" aria-hidden="true"></span>
	</button>
</div>
<div class="rail-wrap">
	<nav
		class="rail"
		aria-label="Streams and messages"
		onmouseenter={() => ui.scheduleFlyoutOpen()}
		onmouseleave={() => ui.scheduleFlyoutClose()}
		onfocusin={() => ui.keepFlyoutOpen()}
		onfocusout={() => ui.scheduleFlyoutClose()}
	>
		<!-- Rail chips are DIRECT LINKS: the <a href> navigates (middle-click
		     etc. keep working). A STREAM chip additionally hands the click to
		     `onActivateStream` — the popout STAYS OPEN and switches to that
		     stream's tree (2026-12 user ask) instead of being closed. -->
		{#each sortedStreams.filter((s) => !s.is_muted) as stream (stream.id)}
			<!-- Rail chips NEVER show muted streams (a stale flyout search must
			     not resurrect them here — the rail has no filter of its own) -->
			<a
				href="/streams/{stream.id}"
				class="rail-item {currentStreamId === stream.id ? 'active' : ''}"
				animate:flip={{ duration: Math.min(REORDER_MS, 150), easing: cubicOut }}
				style={chipStyle(stream.id)}
				title="{stream.name}{streamIsPrivate(stream) ? ' · private' : ''}{stream.is_pinned ? ' · pinned' : ''} — open + show in the popout"
				aria-label={stream.name}
				aria-current={currentStreamId === stream.id ? "page" : undefined}
				onclick={(e) => {
					// plain left-click only: modified clicks (new tab…) keep the
					// browser's own semantics and must not pop the sidebar out
					if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) return;
					e.preventDefault();
					onActivateStream(stream.id);
				}}
			>
				{#if streamIconClass(stream.icon)}
					<span class="rail-chip rail-chip-stream {streamIconClass(stream.icon)}" aria-hidden="true"></span>
				{:else}
					<span class="rail-chip rail-chip-stream" aria-hidden="true">{streamInitials(stream.name)}</span>
				{/if}
				{#if streamIsPrivate(stream)}
					<!-- small lock badge: private/team-restricted stream
					     (bottom-right — the unread dot / live ring own the
					     top-right corner) -->
					<span class="rail-lock" title="Private stream" aria-label="Private stream">
						<i class="ph ph-lock-simple-fill" aria-hidden="true"></i>
					</span>
				{/if}
				{#if unreadFor(stream.id).count > 0}
					<span
						class="rail-dot"
						class:mention={unreadFor(stream.id).mention}
					>{formatUnreadCount(unreadFor(stream.id).count)}</span>
				{:else if callStore.isStreamCallLive(stream.id)}
					<!-- lobby meetings included (streamLiveCalls covers the
					     `sf-stream-*` room + this stream's topic calls) -->
					<span
						class="rail-live"
						title={callStore.streamLiveCalls(stream.id)[0]?.mode === "meeting"
							? "Ongoing meeting in this stream"
							: "Ongoing call in this stream"}
					></span>
				{/if}
			</a>
		{/each}
		{#if streams.length > 0}<div class="rail-sep" role="separator"></div>{/if}
		{#each dmThreads as dm (dm.topic_id)}
			<a
				href="/streams/{dm.stream_id}/topics/{dm.topic_id}"
				class="rail-item {currentTopicId === dm.topic_id ? 'active' : ''}"
				style={dm.is_bot ? "" : chipStyle(dm.topic_id)}
				title="{dm.other_user_name || dm.other_user_email || 'Direct message'}{dm.is_bot ? ' (bot)' : ''} — click to open"
				aria-label={dm.other_user_name || dm.other_user_email || 'Direct message'}
				aria-current={currentTopicId === dm.topic_id ? "page" : undefined}
				onclick={() => ui.closeFlyoutNow()}
			>
				{#if dm.is_bot}
					<span class="rail-chip bot" aria-hidden="true"><span class="ph ph-robot"></span></span>
				{:else if dm.other_user_avatar_url}
					<AnimatedImage
						mode="avatar"
						src={dm.other_user_avatar_url}
						alt=""
						likelyAnimated={isAnimatedMediaUrl(dm.other_user_avatar_url)}
						size={30}
						style="width: 30px; height: 30px; border-radius: 8px;"
					/>
				{:else}
					<span class="rail-chip" aria-hidden="true">{(dm.other_user_name || dm.other_user_email || "?").slice(0, 2).toUpperCase()}</span>
				{/if}
				{#if (dm.unread_count ?? 0) > 0}
					<span class="rail-dot" class:mention={dm.has_mention}>{formatUnreadCount(dm.unread_count)}</span>
				{:else if callStore.isTopicCallLive(dm.topic_id)}
					<!-- DM calls are visible on the rail too — the peer chip
					     pulses while their call is live (steady when THIS tab is
					     the one in the call) -->
					<span
						class="rail-live"
						class:steady={callStore.isOwnRoom(`sf-topic-${dm.topic_id}`)}
						title="Ongoing call in this direct message"
					></span>
				{/if}
			</a>
		{/each}
		{#if currentUser?.isSuperuser}
			<div class="rail-spacer"></div>
			<a
				href="/admin/users"
				class="rail-item {page.url.pathname.startsWith('/admin') ? 'active' : ''}"
				title="Admin — click to open"
				aria-label="Admin"
				aria-current={page.url.pathname.startsWith('/admin') ? "page" : undefined}
				onclick={() => ui.closeFlyoutNow()}
			>
				<span class="ph ph-shield-star" aria-hidden="true"></span>
			</a>
		{/if}
	</nav>
	<div
		class="sidebar-flyout"
		class:open={ui.flyoutOpen}
		role="region"
		aria-label="Expanded navigation"
		onmouseenter={() => ui.keepFlyoutOpen()}
		onmouseleave={() => ui.scheduleFlyoutClose()}
		onfocusin={() => ui.keepFlyoutOpen()}
		onfocusout={() => ui.scheduleFlyoutClose()}
		onclickcapture={(e) => ui.onFlyoutClickCapture(e)}
	>
		<div class="flyout-head">
			<span class="flyout-title">SprintFlow</span>
		</div>
		<div class="sidebar-content flyout-content">
			{@render body()}
		</div>
	</div>
</div>
<button
	type="button"
	class="rail-user"
	onclick={onExpand}
	title="{currentUser?.name ?? 'Not authenticated'} — expand sidebar"
>
	<UserAvatar name={currentUser?.name} avatarUrl={currentUser?.avatar_url} size={26} title={currentUser?.name ?? "Expand sidebar"} colorKey={currentUser?.id} />
	<span class="rail-presence" class:offline={!wsOnline}></span>
</button>

<style>
	/* Sidebar Content — overflow-x hidden guards against fractional-pixel
	   horizontal scrollbars (badge/padding rounding at any zoom).
	   overflow-anchor off: the FLIP lift reorders big DOM chunks — Chrome's
	   scroll anchoring would fight the glide by compensating scrollTop on
	   its own. The flyout reuses this class for its scrolling body. */
	.sidebar-content {
		flex: 1;
		overflow-y: auto;
		overflow-x: hidden;
		overflow-anchor: none;
		padding: 8px 0;
	}

	.org-logo {
		width: 24px;
		height: 24px;
		border-radius: 6px;
		object-fit: contain;
		display: block;
		flex-shrink: 0;
		/* Dark app-icon plate (--logo-plate-* in app.css): the mark's pale
		   orbit ring needs dark behind it — on light themes it vanished. */
		background: var(--logo-plate-bg);
		border: var(--logo-plate-border);
		box-shadow: var(--logo-plate-shadow);
		padding: 2px;
	}

	.rail-head {
		height: var(--topbar-h, 40px);
		padding: 0;
		background: var(--bg-surface);
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.rail-head-btn {
		width: 100%;
		height: 100%;
		display: flex;
		align-items: center;
		justify-content: center;
		border: none;
		background: transparent;
		cursor: pointer;
		position: relative;
		transition: background 0.15s;
	}

	.rail-head-btn:hover {
		background: var(--bg-elevated);
	}

	.rail-head-btn .org-logo {
		width: 26px;
		height: 26px;
	}

	.rail-head-chevron {
		position: absolute;
		right: 5px;
		font-size: 11px;
		color: var(--accent);
		opacity: 0;
		transform: translateX(-3px);
		transition: opacity 0.15s, transform 0.15s;
	}

	.rail-head-btn:hover .rail-head-chevron,
	.rail-head-btn:focus-visible .rail-head-chevron {
		opacity: 1;
		transform: translateX(0);
	}

	.rail-wrap {
		position: relative;
		flex: 1;
		min-height: 0;
		display: flex;
		flex-direction: column;
	}

	.rail {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		overflow-x: hidden;
		overflow-anchor: none;
		display: flex;
		flex-direction: column;
		align-items: center;
		padding: 8px 0 4px;
		scrollbar-width: none;
	}

	.rail::-webkit-scrollbar {
		display: none;
	}

	.rail-item {
		position: relative;
		width: 34px;
		height: 34px;
		border-radius: 9px;
		display: flex;
		align-items: center;
		justify-content: center;
		color: var(--text-tertiary);
		font-size: 16px;
		margin-bottom: 4px;
		flex-shrink: 0;
		transition: background 0.15s, color 0.15s;
		/* link reset — rail chips are direct jump links */
		border: none;
		background: transparent;
		padding: 0;
		font-family: inherit;
		text-decoration: none;
		cursor: pointer;
	}

	.rail-item:hover {
		background: var(--bg-hover);
		color: var(--text-primary);
	}

	.rail-item.active {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.rail-item.active::before {
		content: '';
		position: absolute;
		left: -6px;
		top: 7px;
		bottom: 7px;
		width: 3px;
		border-radius: 2px;
		background: var(--accent);
	}

	.rail-dot {
		position: absolute;
		top: 2px;
		right: 0;
		min-width: 15px;
		height: 13px;
		padding: 0 3px;
		border-radius: 7px;
		/* the shared unread accent — collapsed rail included, so a count on a
		   chip means unread messages and nothing else */
		background: var(--accent);
		color: white;
		font-size: 9px;
		font-weight: 700;
		line-height: 13px;
		text-align: center;
		border: 1.5px solid var(--bg-deep);
		box-sizing: content-box;
	}

	.rail-dot.mention {
		background: color-mix(in srgb, var(--accent) 88%, black);
		color: white;
		box-shadow: 0 0 6px color-mix(in srgb, var(--accent) 55%, transparent);
	}

	.rail-live {
		position: absolute;
		top: 3px;
		right: 4px;
		width: 8px;
		height: 8px;
		border-radius: 50%;
		background: var(--accent);
		border: 2px solid var(--bg-deep);
		animation: call-blink-pulse 1.3s ease-in-out infinite;
	}

	/* .steady = the room THIS tab is on: the user answered, so the ring
	   stays lit without the incoming-ring pulse. */
	.rail-live.steady {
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

	/* private-stream badge on the rail chip — bottom-right corner (the
	   unread dot / live ring own the top-right). Small round tag with a
	   lock glyph, mirroring the sidebar row's lock-in-tile treatment. */
	.rail-lock {
		position: absolute;
		bottom: -3px;
		right: -3px;
		width: 14px;
		height: 14px;
		border-radius: 50%;
		background: var(--bg-deep);
		border: 1.5px solid var(--border-default);
		color: var(--text-secondary);
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 8px;
		line-height: 1;
		pointer-events: none;
	}

	/* project/DM chip: deterministic hue per entity (unique color per
	   project), filled tile + white initials — scannable like Slack/Linear */
	.rail-chip {
		width: 30px;
		height: 30px;
		border-radius: 8px;
		display: flex;
		align-items: center;
		justify-content: center;
		background: hsl(var(--chip-h, 220) 58% 38%);
		color: white;
		font-size: 12px;
		font-weight: 700;
		letter-spacing: 0.02em;
		flex-shrink: 0;
		user-select: none;
	}

	/* Persisted emoji identity — replaces the initials fallback. */
	.rail-chip.rail-chip-stream {
		font-size: 15px;
		font-weight: 400;
	}

	.rail-chip-pic {
		object-fit: cover;
		background: var(--bg-elevated);
	}

	.rail-chip.bot {
		background: var(--accent-dim);
		color: var(--accent);
		font-size: 15px;
	}

	.rail-sep {
		width: 28px;
		height: 1px;
		background: var(--border-subtle);
		margin: 4px 0 6px;
		flex-shrink: 0;
	}

	.rail-spacer {
		flex: 1;
	}

	.rail-user {
		border: none;
		background: var(--bg-surface);
		border-top: 1px solid var(--border-subtle);
		padding: 8px 0 10px;
		display: flex;
		align-items: center;
		justify-content: center;
		cursor: pointer;
		position: relative;
		width: 100%;
		transition: background 0.15s;
	}

	.rail-user:hover {
		background: var(--bg-elevated);
	}

	.rail-presence {
		position: absolute;
		top: 8px;
		right: 10px;
		width: 8px;
		height: 8px;
		border-radius: 50%;
		background: var(--status-completed);
		border: 2px solid var(--bg-surface);
	}

	.rail-presence.offline {
		background: var(--text-tertiary);
	}

	/* flyout — reveals the full tree while the rail is hovered. Visibility is
	   JS-driven (`.open`): pure :hover died in the 6px rail→panel gap and had
	   no linger. The linger timer + keepFlyoutOpen on enter make the gap
	   crossing reliable; clicking a flyout link closes it instantly. */
	.sidebar-flyout {
		position: absolute;
		left: calc(100% + 6px);
		top: 0;
		bottom: 0;
		width: 280px;
		/* frosted glass over scrolling content — canonical dialog recipe.
		   This panel KEEPS its filter on the element, unlike the structural
		   surfaces (.sidebar, .pins-bar): the open state is `transform:
		   translateX(0)`, and a transformed element is a backdrop root — a
		   backdrop-filter on a child carrier would then sample only this
		   panel, not the page behind it, and the frost would vanish. Matches
		   the popup policy frost-base.css documents ("Popups: opaque frosted
		   panes" get direct filters). */
		background: var(--popover-tint, color-mix(in srgb, var(--bg-deepest) 55%, var(--bg-surface)));
		backdrop-filter: blur(var(--popover-blur, 24px)) saturate(var(--frost-saturate, 1.15));
		-webkit-backdrop-filter: blur(var(--popover-blur, 24px)) saturate(var(--frost-saturate, 1.15));
		border: 1px solid var(--border-default);
		border-radius: 10px;
		box-shadow: 0 18px 50px rgba(0, 0, 0, 0.5);
		display: flex;
		flex-direction: column;
		overflow: hidden;
		z-index: 450;
		opacity: 0;
		transform: translateX(-6px);
		pointer-events: none;
		transition: opacity 0.15s ease, transform 0.15s ease;
	}

	.sidebar-flyout.open {
		opacity: 1;
		transform: translateX(0);
		pointer-events: auto;
	}

	.flyout-head {
		height: var(--topbar-h, 40px);
		display: flex;
		align-items: center;
		padding: 0 12px;
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.flyout-title {
		font-size: 12.5px;
		font-weight: var(--font-semibold);
		color: var(--text-primary);
	}

	.flyout-content {
		flex: 1;
		min-height: 0;
		padding: 4px 0 8px;
	}
</style>
