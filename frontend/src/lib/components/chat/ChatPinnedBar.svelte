<!--
	ChatPinnedBar — the topic's pinned strip above the message list
	(data-testid="pins-bar" — pins-bar-e2e relies on it).

	Shows ONLY the pins passed in — ChatBox computes the TOPIC-scoped list
	(`topicPins` = p.topic_id === topicId). Chips are keyed by `id`, never
	`message_id` (stream topic pins have no message id). A chip of this
	topic's own message jumps to the message in place; a sibling/board chip
	navigates (ChatBox owns openPin → goto/?message= deep link).

	2026-11-16 user ask:
	- EVERY pinned item is unpinnable right from the bar (topic chat AND
	  DM threads — both render through here): the ✕ calls onUnpin, which
	  ChatBox wires to ChatPinsStore.unpinEntry (pin_id → stream endpoint,
	  plain message pin → the message endpoint).
	- Pin content is MARKDOWN-rendered (the same html:false pipeline as
	  message bodies), clamped while collapsed with a Read more / Show
	less toggle when it is too long to show at once.
-->
<script lang="ts">
	import type { StreamPinnedItem } from "$lib/services/api";
	import MarkdownRenderer from "$lib/components/MarkdownRenderer.svelte";
	import { pinText, pinIsForeign } from "./chat-pins";

	/** Content longer than this (or multi-line) gets the Read more toggle. */
	const LONG_PIN_CHARS = 160;

	interface Props {
		pins: StreamPinnedItem[];
		/** The open topic — sibling-topic message chips are "foreign". */
		topicId: string;
		/** Reset to false when the topic changes (parent state, $bindable). */
		open?: boolean;
		onOpenPin: (p: StreamPinnedItem) => void;
		/** Unpin straight from the bar (2026-11-16 user ask). */
		onUnpin?: (p: StreamPinnedItem) => void;
	}

	let { pins, topicId, open = $bindable(false), onOpenPin, onUnpin }: Props = $props();

	/** Pin ids currently expanded past the clamp (Read more). */
	let expanded = $state<Set<string>>(new Set());

	function pinSourceText(p: StreamPinnedItem): string {
		return p.content || p.label || "";
	}

	function pinIsLong(p: StreamPinnedItem): boolean {
		const text = pinSourceText(p);
		return text.length > LONG_PIN_CHARS || text.includes("\n");
	}

	function toggleExpanded(id: string) {
		const next = new Set(expanded);
		if (next.has(id)) next.delete(id);
		else next.add(id);
		expanded = next;
	}
</script>

