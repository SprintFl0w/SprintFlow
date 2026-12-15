<script lang="ts">
	/**
	 * SidebarNotesSection — NOTES: the caller's private self-note threads
	 * ("Note to self" sections, DM mode). Each row is one note topic living
	 * in the hidden DM host stream (reporter == assignee == owner) — visible
	 * to nobody else, 404-guarded server-side.
	 *
	 * Rows use the note glyph (SidebarTopicRow's note variant) and navigate
	 * like DM rows. The compose affordance ("Note to Self") lives below the
	 * "Message Sprinty" button in SidebarDmSection; this section appears
	 * once at least one self-note exists.
	 *
	 * Styles are scoped here (Svelte parent rules never reach child markup).
	 */
	import SidebarTopicRow from "./SidebarTopicRow.svelte";
	import { formatUnreadCount } from "./sidebar-groups";
	import type { SelfNote } from "$lib/services/api";
	import type { Topic } from "$lib/types";

	interface Props {
		/** The caller's self-note threads (newest activity first). */
		notes: SelfNote[];
		currentTopicId?: string | undefined;
	}

	let { notes, currentTopicId }: Props = $props();

	// SelfNote rows → Topic-like objects for SidebarTopicRow (draft notes
	// carry no task meta; unread is always 0 — you wrote every line).
	const rows: Topic[] = $derived(
		notes.map(
			(n) =>
				({
					id: n.topic_id,
					subject: n.subject,
					stream_id: n.stream_id,
					topic_type: "note",
					status: "not_started",
					unread_count: 0,
					has_mention: false,
				}) as unknown as Topic,
		),
	);
</script>

<!-- Notes: private "Note to self" threads (DM mode) — only the owner
     sees them; each row is one note "section". -->
{#if rows.length > 0}
	<div class="sidebar-section notes-section">
		<div class="section-header">
			<span class="section-title">NOTES</span>
			<span class="section-count">{rows.length}</span>
		</div>
		<div class="notes-list">
			{#each rows as note (note.id)}
				<a
					href="/streams/{note.stream_id}/topics/{note.id}"
					class="note-link {currentTopicId === note.id ? 'active' : ''}"
					aria-current={currentTopicId === note.id ? "page" : undefined}
				>
					<SidebarTopicRow
						topic={note}
						streamId={note.stream_id}
						active={currentTopicId === note.id}
						note
						formatUnread={formatUnreadCount}
					/>
				</a>
			{/each}
		</div>
	</div>
{/if}

<style>
	.sidebar-section {
		margin-bottom: 4px;
	}

	.section-header {
		padding: 6px 12px 3px;
		display: flex;
		align-items: center;
		gap: 6px;
	}

	.section-title {
		font-size: 11px;
		font-weight: var(--font-semibold);
		color: var(--text-tertiary);
		letter-spacing: 0.06em;
		text-transform: uppercase;
	}

	.section-count {
		font-size: 9.5px;
		color: var(--text-tertiary);
		background: var(--bg-elevated);
		border-radius: 7px;
		padding: 0 5px;
		line-height: 1.5;
	}

	.notes-list {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}

	.note-link {
		display: block;
		border-radius: 6px;
		text-decoration: none;
		transition: background 0.15s;
	}

	.note-link:hover {
		background: var(--bg-highlight);
	}

	.note-link.active {
		background: var(--bg-highlight);
	}

	/* SidebarTopicRow's root is .topic-link (a child component root — parent
	   scoping only reaches it via :global): chip-like inset like the tree. */
	.notes-list :global(.topic-link) {
		border-radius: 6px;
		margin: 0 6px 0 4px;
	}
</style>
