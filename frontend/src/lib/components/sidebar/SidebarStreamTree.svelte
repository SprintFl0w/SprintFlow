<script lang="ts">
	/**
	 * SidebarStreamTree — the open tree under a stream row (`.topics-list`):
	 * the contextual topic-sort row (which also hosts the three compact
	 * surface icon-toggles — Stream Lobby / Task Board / Reading Room),
	 * the sprint archive + nested sprint topics, and the BACKLOG /
	 * COMPLETED / CANCELLED / TRANSCRIPTS collapsible groups.
	 *
	 * Styles are scoped here (Svelte parent rules never reach child
	 * markup), including the .kbsel highlights for the walkable surface/
	 * sprint rows. Group/see-more state lives on the shared `ui` state
	 * instance (SidebarUiState); topic lists arrive pre-grouped.
	 */
	import { flip } from "svelte/animate";
import Select from "$lib/components/Select.svelte";
	import { uiPrefSetEnum } from "$lib/utils/ui-prefs";
	import SidebarSprintTree from "$lib/components/sidebar/SidebarSprintTree.svelte";
	import SidebarTopicRow from "$lib/components/sidebar/SidebarTopicRow.svelte";
	import UnreadBadge from "$lib/components/sidebar/UnreadBadge.svelte";
	import type { SprintSummary, Stream, Topic } from "$lib/types";
	import { callStore } from "$lib/services/calls.svelte";
	import {
		MAX_BACKLOG_VISIBLE,
		MAX_COMPLETED_VISIBLE,
		TOPIC_SORTS,
		chipStyle,
		formatUnreadCount,
		type StreamView,
		type TopicSortKey,
	} from "./sidebar-groups";
	import type { SidebarUiState } from "./sidebar-state.svelte";

	interface Props {
		stream: Stream;
		currentTopicId?: string | undefined;
		/** Which of the three surfaces is active (null = none / inside a topic). */
		activeSurface: StreamView | null;
		sprints: SprintSummary[];
		activeSprint: SprintSummary | null;
		/** ONE sprint's unfinished tasks — forwarded to SidebarSprintTree
		 *  (2026-10-30: every sprint row expands to its own list). */
		sprintTasks: (sprintId: string) => Topic[];
		/** ONE sprint's completed tasks — the folded COMPLETED inside it. */
		sprintCompleted: (sprintId: string) => Topic[];
		/** LESSONS (classroom) — the #lesson topics (same row mechanism). */
		lessons?: Topic[];
		/** One lesson's assignments (children by parent_topic_id). */
		lessonAssignments?: (lessonId: string) => Topic[];
		backlogTopics: Topic[];
		completedTopics: Topic[];
		noteTopics: Topic[];
		/** Simple (non-task chat) topics — the 💬 TOPICS group (2026-11). */
		simpleTopics: Topic[];
		cancelledTopics: Topic[];
		transcripts: Topic[];
		sortValue: TopicSortKey;
		sortDirVisible: boolean;
		sortDir?: "asc" | "desc";
		/** Stream unread rollup — gates the tree's "All read" button. */
		treeUnread: { count: number; mention: boolean };
		/** The lobby chat topic's unread count (badge on the Lobby segment). */
		lobbyUnread?: number;
		/** Sprint scope-doc unread lookup (2026-11 user ask: sprint topics
		 *  never showed unread) — the badge on every sprint row; the doc is
		 *  a chat thread in the stream's loaded topic list. */
		docUnread?: (topicId: string) => { count: number; mention: boolean };
		/** Unread-only lens (2026-10): the topic groups show ONLY unread
		 *  rows — the 🔥 toggle beside the sort combo flips it. */
		unreadOnly?: boolean;
		onToggleUnread: () => void;
		/** Shared sidebar UI state (group collapse + see-more flags). */
		ui: SidebarUiState;
		onSortChange: (option: TopicSortKey) => void;
		onDirectionToggle: () => void;
	}

	let {
		stream,
		currentTopicId,
		activeSurface,
		sprints,
		activeSprint,
		sprintTasks,
		sprintCompleted,
		lessons = [],
		lessonAssignments,
		backlogTopics,
		completedTopics,
		noteTopics,
		simpleTopics,
		cancelledTopics,
		transcripts,
		sortValue,
		sortDirVisible,
		sortDir,
		treeUnread,
		lobbyUnread = 0,
		docUnread,
		unreadOnly = false,
		onToggleUnread,
		ui,
		onSortChange,
		onDirectionToggle,
	}: Props = $props();

	// ── Stream Options gates (2026-11) ──
	// simple mode: chat-only stream — no SPRINTS/BACKLOG/COMPLETED/
	// CANCELLED groups and no Board surface. lobbyEnabled=false: soft-hide
	// the Lobby surface segment (and its unread badge) — data never deleted.
	const isSimpleMode = $derived(stream.mode === "simple");
	const lobbyEnabled = $derived(stream.lobby_enabled !== false);

	// ── SPRINTS section — extracted to SidebarSprintTree (2026-10-30):
	// every sprint row (active/planned/closed) expands to its own tasks,
	// completed tasks fold INSIDE their sprint. The empty-state check below
	// still needs to know whether ANY topic lives in a sprint.
	const anySprintTopics = $derived.by(() => {
		for (const sp of sprints) {
			if (sprintTasks(sp.sprint_id).length > 0 || sprintCompleted(sp.sprint_id).length > 0) return true;
		}
		return false;
	});

	function visibleBacklogTopics(): Topic[] {
		if (ui.showMoreBacklog[stream.id]) return backlogTopics;
		return backlogTopics.slice(0, MAX_BACKLOG_VISIBLE);
	}

	function visibleCompletedTopics(): Topic[] {
		if (ui.showMoreCompleted[stream.id]) return completedTopics;
		return completedTopics.slice(0, MAX_COMPLETED_VISIBLE);
	}

	function visibleNoteTopics(): Topic[] {
		if (ui.showMoreNotes[stream.id]) return noteTopics;
		return noteTopics.slice(0, MAX_COMPLETED_VISIBLE);
	}

	function visibleSimpleTopics(): Topic[] {
		if (ui.showMoreSimple[stream.id]) return simpleTopics;
		return simpleTopics.slice(0, MAX_COMPLETED_VISIBLE);
	}

	// ── per-surface unread badges (2026-10 user mandate: every surface
	// header shows its unread) ──
	// ── SECTION-HEADER unread badges (2026-10 rev-3: badges live on the
	// group captions, not the surface toggles — only Lobby keeps one) ──
	// (SPRINTS caption unread moved into SidebarSprintTree — it owns the
	// sprint task + doc badge totals now.)
	/** BACKLOG caption. */
	const backlogUnread = $derived(backlogTopics.reduce((sum, tp) => sum + (tp.unread_count ?? 0), 0));
	/** 💬 TOPICS caption — simple chat topics (Stream Options 2026-11). */
	const simpleUnread = $derived(simpleTopics.reduce((sum, tp) => sum + (tp.unread_count ?? 0), 0));
	/** COMPLETED caption. */
	const completedUnread = $derived(completedTopics.reduce((sum, tp) => sum + (tp.unread_count ?? 0), 0));
	/** NOTES caption — draft note topics (no task meta). */
	const notesUnread = $derived(noteTopics.reduce((sum, tp) => sum + (tp.unread_count ?? 0), 0));
	/** TRANSCRIPTS caption. */
	const readingUnread = $derived(transcripts.reduce((sum, tp) => sum + (tp.unread_count ?? 0), 0));
