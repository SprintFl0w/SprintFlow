<script lang="ts">
	/**
	 * SidebarTopicRow — one topic row in the sidebar tree (P2-3, audit F8).
	 * Used by the sprint-topics, BACKLOG and COMPLETED groups; the lobby row
	 * and DM rows keep their bespoke markup in Sidebar.svelte.
	 * Styles are scoped here (Svelte parent rules never reach child markup),
	 * including this row's share of the keyboard-walker .kbsel highlight.
	 */
	import { callStore } from "$lib/services/calls.svelte";
	import { stripLeadingEmojis } from "$lib/utils/emoji-utils";
	import TopicStatusBadge from "$lib/components/sidebar/TopicStatusBadge.svelte";
	import { sidebarBadgeShape } from "$lib/components/sidebar/topic-badge-shape.svelte";
	import type { Topic } from "$lib/types";

	interface Props {
		topic: Topic;
		streamId: string;
		active: boolean;
		/** COMPLETED group variant: dimmed + strikethrough title. */
		completed?: boolean;
		/** NOTE variant: the note glyph replaces the status/progress/
		 *  priority badge — draft notes carry no task meta. Auto-on for
		 *  topic_type "note". */
		note?: boolean;
		/** SIMPLE variant (Stream Options 2026-11): the 💬 glyph replaces
		 *  the status badge — simple topics are chat-only (no task meta,
		 *  never convertible to tasks). Auto-on for topic_type "simple". */
		simple?: boolean;
		formatUnread?: (count: number | undefined) => string;
	}

	let {
		topic,
		streamId,
		active,
		completed = false,
		note = false,
		simple = false,
		formatUnread = (n) => String(n ?? 0),
	}: Props = $props();

	// design-review shape switch (circle | square) — synced from localStorage
	$effect(() => sidebarBadgeShape.sync());

	const isNote = $derived(note || topic.topic_type === "note");
	const isSimple = $derived(simple || topic.topic_type === "simple");
	const subject = $derived(stripLeadingEmojis(topic.subject) || (topic.subject ?? "").trim() || "Untitled");
</script>

<a
	href="/streams/{streamId}/topics/{topic.id}"
	class="topic-link"
	class:completed-link={completed}
	class:active={active}
	aria-current={active ? "page" : undefined}
