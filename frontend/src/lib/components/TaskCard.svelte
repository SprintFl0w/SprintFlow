<script lang="ts">
	import { goto } from "$app/navigation";
	import { topicsApi } from "$lib/services/api";
	import { callStore } from "$lib/services/calls.svelte";
	import { streamStatuses } from "$lib/services/stream-statuses.svelte";
	import { viewport } from "$lib/utils/viewport.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import { normalizePriority, stripLeadingEmojis } from "$lib/utils/emoji-utils";
	import { taskFullView } from "$lib/stores/task-full-view.svelte";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import type { SprintSummary, Topic, TopicParticipant } from "$lib/types";
	import OptionMenu from "$lib/components/OptionMenu.svelte";
	import TagChips from "$lib/components/TagChips.svelte";
	import TaskCardMenus from "$lib/components/task/TaskCardMenus.svelte";
	import { TaskCardState } from "$lib/components/task/taskcard-state.svelte";
	import {
		buildAssigneeItems,
		buildParticipantAvatars,
		buildSprintItems,
		buildUserMap,
		dueColor,
		formatDueDate,
		formatDueShort,
		resolveStatusInfo,
		timeAgo,
	} from "$lib/components/task/taskcard-helpers";

	interface Props {
		topic: Topic;
		/** Stream display name — the description composer's placeholder
		 *  breadcrumb ("Stream › Subject"). Empty on surfaces that don't
		 *  know it yet (those keep the generic placeholder). */
		streamName?: string;
		/** All workspace users for the assignee picker */
		users: Array<{ id: string; name: string; email?: string; avatar_url?: string | null; avatarUrl?: string | null }>;
		/** People who actually participated (posted messages) in this topic */
		participants: TopicParticipant[];
		messageCount: number;
		onUpdated: (topicId: string, patch: Partial<Topic>) => void;
		/** Bulk-selection mode: the left checkbox toggles selection instead of done. */
		selectable?: boolean;
		selected?: boolean;
		onSelect?: (topicId: string, selected: boolean) => void;
		/** The stream's sprints for the quick add-to-sprint picker */
		sprints?: SprintSummary[];
		/** Whether this topic is pinned to the top of the stream */
		pinned?: boolean;
		/** Pin / unpin the topic (stream pins cap at 5) */
		onPinToggle?: (topicId: string, pinned: boolean) => void;
		/** Click a tag pill → the board filters by that tag (tag:<name>). */
		onTagFilter?: (tag: string) => void;
		/** Drop another task onto THIS card → file it under this task
		 *  (parent_topic_id = target id). BasKet-style peer-to-peer grouping
		 *  (2026-12); board supplies the handler + cycle guard. */
		onDropGroup?: (draggedTopicId: string, targetTopicId: string) => void;
		/** When this card leads a group, dragging it carries the WHOLE
		 *  group (text/sf-topic-group=[leader, ...children]) so sprint/
		 *  lesson headers can move everyone in one gesture. */
		groupMemberIds?: string[];
	}

	let {
		topic,
		streamName = "",
		users,
		participants,
		messageCount,
		onUpdated,
		selectable = false,
		selected = false,
		onSelect,
		sprints = [],
		pinned = false,
		onPinToggle,
		onTagFilter,
		onDropGroup,
		groupMemberIds,
	}: Props = $props();

	// Shared card UI state (menus, triggers, drafts) — one $state class
	// instance handed down to the task/ children (see taskcard-state.svelte.ts).
	const ui = new TaskCardState();

	// Mobile (≤767px): label chips collapse to a "+n" pill — the first tap
	// expands the full tag editor inline (one call away, never removed).
	let tagsExpanded = $state(false);
	/** Drag-to-group: set while this card is being dragged. */
	let dragging = $state(false);
	/** Set while another card hovers mid-drop-to-group on THIS card. */
	let groupDropHover = $state(false);

	// Custom per-stream workflow: options + labels come from the stream's
	// vocabulary when it defines one; global STATUS_META otherwise.
	$effect(() => {
		streamStatuses.ensure();
	});
	const customStatuses = $derived(streamStatuses.get(topic.stream_id));
	const statusInfo = $derived.by(() => resolveStatusInfo(customStatuses, topic.status));

	// ── Derived people ────────────────────────────────────────────────

	const userById = $derived(buildUserMap(users));

	const displayName = (id: string | null | undefined): string => {
		if (!id) return "";
		return userById.get(id)?.name || "Unknown";
	};

	const participantAvatars = $derived(
		buildParticipantAvatars(topic, participants, userById),
	);

	const visibleAvatars = $derived(participantAvatars.slice(0, 4));
	const extraAvatars = $derived(
		participantAvatars.length - visibleAvatars.length,
	);

	// ── Actions ───────────────────────────────────────────────────────

	async function saveField(patch: Partial<Topic>) {
		ui.saving = true;
		try {
			await topicsApi.update(topic.id, patch);
			onUpdated(topic.id, patch);
		} catch (e) {
			console.error("Failed to update topic:", e);
		} finally {
			ui.saving = false;
			ui.closeMenus();
		}
	}

	async function saveStatus(status: string) {
		ui.saving = true;
		try {
			// The backend applies the linked transitions (completed ⇒ 100%,
			// New ⇒ 0%, …) and returns the authoritative topic — apply it
			// whole instead of guessing the pair client-side.
			const updated = await topicsApi.updateStatus(topic.id, status as Topic["status"]);
			onUpdated(topic.id, updated as Partial<Topic>);
		} catch (e) {
			console.error("Failed to update status:", e);
		} finally {
			ui.saving = false;
			ui.closeMenus();
		}
	}

	/** Rename via the pencil button or keyboard `e` (exported for the
	    board's keyboard surface — see openDueEditor etc. below). */
	export function startSubjectEdit() {
		ui.subjectDraft = stripLeadingEmojis(topic.subject);
		ui.editingSubject = true;
		ui.closeMenus();
	}

	// ── Keyboard verbs (board normal mode) — the board page reaches these
	// through bind:this refs so `e/E/d/s/P/=/a` act on the selected card. ──
	export function openDueEditor(): void {
		ui.editingDue = true;
	}

	export function openStatusMenu(): void {
		ui.openMenu = "status";
	}

	export function openPriorityMenu(): void {
		ui.openMenu = "priority";
	}

	export function openProgressMenu(): void {
		ui.openMenu = "progress";
	}

	export function openAssigneeMenu(): void {
		ui.openMenu = "assignee";
	}

	/** Keyboard `E` opens the DOCKED inspector with focus on the
	 *  description — the card itself no longer carries a description
	 *  button (one editor, one place: the inspector). */
	export function startDescriptionEdit() {
		taskFullView.open(topic.id);
		return Promise.resolve();
	}

	async function saveSubject() {
		const next = ui.subjectDraft.trim();
		ui.editingSubject = false;
		if (!next || next === stripLeadingEmojis(topic.subject)) return;
		await saveField({ subject: next });
	}

	// ── Due date ──────────────────────────────────────────────────────

	async function saveDueDate(event: Event) {
		const value = (event.currentTarget as HTMLInputElement).value;
		ui.editingDue = false;
		await saveField({ due_date: value || null });
	}

	/** ── OptionMenu item arrays (shared menu panel — OptionMenu.svelte) ── */
	const sprintMenuItems = $derived(buildSprintItems(sprints, topic.sprint_id));

	const assigneeItems = $derived(buildAssigneeItems(users, topic.assignee_id));

	function openTopic() {
		goto(`/streams/${topic.stream_id}/topics/${topic.id}`);
	}

	/** Quick add-to-sprint from the card hover actions. */
	async function saveSprint(sprintId: string | null) {
		if (ui.saving) return;
		ui.saving = true;
		try {
			const ok = await topicsApi.assignTopicToSprint(topic.id, sprintId);
			if (ok) {
				onUpdated(topic.id, { sprint_id: sprintId });
				ui.closeMenus();
			}
		} catch (e) {
			console.error("Failed to update sprint:", e);
		} finally {
			ui.saving = false;
		}
	}

	/** The stream's ACTIVE sprints (the "current" sprint, product ask:
	    single click assigns to it). */
	const activeSprints = $derived(sprints.filter((s) => s.status === "active"));

	/** Left-click on the sprint button: not in an active sprint → join
	    the first active one; already in the active sprint → leave it.
	    Right-click still opens the full sprint picker. */
	async function quickToggleSprint() {
		if (ui.saving) return;
		if (activeSprints.length === 0) {
			// no current sprint — fall back to the picker so the user sees why
			ui.toggleMenu("sprint");
			return;
		}
		const current = topic.sprint_id;
		const inActive = activeSprints.some((s) => s.sprint_id === current);
		if (inActive) {
			await saveSprint(null);
		} else {
			// prefer the one already assigned-to if it is merely stale, else
			// the first active sprint
			await saveSprint(activeSprints[0].sprint_id);
		}
	}

	const sprintQuickTitle = $derived.by(() => {
		if (activeSprints.length === 0) return "Sprint — no active sprint (click for options)";
		const inActive = activeSprints.some((s) => s.sprint_id === topic.sprint_id);
		return inActive
			? `In ${activeSprints.find((s) => s.sprint_id === topic.sprint_id)?.name ?? "sprint"} — click to remove`
			: `Add to current sprint: ${activeSprints[0].name}`;
	});

	function handleCardClick() {
		// In selection mode the whole row is the click target — fly through
		// tasks marking them without aiming at tiny checkboxes.
		if (selectable) {
			onSelect?.(topic.id, !selected);
			return;
		}
		// 2026-12-10: CLICK = DETAILS — the card opens the DOCKED inspector
		// (description, people, activity) instead of navigating away from
		// the board. Going INTO the topic is the separate chevron+enter
		// button at the far right of the row.
		taskFullView.open(topic.id);
	}