<div class="pins-bar" data-testid="pins-bar">
	<button class="pins-toggle" onclick={() => (open = !open)}>
		<i class="ph ph-push-pin-fill"></i>
		{pins.length} pinned
		<i class="ph ph-caret-{open ? "up" : "down"}"></i>
	</button>
	{#if open}
		<div class="pins-list">
			{#each pins as p (p.id)}
				<!-- Pins of this topic: a message chip scrolls to the
				     message in place; a topic/doc chip opens it. -->
				{@const foreign = pinIsForeign(p, topicId) || p.kind === "topic" || p.kind === "doc"}
				<div class="pin-row" class:pin-foreign={foreign}>
					<!-- The jump/open affordance stays a button; the unpin ✕ is a
					     SIBLING control so we never nest buttons. -->
					<button
						class="pin-main"
						onclick={() => onOpenPin(p)}
						title={foreign
							? `Open: ${p.topic_subject || "pinned item"}`
							: "Jump to message"}
					>
						{#if p.kind === "topic" || p.kind === "doc"}
							<i class="ph ph-check-square" aria-hidden="true"></i>
						{:else if p.sender_name}
							<span class="pin-sender">{p.sender_name}</span>
						{/if}
						{#if p.kind === "topic" || p.kind === "doc"}
							<!-- Board pins carry a subject label, not markdown content. -->
							<span class="pin-content">{pinText(p)}</span>
						{:else}
							<span
								class="pin-content pin-md"
								class:clamped={pinIsLong(p) && !expanded.has(p.id)}
							>
								<MarkdownRenderer content={pinSourceText(p)} class="pin-md-body" />
							</span>
						{/if}
						{#if p.kind === "message" && pinIsForeign(p, topicId) && p.topic_subject}
							<span class="pin-topic">{p.topic_subject}</span>
						{/if}
					</button>
					{#if pinIsLong(p)}
						<button
							class="pin-more"
							onclick={() => toggleExpanded(p.id)}
							title={expanded.has(p.id) ? "Show less" : "Show the full pinned item"}
						>
							{expanded.has(p.id) ? "Show less" : "Read more"}
						</button>
					{/if}
					{#if onUnpin}
						<button
							class="pin-unpin"
							data-testid="pin-unpin"
							onclick={() => onUnpin(p)}
							title="Unpin"
							aria-label="Unpin pinned item"
						>
							<i class="ph ph-x"></i>
						</button>
					{/if}
				</div>
			{/each}
		</div>
	{/if}
</div>

<style>
	/* ── pinned messages bar (Tier 1) ── */
	.pins-bar {
		position: sticky;
		top: 0;
		z-index: 5;
		/* The message list is a fixed-height flex column — without this the
		   bar (overflow:hidden ⇒ flex min-size 0) is the one child flexbox
		   can crush to a sliver instead of overflowing into a scrollbar, so
		   long threads squeezed it down to "just the border" and message
		   rows painted over its toggle (DM report 2026-11-04). */
		flex-shrink: 0;
		margin: -6px -4px 6px;
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		overflow: hidden;
		/* The blur lives on a ::before carrier, not on the bar itself. A
		   backdrop-filter here turned the pinned row — every 11px label in it —
		   into a compositing surface, and (on macOS/Windows Chromium) cost the
		   whole subtree subpixel anti-aliasing. Same frost, text back on the
		   page layer. sticky + z-index already makes this a stacking context,
		   so the z-index:-1 child paints above the tint, below the chips. */
	}

	.pins-bar::before {
		content: "";
		position: absolute;
		inset: 0;
		z-index: -1;
		pointer-events: none;
		border-radius: inherit;
		backdrop-filter: blur(6px);
		-webkit-backdrop-filter: blur(6px);
	}
	.pins-toggle {
		display: flex;
		align-items: center;
		gap: 6px;
		width: 100%;
		background: transparent;
		border: none;
		color: var(--text-secondary);
		font-size: 11px;
		font-weight: 600;
		padding: 6px 10px;
		cursor: pointer;
	}
	.pins-toggle:hover {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}
	.pins-toggle i {
		color: var(--accent);
		font-size: 12px;
	}
	.pins-list {
		display: flex;
		flex-direction: column;
		border-top: 1px solid var(--border-subtle);
		max-height: 260px;
		overflow-y: auto;
	}
	.pin-row {
		display: flex;
		align-items: flex-start;
		gap: 4px;
		border-bottom: 1px solid var(--border-subtle);
		color: var(--text-secondary);
		font-size: 11.5px;
		padding: 4px 6px 4px 4px;
	}
	.pin-row:last-child { border-bottom: none; }
	.pin-row:hover { background: var(--bg-highlight); }
	.pin-main {
		display: flex;
		align-items: baseline;
		gap: 8px;
		flex: 1;
		min-width: 0;
		background: transparent;
		border: none;
		color: inherit;
		font: inherit;
		padding: 2px 4px;
		cursor: pointer;
		text-align: left;
	}
	/* chips that leave this thread (other topic / board pin) */
	.pin-foreign { border-left: 2px solid var(--border-subtle); }
	.pin-topic {
		margin-left: auto;
		font-size: 11px;
		color: var(--text-tertiary);
		max-width: 34%;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		flex-shrink: 0;
	}
	.pin-sender {
		font-weight: 600;
		color: var(--text-primary);
		flex-shrink: 0;
	}
	.pin-content {
		overflow: hidden;
		min-width: 0;
		flex: 1;
	}
	/* Plain-label pins keep the one-line ellipsis. */
	.pin-main:not(:has(.pin-md)) .pin-content {
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	/* Markdown pins clamp while collapsed — the Read more toggle reveals
	   the rest. The clamp rides the WRAPPER (the rendered markdown is a
	   block-level <div> inside {@html}). */
	.pin-md.clamped {
		max-height: 4.6em;
		overflow: hidden;
	}
	.pin-md :global(.pin-md-body) {
		display: block;
	}
	.pin-md :global(.pin-md-body p) {
		margin: 0 0 2px;
	}
	.pin-md :global(.pin-md-body p:last-child) {
		margin-bottom: 0;
	}
	.pin-more {
		background: transparent;
		border: none;
		color: var(--accent);
		font-size: 10.5px;
		font-weight: 600;
		padding: 4px 2px;
		cursor: pointer;
		flex-shrink: 0;
		align-self: flex-end;
		white-space: nowrap;
	}
	.pin-more:hover { text-decoration: underline; }
	.pin-unpin {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		font-size: 11px;
		padding: 3px 4px;
		cursor: pointer;
		flex-shrink: 0;
		border-radius: 4px;
	}
	.pin-unpin:hover {
		color: var(--danger, #e5484d);
		background: var(--bg-highlight);
	}
	@media (max-width: 767px) {
		.pin-row { flex-wrap: wrap; gap: 3px 4px; }
		.pin-sender, .pin-content, .pin-topic {
			min-width: 0;
			max-width: 100%;
			white-space: normal;
			overflow-wrap: anywhere;
		}
		.pin-sender, .pin-content { flex: 1 1 100%; }
		.pin-topic { margin-left: 0; }
	}
</style>
