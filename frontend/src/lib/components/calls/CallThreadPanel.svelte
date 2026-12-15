<script lang="ts">
	/**
	 * CallThreadPanel — the maximized meeting's reply thread (MIDDLE of
	 * the dock-main area).
	 *
	 * Layout top→bottom: a highlighted HERO card with the local user's
	 * LAST reply (a pinned echo — the thread below is the complete
	 * chronological list, so the hero never scrolls out of view), then
	 * the full thread of every loaded message whose `>>ref` resolves to
	 * the meeting-start message. Auto-scrolled to the newest row while
	 * the user sits at the bottom (scrolling up to read suspends the
	 * stick until they return). Bodies render through
	 * `renderMessageHtml(content, maps)` — `>>refs` become .msg-ref jump
	 * links; there is no `renderedContent` on the wire.
	 */
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import CopySourceButton from "$lib/components/CopySourceButton.svelte";
	import { renderMessageHtml, type ShortIdMaps } from "$lib/utils/chat-refs";
	import { getSessionUserId } from "$lib/services/session";
	import type { Message } from "$lib/types";

	interface Props {
		/** A share announcement was clicked — the dock opens maximized. */
		onShareClick?: () => void;
		/** Collapse the thread overlay (the ✕ in the header) — the panel
		 * is TOGGLEABLE everywhere (2026-10-27). */
		onCollapse?: () => void;
		/** Thread replies — chronological (oldest first). */
		messages: Message[];
		/** Short-id maps over the loaded set (meeting id included). */
		maps: ShortIdMaps;
		/** The local user's last reply — the pinned hero card (nullable). */
		hero: Message | null;
		/** Coalesced load in flight. */
		loading?: boolean;
		/** Short id of the thread ROOT (the meeting-start message). */
		rootShortId?: string | null;
		/** Load failure (rare — surface quietly in the head). */
		error?: string;
		/** ArrowUp select (the compose) — flash-highlight this row. */
		flashId?: string | null;
	}

	let {
		messages,
		maps,
		hero,
		loading = false,
		rootShortId = null,
		error = "",
		flashId = null,
		onShareClick,
		onCollapse,
	}: Props =
		$props();

	let scroller = $state<HTMLDivElement | null>(null);
	/** Stick to the newest row unless the user scrolled up to read. */
	let stickToBottom = $state(true);

	const meId = $derived(getSessionUserId());

	function onScroll(): void {
		const el = scroller;
		if (!el) return;
		stickToBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 48;
	}

	// Declare BEFORE this effect (Svelte 5 TDZ): scroll to the newest row
	// whenever the thread grows and the user hasn't scrolled away.
	$effect(() => {
		void messages.length;
		void stickToBottom;
		if (!stickToBottom) return;
		const el = scroller;
		if (!el) return;
		el.scrollTop = el.scrollHeight;
	});

	function shareIcon(kind: string | undefined): string {
		switch (kind) {
			case "stage":
				return "ph ph-broadcast"; // the ONE rolling stage line
			case "board":
				return "ph ph-pencil-simple";
			case "screen":
				return "ph ph-monitor";
			case "audio":
				return "ph ph-speaker-high";
			case "pdf":
			case "image":
			case "html":
				return "ph ph-file";
			default:
				return "ph ph-film-strip";
		}
	}

	function timeOf(m: Message): string {
		const d = new Date(m.created_at);
		return Number.isNaN(d.getTime())
			? ""
			: d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
	}

	function senderName(m: Message): string {
		return m.sender?.name || "User";
	}
</script>