</script>

<div
	class="task-card"
	data-topic-id={topic.id}
	class:saving={ui.saving}
	class:selected
	class:dragging={dragging}
	class:group-drop-target={groupDropHover}
	class:priority-urgent={normalizePriority(topic.priority) === "urgent"}
	class:priority-high={normalizePriority(topic.priority) === "high"}
	style="--status-color: {statusInfo.color}"
	draggable="true"
	ondragstart={(e) => {
		// REDESIGN: drag-to-group — the card carries its id; group headers
		// (lessons, sprints, unfiled/backlog) are the drop targets.
		e.dataTransfer?.setData("text/sf-topic", topic.id);
		// 2026-12: a GROUP LEADER carries its whole group — sprint/lesson
		// headers move every member in one gesture (see StreamTaskBoard
		// onSectionDrop). Children keep following their parent after a
		// refile, so the leader alone carries for lesson moves too.
		if (groupMemberIds && groupMemberIds.length > 1 && e.dataTransfer) {
			e.dataTransfer.setData("text/sf-topic-group", JSON.stringify(groupMemberIds));
		}
		if (e.dataTransfer) e.dataTransfer.effectAllowed = "move";
		dragging = true;
	}}
	ondragend={() => {
		dragging = false;
		groupDropHover = false;
	}}
	ondragover={(e) => {
		// Task→task grouping: accept a dragged task that is not this card
		// (the board's handler guards self-drops + cycles).
		if (!onDropGroup) return;
		if (![...e.dataTransfer?.types ?? []].includes("text/sf-topic")) return;
		e.preventDefault();
		if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
		groupDropHover = true;
	}}
	ondragleave={(e) => {
		// 2026-12-10 PERF FIX: dragleave BUBBLES from every child element
		// (chips, buttons, spans) — without a containment guard each
		// boundary crossing toggled the accent mark off→on, dozens of
		// repaint pairs per row (the "duplicate drag marks" + drag jank).
		// Only clear when the pointer actually LEFT this card.
		const card = e.currentTarget as HTMLElement;
		const to = e.relatedTarget as Node | null;
		if (to && card.contains(to)) return;
		groupDropHover = false;
	}}
	ondrop={(e) => {
		groupDropHover = false;
		if (!onDropGroup) return;
		const draggedId = e.dataTransfer?.getData("text/sf-topic");
		e.preventDefault();
		if (draggedId && draggedId !== topic.id) onDropGroup(draggedId, topic.id);
	}}
