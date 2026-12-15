<script lang="ts">
	/**
	 * SidebarSprintTree — the stream tree's SPRINTS section, extracted from
	 * SidebarStreamTree (2026-10-30).
	 *
	 * EVERY sprint row (active / planned / closed) is expandable now:
	 *   ▸ ⚡ Sprint name ·window· [doc unread] [caret]
	 *     ├ task rows (unfinished, capped + see more)
	 *     └ ▸ COMPLETED (n)   ← folded INSIDE the sprint (2026-10-30 user
	 *       └ …                  ask: completed sprint tasks stay inside
	 *                            sprints, never in the stream-level group)
	 *
	 * The row itself stays the scope-doc LINK (title contract + the
	 * keyboard walker clicks `.sprint-row`); the caret toggles the task
	 * list. Active sprint expands by default (parity with the old
	 * always-nested active tasks); planned/closed fold. Expansion, folds
	 * and see-more flags live on `ui` keyed `${streamId}:${sprintId}` so
	 * two open trees never share state. Pure grouping math lives in
	 * `sidebar-groups.ts`; data accessors arrive as function props (the
	 * `docUnread` pattern) so the section reads the already-loaded topic
	 * list — zero extra requests.
	 */
	import { flip } from "svelte/animate";
	import SidebarTopicRow from "$lib/components/sidebar/SidebarTopicRow.svelte";
	import TopicStatusBadge from "$lib/components/sidebar/TopicStatusBadge.svelte";
	import UnreadBadge from "$lib/components/sidebar/UnreadBadge.svelte";
	import { featureFlags } from "$lib/services/features.svelte";
	import type { SprintSummary, Stream, Topic } from "$lib/types";
	import {
		MAX_COMPLETED_VISIBLE,
		MAX_VISIBLE_TOPICS,
		formatUnreadCount,
		sprintRowMeta,
	} from "./sidebar-groups";
	import { nestTopics } from "$lib/utils/topic-groups";
	import type { SidebarUiState } from "./sidebar-state.svelte";

	interface Props {
		stream: Stream;
		currentTopicId?: string | undefined;
		/** ALL sprints of the stream (any status). */
		sprints: SprintSummary[];
		activeSprint: SprintSummary | null;
		/** One sprint's unfinished tasks (lens-aware accessor). */
		sprintTasks: (sprintId: string) => Topic[];
		/** One sprint's completed tasks (lens-aware accessor). */
		sprintCompleted: (sprintId: string) => Topic[];
		/** LESSONS (classroom): the #lesson topics. They ride the SAME
		 *  expandable-row mechanism — one row per lesson, assignments
		 *  nested under it. Zero extra requests. */
		lessons?: Topic[];
		/** One lesson's assignments (children by parent_topic_id). */
		lessonAssignments?: (lessonId: string) => Topic[];
		/** Sprint scope-doc unread lookup (docs are chat threads). */
		docUnread?: (topicId: string) => { count: number; mention: boolean };
		/** Shared sidebar UI state (group collapse + per-sprint flags). */
		ui: SidebarUiState;
	}

	let {
		stream,
		currentTopicId,
		sprints,
		activeSprint,
		sprintTasks,
		sprintCompleted,
		lessons = [],
		lessonAssignments,
		docUnread,
		ui,
	}: Props = $props();

	// ── sprint ordering (2026-10-25 contract kept): active first, the
	// remaining OPEN sprints under a 4-row cap + "See more sprints", closed
	// under their own collapsed caption.
	const openSprints = $derived(sprints.filter((sp) => sp.status !== "closed"));
	const otherOpenSprints = $derived(openSprints.filter((sp) => sp.sprint_id !== activeSprint?.sprint_id));
	const closedSprints = $derived(sprints.filter((sp) => sp.status === "closed"));

	/** SPRINTS caption unread — every sprint's tasks (unfinished AND
	 *  completed: completed rows can still carry unread) plus every OPEN
	 *  sprint's scope doc. Closed sprints' docs ride their own caption. */
	const sprintsCaptionUnread = $derived.by(() => {
		let sum = 0;
		for (const sp of sprints) {
			for (const t of sprintTasks(sp.sprint_id)) sum += t.unread_count ?? 0;
			for (const t of sprintCompleted(sp.sprint_id)) sum += t.unread_count ?? 0;
		}
		if (docUnread) {
			for (const sp of openSprints) sum += docUnread(sp.doc_topic_id).count;
		}
		return sum;
	});

	/** CLOSED SPRINTS caption — the archived sprints' scope-doc unread. */
	const closedSprintsDocUnread = $derived.by(() => {
		if (!docUnread) return 0;
		let count = 0;
		for (const sp of closedSprints) count += docUnread(sp.doc_topic_id).count;
		return count;
	});

	function visibleSprintTasks(sp: SprintSummary, tasks: Topic[]): Topic[] {
		if (ui.showMoreSprintTasks[`${stream.id}:${sp.sprint_id}`]) return tasks;
		return tasks.slice(0, MAX_VISIBLE_TOPICS);
	}

	function visibleSprintDone(sp: SprintSummary, done: Topic[]): Topic[] {
		if (ui.showMoreSprintDone[`${stream.id}:${sp.sprint_id}`]) return done;
		return done.slice(0, MAX_COMPLETED_VISIBLE);
	}

	/** LESSONS caption unread — every lesson's assignments. */
	const lessonsCaptionUnread = $derived.by(() => {
		let sum = 0;
		if (lessonAssignments) {
			for (const l of lessons) for (const t of lessonAssignments(l.id)) sum += t.unread_count ?? 0;
		}
		return sum;
	});

	/** Group label follows the edition — classroom speaks "lessons",
	 *  everything else speaks "groups" (topic grouping is universal). */
	const lessonsLabel = $derived(featureFlags.classroomEnabled ? "LESSONS" : "GROUPS");

	/** The lesson's OPEN assignment list (ui reuse — keyed
	 *  `${streamId}:${lessonId}`, exactly like a sprint's task list). */
	function visibleLessonTasks(lesson: Topic, tasks: Topic[]): Topic[] {
		if (ui.showMoreSprintTasks[`${stream.id}:${lesson.id}`]) return tasks;
		return tasks.slice(0, MAX_VISIBLE_TOPICS);
	}
