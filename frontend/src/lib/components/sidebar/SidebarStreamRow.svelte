<script lang="ts">
	/**
	 * SidebarStreamRow — one stream row in the STREAMS list: the chevron
	 * toggle, the link (icon tile + name + unread badge + live-call badge)
	 * and the trailing pin/mute/read-all control gutter.
	 *
	 * Styles are scoped here (Svelte parent rules never reach child
	 * markup), including this row's share of the keyboard-walker .kbsel
	 * highlight. The `.stream-group` panel wrapper around it stays in
	 * Sidebar.svelte (it carries the FLIP animate directive).
	 */
	import { callStore } from "$lib/services/calls.svelte";
	import { joinLiveCall } from "$lib/services/call-join";
	import type { Stream } from "$lib/types";
	import OptionMenu from "$lib/components/OptionMenu.svelte";
	import type { OptionMenuItem } from "$lib/components/OptionMenu.svelte";
	import { callIcon, callLiveTitle, chipStyle, formatUnreadCount, liveHeadcount, streamIsPrivate } from "./sidebar-groups";
	import { streamIconClass } from "$lib/utils/stream-icon";
	import UnreadBadge from "./UnreadBadge.svelte";

	interface Props {
		stream: Stream;
		/** The stream the user is inside right now. */
		current: boolean;
		/** The stream's tree is expanded (chevron state). */
		treeOpen: boolean;
		/** Stream ROW badge: unread messages (loaded lists or server rollup). */
		unread: { count: number; mention: boolean };
		busy?: boolean;
		/** Stream-name click (2026-10 user ask): solo-expand this stream's
		 *  tree (collapse the others), navigate, scroll + focus the row. The
		 *  chevron keeps its plain toggle. */
		onActivate: () => void;
		onToggleTree: () => void;
		onReadAll: () => void;
		onPin: () => void;
		onMute: () => void;
	}

	let {
		stream,
		current,
		treeOpen,
		unread,
		busy,
		onActivate,
		onToggleTree,
		onReadAll,
		onPin,
		onMute,
	}: Props = $props();

	// Live-meeting badge (2026-10): the sidebar answers "where are meetings
	// happening" at a glance — a pulsing meeting/voice glyph + total
	// headcount. Clicking JOINS the first call (the row's normal navigation
	// is suppressed); the badge sits inside the row's <a>, so the click must
	// preventDefault.
	const liveCalls = $derived(callStore.streamLiveCalls(stream.id));

	// ── Per-stream ⋯ menu (2026-11 user ask): pin + mute moved inside ──
	// The trailing gutter keeps ONLY the read-all button outside; the row
	// state stays glanceable via a small dot on the trigger (accent for
	// pinned, dim for muted) while the menu labels carry the action.
	let streamMenuTrigger: HTMLElement | null = $state(null);
	let streamMenuOpen = $state(false);

	const streamRowMenuItems = $derived.by<OptionMenuItem[]>(() => [
		{
			value: "pin",
			label: stream.is_pinned ? "Unpin stream" : "Pin to top",
			emoji: stream.is_pinned ? "ph ph-push-pin-fill" : "ph ph-push-pin",
		},
		{
			value: "mute",
			label: stream.is_muted ? "Unmute stream" : "Mute stream",
			emoji: stream.is_muted ? "ph ph-bell" : "ph ph-bell-slash",
		},
	]);

	function pickStreamRowMenu(value: string): void {
		streamMenuOpen = false;
		if (value === "pin") onPin();
		else if (value === "mute") onMute();
	}
</script>