>
	<div class="card-main" onclick={handleCardClick} role="button" tabindex="0">
		<!-- Front cluster: progress -> status -> priority triggers + menus
		     (product order — see TaskCardMenus.svelte). -->
		<TaskCardMenus {topic} {ui} onPick={saveField} onStatusPick={saveStatus} />

		<!-- Title -->
		<div class="title-wrap">
			{#if ui.editingSubject}
				<input
					class="subject-input"
					bind:value={ui.subjectDraft}
					onclick={(e) => e.stopPropagation()}
					onkeydown={(e) => {
						e.stopPropagation();
						if (e.key === "Enter") saveSubject();
						if (e.key === "Escape") ui.editingSubject = false;
					}}
					onblur={saveSubject}
					autofocus
				/>
			{:else}
				{#if callStore.isTopicCallLive(topic.id)}
					<!-- Ongoing-meeting glyph on the related task (2026-10):
					     the board answers "where is this being discussed right
					     now?" — click opens the topic where the Join pill lives.
					     STEADY when this tab is the one in the call (a pulse
					     reads as an incoming ring). -->
					<span
						class="task-call-live ph {callStore.topicCallIcon(topic.id)}"
						class:meeting={callStore.topicLiveCall(topic.id)?.mode === "meeting"}
						class:steady={callStore.isOwnRoom(`sf-topic-${topic.id}`)}
						role="button"
						tabindex="0"
						title={callStore.topicCallTitle(topic.id)}
						aria-label={callStore.topicCallTitle(topic.id)}
						onclick={(e) => {
							e.stopPropagation();
							goto(`/streams/${topic.stream_id}/topics/${topic.id}`);
						}}
						onkeydown={(e) => {
							if (e.key === "Enter" || e.key === " ") {
								e.preventDefault();
								e.stopPropagation();
								goto(`/streams/${topic.stream_id}/topics/${topic.id}`);
							}
						}}
					></span>
				{/if}
				<span class="task-title" title={stripLeadingEmojis(topic.subject)}>
					{stripLeadingEmojis(topic.subject)}
				</span>
					<!-- SPRINT CHOICE (2026-12-18 user spec): the ONLY always-visible
				     button, and it comes FIRST — directly next to the task title.
				     Click = quick toggle into/out of the active sprint;
				     right-click = the full picker menu. -->
				{#if sprints.length > 0}
					<div
						class="menu-anchor sprint-anchor"
						onclick={(e) => e.stopPropagation()}
					>
						<button
							bind:this={ui.sprintTrigger}
							class="icon-btn subtle sprint-btn"
							class:sprint-active={!!topic.sprint_id}
							title={sprintQuickTitle}
							aria-label={sprintQuickTitle}
							onclick={quickToggleSprint}
							oncontextmenu={(e) => {
								e.preventDefault();
								ui.toggleMenu("sprint");
							}}
						>
							<i class="ph ph-lightning" aria-hidden="true"></i>
						</button>
						<OptionMenu
							open={ui.openMenu === "sprint"}
							trigger={ui.sprintTrigger}
							onclose={ui.closeMenus}
							items={sprintMenuItems}
							onpick={(v) => saveSprint(v === "__none__" ? null : v)}
						/>
					</div>
				{/if}
				<!-- Tags (2026-10): pills live beside the title — click a pill
				     filters the board by that tag; 🏷 opens the inline editor
				     (revealed on hover when the task has no tags yet). -->
				{#if (topic.tags?.length ?? 0) > 0 && viewport.isMobile && !tagsExpanded}
					{@const tagCount = topic.tags?.length ?? 0}
					<!-- Mobile: tag chips collapse to a +n pill — tap expands the
					     full (editable, filterable) chip row below the title. -->
					<button
						class="tags-more"
						onclick={(e) => {
							e.stopPropagation();
							tagsExpanded = true;
						}}
						title={`Show ${tagCount} tag${tagCount === 1 ? "" : "s"}`}
					>
						+{tagCount} 🏷
					</button>
				{:else if (topic.tags?.length ?? 0) > 0}
					<div class="tag-anchor" onclick={(e) => e.stopPropagation()}>
						<TagChips
							tags={topic.tags ?? []}
							editable
							size="sm"
							addTitle="Edit tags — [tag1,tag2] works in the capture bar too"
							onFilter={(t) => onTagFilter?.(t)}
							onChanged={(next) => saveField({ tags: next } as Partial<Topic>)}
						/>
					</div>
				{:else if !viewport.isMobile}
					<div class="tag-anchor tag-anchor-empty" onclick={(e) => e.stopPropagation()}>
						<TagChips
							tags={[]}
							editable
							size="sm"
							addTitle="Add tags — [tag1,tag2] works in the capture bar too"
							onChanged={(next) => saveField({ tags: next } as Partial<Topic>)}
						/>
					</div>
				{/if}
				{/if}
			</div>

		<!-- Participants — FIXED-WIDTH column (right-aligned avatars): the
		     board's right meta columns (assignee · due · messages · updated)
		     line up across every card regardless of how many people took
		     part (2026-10 alignment fix). -->
		<div class="people" title="Participants" onclick={(e) => e.stopPropagation()}>
			{#each visibleAvatars as p (p.id)}
				<div class="avatar" class:active={p.active} title={p.title}>
					<UserAvatar name={p.name} avatarUrl={p.avatarUrl} size={22} colorKey={p.id} profileUser={{ id: p.id, name: p.name, avatarUrl: p.avatarUrl }} />
				</div>
			{/each}
			{#if extraAvatars > 0}
				<div class="avatar more" title="{extraAvatars} more">+{extraAvatars}</div>
			{/if}
		</div>

		<!-- Assignee — fixed-width slot so the due/messages columns start at
		     the same x on every card (assigned avatar ≈ unassigned @ glyph) -->
		<div class="menu-anchor assignee-anchor" onclick={(e) => e.stopPropagation()}>
			<button
				bind:this={ui.assigneeTrigger}
				class="assignee-btn"
				onclick={() => ui.toggleMenu("assignee")}
				title={topic.assignee_id
					? `Assignee: ${displayName(topic.assignee_id)} — click to change`
					: "Assign someone"}
				class:assigned={!!topic.assignee_id}
			>
				{#if topic.assignee_id}
					<div class="avatar assigned" title={displayName(topic.assignee_id)}>
						<UserAvatar name={displayName(topic.assignee_id)} avatarUrl={userById.get(topic.assignee_id)?.avatar_url ?? null} size={22} colorKey={topic.assignee_id} profileUser={{ id: topic.assignee_id, name: displayName(topic.assignee_id), avatarUrl: userById.get(topic.assignee_id)?.avatar_url ?? null }} />
					</div>
				{:else}
					<!-- single @ glyph IS the assign affordance (2026-10) — the old
					     "＋ Assign" text made every unassigned card shout -->
					<i class="ph ph-at assign-at" aria-hidden="true"></i>
				{/if}
			</button>
			<OptionMenu
				open={ui.openMenu === "assignee"}
				trigger={ui.assigneeTrigger}
				onclose={ui.closeMenus}
				items={assigneeItems}
				onpick={(v) => saveField({ assignee_id: v === "" ? null : v })}
			>
				{#snippet item(opt, active)}
					<button
						type="button"
						class="sf-menu-item"
						class:selected={opt.selected}
						role="option"
						aria-selected={opt.selected}
						data-active={active}
						onclick={() => saveField({ assignee_id: opt.value === "" ? null : opt.value })}
					>
						{#if opt.value !== ""}
							{@const u = users.find((x) => x.id === opt.value)}
							<UserAvatar name={u?.name} avatarUrl={u?.avatar_url ?? u?.avatarUrl ?? null} size={18} colorKey={opt.value} />
						{/if}
						{opt.label}
						{#if opt.selected}<span class="check">✓</span>{/if}
					</button>
				{/snippet}
			</OptionMenu>
		</div>

		<!-- Due date -->
		<div class="due-anchor" onclick={(e) => e.stopPropagation()}>
			{#if ui.editingDue}
				<input
					type="date"
					class="due-input"
					value={topic.due_date ? topic.due_date.slice(0, 10) : ""}
					onchange={saveDueDate}
					onblur={saveDueDate}
					onkeydown={(e) => {
						if (e.key === "Escape") ui.editingDue = false;
					}}
				/>
			{:else}
				<button
					class="meta-chip due due-chip"
					style="color: {dueColor(topic.due_date)}"
					onclick={() => (ui.editingDue = true)}
					title={topic.due_date ? `Due ${formatDueDate(topic.due_date)} — ${isoChipTitle(topic.due_date)}` : "Set due date"}
				>
					{topic.due_date ? formatDueShort(topic.due_date) : "＋"}
				</button>
			{/if}
		</div>

		<!-- Description / messages: 💬 count when the thread exists,
		     otherwise a hover-revealed add-description affordance in the
		     same fixed slot so the meta columns stay aligned -->
		{#if messageCount > 0 || (topic.unread_count ?? 0) > 0}
			<!-- 2026-10: the number is UNREAD now (user mandate) — total
			     message count only shows as the fallback when nothing is
			     unread. Accent pill = the ONE unread look (never yellow).
			     2026-10 user ask: CLICK goes straight to the topic (never
			     expands) — the expansion lives on the chevron beside it. -->
			<button
				class="meta-chip desc-toggle"
				class:has-desc={!!topic.first_message_id}
				class:unread={(topic.unread_count ?? 0) > 0}
				class:mention={topic.has_mention}
				onclick={(e) => {
					e.stopPropagation();
					openTopic();
				}}
				title={(topic.unread_count ?? 0) > 0
					? `${topic.unread_count} unread message${(topic.unread_count ?? 0) === 1 ? "" : "s"} — click to open the topic`
					: `Description · ${messageCount} message${messageCount === 1 ? "" : "s"} — click to open the topic`}
			>
				💬{(topic.unread_count ?? 0) > 0 ? topic.unread_count : messageCount}
			</button>
		{:else}
			<!-- invisible slot keeps the meta columns aligned across cards -->
			<div class="desc-slot-spacer" aria-hidden="true"></div>
		{/if}

		<span class="updated" title={isoChipTitle(topic.updated_at)}>
			{timeAgo(topic.updated_at)}
		</span>
	</div>

<!-- HOVER TOOLBAR (2026-12-18 user spec): pin / rename / go-in float
     ON TOP of the hovered row (top-right overlay) instead of sitting
     NEXT to the title — zero layout shift, no row reflow. It is a DOM
     child of the card, so hovering the toolbar keeps :hover alive. -->
<div class="hover-actions">
	<button
		class="icon-btn subtle"
		class:pin-active={pinned}
		title={pinned ? "Unpin from top" : "Pin to top"}
		aria-label={pinned ? "Unpin task" : "Pin task"}
		onclick={(e) => {
			e.stopPropagation();
			onPinToggle?.(topic.id, !pinned);
		}}
	>
		<i class="ph ph-push-pin" aria-hidden="true"></i>
	</button>
	<button
		class="icon-btn subtle"
		title="Rename — inline edit"
		aria-label="Rename task inline"
		onclick={(e) => {
			e.stopPropagation();
			startSubjectEdit();
		}}
	>
		<i class="ph ph-pencil-simple" aria-hidden="true"></i>
	</button>
	<!-- GO IN (2026-12-10): the ONLY navigate-into-the-topic
	     affordance — the card click opens the docked details
	     instead. Open-folder reads "enter this task". -->
	<button
		class="icon-btn subtle go-in-btn"
		onclick={(e) => {
			e.stopPropagation();
			openTopic();
		}}
		aria-label="Go in — open the topic"
		title="Go in — open the topic (chat, activity)"
	>
		<i class="ph ph-folder-open" aria-hidden="true"></i>
	</button>
</div>
</div>

<style>
	/* Flat list rows — no card boxes; a hairline divider separates tasks.
	   (The board page drops the divider on the LAST row of each list —
	   :last-child can't fire here: every card is the sole child of its
	   [data-kb-row] wrapper.) */
	.task-card {
		position: relative;
		background: transparent;
		border: none;
		/* 2026-12: no per-row divider — sections carry one line at their END */
		border-radius: 0;
		margin-bottom: 0;
		transition: background 0.12s;
	}
	/* Drag-to-group: the dragged card dims; the original stays as the ghost. */
	.task-card.dragging {
		opacity: 0.45;
		cursor: grabbing;
	}
	/* Drop-to-group affordance: a hovered-under card glows so the user
	   sees WHERE the group will form before releasing (2026-12). */
	.task-card.group-drop-target {
		box-shadow: inset 0 2px 0 var(--accent), inset 0 -2px 0 var(--accent);
		background: color-mix(in srgb, var(--accent) 8%, transparent);
	}
	.task-card.saving {
		box-shadow: inset 2px 0 0 var(--accent);
	}

	/* Tag pills beside the title (2026-10). With no tags yet the 🏷
	   affordance only exists on hover (zero footprint on clean rows). */
	.tag-anchor {
		display: inline-flex;
		align-items: center;
		min-width: 0;
		overflow: hidden;
		flex-shrink: 0;
		max-width: 40%;
	}
	/* CSS custom properties inherit across component scopes — the hover
	   reveal is owned here, applied inside TagChips via var(--tag-reveal). */
	.tag-anchor-empty {
		--tag-reveal: 0;
	}
	.task-card:hover .tag-anchor-empty,
	.tag-anchor-empty:has(.tag-add.active) {
		--tag-reveal: 1;
	}
	.task-card:hover {
		background: var(--bg-highlight);
	}
	.task-card.selected {
		background: var(--accent-dim);
		box-shadow: inset 2px 0 0 var(--accent);
	}

	.card-main {
		display: flex;
		align-items: center;
		gap: 8px;
		/* 2026-12 user ask: reduce vertical spacing for ALL rows (was 7px) */
		padding: 4px 10px;
		cursor: pointer;
		flex-wrap: wrap;
	}

	/* Title */
	.title-wrap {
		display: flex;
		align-items: center;
		gap: 4px;
		flex: 1 1 220px;
		min-width: 180px;
		/* no overflow clip here: the sprint dropdown must escape the row */
	}
	.task-title {
		font-size: 12px;
		font-weight: 500;
		color: var(--text-primary);
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		min-width: 0;
		flex: 0 1 auto;
	}

	/* Ongoing-meeting glyph (2026-10): pulsing indicator that the task's
	 * topic has a live call — click navigates to the topic to join.
	 * `.steady` = the call THIS tab is on: lit, no incoming pulse. */
	.task-call-live {
		flex-shrink: 0;
		font-size: 13px;
		color: #22c55e;
		cursor: pointer;
		animation: task-call-pulse 1.3s ease-in-out infinite;
	}

	.task-call-live.steady {
		animation: none;
	}

	.task-call-live.meeting {
		color: var(--accent);
	}

	.task-call-live:hover {
		filter: brightness(1.25);
	}

	@keyframes task-call-pulse {
		0%,
		100% {
			opacity: 1;
			transform: scale(1);
		}
		50% {
			opacity: 0.45;
			transform: scale(0.92);
		}
	}

	/* Sprint hover action + dropdown */
	.icon-btn.subtle.sprint-active {
		color: var(--accent);
	}
	.icon-btn.subtle.pin-active {
		color: var(--accent);
		opacity: 1;
	}
	.subject-input {
		width: 100%;
		background: var(--bg-deepest);
		border: 1px solid var(--accent);
		border-radius: 5px;
		color: var(--text-primary);
		font-size: 12px;
		padding: 3px 8px;
		outline: none;
	}

	/* People — FIXED-WIDTH column so the assignee/due/message columns that
	   follow start at the same x on every card. Avatars right-align inside
	   the slot (they read as one cluster beside the assignee); rows with
	   fewer participants leave the slack on the left instead of shifting
	   everything downstream (2026-10 board alignment fix). 74px fits the
	   4-avatar slice (22 + 3×16 overlap) exactly. */
	.people {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		width: 74px;
		flex-shrink: 0;
	}
	.people .avatar:not(:first-child),
	.people .avatar.more {
		margin-left: -6px;
	}
	.avatar {
		width: 22px;
		height: 22px;
		border-radius: 50%;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		font-size: 8.5px;
		font-weight: 700;
		color: #fff;
		border: 2px solid var(--bg-surface);
		position: relative;
		box-sizing: border-box;
	}
	.avatar.active::after {
		content: "";
		position: absolute;
		bottom: -2px;
		right: -2px;
		width: 7px;
		height: 7px;
		border-radius: 50%;
		background: #34d399;
		border: 1.5px solid var(--bg-surface);
		box-sizing: content-box;
	}
	.avatar.more {
		background: var(--bg-elevated);
		color: var(--text-tertiary);
		font-size: 8px;
	}

	/* Assignee */
	.assignee-btn {
		display: inline-flex;
		align-items: center;
		gap: 6px;
		background: transparent;
		border: 1px dashed var(--border-default);
		border-radius: 999px;
		padding: 1px 5px;
		cursor: pointer;
		color: var(--text-tertiary);
		transition: border-color 0.15s;
		flex-shrink: 0;
	}
	/* Assigned: compact avatar with an accent ring, tooltip carries the name */
	.assignee-btn.assigned {
		border: 1px solid transparent;
		padding: 1px;
	}
	.assignee-btn.assigned .avatar.assigned {
		box-shadow: 0 0 0 1.5px var(--accent-dim);
	}
	.assignee-btn:hover {
		border-color: var(--accent);
	}
	.assignee-btn .avatar.assigned {
		border-color: transparent;
		width: 20px;
		height: 20px;
	}
	.assignee-name {
		font-size: 10px;
		color: var(--text-secondary);
		max-width: 90px;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}
	.assignee-name.unassigned {
		color: var(--text-tertiary);
	}
	/* Unassigned state: one quiet @ glyph (same footprint as the avatar). */
	.assign-at {
		font-size: 14px;
		line-height: 1;
		padding: 2px 5px 2px 4px;
		color: var(--text-tertiary);
	}
	.assignee-btn:hover .assign-at {
		color: var(--accent);
	}

	/* Meta chips */
		.meta-chip.unread {
		background: var(--accent);
		color: white;
		font-weight: 700;
	}
	.meta-chip.unread.mention {
		background: color-mix(in srgb, var(--accent) 88%, black);
	}
.meta-chip {
		background: transparent;
		border: 1px solid var(--border-subtle);
		border-radius: 5px;
		padding: 2px 6px;
		font-size: 11px;
		cursor: pointer;
		color: var(--text-secondary);
		line-height: 1.3;
		transition: border-color 0.15s;
		white-space: nowrap;
	}
	.meta-chip:hover {
		border-color: var(--accent);
	}
	.meta-chip.desc-toggle {
		width: 50px;
		justify-content: center;
	}
	.meta-chip.desc-toggle.has-desc {
		color: var(--text-primary);
	}

	/* Due chip: ONE ICON SIZE (2026-10 user ask) — fixed tabular dd/mm
	   square-ish chip instead of the wide 📅 text date. Full date lives in
	   the title tooltip; overdue/soon coloring comes from the inline
	   dueColor style. Empty state renders a quiet ＋ in the same slot. */
	.meta-chip.due-chip {
		width: 32px;
		height: 20px;
		padding: 0;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		font-size: 10px;
		font-variant-numeric: tabular-nums;
		letter-spacing: 0.02em;
		font-weight: 600;
	}

	/* Empty message slot: invisible, preserves column alignment */
	.desc-slot-spacer {
		width: 50px;
		flex-shrink: 0;
	}
	.updated {
		font-size: 9.5px;
		color: var(--text-tertiary);
		white-space: nowrap;
		min-width: 48px;
		text-align: right;
	}

	/* Due */
	.due-input {
		background: var(--bg-deepest);
		border: 1px solid var(--accent);
		border-radius: 5px;
		color: var(--text-primary);
		font-size: 10px;
		padding: 2px 4px;
	}

	/* Dropdown menus are the shared OptionMenu panel (app.css .sf-menu*);
	   only the trigger anchors stay local. */
	.menu-anchor {
		position: relative;
		display: inline-flex;
	}

	/* Assignee slot: constant width (26px) + centered trigger — the assigned
	   20px avatar and the unassigned @ glyph occupy the same footprint, so
	   the due chip / message count / updated columns never stagger. */
	.assignee-anchor {
		width: 26px;
		justify-content: center;
		flex-shrink: 0;
	}

	/* The due chip forms the right-anchored alignment column */
	.due-anchor {
		position: relative;
		display: inline-flex;
		justify-content: center;
		width: 44px;
		margin-left: auto;
	}
	.icon-btn.subtle {
		background: transparent;
		border: none;
		/* BRIGHTER (2026-12-10): hover chrome was too faint at tertiary —
		   secondary reads at a glance, accent still marks the hover. */
		color: var(--text-secondary);
		cursor: pointer;
		font-size: 12px;
		padding: 2px;
		opacity: 0;
		transition: opacity 0.15s, color 0.15s;
	}
	/* SPRINT CHOICE is the exception (2026-12-18): the ONLY always-visible
	   button — it sits in the row next to the title, never hover-gated. */
	.sprint-anchor .icon-btn.subtle {
		opacity: 1;
	}
	.task-card:hover .icon-btn.subtle {
		opacity: 1;
	}
	.icon-btn.subtle:hover {
		color: var(--accent);
	}
	.icon-btn.subtle.pin-active,
	.icon-btn.subtle.sprint-active {
		color: var(--accent);
		opacity: 1;
	}

	/* ── HOVER TOOLBAR (2026-12-18 user spec) ───────────────────────────
	   Pin / rename / go-in float ON TOP of the hovered row (top-right
	   overlay) instead of NEXT to the title — no layout shift, the meta
	   columns never move. Opaque popover surface (house rule: popups are
	   never translucent) so it stays readable over any row content. */
	.hover-actions {
		position: absolute;
		top: 1px;
		right: 6px;
		z-index: 4;
		display: inline-flex;
		align-items: center;
		gap: 2px;
		padding: 0 4px;
		background: var(--popover-tint, var(--bg-surface));
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		box-shadow: 0 2px 10px rgba(0, 0, 0, 0.28);
		opacity: 0;
		pointer-events: none;
		transition: opacity 0.12s;
	}
	.task-card:hover .hover-actions,
	.task-card:focus-within .hover-actions {
		opacity: 1;
		pointer-events: auto;
	}
	.hover-actions .icon-btn.subtle {
		opacity: 1;
	}
	/* GO IN button (2026-12-10): hover-revealed with the other subtle
	   icon buttons inside the toolbar; open-folder reads "enter this task". */
	.go-in-btn {
		width: 22px;
	}
	.go-in-btn:hover {
		color: var(--accent);
	}

  @media (max-width: 767px) {
    /* Phone row: status cluster + wrapping title + messages pill + age.
       Low-priority columns (participants, assignee, due date) and the
       hover-only icon chrome fold into the task view — the row itself
       opens it, so everything stays one tap away. */
    .card-main {
      gap: 2px;
      padding: 6px 8px;
      min-height: 44px;
    }
    /* Priority reads as ROW COLOR on phones (2026-10 user ask) — the
       priority icon is hidden (TaskCardMenus) and RAISED priorities
       (urgent/high) carry a 3px inset accent bar + faint tint instead.
       Same treatment as Minimal desktop (ui-modes.css). */
    .task-card.priority-urgent { --priority-color: #f44336; }
    .task-card.priority-high { --priority-color: #ffcc32; }
    .task-card.priority-urgent .card-main,
    .task-card.priority-high .card-main {
      border-left: 3px solid var(--priority-color, var(--accent));
      background: color-mix(in srgb, var(--priority-color, var(--accent)) 7%, transparent);
      border-radius: 4px;
    }
    .title-wrap {
      /* 2026-10 user ask: the 💬 unread pill gets its OWN COLUMN —
         right-aligned and identical on every row (the follow-up to
         "too spread": the front cluster is slim now, so growing the
         title no longer spreads the row, it just fills the middle).
         Basis 0% (not auto): a long title's content size would
         otherwise trip the parent's flex-wrap and drop the pill to
         its own line — with a 0 basis the title always shares line 1
         and shrinks/clamps instead. */
      flex: 1 1 0%;
      min-width: 0;
      flex-wrap: wrap;
    }
    .task-title {
      font-size: 14px;
      line-height: 1.35;
      display: block;
      overflow: visible;
      overflow-wrap: anywhere;
      white-space: normal;
    }
    /* Hover-only affordances are dead weight on touch (the row opens the
       task, where rename/pin/sprint/description all live). The floating
       toolbar goes with them. */
    .icon-btn.subtle { display: none; }
    .hover-actions { display: none; }
    /* Low-priority meta columns fold into the task view. */
    .people,
    .assignee-anchor,
    .due-anchor,
    .desc-slot-spacer,
    .updated { display: none; }
    /* The messages pill stays a compact pill right after the title
       cluster (2026-10 user ask: rows must not spread to the far edge);
       it sits inside the ≥44px row, so the row remains the fair target.
       The unread accent look comes from .meta-chip.unread, untouched. */
    .meta-chip.desc-toggle {
      width: auto;
      min-width: 26px;
      min-height: 26px;
      padding: 0 6px;
      font-size: 12px;
    }
    /* Expanded tag chips take their own wrapped line under the title. */
    .tag-anchor {
      max-width: 100%;
      flex-basis: 100%;
      order: 10;
    }
    .tags-more {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-height: 30px;
      padding: 0 8px;
      background: transparent;
      border: 1px solid var(--border-subtle);
      border-radius: 999px;
      font-size: 11px;
      font-weight: 600;
      color: var(--text-tertiary);
      cursor: pointer;
      flex-shrink: 0;
    }
    .tags-more:hover {
      color: var(--text-primary);
      border-color: var(--accent);
    }
  }

  /* ── NARROW-BOARD COLLAPSE (2026-12-18) — LAST in the sheet so it wins
     the cascade. Desktop band (≥768px viewport) where the inspector
     docks beside the board and the column squeezes to ≈290–620px:
     the card sheds its low-priority columns INSTEAD of wrapping the row
     into 3–4 jagged lines (title-wrap's old min-width: 180px + the
     fixed meta columns could not fit, so flex-wrap broke everything).
     One row per task, ALWAYS — the row click opens the task where all
     the shed columns live anyway. Phones (≤767px) keep their own
     tested contract — these rules never fire there (viewport gate). */
  @container taskdash (max-width: 620px) {
    @media (min-width: 768px) {
      /* the title must be allowed to shrink (was the wrap driver) */
      .title-wrap { min-width: 0; flex: 1 1 0%; }
      .people,
      .updated { display: none; }
    }
  }
  @container taskdash (max-width: 460px) {
    @media (min-width: 768px) {
      .meta-chip.desc-toggle,
      .desc-slot-spacer,
      .tag-anchor { display: none; }
    }
  }
</style>
