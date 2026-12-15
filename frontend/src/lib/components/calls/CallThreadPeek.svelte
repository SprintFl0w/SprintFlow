<!--
	CallThreadPeek — the meeting thread's LAST-MESSAGE floating bar
	(2026-11-06 user ask: "last message floating bar is needed"; same-day
	revision: PURE-TEXT preview, longer + fuller, TRANSPARENT background).
	While the thread DRAWER is closed, a wide two-line bar floats at the
	stage's top right: 💬 · avatar · name · snippet · reply count — one
	click opens the drawer. The snippet is the message's raw content with
	markdown stripped (images die, links keep their label, refs/punct
	noise die) — NEVER rendered markdown. Live: the meetingThread store
	upserts on every `message.created` for the meeting place, so the bar
	follows without polling.

	Mounted inside CallMaximizedView's `.mv-layer` (pointer-transparent
	layer; the bar re-enables pointer events itself). `dropped` drops it
	under the stage-zoom button while a screen track owns the stage.

	Frost: translucent surface tint on the ELEMENT + the reading recipe on
	a childless ::before carrier (blur + saturate, z -1, radius inherit,
	pointer-events none) — the same shape DoodleToolbar uses on this same
	stage; inert on classic themes, never theme-branched.
-->
<script lang="ts">
	import { dock } from "./dock-state.svelte";
	import { meetingThread } from "$lib/services/calls/meeting-thread.svelte";
	import type { Message } from "$lib/types";
	import UserAvatar from "$lib/components/UserAvatar.svelte";

	interface Props {
		/** A screen track owns the stage — duck under the ⛶ zoom button. */
		dropped?: boolean;
	}

	let { dropped = false }: Props = $props();

	/* Thread content — the same derivations the drawer renders. */
	const thread = $derived(meetingThread.threadMessages());
	const last = $derived(thread.length > 0 ? thread[thread.length - 1] : null);
	const count = $derived(thread.length);

	/** Snippet hard cap — the CSS two-line clamp does the visible cut. */
	const SNIPPET_MAX = 320;

	function senderName(m: Message): string {
		return m.sender?.name || "User";
	}

	/**
	 * PURE TEXT preview (2026-11-06 user ask): raw message content with
	 * markdown stripped — images die entirely, links keep their label,
	 * `>>refs` and markdown punctuation noise die. No renderer, no HTML.
	 */
	function snippetOf(content: string | null | undefined): string {
		const text = (content ?? "")
			.replace(/!\[[^\]]*\]\([^)]*\)/g, " ") // ![alt](url) — dies
			.replace(/\[([^\]]*)\]\([^)]*\)/g, "$1") // [label](url) → label
			.replace(/\u003e\u003e[0-9a-f]{5,}/g, " ") // >>refs — die
			.replace(/[#*_`~>\[\]()]/g, " ") // markdown punctuation noise
			.replace(/\s+/g, " ")
			.trim();
		return text.length > SNIPPET_MAX ? `${text.slice(0, SNIPPET_MAX - 1)}…` : text;
	}

	/** Open the thread drawer (the rail's 💬 toggle, from the bar). */
	function open(): void {
		dock.showRailPanel("thread");
		dock.threadOpen = dock.railPanel === "thread";
	}
</script>

<button
	class="thread-peek"
	class:dropped
	onclick={open}
	title={last ? `Thread — ${senderName(last)}: ${snippetOf(last.content)}` : "Show the meeting thread"}
	aria-label="Show the meeting thread"
>
	<span class="peek-icon ph ph-chat-centered-dots"></span>
	{#if count > 1}
		<span class="peek-count">{count}</span>
	{/if}
</button>

<style>
	.thread-peek {
		position: absolute;
		top: 8px;
		right: 8px;
		display: inline-flex;
		align-items: center;
		gap: 5px;
		width: auto;
		padding: 7px 10px;
		border-radius: 10px;
		border: 1px solid var(--border-subtle);
		/* TRANSPARENT (2026-11-06 user ask): the theme's own surface tint —
		   glass themes carry the alpha; classic themes stay opaque and the
		   carrier below is inert there. NEVER popover-tint (that one is
		   alpha-1 by mandate) and no backdrop-filter on the element. */
		background: var(--bg-surface);
		color: var(--text-primary);
		font-size: 12px;
		cursor: pointer;
		pointer-events: auto;
		box-shadow: 0 10px 30px rgba(0, 0, 0, 0.28);
		transition: top 0.15s ease, border-color 0.15s ease;
	}

	/* the frost carrier — the house childless-::before shape */
	.thread-peek::before {
		content: "";
		position: absolute;
		inset: 0;
		z-index: -1;
		border-radius: inherit;
		pointer-events: none;
		backdrop-filter: blur(min(20px, var(--frost-blur, 12px)))
			saturate(var(--chat-saturate, 0.8));
		-webkit-backdrop-filter: blur(min(20px, var(--frost-blur, 12px)))
			saturate(var(--chat-saturate, 0.8));
	}

	.thread-peek:hover {
		border-color: color-mix(in srgb, var(--accent) 45%, var(--border-subtle));
	}

	/* a screen track owns the stage — clear the ⛶ zoom button (26px tall
	   at top 6 in the stage's top-right corner) */
	.thread-peek.dropped {
		top: 40px;
	}

	.peek-icon {
		font-size: 15px;
		color: var(--text-secondary);
		flex-shrink: 0;
		margin-top: 1px;
	}

	.thread-peek:hover .peek-icon {
		color: var(--accent);
	}

	.peek-avatar {
		flex-shrink: 0;
		margin-top: 1px;
	}

	.peek-main {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 2px;
	}

	.peek-top {
		display: flex;
		align-items: baseline;
		gap: 6px;
		min-width: 0;
	}

	.peek-name {
		font-weight: 700;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		min-width: 0;
	}

	/* PURE TEXT, two lines, then an ellipsis — the JS cap only bounds the
	   DOM text; the clamp does the visible cut. */
	.peek-snippet {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 2;
		overflow: hidden;
		font-weight: 400;
		font-size: 12px;
		line-height: 1.4;
		color: var(--text-secondary);
		overflow-wrap: anywhere;
	}

	.peek-count {
		flex-shrink: 0;
		margin-top: 1px;
		font-size: 10px;
		font-weight: 700;
		color: var(--text-secondary);
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 999px;
		padding: 0 6px;
	}

	.thread-peek:hover .peek-count {
		color: var(--accent);
	}

	.peek-empty {
		font-weight: 600;
	}
</style>