<div class="thread-panel">
	<div class="thread-head">
		<span class="ph ph-chat-centered-dots"></span>
		<span class="thread-title">Meeting thread</span>
		{#if rootShortId}<span class="thread-root" title="Replies to the meeting-start message">&gt;&gt;{rootShortId}</span>{/if}
		<span class="thread-count">{messages.length}</span>
		{#if loading}
			<span class="thread-spinner ph ph-circle-notch" title="Loading thread…"></span>
		{/if}
		{#if onCollapse}
			<button
				class="thread-collapse"
				title="Hide the thread"
				aria-label="Hide thread"
				onclick={() => onCollapse?.()}
			>
				<span class="ph ph-x"></span>
			</button>
		{/if}
	</div>

	{#if error}
		<div class="thread-error">{error}</div>
	{/if}

	{#if hero}
		<!-- ── HERO: the local user's last reply, pinned + highlighted ── -->
		<div class="hero-card">
			<span class="hero-copy">
				<!-- Copy source: the RAW markdown (hero.content) to the clipboard -->
				<CopySourceButton source={hero.content || ""} />
			</span>
			<span class="hero-tag">
				<span class="ph ph-arrow-bend-up-left"></span>
				Your last message
			</span>
			<div class="hero-row">
				<UserAvatar
					name={senderName(hero)}
					avatarUrl={hero.sender?.avatar_url ?? null}
					size={24}
					colorKey={hero.sender_id}
					profileUser={hero.sender as any}
				/>
				<div class="hero-body">
					{@html renderMessageHtml(hero.content || "", maps)}
				</div>
			</div>
		</div>
	{/if}

	<div class="thread-scroll" bind:this={scroller} onscroll={onScroll}>
		{#each messages as m (m.id)}
			{#if m.meta?.kind === "share_event"}
				<!-- SHARE ANNOUNCEMENT (2026-10-27): a stage event — one click
				     opens the theater; the glow icon mirrors the dock button. -->
				<button
					class="share-pill"
					onclick={() => onShareClick?.()}
					title="Open the call stage (maximized)"
				>
					<span class="share-pill-icon">
						<span class={shareIcon(m.meta.share)}></span>
					</span>
					<span class="share-pill-name">{senderName(m)}</span>
					<span class="share-pill-text">{m.content}</span>
				</button>
				{:else}
			<div class="thread-row" class:mine={m.sender_id === meId} class:flash={m.id === flashId}>
				<UserAvatar
					name={senderName(m)}
					avatarUrl={m.sender?.avatar_url ?? null}
					size={22}
					colorKey={m.sender_id}
					profileUser={m.sender as any}
				/>
				<div class="row-main">
					<div class="row-meta">
						<span class="row-name">{senderName(m)}</span>
						<span class="row-at">{timeOf(m)}</span>
					</div>
					<div class="row-body">
						{@html renderMessageHtml(m.content || "", maps)}
					</div>
				</div>
				<span class="row-copy">
					<!-- Copy source: the RAW markdown (m.content) to the clipboard -->
					<CopySourceButton source={m.content || ""} />
				</span>
			</div>
			{/if}
		{/each}
		{#if messages.length === 0 && !loading}
			<div class="thread-empty">No replies yet — say something below.</div>
		{/if}
	</div>
</div>

<style>
	.thread-panel {
		flex: 1;
		min-height: 0;
		width: 100%;
		display: flex;
		flex-direction: column;
		/* OPAQUE — maximized dialogs never show the page through them. */
		background: rgb(from var(--bg-surface) r g b / 1);
		border: 1px solid var(--border-subtle);
		border-radius: 10px;
		overflow: hidden;
	}

	.thread-collapse {
		margin-left: auto;
		background: transparent;
		border: none;
		color: var(--text-secondary);
		cursor: pointer;
		font-size: 13px;
		line-height: 1;
		padding: 2px 4px;
		border-radius: 6px;
	}

	.thread-collapse:hover {
		color: var(--text-primary);
		background: var(--bg-highlight);
	}

	.thread-head {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 7px 10px;
		border-bottom: 1px solid var(--border-subtle);
		flex-shrink: 0;
	}

	.thread-head .ph {
		font-size: 13px;
		color: var(--text-tertiary);
	}

	.thread-title {
		font-size: 11px;
		font-weight: 600;
		letter-spacing: 0.02em;
		text-transform: uppercase;
		color: var(--text-secondary);
	}

	.thread-root {
		font-family: var(--font-mono, monospace);
		font-size: 10px;
		color: var(--accent);
		background: var(--bg-highlight);
		border-radius: 6px;
		padding: 1px 6px;
	}

	.thread-count {
		font-size: 10px;
		color: var(--text-tertiary);
		background: var(--bg-highlight);
		border-radius: 8px;
		padding: 1px 6px;
	}

	.thread-spinner {
		margin-left: auto;
		font-size: 12px;
		color: var(--text-tertiary);
		animation: thread-spin 1s linear infinite;
	}

	@keyframes thread-spin {
		to {
			transform: rotate(360deg);
		}
	}

	.thread-error {
		flex-shrink: 0;
		font-size: 11px;
		color: #f43f5e;
		background: rgba(244, 63, 94, 0.08);
		border-bottom: 1px solid rgba(244, 63, 94, 0.25);
		padding: 5px 10px;
	}

	/* ── HERO card — the local user's last reply, pinned at the top ── */
	.hero-card {
		position: relative; /* anchors the hover Copy-source button */
		flex-shrink: 0;
		margin: 8px 8px 4px;
		border: 1px solid var(--border-subtle);
		border-left: 2px solid var(--accent);
		border-radius: 8px;
		padding: 6px 9px 7px;
		/* OPAQUE accent layer (never translucent glass in the maximized
		   dialog) — relative-color trick over the highlight token. */
		background: rgb(from var(--bg-highlight) r g b / 1);
	}

	/* ── Copy source (raw markdown) — hover-revealed on hero + rows ── */
	.hero-copy,
	.row-copy {
		position: absolute;
		top: 5px;
		right: 6px;
		display: inline-flex;
		opacity: 0;
		transition: opacity 0.15s;
	}
	.hero-card:hover .hero-copy,
	.hero-copy:focus-within,
	.thread-row:hover .row-copy,
	.thread-row .row-copy:focus-within {
		opacity: 1;
	}

	.hero-tag {
		display: inline-flex;
		align-items: center;
		gap: 4px;
		font-size: 9.5px;
		font-weight: 600;
		letter-spacing: 0.03em;
		text-transform: uppercase;
		color: var(--accent);
		margin-bottom: 4px;
	}

	.hero-tag .ph {
		font-size: 10px;
	}

	.hero-row {
		display: flex;
		align-items: flex-start;
		gap: 8px;
		min-width: 0;
	}

	.hero-body {
		flex: 1;
		min-width: 0;
		font-size: 13px;
		line-height: 1.45;
		color: var(--text-primary);
		overflow-wrap: anywhere;
	}

	/* ── Thread rows ────────────────────────────────────────────────── */
	.thread-scroll {
		flex: 1;
		min-height: 0;
		overflow-y: auto;
		display: flex;
		flex-direction: column;
		gap: 2px;
		padding: 6px 8px 8px;
	}

	/* SHARE ANNOUNCEMENT pill — compact, clickable, glows while relevant. */
	.share-pill {
		display: flex;
		align-items: center;
		gap: 7px;
		width: 100%;
		padding: 5px 8px;
		border-radius: 8px;
		border: 1px solid var(--border-subtle);
		background: var(--popover-tint, var(--bg-surface));
		color: var(--text-secondary);
		font-size: 11px;
		cursor: pointer;
		text-align: left;
	}

	.share-pill:hover {
		border-color: var(--accent);
		color: var(--text-primary);
	}

	.share-pill-icon {
		color: var(--accent);
		font-size: 14px;
		display: inline-flex;
	}

	.share-pill-name {
		font-weight: 700;
		color: var(--text-primary);
		white-space: nowrap;
	}

	.share-pill-text {
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	@media (max-width: 767px) {
		.share-pill { flex-wrap: wrap; }
		.share-pill-name { flex: 1; min-width: 0; white-space: normal; overflow-wrap: anywhere; }
		.share-pill-text { flex: 1 1 100%; white-space: normal; overflow: visible; overflow-wrap: anywhere; }
	}

	.thread-row {
		position: relative; /* anchors the hover Copy-source button */
		display: flex;
		align-items: flex-start;
		gap: 8px;
		padding: 5px 7px;
		border-radius: 8px;
		border-left: 2px solid transparent;
		min-width: 0;
	}

	.thread-row:hover {
		background: rgb(from var(--bg-highlight) r g b / 1);
	}

	/* own replies carry a quiet accent edge (mirrors the hero) */
	.thread-row.mine {
		border-left-color: var(--accent);
	}

	/* ArrowUp select (the compose) — one accent wash that fades out
	   (mirrors ChatBox's selection flash). */
	.thread-row.flash {
		animation: row-flash 1.6s ease-out;
	}

	@keyframes row-flash {
		0% {
			background: color-mix(in srgb, var(--accent) 24%, transparent);
		}
		100% {
			background: transparent;
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.thread-row.flash {
			animation: none;
			background: color-mix(in srgb, var(--accent) 16%, transparent);
		}
	}

	.row-main {
		flex: 1;
		min-width: 0;
	}

	.row-meta {
		display: flex;
		align-items: baseline;
		gap: 6px;
		min-width: 0;
	}

	.row-name {
		font-size: 11px;
		font-weight: 600;
		color: var(--text-secondary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.thread-row.mine .row-name {
		color: var(--accent);
	}

	.row-at {
		font-size: 9.5px;
		color: var(--text-tertiary);
		flex-shrink: 0;
	}

	.row-body {
		font-size: 13px;
		line-height: 1.45;
		color: var(--text-primary);
		overflow-wrap: anywhere;
	}

	/* >>ref jump links produced by renderMessageHtml */
	.row-body :global(a.msg-ref),
	.hero-body :global(a.msg-ref) {
		color: var(--accent);
		font-family: var(--font-mono, monospace);
		font-size: 11px;
		text-decoration: none;
		background: var(--bg-highlight);
		border-radius: 4px;
		padding: 0 3px;
	}

	.row-body :global(p),
	.hero-body :global(p) {
		margin: 0;
	}

	.thread-empty {
		padding: 10px 6px;
		font-size: 11px;
		color: var(--text-tertiary);
		text-align: center;
	}
</style>