>
	<div class="topic-item" class:completed-item={completed}>
		{#if isNote}
			<!-- Draft note: the note glyph (task meta does not apply — any
			     task command converts the note into a task). -->
			<span class="note-badge" title="Draft note — task commands convert it into a task">
				<span class="ph ph-note-pencil" aria-hidden="true"></span>
			</span>
		{:else if isSimple}
			<!-- Simple topic (Stream Options 2026-11): the chat glyph replaces
			     the status/progress/priority badge — chat only, no task
			     fields, never a task. -->
			<span class="note-badge simple-badge" title="Simple topic — chat only, no task fields">
				<span class="ph ph-chat-circle-text" aria-hidden="true"></span>
			</span>
		{:else}
			<!-- Composite glyph: status emoji in the middle, progress sweeps the
			     border, the border color carries priority (2026-10 design). -->
			<TopicStatusBadge
				status={topic.status}
				progress={topic.progress}
				priority={topic.priority}
				shape={sidebarBadgeShape.shape}
				dimmed={completed}
			/>
		{/if}
		<span class="topic-title" class:completed-title={completed} title={subject}>
			{subject}
		</span>
		{#if (topic.unread_count ?? 0) > 0}
			<span
				class="unread-badge"
				class:mention={topic.has_mention}
				title="Unread messages{topic.has_mention ? ' — you were mentioned' : ''}"
			>{formatUnread(topic.unread_count)}</span>
		{/if}
		{#if callStore.isTopicCallLive(topic.id)}
			<!-- mode-aware ongoing-call glyph: camera for meetings, phone
			     for voice; tooltip carries the kind + headcount. Includes the
			     call THIS tab is on (store's allKnown list). -->
			<span
				class="call-live-blink ph {callStore.topicCallIcon(topic.id)}"
				title={callStore.topicCallTitle(topic.id)}
			></span>
		{/if}
	</div>
</a>

<style>
	.topic-link {
		display: block;
		text-decoration: none;
		color: inherit;
	}

	.topic-link:hover {
		background: var(--bg-elevated);
	}

	/* ACTIVE row — the "you are here" state (2026-10-30 user ask: users
	   could not tell where they were). Distinct from hover: the accent
	   family the ACTIVE stream group already uses (accent tint + the
	   .topic-item's reserved 2px left border carries the accent bar), so
	   the tree reads one continuous "current" language from the stream
	   panel down to the row. Hover stays neutral grey. */
	.topic-link.active {
		background: color-mix(in srgb, var(--accent) 9%, transparent);
		color: var(--text-primary);
	}

	.topic-link.active .topic-item {
		border-left-color: var(--accent);
	}

	.topic-link.active .topic-title {
		color: var(--text-primary);
		font-weight: var(--font-medium, 500);
	}

	/* keyboard-walker highlight — the parent adds .kbsel to this element */
	.topic-link.kbsel {
		background: var(--bg-highlight);
		outline: 1px solid var(--accent);
		outline-offset: -1px;
		border-radius: var(--rounded-sm, 6px);
	}

	.topic-item {
		display: flex;
		align-items: center;
		gap: 4px;
		padding: 3px 8px 3px 6px;
		cursor: pointer;
		font-size: 11.5px;
		color: var(--text-secondary);
		transition: background 0.15s;
		border-left: 2px solid transparent;
	}

	/* NOTE variant badge — same footprint as TopicStatusBadge's composite
	   glyph so tree rows align; hue follows the owner id for a soft identity. */
	.note-badge {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 18px;
		height: 18px;
		flex-shrink: 0;
		border-radius: 5px;
		background: color-mix(in srgb, var(--accent) 14%, transparent);
		color: var(--accent);
		font-size: 12px;
		line-height: 1;
	}

	/* SIMPLE variant — same footprint, chat-green tint to read as a
	   conversation row rather than work (Stream Options 2026-11). */
	.note-badge.simple-badge {
		background: color-mix(in srgb, var(--status-completed, #34d399) 16%, transparent);
		color: var(--status-completed, #34d399);
	}

	.topic-item:hover {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	.topic-title {
		display: -webkit-box;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		-webkit-box-orient: vertical;
		overflow: hidden;
		font-size: 11.5px;
		color: inherit;
		line-height: 1.4;
		overflow-wrap: anywhere;
		flex: 1;
		min-width: 0;
	}

	/* unread badge — THE accent pill, same as Sidebar.svelte's stream/DM
	   badges. ONE look for unread everywhere (stream rows, sprint/backlog/
	   COMPLETED topic rows, DMs, rail dots) so an unread count can never be
	   mistaken for the quiet grey open-tasks pill. */
	.unread-badge {
		font-size: 10px;
		font-weight: 700;
		line-height: 1;
		height: 16px;
		padding: 0 6px;
		border-radius: 999px;
		background: var(--accent);
		color: white;
		min-width: 16px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
	}

	/* mentioned in unread content → same accent pill, darker + glow.
	   88% accent keeps white text ≥4.5:1 (plain white-on-accent is 4.23:1) */
	.unread-badge.mention {
		background: color-mix(in srgb, var(--accent) 88%, black);
		color: white;
		box-shadow: 0 0 6px color-mix(in srgb, var(--accent) 55%, transparent);
	}

	.call-live-blink {
		font-size: 12px;
		color: var(--accent);
		flex-shrink: 0;
		animation: call-blink-pulse 1.3s ease-in-out infinite;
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

	/* COMPLETED variant — dim the CONTENT (glyph + title), never the whole
	   row: the unread badge is an attention signal and keeps full accent
	   strength on done tasks, so "12 unread on a finished task" still reads
	   as mail (the old whole-row 0.62 opacity washed it into the grey).
	   The glyph dims via the badge's own `dimmed` prop — parent scoped
	   rules never reach child-component markup. */
	.completed-item .topic-title {
		opacity: 0.62;
	}

	.completed-link:hover .topic-title {
		opacity: 1;
	}

	.completed-title {
		text-decoration: line-through;
		text-decoration-color: var(--text-tertiary);
		text-decoration-thickness: 1px;
	}
</style>