</script>

<div class="topics-list">
	<!-- F3: contextual topic sort — exists only while a tree is open; a
	     compact dropdown (Priority reflects the real composite default).
	     Reuses the header combo styles. -->
	<div class="topic-sort-row">
		<span class="stream-sort-combo topic-sort-combo" title="Sort topics" aria-label="Sort topics">
			<Select
				variant="ghost"
				size="sm"
				value={sortValue}
				controlled
				ariaLabel="Sort topics"
				options={TOPIC_SORTS.map((opt) => ({ value: opt.key, label: opt.label }))}
				onchange={(v) => onSortChange(v as TopicSortKey)}
			/>
		</span>
		{#if sortDirVisible}
			<button
				type="button"
				class="topic-sort-dir"
				onclick={onDirectionToggle}
				aria-label="Toggle sort direction"
			>{sortDir === "asc" ? "↑" : "↓"}</button>
		{/if}
		<!-- 2026-10 rev-4: the three surface entries live IN the sort row as
		     small icon toggles (user ask: the full-width pill row pushed the
		     whole tree a row down). One glyph each — full names stay in the
		     tooltips; ONLY the Lobby toggle carries an unread badge (its own
		     chat unread), unread badges live on the SECTION HEADERS (user
		     mandate). Stream Options (2026-11): lobbyEnabled=false soft-hides
		     the Lobby segment (the backend drops the lobby topic from the
		     payload, so the count zeroes out anyway); simple mode has no
		     Board surface. -->
		<span class="stream-surfaces" role="tablist" aria-label="Stream surfaces">
			{#if lobbyEnabled}
				<a
					href="/streams/{stream.id}"
					class="surface-seg lobby-link"
					class:active={activeSurface === "lobby"}
					onclick={() => uiPrefSetEnum("streamView", "lobby")}
					aria-current={activeSurface === "lobby" ? "page" : undefined}
					aria-label="Stream Lobby"
					title="Stream Lobby — bird's-eye activity feed for every topic in this stream"
				>
					<span class="lobby-icon ph ph-eye"></span>
					{#if lobbyUnread}
						<UnreadBadge
							text={lobbyUnread > 99 ? "99+" : String(lobbyUnread)}
							title="Unread in the lobby"
						/>
					{/if}
					<span class="lobby-live" title="Live — subscribed to all child activity"></span>
					{#if callStore.roomLiveCall(`sf-stream-${stream.id}`)}
						<span
							class="call-live-blink ph {callStore.roomCallIcon(`sf-stream-${stream.id}`)}"
							class:steady={callStore.isOwnRoom(`sf-stream-${stream.id}`)}
							title={callStore.roomCallTitle(`sf-stream-${stream.id}`)}
						></span>
					{/if}
				</a>
			{/if}
			{#if !isSimpleMode}
				<a
					href="/streams/{stream.id}?view=tasks"
					class="surface-seg board-link"
					class:active={activeSurface === "tasks"}
					aria-current={activeSurface === "tasks" ? "page" : undefined}
					aria-label="Task Board"
					title="Task Board — every topic in this stream"
				>
					<span class="lobby-icon ph ph-kanban"></span>
				</a>
			{/if}
			<a
				href="/streams/{stream.id}?view=reading"
				class="surface-seg reading-link"
				class:active={activeSurface === "reading"}
				aria-current={activeSurface === "reading" ? "page" : undefined}
				aria-label="Reading Room"
				title="Reading Room — documents, files, links and saved messages"
			>
				<span class="lobby-icon ph ph-books"></span>
			</a>
		</span>
		<!-- Read-all for THIS stream lives on the stream ROW's trailing
		     gutter (SidebarStreamRow) — a labeled duplicate here read as two
		     buttons for one action the moment the tree opened (2026-10-27
		     user ask). The unread-only lens takes the right edge again. -->
		<!-- Unread-only lens toggle (2026-10 — the board's unread badge, tree
		     edition): ON = every topic group below keeps ONLY unread rows.
		     Stays visible while on (even with nothing unread) as the
		     off-switch; takes the right edge when "All read" is hidden. -->
		<button
			type="button"
			class="tree-unread-toggle"
			class:push={treeUnread.count === 0}
			class:active={unreadOnly}
			aria-pressed={unreadOnly}
			onclick={onToggleUnread}
			title={unreadOnly
				? "Showing unread topics only — click to show all topics"
				: "Show only topics with unread messages"}
		>
			<span class="ph ph-fire" aria-hidden="true"></span>
			{#if unreadOnly}Unread{/if}
		</button>
	</div>
	<!-- (2026-10 rev-4: the old one-row `.stream-surfaces` pill row moved
	     INTO the topic-sort row above as small icon toggles.) -->
	{#if !isSimpleMode && ((sprints.length > 0 && !stream.sprints_disabled) || lessons.length > 0)}
		<!-- SPRINTS section (2026-10-30): extracted to SidebarSprintTree —
		     every sprint row expands to its own tasks and folds its
		     COMPLETED tasks INSIDE the sprint. Lessons (classroom) ride the
		     same tree as a sibling section. -->
		<SidebarSprintTree
			{stream}
			{currentTopicId}
			{sprints}
			{activeSprint}
			{sprintTasks}
			{sprintCompleted}
			{lessons}
			{lessonAssignments}
			{docUnread}
			{ui}
		/>
	{/if}
	{#if !anySprintTopics && backlogTopics.length === 0 && completedTopics.length === 0 && cancelledTopics.length === 0 && noteTopics.length === 0 && simpleTopics.length === 0}
		<div class="no-topics">{unreadOnly ? "All caught up — nothing unread" : "No topics yet"}</div>
	{:else if !isSimpleMode && !anySprintTopics && backlogTopics.length === 0}
		<div class="no-topics">{unreadOnly ? "Nothing unread here" : "No active topics"}</div>
	{/if}

	{#if !isSimpleMode && backlogTopics.length > 0 && !stream.sprints_disabled}
		<!-- BACKLOG is a SPRINT concept (2026-12-07 user mandate): only
		     streams with sprints enabled carry it. A sprint-disabled stream
		     renders its ungrouped topics FLAT (no caption) below. -->
		<button
			type="button"
			class="group-caption backlog-caption"
			onclick={() => ui.toggleGroup(stream.id, "backlog")}
			aria-expanded={!ui.groupCollapsed(stream.id, "backlog")}
			title="Toggle backlog"
		>
			BACKLOG (Not in Sprint)
			{#if backlogUnread}
				<span class="caption-unread" title="Unread in backlog">{backlogUnread > 99 ? "99+" : backlogUnread}</span>
			{/if}
			<span
				class="group-caret ph {ui.groupCollapsed(stream.id, 'backlog') ? 'ph-caret-right' : 'ph-caret-down'}"
				aria-hidden="true"
			></span>
		</button>
		{#if !ui.groupCollapsed(stream.id, "backlog")}
			{#each visibleBacklogTopics() as topic (topic.id)}
				<div class="row-anim" animate:flip={{ duration: 250 }}>
								<SidebarTopicRow
									topic={topic}
									streamId={stream.id}
									active={currentTopicId === topic.id}
									formatUnread={formatUnreadCount}
								/>
				</div>
			{/each}
			{#if backlogTopics.length > MAX_BACKLOG_VISIBLE}
				<button type="button" class="see-more" onclick={() => ui.toggleMoreBacklog(stream.id)}>
					{#if ui.showMoreBacklog[stream.id]}
						Show less
					{:else}
						See more ({backlogTopics.length - MAX_BACKLOG_VISIBLE} more)
					{/if}
				</button>
			{/if}
		{/if}
	{:else if !isSimpleMode && stream.sprints_disabled && backlogTopics.length > 0}
		<!-- No sprints → NO grouping (user mandate): the tasks render flat,
		     directly under the tree — see-more cap still applies. -->
		{#each visibleBacklogTopics() as topic (topic.id)}
			<div class="row-anim" animate:flip={{ duration: 250 }}>
				<SidebarTopicRow
					topic={topic}
					streamId={stream.id}
					active={currentTopicId === topic.id}
					formatUnread={formatUnreadCount}
				/>
			</div>
		{/each}
		{#if backlogTopics.length > MAX_BACKLOG_VISIBLE}
			<button type="button" class="see-more" onclick={() => ui.toggleMoreBacklog(stream.id)}>
				{#if ui.showMoreBacklog[stream.id]}
					Show less
				{:else}
					See more ({backlogTopics.length - MAX_BACKLOG_VISIBLE} more)
				{/if}
			</button>
		{/if}
	{/if}

	{#if simpleTopics.length > 0}
		<!-- 💬 TOPICS (Stream Options 2026-11): simple non-task chat topics
		     in their OWN group — never mixed into BACKLOG, expanded by
		     default (not in GROUPS_COLLAPSED_BY_DEFAULT). The 💬 glyph
		     replaces the status/progress/priority badge on rows (they carry
		     no task meta and are never convertible to tasks). -->
		<button
			type="button"
			class="group-caption completed-caption topics-caption"
			onclick={() => ui.toggleGroup(stream.id, "topics")}
			aria-expanded={!ui.groupCollapsed(stream.id, "topics")}
			title="Toggle simple topics"
		>
			💬 TOPICS ({simpleTopics.length})
			{#if simpleUnread}
				<span class="caption-unread" title="Unread in topics">{simpleUnread > 99 ? "99+" : simpleUnread}</span>
			{/if}
			<span
				class="group-caret ph {ui.groupCollapsed(stream.id, 'topics') ? 'ph-caret-right' : 'ph-caret-down'}"
				aria-hidden="true"
			></span>
		</button>
		{#if !ui.groupCollapsed(stream.id, "topics")}
			{#each visibleSimpleTopics() as topic (topic.id)}
				<div class="row-anim" animate:flip={{ duration: 250 }}>
					<SidebarTopicRow
						topic={topic}
						streamId={stream.id}
						active={currentTopicId === topic.id}
						simple
						formatUnread={formatUnreadCount}
					/>
				</div>
			{/each}
			{#if simpleTopics.length > MAX_COMPLETED_VISIBLE}
				<button type="button" class="see-more" onclick={() => ui.toggleMoreSimple(stream.id)}>
					{#if ui.showMoreSimple[stream.id]}
						Show less
					{:else}
						See more ({simpleTopics.length - MAX_COMPLETED_VISIBLE} more)
					{/if}
				</button>
			{/if}
		{/if}
	{/if}

	{#if !isSimpleMode && completedTopics.length > 0}
		<button
			type="button"
			class="group-caption completed-caption"
			onclick={() => ui.toggleGroup(stream.id, "completed")}
			aria-expanded={!ui.groupCollapsed(stream.id, "completed")}
			title="Toggle completed tasks"
		>
			COMPLETED ({completedTopics.length})
			{#if completedUnread}
				<span class="caption-unread" title="Unread in completed">{completedUnread > 99 ? "99+" : completedUnread}</span>
			{/if}
			<span
				class="group-caret ph {ui.groupCollapsed(stream.id, 'completed') ? 'ph-caret-right' : 'ph-caret-down'}"
				aria-hidden="true"
			></span>
		</button>
		{#if !ui.groupCollapsed(stream.id, "completed")}
			{#each visibleCompletedTopics() as topic (topic.id)}
				<div class="row-anim" animate:flip={{ duration: 250 }}>
								<SidebarTopicRow
									topic={topic}
									streamId={stream.id}
									active={currentTopicId === topic.id}
									completed
									formatUnread={formatUnreadCount}
								/>
				</div>
			{/each}
			{#if completedTopics.length > MAX_COMPLETED_VISIBLE}
				<button type="button" class="see-more" onclick={() => ui.toggleMoreCompleted(stream.id)}>
					{#if ui.showMoreCompleted[stream.id]}
						Show less
					{:else}
						See more ({completedTopics.length - MAX_COMPLETED_VISIBLE} more)
					{/if}
				</button>
			{/if}
		{/if}
	{/if}

	{#if noteTopics.length > 0}
		<!-- NOTES (2026-10): draft note topics — "not in backlog, not
		     prioritized on listing". Collapsed by default (GROUPS_COLLAPSED_
		     BY_DEFAULT); the note glyph replaces the task badge on rows. -->
		<button
			type="button"
			class="group-caption completed-caption notes-caption"
			onclick={() => ui.toggleGroup(stream.id, "notes")}
			aria-expanded={!ui.groupCollapsed(stream.id, "notes")}
			title="Toggle draft notes"
		>
			📝 NOTES ({noteTopics.length})
			{#if notesUnread}
				<span class="caption-unread" title="Unread in notes">{notesUnread > 99 ? "99+" : notesUnread}</span>
			{/if}
			<span
				class="group-caret ph {ui.groupCollapsed(stream.id, 'notes') ? 'ph-caret-right' : 'ph-caret-down'}"
				aria-hidden="true"
			></span>
		</button>
		{#if !ui.groupCollapsed(stream.id, "notes")}
			{#each visibleNoteTopics() as topic (topic.id)}
				<div class="row-anim" animate:flip={{ duration: 250 }}>
					<SidebarTopicRow
						topic={topic}
						streamId={stream.id}
						active={currentTopicId === topic.id}
						note
						formatUnread={formatUnreadCount}
					/>
				</div>
			{/each}
			{#if noteTopics.length > MAX_COMPLETED_VISIBLE}
				<button type="button" class="see-more" onclick={() => ui.toggleMoreNotes(stream.id)}>
					{#if ui.showMoreNotes[stream.id]}
						Show less
					{:else}
						See more ({noteTopics.length - MAX_COMPLETED_VISIBLE} more)
					{/if}
				</button>
			{/if}
		{/if}
	{/if}

	{#if !isSimpleMode && cancelledTopics.length > 0}
		<button
			type="button"
			class="group-caption completed-caption"
			onclick={() => ui.toggleGroup(stream.id, "cancelled")}
			aria-expanded={!ui.groupCollapsed(stream.id, "cancelled")}
			title="Toggle cancelled tasks"
		>
			CANCELLED ({cancelledTopics.length})
			<span
				class="group-caret ph {ui.groupCollapsed(stream.id, 'cancelled') ? 'ph-caret-right' : 'ph-caret-down'}"
				aria-hidden="true"
			></span>
		</button>
		{#if !ui.groupCollapsed(stream.id, "cancelled")}
			{#each cancelledTopics as topic (topic.id)}
				<SidebarTopicRow
					topic={topic}
					streamId={stream.id}
					active={currentTopicId === topic.id}
					completed
					formatUnread={formatUnreadCount}
				/>
			{/each}
		{/if}
	{/if}

	{#if transcripts.length > 0}
		<button
			type="button"
			class="group-caption completed-caption transcripts-caption"
			onclick={() => ui.toggleGroup(stream.id, "transcripts")}
			aria-expanded={!ui.groupCollapsed(stream.id, "transcripts")}
			title="Toggle meeting transcript docs (voice calls)"
		>
			🎙 TRANSCRIPTS ({transcripts.length})
			{#if readingUnread}
				<span class="caption-unread" title="Unread in transcripts">{readingUnread > 99 ? "99+" : readingUnread}</span>
			{/if}
			<span
				class="group-caret ph {ui.groupCollapsed(stream.id, 'transcripts') ? 'ph-caret-right' : 'ph-caret-down'}"
				aria-hidden="true"
			></span>
		</button>
		{#if !ui.groupCollapsed(stream.id, "transcripts")}
			{#each transcripts as topic (topic.id)}
				<div class="row-anim" animate:flip={{ duration: 250 }}>
								<SidebarTopicRow
									topic={topic}
									streamId={stream.id}
									active={currentTopicId === topic.id}
									formatUnread={formatUnreadCount}
								/>
				</div>
			{/each}
		{/if}
	{/if}
</div>

<style>
	.topics-list {
		/* nested under its stream: a deeper indent than the old 6+12 (the
		   child column sat nearly flush with sibling stream rows and read as
		   more top-level entries) plus a softly-strengthened guide line —
		   child content now starts clearly inside the parent's group panel */
		margin-left: 8px;
		padding-left: 14px;
		margin-top: 2px;
		margin-bottom: 3px;
		border-left: 1px solid color-mix(in srgb, var(--border-default) 55%, transparent);
		display: flex;
		flex-direction: column;
	}

	/* Child rows read as chips INSIDE the tree, not full-bleed top-level
	   rows: rounded, inset from the group's right edge, so hover/active
	   washes render as compact pills inside the parent panel. (.topic-link
	   is SidebarTopicRow's root — parent scoping only reaches the child
	   component's root element, hence :global.) */
	.topics-list :global(.topic-link) {
		border-radius: 5px;
		margin-right: 6px;
	}

	.topics-list .no-topics {
		font-size: 11px;
	}

	.no-topics {
		padding: 10px 8px 10px 6px;
		font-size: 11.5px;
		color: var(--text-tertiary);
		font-style: italic;
	}

	/* ── F3: contextual topic sort (inside an open tree) — now also hosts
	   the three surface icon-toggles; flex-wrap is the safety valve for the
	   240px sidebar when "All read" + a dir chip + an active 🔥 Unread
	   label all crowd the same row (rare; the overflow wraps tidily). ── */
	.topic-sort-row {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: 2px;
		row-gap: 3px;
		padding: 2px 5px 6px 6px;
		min-width: 0;
	}

	.topic-sort-row .topic-sort-combo {
		/* hug the label — a full-width stretched combo read as a giant input
		   bar with the direction chip stranded at the far edge */
		flex: 0 1 auto;
		min-width: 0;
	}

	.topic-sort-dir {
		border: 1px solid var(--border-default);
		border-radius: 6px;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 11px;
		padding: 2px 7px;
		cursor: pointer;
		flex-shrink: 0;
	}

	.topic-sort-dir:hover {
		color: var(--text-primary);
		background: var(--bg-elevated);
	}

	/* the header sort-combo styles the tree's combo reuses (trimmed leading
	   pad — the row now also hosts the surface toggles and must hug) */
	.stream-sort-combo {
		display: inline-flex;
		align-items: center;
		gap: 1px;
		border: 1px solid var(--border-default);
		border-radius: 5px;
		padding: 1px 3px 1px 4px;
		background: var(--bg-surface);
		cursor: pointer;
		transition: border-color 0.15s, background 0.15s;
	}

	.stream-sort-combo:hover {
		border-color: var(--accent);
		background: var(--bg-elevated);
	}

	/* The reusable Select trigger — ghost chip tuned to the sidebar's
	   compact combo wrapper (native <select> is gone). */
	.stream-sort-combo :global(.sf-select) {
		color: var(--text-tertiary);
		font-size: 10.5px;
		letter-spacing: 0.04em;
		padding: 2px 0;
		gap: 1px;
	}

	.stream-sort-combo:hover :global(.sf-select) {
		color: var(--text-primary);
	}

	/* ── Unread-only lens toggle (2026-10) — the board's unread badge, tree
	   edition. Owns the row's right edge since the duplicated "All read"
	   button moved back onto the stream row's gutter (2026-10-27). .active
	   marks the lens-on state. ── */
	.topic-sort-row .tree-unread-toggle {
		display: inline-flex;
		align-items: center;
		gap: 3px;
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-secondary);
		font-size: 10px;
		font-weight: var(--font-medium, 500);
		padding: 2px 6px;
		margin-left: 1px;
		border-radius: var(--rounded-xs, 4px);
		cursor: pointer;
		white-space: nowrap;
		flex-shrink: 0;
		transition: color 0.15s, border-color 0.15s, background 0.15s;
	}
	.topic-sort-row .tree-unread-toggle.push {
		margin-left: auto;
	}
	.topic-sort-row .tree-unread-toggle .ph-fire {
		font-size: 11px;
		line-height: 1;
	}
	.topic-sort-row .tree-unread-toggle:hover {
		color: var(--accent);
		border-color: var(--accent);
		background: var(--bg-highlight);
	}
	.topic-sort-row .tree-unread-toggle.active {
		color: #fff;
		border-color: var(--accent);
		background: var(--accent);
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

	/* ── Collapsible group captions (2026-10) ──
	   SPRINTS / BACKLOG / COMPLETED / CANCELLED / TRANSCRIPTS are all real
	   toggle buttons now; .group-caption is the shared affordance (button
	   reset + caret slot), the specific classes only keep their accents. */
	.group-caption {
		display: flex;
		align-items: center;
		gap: 5px;
		margin: 8px 8px 2px 6px;
		padding: 0;
		background: transparent;
		border: none;
		/* NO width:100% — as a flex-column item the button stretches to the
		   container minus its margins; width:100% would overflow by the margin
		   sum and clip the caret at the sidebar edge. */
		font-family: inherit;
		font-size: 10.5px;
		font-weight: var(--font-semibold);
		letter-spacing: 0.12em;
		color: var(--text-tertiary);
		text-align: left;
		cursor: pointer;
		user-select: none;
	}
	.group-caption:hover {
		color: var(--text-secondary);
	}
	.group-caret {
		margin-left: auto;
		font-size: 10px;
		line-height: 1;
		flex-shrink: 0;
		opacity: 0.8;
	}

	/* ── Completed group (rev 2) ── */
	.completed-caption {
		display: flex;
		align-items: center;
		gap: 5px;
		margin: 8px 8px 2px 6px;
		font-size: 10.5px;
		font-weight: 600;
		letter-spacing: 0.6px;
		color: var(--text-tertiary);
		cursor: pointer;
		user-select: none;
	}
	/* meeting-transcript docs — voice-call artifacts get their own group */
	.transcripts-caption {
		color: var(--accent);
		opacity: 0.85;
	}
	/* draft note topics — the note glyph tints the caption */
	.notes-caption {
		color: var(--accent);
		opacity: 0.85;
	}
	/* simple chat topics — the 💬 glyph tints the caption (Stream Options
	   2026-11); same accent family as NOTES so the two non-task groups read
	   as siblings */
	.topics-caption {
		color: var(--accent);
		opacity: 0.85;
	}
	.completed-caption:hover {
		color: var(--text-secondary);
	}

	/* keyboard-walker highlight — the walker adds .kbsel to this element
	   (sprint rows live in SidebarSprintTree, which styles its own) */
	.surface-link.kbsel {
		background: var(--bg-highlight);
		outline: 1px solid var(--accent);
		outline-offset: -1px;
		border-radius: var(--rounded-sm, 6px);
	}

	/* 2026-10: sidebar surface entries — Stream Lobby / Task Board / Reading
	   Room as three separate rows with their OWN active states (mirrors the
	   header tabs; supersedes the old single toggle row that deliberately
	   had no active state because its label flipped). `.surface-link` is
	   the shared row look; `.lobby-link`/`.board-link`/`.reading-link` keep
	   the per-surface hooks (live dot, call blink, tests). */
	.row-anim {
		display: block;
	}
	.caption-unread {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		min-width: 16px;
		height: 14px;
		padding: 0 4px;
		border-radius: 7px;
		background: var(--accent);
		color: #fff;
		font-size: 9px;
		font-weight: 700;
		line-height: 1;
		/* ONE badge column (2026-10 user mandate): caption badges pin to the
		   right edge — the same column the topic-row badges live in — instead
		   of floating inline after the caption text (a wrapping caption
		   pushed them around, so BACKLOG's badge sat at the edge while
		   COMPLETED's hugged its text). */
		margin-left: auto;
		margin-right: 2px;
	}
	/* when a badge is present it owns the right-edge push; the caret hugs it */
	.caption-unread ~ .group-caret {
		margin-left: 0;
	}
	/* ── 2026-10 rev-4: sidebar surface entries — Stream Lobby / Task
	   Board / Reading Room — as small icon toggles INSIDE the sort row
	   (user ask: the full-width pill row pushed the tree a row down).
	   One glyph each; the per-surface hooks stay (.lobby-link/.board-link/
	   .reading-link — live dot, call blink, stream-routing e2e) and full
	   names live in the tooltips. ── */
	.stream-surfaces {
		display: inline-flex;
		align-items: center;
		gap: 2px;
		margin-left: 3px;
		flex-shrink: 0;
	}
	.surface-seg {
		position: relative;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 22px;
		height: 20px;
		padding: 0;
		text-decoration: none;
		color: var(--text-secondary);
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: var(--rounded-xs, 4px);
		transition: background 0.15s, color 0.15s, border-color 0.15s;
	}
	.surface-seg:hover {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}
	.surface-seg.active {
		background: var(--accent);
		border-color: var(--accent);
		color: #fff;
	}
	.surface-seg .lobby-icon {
		font-size: 12px;
		line-height: 1;
		/* every surface OF this stream — tinted with the stream's UUID hue */
		color: hsl(var(--chip-h, 220) 72% 62%);
	}
	.surface-seg:hover .lobby-icon {
		color: var(--text-primary);
	}
	.surface-seg.active .lobby-icon {
		color: #fff;
	}
	/* the badge is UnreadBadge's own markup — :global() is required for the
	   parent-scoped corner overlay (Svelte rules never reach child markup).
	   Shrunk to a corner chip: the pill overhangs the 22px glyph button like
	   a notification dot. */
	.surface-seg :global(.unread-badge) {
		position: absolute;
		top: -5px;
		right: -6px;
		height: 13px;
		min-width: 13px;
		padding: 0 3px;
		font-size: 9px;
	}
	/* while an unread badge owns the corner the ambient live dot yields —
	   a 22px glyph can't wear pill + dot without turning to noise. (Same
	   sibling-adjustment pattern as before; :global wraps the whole tail —
	   Svelte forbids :global mid-sequence.) */
	.surface-seg :global(.unread-badge ~ .lobby-live) {
		display: none;
	}
	/* the ambient live dot sits in the glyph's bottom-right corner */
	.surface-seg .lobby-live {
		position: absolute;
		right: 2px;
		bottom: 2px;
		width: 5px;
		height: 5px;
		border-radius: 2px;
		background: var(--status-completed);
		box-shadow: 0 0 6px var(--status-completed);
	}

	/* ── Blinking call indicator: a topic/DM call is live — every stream
	   member sees this via call.active/call.ended realtime events.
	   `.steady` = the room THIS tab is on: the user answered, so the glyph
	   stays lit without the incoming-ring pulse. Corner-overlay on the
	   compact surface toggles (scoped here — the topic/DM rows carry their
	   own copies). ── */
	.call-live-blink {
		position: absolute;
		right: 1px;
		bottom: 1px;
		font-size: 10px;
		color: var(--accent);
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

	.see-more {
		padding: 6px 12px;
		font-size: 11px;
		color: var(--accent);
		cursor: pointer;
		text-align: center;
		transition: color 0.15s;
		/* see-more is a real button now (group captions size via flex
		   stretch — see .group-caption; no width:100% here) */
		background: transparent;
		border: none;
		width: 100%;
		font-family: inherit;
	}

	.see-more:hover {
		color: var(--accent-hover);
		text-decoration: underline;
	}
</style>