</script>

<!-- One sprint's expandable subtree: the row (doc link + caret) and,
     when open, its task list + folded COMPLETED caption. -->
{#snippet sprintBlock(sp: SprintSummary, defaultOpen: boolean)}
	{@const open = ui.sprintExpanded(stream.id, sp.sprint_id, defaultOpen)}
	{@const du = docUnread?.(sp.doc_topic_id)}
	<div class="sprint-block">
		<div class="sprint-row-wrap">
			<a
				href="/streams/{stream.id}/topics/{sp.doc_topic_id}"
				class="sprint-row {sp.status}"
				title="Open {sp.name} scope doc"
			>
				<span
					class="sprint-glyph {sp.status === 'active'
						? 'live'
						: sp.status === 'planned'
						? 'planned'
						: 'past'} ph {sp.status === 'active' ? 'ph-lightning-fill' : 'ph-lightning'}"
					aria-hidden="true"
				></span>
				<span class="sprint-row-name">{sp.name}</span>
				<span class="sprint-row-meta">{sprintRowMeta(sp)}</span>
				{#if du && du.count > 0}
					<UnreadBadge
						text={formatUnreadCount(du.count)}
						mention={du.mention}
						title="Unread in the scope doc{du.mention ? ' — you were mentioned' : ''}"
					/>
				{/if}
			</a>
			<!-- The expander lives OUTSIDE the anchor — a button inside an <a>
			     is invalid HTML and would fight the doc navigation. -->
			<button
				type="button"
				class="sprint-caret"
				aria-expanded={open}
				aria-label="{open ? 'Hide' : 'Show'} {sp.name} tasks"
				onclick={() => ui.toggleSprint(stream.id, sp.sprint_id, defaultOpen)}
				title={open ? "Hide this sprint's tasks" : "Show this sprint's tasks"}
			>
				<span class="ph {open ? 'ph-caret-down' : 'ph-caret-right'}" aria-hidden="true"></span>
			</button>
		</div>
		{#if open}
			{@const tasks = sprintTasks(sp.sprint_id)}
			{@const done = sprintCompleted(sp.sprint_id)}
			{@const nesting = nestTopics(tasks)}
			<div class="sprint-topics">
				<!-- TOPIC GROUPS INSIDE SPRINTS (2026-12-07): a task whose
				     parent is in the same sprint nests under a parent row
				     (SidebarTopicRow keeps the parent's status), COLLAPSED by
				     default. Parentless tasks stay flat. -->
				{#each visibleSprintTasks(sp, nesting.flat) as topic (topic.id)}
					{@const hasKids = nesting.hasChildren(topic.id)}
					{@const pKey = `${sp.sprint_id}:p:${topic.id}`}
					{@const pOpen = ui.sprintExpanded(stream.id, pKey, false)}
					<div class="row-anim" animate:flip={{ duration: 250 }}>
						{#if hasKids}
							<!-- 2026-12-08 user fix: the group expander rides ON the
							     parent's own row — caret first, outside the anchor like
							     every other caret in the tree — instead of dangling on
							     its own line under the task text. -->
							<div class="parent-line">
								<button
									type="button"
									class="sprint-caret nested-caret"
									aria-expanded={pOpen}
									aria-label="{pOpen ? 'Hide' : 'Show'} {topic.subject} children"
									onclick={() => ui.toggleSprint(stream.id, pKey, false)}
									title={pOpen ? "Hide this task's children" : "Show this task's children"}
								>
									<span class="ph {pOpen ? 'ph-caret-down' : 'ph-caret-right'}" aria-hidden="true"></span>
								</button>
								<SidebarTopicRow
									{topic}
									streamId={stream.id}
									active={currentTopicId === topic.id}
									formatUnread={formatUnreadCount}
								/>
							</div>
						{:else}
							<SidebarTopicRow
								{topic}
								streamId={stream.id}
								active={currentTopicId === topic.id}
								formatUnread={formatUnreadCount}
							/>
						{/if}
						{#if hasKids && pOpen}
							<div class="sprint-topics nested-children" data-testid="sprint-nested-group">
								{#each nesting.childrenOf(topic.id) as child (child.id)}
									<div class="row-anim" animate:flip={{ duration: 250 }}>
										<SidebarTopicRow
											topic={child}
											streamId={stream.id}
											active={currentTopicId === child.id}
											formatUnread={formatUnreadCount}
										/>
									</div>
								{/each}
							</div>
						{/if}
					</div>
				{/each}
				{#if tasks.length > MAX_VISIBLE_TOPICS}
					<button
						type="button"
						class="see-more"
						onclick={() => ui.toggleMoreSprintTasks(stream.id, sp.sprint_id)}
					>
						{ui.showMoreSprintTasks[`${stream.id}:${sp.sprint_id}`]
							? "Show less"
							: `See more (${tasks.length - MAX_VISIBLE_TOPICS} more)`}
					</button>
				{/if}
				{#if done.length > 0}
					<!-- Completed tasks FOLD INSIDE their sprint (2026-10-30 user
					     ask) — they never leak to the stream-level COMPLETED group. -->
					<button
						type="button"
						class="group-caption sprint-done-caption"
						onclick={() => ui.toggleSprintDone(stream.id, sp.sprint_id)}
						aria-expanded={ui.sprintCompletedOpen(stream.id, sp.sprint_id)}
						title="Toggle {sp.name} completed tasks"
					>
						COMPLETED ({done.length})
						<span
							class="group-caret ph {ui.sprintCompletedOpen(stream.id, sp.sprint_id)
								? 'ph-caret-down'
								: 'ph-caret-right'}"
							aria-hidden="true"
						></span>
					</button>
					{#if ui.sprintCompletedOpen(stream.id, sp.sprint_id)}
						{#each visibleSprintDone(sp, done) as topic (topic.id)}
							<div class="row-anim" animate:flip={{ duration: 250 }}>
								<SidebarTopicRow
									{topic}
									streamId={stream.id}
									active={currentTopicId === topic.id}
									formatUnread={formatUnreadCount}
								/>
							</div>
						{/each}
						{#if done.length > MAX_COMPLETED_VISIBLE}
							<button
								type="button"
								class="see-more"
								onclick={() => ui.toggleMoreSprintDone(stream.id, sp.sprint_id)}
							>
								{ui.showMoreSprintDone[`${stream.id}:${sp.sprint_id}`]
									? "Show less"
									: `See more (${done.length - MAX_COMPLETED_VISIBLE} more)`}
							</button>
						{/if}
					{/if}
				{/if}
			</div>
		{/if}
	</div>
{/snippet}

	{#if lessons.length > 0}
		<!-- GROUPS (universal topic grouping; classroom calls them
		     lessons): same expandable-row language as sprints — row = the
		     parent topic (click opens it, status glyph kept), caret = its
		     children. TOP-LEVEL group: renders even when sprints are
		     disabled. Rows EXPAND BY DEFAULT (groups not in sprints).
		     Expansion/see-more reuse the sprint state keys. -->
		<button
			type="button"
			class="group-caption lessons-caption"
			onclick={() => ui.toggleGroup(stream.id, "lessons")}
			aria-expanded={!ui.groupCollapsed(stream.id, "lessons")}
			title="Toggle groups"
		>
			{lessonsLabel}
			{#if lessonsCaptionUnread}
				<span class="caption-unread" title="Unread in groups">{lessonsCaptionUnread > 99 ? "99+" : lessonsCaptionUnread}</span>
			{/if}
			<span
				class="group-caret ph {ui.groupCollapsed(stream.id, 'lessons') ? 'ph-caret-right' : 'ph-caret-down'}"
				aria-hidden="true"
			></span>
		</button>
		{#if !ui.groupCollapsed(stream.id, "lessons")}
			{#each lessons as lesson (lesson.id)}
				{@const open = ui.sprintExpanded(stream.id, lesson.id, true)}
				<div class="sprint-block">
					<div class="sprint-row-wrap">
						<a
							href="/streams/{stream.id}/topics/{lesson.id}"
							class="sprint-row lesson"
							title="Open group — {lesson.subject}"
						>
							<span class="sprint-glyph lesson ph ph-book-open-text" aria-hidden="true"></span>
							<!-- Parent topic keeps its own task status (2026-12-07). -->
							<TopicStatusBadge
								status={lesson.status}
								progress={lesson.progress}
								priority={lesson.priority}
							/>
							<span class="sprint-row-name">{lesson.subject}</span>
							{#if lessonAssignments}
								<span class="sprint-row-meta">{lessonAssignments(lesson.id).length}</span>
							{/if}
						</a>
						<button
							type="button"
							class="sprint-caret"
							aria-expanded={open}
							aria-label="{open ? 'Hide' : 'Show'} {lesson.subject} children"
							onclick={() => ui.toggleSprint(stream.id, lesson.id, true)}
							title={open ? "Hide this group's topics" : "Show this group's topics"}
						>
							<span class="ph {open ? 'ph-caret-down' : 'ph-caret-right'}" aria-hidden="true"></span>
						</button>
					</div>
					{#if open && lessonAssignments}
						{@const tasks = lessonAssignments(lesson.id)}
						<div class="sprint-topics">
							{#each visibleLessonTasks(lesson, tasks) as topic (topic.id)}
								<div class="row-anim" animate:flip={{ duration: 250 }}>
									<SidebarTopicRow
										{topic}
										streamId={stream.id}
										active={currentTopicId === topic.id}
										formatUnread={formatUnreadCount}
									/>
								</div>
							{/each}
							{#if tasks.length > MAX_VISIBLE_TOPICS}
								<button
									type="button"
									class="see-more"
									onclick={() => ui.toggleMoreSprintTasks(stream.id, lesson.id)}
								>
									{ui.showMoreSprintTasks[`${stream.id}:${lesson.id}`]
										? "Show less"
										: `See more (${tasks.length - MAX_VISIBLE_TOPICS} more)`}
								</button>
							{/if}
						</div>
					{/if}
				</div>
			{/each}
		{/if}
	{/if}

{#if sprints.length > 0}
	<button
		type="button"
		class="group-caption sprints-caption"
		onclick={() => ui.toggleGroup(stream.id, "sprints")}
		aria-expanded={!ui.groupCollapsed(stream.id, "sprints")}
		title="Toggle sprints"
	>
		SPRINTS
		{#if sprintsCaptionUnread}
			<span class="caption-unread" title="Unread in sprints">{sprintsCaptionUnread > 99 ? "99+" : sprintsCaptionUnread}</span>
		{/if}
		<span
			class="group-caret ph {ui.groupCollapsed(stream.id, 'sprints') ? 'ph-caret-right' : 'ph-caret-down'}"
			aria-hidden="true"
		></span>
	</button>
	{#if !ui.groupCollapsed(stream.id, "sprints")}
		{#if activeSprint}
			{@render sprintBlock(activeSprint, true)}
		{/if}
		{#each otherOpenSprints.slice(0, ui.showAllSprints[stream.id] ? undefined : 4) as sp (sp.sprint_id)}
			{@render sprintBlock(sp, false)}
		{/each}
		{#if otherOpenSprints.length > 4}
			<button type="button" class="see-more" onclick={() => ui.toggleAllSprints(stream.id)}>
				{ui.showAllSprints[stream.id] ? "Show less" : `See more sprints (${otherOpenSprints.length - 4} more)`}
			</button>
		{/if}
		{#if closedSprints.length > 0}
			<!-- 2026-10-25 user ask: closed sprints collapse under their own
			     caption; 2026-10-30: their rows expand to their tasks too. -->
			<button
				type="button"
				class="group-caption closed-sprints-caption"
				onclick={() => ui.toggleGroup(stream.id, "closed-sprints")}
				aria-expanded={!ui.groupCollapsed(stream.id, "closed-sprints")}
				title="Toggle closed sprints"
			>
				CLOSED SPRINTS ({closedSprints.length})
				{#if closedSprintsDocUnread}
					<span class="caption-unread" title="Unread in closed sprint docs">{closedSprintsDocUnread > 99 ? "99+" : closedSprintsDocUnread}</span>
				{/if}
				<span
					class="group-caret ph {ui.groupCollapsed(stream.id, 'closed-sprints') ? 'ph-caret-right' : 'ph-caret-down'}"
					aria-hidden="true"
				></span>
			</button>
			{#if !ui.groupCollapsed(stream.id, "closed-sprints")}
				<div class="closed-sprints">
					{#each closedSprints as sp (sp.sprint_id)}
						{@render sprintBlock(sp, false)}
					{/each}
				</div>
			{/if}
		{/if}
	{/if}

{/if}

<style>
	/* ── Collapsible group captions — copied from SidebarStreamTree (scoped
	   CSS moves WITH the markup that owns it) ── */
	.group-caption {
		display: flex;
		align-items: center;
		gap: 5px;
		margin: 8px 8px 2px 6px;
		padding: 0;
		background: transparent;
		border: none;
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
		/* ONE badge column: caption badges pin to the right edge */
		margin-left: auto;
		margin-right: 2px;
	}
	.caption-unread ~ .group-caret {
		margin-left: 0;
	}

	.see-more {
		padding: 6px 12px;
		font-size: 11px;
		color: var(--accent);
		cursor: pointer;
		text-align: center;
		transition: color 0.15s;
		background: transparent;
		border: none;
		width: 100%;
		font-family: inherit;
	}
	.see-more:hover {
		color: var(--accent-hover);
		text-decoration: underline;
	}

	/* ── Sprint rows (mockup 09 parity) ── */
	.sprint-row-wrap {
		display: flex;
		align-items: center;
		gap: 2px;
		margin: 1px 6px 1px 0;
	}
	.sprint-row {
		display: flex;
		align-items: center;
		gap: 6px;
		flex: 1;
		min-width: 0;
		padding: 4px 2px 4px 6px;
		border-radius: 4px;
		text-decoration: none;
		transition: background 0.15s;
	}
	.sprint-row:hover {
		background: var(--bg-elevated);
	}
	.sprint-row.active {
		background: var(--bg-highlight);
	}
	/* keyboard-walker highlight — the walker adds .kbsel to the anchor */
	.sprint-row.kbsel {
		background: var(--bg-highlight);
		outline: 1px solid var(--accent);
		outline-offset: -1px;
		border-radius: var(--rounded-sm, 6px);
	}

	.sprint-caret {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 18px;
		height: 18px;
		padding: 0;
		flex-shrink: 0;
		background: transparent;
		border: none;
		border-radius: 4px;
		color: var(--text-tertiary);
		cursor: pointer;
		transition: color 0.15s, background 0.15s;
	}
	.sprint-caret:hover {
		color: var(--text-primary);
		background: var(--bg-elevated);
	}
	.sprint-caret > span {
		font-size: 10px;
		line-height: 1;
	}

	.sprint-glyph {
		font-size: 13px;
		flex-shrink: 0;
		line-height: 1;
	}
	.sprint-glyph.live {
		color: var(--status-completed);
		filter: drop-shadow(0 0 4px color-mix(in srgb, var(--status-completed) 60%, transparent));
	}
	.sprint-glyph.planned {
		color: var(--accent);
	}
	.sprint-glyph.past {
		color: var(--text-tertiary);
		opacity: 0.55;
	}
	/* Lesson rows ride the same geometry; the glyph + accent differ. */
	.sprint-glyph.lesson {
		color: var(--accent);
	}
	.lessons-caption {
		margin-top: 10px;
	}
	.sprint-row-name {
		font-size: 11px;
		font-weight: var(--font-medium);
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		flex: 1;
		min-width: 0;
	}
	.sprint-row.closed .sprint-row-name {
		color: var(--text-secondary);
	}
	.sprint-row-meta {
		font-size: 10px;
		color: var(--text-tertiary);
		white-space: nowrap;
		flex-shrink: 0;
	}
	/* scope-doc unread badge — :global, parent-scoped rules never reach
	   child-component markup */
	.sprint-row :global(.unread-badge) {
		margin-left: auto;
		flex-shrink: 0;
	}

	/* ── Sprint-nested topics ── */
	.sprint-topics {
		margin-left: 12px;
		padding-left: 0;
		border-left: 1px solid var(--border-subtle);
	}
	/* nested group INSIDE a sprint — one more indent step */
	.sprint-topics.nested-children {
		margin-left: 10px;
	}
	.nested-caret {
		background: none;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		padding: 0 2px;
		font-size: 12px;
	}
	/* Parent task row that owns a nested group: the expander caret shares
	   the row's FIRST line — caret left of the glyph/text, outside the
	   anchor (2026-12-08 user fix: it used to dangle on its own line
	   under the task text). The anchor flexes so the title keeps its
	   clamp/ellipsis inside the shared line. */
	.parent-line {
		display: flex;
		align-items: center;
	}
	.parent-line > .topic-link {
		flex: 1;
		min-width: 0;
	}
	.parent-line > .nested-caret {
		flex-shrink: 0;
	}
	.row-anim {
		display: block;
	}

	/* the folded COMPLETED caption inside a sprint — nested one step like
	   the closed-sprints caption (quieter type + indent) */
	.sprint-done-caption {
		margin: 6px 8px 2px 10px;
		font-size: 10px;
	}
	.closed-sprints-caption {
		margin: 6px 8px 2px 14px;
		font-size: 10px;
	}
	.closed-sprints {
		margin-left: 10px;
	}
	.closed-sprints .sprint-row-wrap {
		margin-left: 4px;
	}
</style>