<div class="stream-entry" class:active={current} class:pinned={stream.is_pinned} class:muted={stream.is_muted}>
	<button
		class="stream-chevron"
		class:open={treeOpen}
		onclick={onToggleTree}
		aria-expanded={treeOpen}
		aria-label={(treeOpen ? "Collapse " : "Expand ") + stream.name + " topics"}
	>
		<span class="ph ph-caret-right" aria-hidden="true"></span>
	</button>
	<!-- Clicking the stream NAME activates the stream (2026-10): solo-expand
	     its tree (collapse the others), navigate, scroll + focus the row —
	     see Sidebar.activateStream. Modifier-clicks keep the browser's
	     native open-in-new-tab. The old behavior (click = toggle tree only
	     when already inside, plain navigate otherwise) lived here; it moved
	     to the activate handler so both halves act the same everywhere. -->
	<a
		href="/streams/{stream.id}"
		class="stream-link {current ? 'active' : ''}"
		aria-current={current ? "page" : undefined}
		onclick={(e) => {
			if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return; // new-tab intent
			e.preventDefault();
			onActivate();
		}}
	>
		<div class="stream-item" style={chipStyle(stream.id)}>
			<!-- unique color per stream (hue from its UUID) — the expanded list
			     matches the collapsed rail chips. Private/team-restricted
			     streams carry a LOCK glyph instead of the hash so access reads
			     at a glance. A persisted stream icon (phosphor, legacy emoji
			     mapped at render) wins over both. -->
			{#if streamIconClass(stream.icon)}
				<span class="stream-icon stream-emoji {streamIconClass(stream.icon)}" title={stream.name} aria-hidden="true"></span>
			{:else}
				<span
					class="stream-icon ph {streamIsPrivate(stream) ? 'ph-lock-simple-fill' : 'ph-hash-straight-fill'}"
					aria-hidden="true"
					title={streamIsPrivate(stream) ? "Private stream" : "Public stream"}
				></span>
			{/if}
			<div class="stream-info">
				<span class="stream-name">{stream.name}</span>
			</div>
			<!-- Stream-overhaul badges: UNREAD MESSAGES / OPEN TASKS (replaces
			     the old total-topic-count badge). -->
			{#if unread.count > 0}
				<UnreadBadge
					text={formatUnreadCount(unread.count)}
					mention={unread.mention}
					title="Unread messages{unread.mention ? ' — you were mentioned' : ''}"
				/>
			{/if}
			{#if liveCalls.length > 0}
				<span
					class="stream-call-live"
					class:steady={liveCalls.some((c) => callStore.isOwnRoom(c.room))}
					role="button"
					tabindex="0"
					aria-label={callLiveTitle(liveCalls[0])}
					title={liveCalls.length > 1
						? `${liveCalls.length} calls live here — click to join the first`
						: callLiveTitle(liveCalls[0])}
					onclick={(e) => {
						e.preventDefault();
						e.stopPropagation();
						const call = liveCalls[0];
						if (call) void joinLiveCall(call);
					}}
					onkeydown={(e) => {
						if (e.key === "Enter" || e.key === " ") {
							e.preventDefault();
							const call = liveCalls[0];
							if (call) void joinLiveCall(call);
						}
					}}
				>
					<span class="ph {callIcon(liveCalls[0])}" aria-hidden="true"></span>{liveHeadcount(liveCalls)}
				</span>
			{/if}
		</div>
	</a>
	<!-- Read-all (2026-10): catches the caller up on this whole stream in
	     one click. ALWAYS rendered so every row reserves the same trailing
	     control gutter — badges line up in one column down the list; with
	     nothing unread the button is inert + invisible (visibility:hidden,
	     no a11y residue). -->
	<button
		class="stream-readall-btn"
		class:empty={unread.count === 0}
		class:busy={busy}
		onclick={onReadAll}
		disabled={busy || unread.count === 0}
		title="Mark all read"
		aria-label="Mark all messages in {stream.name} read"
	>
		<span class="ph {busy ? 'ph-circle-notch' : 'ph-checks'}" class:spin={busy} aria-hidden="true"></span>
	</button>
	<!-- Per-user sidebar pin: on a PINNED row the pin icon is the status
	     indicator AND the unpin toggle (always visible there). On unpinned
	     rows the button renders EMPTY — visibility:hidden, pinning happens
	     through the ⋯ menu's "Pin to top" entry (2026-10-25 user ask) — but
	     the 16px SLOT stays reserved: a pinned row's wider gutter must not
	     squeeze the row's <a> and slide its unread badge out of the badge
	     column (2026-11-12 user ask — notification numbers line up in one
	     column down the list, same contract as the read-all slot). -->
	<button
		class="stream-pin-btn"
		class:empty={!stream.is_pinned}
		class:pinned={stream.is_pinned}
		onclick={onPin}
		disabled={!stream.is_pinned}
		title={stream.is_pinned ? "Unpin stream" : undefined}
		aria-label={stream.is_pinned ? `Unpin ${stream.name}` : undefined}
		aria-pressed={stream.is_pinned ? "true" : undefined}
	>
		<span class="ph ph-push-pin-fill" aria-hidden="true"></span>
	</button>
	<!-- Per-stream actions menu: pin + mute live inside this ⋯ dropdown —
	     the only pin entry point on unpinned rows (pinned rows also carry
	     the always-on pin indicator for one-click unpin). Hover-revealed
	     like the read-all button; no state dot — the pinned row's pin
	     icon and the muted row's dim already carry the state. -->
	<button
		bind:this={streamMenuTrigger}
		class="stream-menu-btn"
		class:on={streamMenuOpen}
		onclick={() => (streamMenuOpen = !streamMenuOpen)}
		title="Stream actions — pin · mute"
		aria-label="Actions for {stream.name}"
		aria-expanded={streamMenuOpen}
	>
		<span class="ph ph-dots-three-vertical" aria-hidden="true"></span>
	</button>
	<OptionMenu
		open={streamMenuOpen}
		trigger={streamMenuTrigger}
		onclose={() => (streamMenuOpen = false)}
		items={streamRowMenuItems}
		align="right"
		onpick={pickStreamRowMenu}
	/>
</div>

<style>
	/* Stream Items — entry wrapper carries the chevron + active bar */
	.stream-entry {
		display: flex;
		/* center — the hover ✓/pin buttons used to stretch full row height
		   (align-items: stretch) and float off the row's baseline */
		align-items: center;
		position: relative;
		/* inset for the trailing hover controls — their glyphs must never
		   touch the sidebar's right divider */
		padding-right: 4px;
		/* match the group panel's rounding — a row hover/active wash inside
		   an open tree must never poke square corners out of the panel */
		border-radius: 8px;
	}

	.stream-entry:hover {
		background: var(--bg-elevated);
	}

	.stream-entry.active {
		background: var(--bg-highlight);
	}

	.stream-entry .stream-item {
		color: var(--text-secondary);
	}

	.stream-entry:hover .stream-item,
	.stream-entry.active .stream-item {
		color: var(--text-primary);
	}

	.stream-item {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 6px 12px 6px 4px;
		cursor: pointer;
		transition: background 0.15s;
		position: relative;
		min-height: 28px;
	}

	.stream-link {
		display: block;
		text-decoration: none;
		color: inherit;
	}

	/* Normal-mode selection highlight (router-driven ↑/↓/j/k fallback) —
	   the keyboard walker adds .kbsel to this element */
	.stream-link.kbsel {
		background: var(--bg-highlight);
		outline: 1px solid var(--accent);
		outline-offset: -1px;
		border-radius: var(--rounded-sm, 6px);
	}

	.stream-link {
		flex: 1;
		min-width: 0;
	}

	.stream-chevron {
		width: 16px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 11px;
		cursor: pointer;
		padding: 0;
		transition: transform 0.15s, color 0.15s;
	}

	.stream-chevron:hover {
		color: var(--text-primary);
	}

	.stream-chevron.open {
		transform: rotate(90deg);
	}

	.stream-icon {
		/* unique color per stream (hue from its UUID, set inline on
		   .stream-item) — filled tile + white glyph, same language as the
		   collapsed rail chips so a stream reads as the same entity in both
		   sidebar modes */
		width: 20px;
		height: 20px;
		border-radius: 6px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		background: hsl(var(--chip-h, 220) 58% 38%);
		color: #fff;
		font-size: 11px;
		flex-shrink: 0;
		line-height: 1;
	}

	/* Persisted stream identity (phosphor class) — replaces the hash/lock
	   glyph entirely. Legacy stored emojis map via streamIconClass(). */
	.stream-icon.stream-emoji {
		font-size: 13px;
	}

	.stream-info {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 2px;
	}

	.stream-name {
		font-size: 12px;
		font-weight: var(--font-medium);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	/* ── Live-meeting badge on stream rows (2026-10) ──
	   Pulsing green glyph + headcount — the sidebar's answer to "where are
	   meetings happening?". Click joins the call (the row's navigation is
	   suppressed); hover reads like a button. */
	.stream-call-live {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		font-size: 10.5px;
		font-weight: var(--font-semibold);
		color: #22c55e;
		background: rgba(34, 197, 94, 0.12);
		border: 1px solid rgba(34, 197, 94, 0.35);
		padding: 1px 6px;
		border-radius: 999px;
		flex-shrink: 0;
		cursor: pointer;
		animation: call-blink-pulse 1.3s ease-in-out infinite;
	}

	.stream-call-live:hover {
		background: rgba(34, 197, 94, 0.22);
		color: #4ade80;
	}

	.stream-call-live .ph {
		font-size: 11px;
	}

	/* .steady = the room THIS tab is on: the user answered, so the glyph
	   stays lit without the incoming-ring pulse. */
	.stream-call-live.steady {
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

	/* ── Per-stream actions menu (2026-11) ──
	   Pin + mute live INSIDE the ⋯ dropdown; the trigger shares a 16px
	   gutter slot (hover-revealed) so the badge column never shifts.
	   No state dot: a pinned row's pin icon and a muted row's dim carry
	   the state without decorating the menu trigger. */
	.stream-menu-btn {
		width: 16px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
		border: none;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 11px;
		cursor: pointer;
		padding: 0;
		opacity: 0;
		transition: opacity 0.15s, color 0.15s;
	}

	.stream-entry:hover .stream-menu-btn,
	.stream-menu-btn:focus-visible,
	.stream-menu-btn.on {
		opacity: 1;
	}

	.stream-menu-btn:hover,
	.stream-menu-btn.on {
		color: var(--text-primary);
	}

	/* A muted row (search results only): the name dims and a subtle strike
	   glyph sits with the button so "hidden on purpose" reads at a glance. */
	.stream-entry.muted .stream-name {
		opacity: 0.55;
	}

	.stream-entry.muted .stream-icon {
		opacity: 0.7;
	}

	/* ── Per-user sidebar pins ──
	   The pin icon is VISIBLE only on pinned rows: status indicator +
	   unpin toggle in one element (accent + filled glyph). Unpinned rows
	   render it EMPTY — nothing shows next to the ⋯ menu (2026-10-25
	   user ask) — but the 16px slot stays RESERVED so every row carries
	   the same trailing gutter and the unread badges line up in one
	   column (2026-11-12 user ask; same contract as .stream-readall-btn). */
	.stream-pin-btn {
		width: 16px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
		border: none;
		background: transparent;
		color: var(--accent);
		font-size: 11px;
		cursor: pointer;
		padding: 0;
		transition: color 0.15s;
	}

	/* the reserved empty slot — invisible, non-interactive, no a11y
	   residue (visibility preserves the layout width) */
	.stream-pin-btn.empty {
		visibility: hidden;
	}

	.stream-pin-btn:hover {
		color: var(--text-primary);
	}

	/* ── Read-all per stream (2026-10) ──
	   Hover-only affordance. The old always-dimmed 0.55 opacity made the ✓✓
	   a third floating "badge" on every unread row. The slot stays reserved
	   on clean rows (visibility:hidden) so the badge column never shifts. */
	.stream-readall-btn {
		width: 16px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
		border: none;
		background: transparent;
		color: var(--accent);
		font-size: 11px;
		cursor: pointer;
		padding: 0;
		opacity: 0;
		transition: opacity 0.15s, color 0.15s;
	}

	.stream-readall-btn.empty {
		visibility: hidden;
	}

	.stream-entry:hover .stream-readall-btn,
	.stream-readall-btn:focus-visible,
	.stream-readall-btn.busy {
		opacity: 1;
	}

	.stream-readall-btn:hover {
		color: var(--text-primary);
	}

	.stream-readall-btn.busy {
		cursor: default;
	}

	@media (max-width: 767px) {
		.stream-menu-btn, .stream-readall-btn { opacity: 1; }
	}

	.spin {
		animation: readall-rotate 0.9s linear infinite;
	}

	@keyframes readall-rotate {
		to { transform: rotate(360deg); }
	}

	@media (prefers-reduced-motion: reduce) {
		.spin {
			animation: none;
		}
	}
</style>
