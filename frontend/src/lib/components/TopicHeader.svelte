<script lang="ts">
	import { browser } from "$app/environment";
	import { getApiUrl } from "$lib/api/config";
	import { wsService } from "$lib/services/websocket";
	import {
		streamsApi,
		topicsApi,
		relationsApi,
		type TopicRelationEntry,
	} from "$lib/services/api";
	import type { SprintStats, Topic, TopicParticipant } from "$lib/types";
	import { getInitialsFromName } from "$lib/utils/emoji-utils";
	import {
		PRIORITY_META,
		PRIORITY_ORDER,
		PROGRESS_META,
		PROGRESS_ORDER,
		STATUS_META,
		STATUS_ORDER,
		normalizePriority,
		normalizeProgress,
		normalizeStatus,
	} from "$lib/utils/emoji-utils";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import { fetchUsers, type MentionUser } from "$lib/utils/mentions";
	import { viewport } from "$lib/utils/viewport.svelte";
	import { streamStatuses } from "$lib/services/stream-statuses.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import Popover from "$lib/components/Popover.svelte";
	import { uiPrefBool, uiPrefSetBool } from "$lib/utils/ui-prefs";
	import { callStore } from "$lib/services/calls.svelte";
	import OptionMenu, { type OptionMenuItem } from "$lib/components/OptionMenu.svelte";
	import TopicHeaderCallControls from "$lib/components/topic/TopicHeaderCallControls.svelte";
	import TopicHeaderDmActions from "$lib/components/topic/TopicHeaderDmActions.svelte";
	import TopicHeaderAccordion from "$lib/components/topic/TopicHeaderAccordion.svelte";
	import TopicHeaderTitleRow from "$lib/components/topic/TopicHeaderTitleRow.svelte";
	import TopicHeaderTaskState from "$lib/components/topic/TopicHeaderTaskState.svelte";
	import { TopicHeaderMenuState, TopicHeaderEditState, TopicHeaderCallState } from "$lib/components/topic/topic-header-state.svelte";
	import {
		getAvatarColor,
		dueColor,
		timeAgo,
		statusInfoOf,
		priorityInfoOf,
		progressInfoOf,
	} from "$lib/components/topic/topic-header-helpers";

	// Calls are optional — buttons only render on configured deployments
	callStore.checkAvailable();
	const callsAvailable = $derived(callStore.available === true);
	import TopicEditModal from "./TopicEditModal.svelte";
	import TaskFullView from "./TaskFullView.svelte";

	interface Props {
		topic: Topic;
		connected?: boolean;
		onBack?: () => void;
		onToggleDetail?: () => void;
		showDetail?: boolean;
		viewers?: Array<{ user_id: string; name: string }>;
	}

	let {
		topic,
		connected = true,
		onBack,
		onToggleDetail,
		showDetail = false,
		viewers = [],
	}: Props = $props();

	// ── Blocker badge (Tier 1 relations) ──
	let blockers = $state<TopicRelationEntry[]>([]);

	async function loadBlockers() {
		if (!topic?.id || topic.topic_type === "dm" || topic.topic_type === "lobby") {
			blockers = [];
			return;
		}
		try {
			const rel = await relationsApi.list(topic.id);
			blockers = (rel.incoming ?? []).filter((e) => e.relation === "blocks");
		} catch {
			blockers = [];
		}
	}

	$effect(() => {
		// topic.id is the dependency; reload per topic
		if (topic?.id) loadBlockers();
	});

	$effect(() => {
		const relHandler = (data: any) => {
			if (data.topic_id !== topic?.id) return;
			loadBlockers();
		};
		wsService.on("topic.relation_added", relHandler);
		wsService.on("topic.relation_removed", relHandler);
		return () => {
			wsService.off("topic.relation_added", relHandler);
			wsService.off("topic.relation_removed", relHandler);
		};
	});

	// Docs get a slim header: chat-centric controls (assignee, participants,
	// message count, due date) live in the detail panel instead.
	const isDoc = $derived(topic.topic_type === "doc");

	// Real-time topic updates flow through the parent: the topic page applies
	// WebSocket payloads to its own `topic` state and re-renders this header
	// via the `topic` prop.

	let showEditModal = $state(false);
	// DMs are conversations, not task surfaces — the whole task-metadata
	// chrome (emoji menus, assignee/due/sprint chips, presence, counts,
	// edit/detail toggles) is irrelevant here and hidden.
	const isDm = $derived(topic.topic_type === "dm");

	// Draft NOTES (2026-10): "no progress, priority, status are applicable"
	// and "cannot be added to Sprint" — the same task-chrome suppression as
	// DMs. Any task command converts the note into a task, at which point
	// the full chrome appears.
	const isNote = $derived(topic.topic_type === "note");

	// SIMPLE topics (Stream Options 2026-11): non-task chat — the same
	// task-chrome suppression, but with no "converts to task" path at all
	// (never convertible). The 💬 glyph in the title row marks the thread.
	const isSimple = $derived(topic.topic_type === "simple");
	/** Task chrome (assignee pick, task state, accordion, mobile sheet
	 *  task rows) is hidden for notes AND simple topics. */
	const hideTaskChrome = $derived(isNote || isSimple);

	function dmOtherParticipant(t: Topic): string | null {
		const me = (() => {
			try {
				return JSON.parse(localStorage.getItem("user") || "null")?.id ?? null;
			} catch {
				return null;
			}
		})();
		if (!me) return null;
		return String(t.reporter_id) === me ? String(t.assignee_id) : String(t.reporter_id);
	}
	// Dropdown menus (direct pick, like the dashboard task cards) and the
	// popover/edit state live in topic-header-state.svelte.ts — shared with
	// the topic/ child components. Instances BEFORE the effects reading them.
	const menu = new TopicHeaderMenuState();
	const edit = new TopicHeaderEditState();
	const call = new TopicHeaderCallState();

	// Sprint membership: the stream's active sprint (one per stream)
	let streamSprint = $state<SprintStats | null>(null);


	$effect(() => {
		// DM lifecycle (2026-11): the hidden host stream has no sprint chrome.
		if (topic.topic_type === "dm") return;
		const sid =
			typeof topic.stream === "object"
				? topic.stream?.id
				: topic.stream_id;
		if (!sid) return;
		topicsApi
			.currentSprint(sid)
			.then((s) => (streamSprint = s))
			.catch(() => {});
	});

	const sprintName = $derived(
		streamSprint && topic.sprint_id === streamSprint.sprint_id
			? streamSprint.name
			: null,
	);
	// ── LiveKit calls & raid fallback live in TopicHeaderCallControls ──

	// Rich info: users, participants, message count
	let users = $state<MentionUser[]>([]);
	let participants = $state<TopicParticipant[]>([]);
	let messageCount = $state(0);
	// Header activity chips (💬 count + last-update age) — collapsed to a
	// single ⋯ toggle by default to keep the bar narrow; expanded on demand.
	// Persisted (localStorage `sprintflow.ui.headerActivity`).
	let activityExpanded = $state(browser ? uiPrefBool("headerActivity", false) : false);
	function toggleActivity() {
		activityExpanded = !activityExpanded;
		uiPrefSetBool("headerActivity", activityExpanded);
	}
	const activitySummary = $derived(
		`${messageCount} message${messageCount === 1 ? "" : "s"} · updated ${timeAgo(topic.updated_at)}`,
	);

	// TOPIC DETAIL ACCORDION (2026-10-01): clicking the task title expands
	// a frosted drop-down under the bar with the markdown description, the
	// link options — and the MAXIMIZE button that opens the full-page
	// TaskFullView dialog. The accordion and the dialog are complementary:
	// quick glance inline, full view maximized. Collapsed by default, not
	// persisted.
	let accordionOpen = $state(false);
	let showFullView = $state(false);

	let participantsDebounce: ReturnType<typeof setTimeout> | null = null;

	// Load users + participants; keep the count live as messages arrive.
	// DM threads skip the participants rollup — it is a HOST-stream endpoint
	// and the DM header never renders task/participant chrome (2026-11).
	$effect(() => {
		fetchUsers().then((list) => (users = list)).catch(() => {});
		if (topic.topic_type !== "dm") loadParticipants();
	});

	$effect(() => {
		const tid = topic.id;
		let bound = false;
		import("$lib/services/websocket").then(({ wsService }) => {
			if (bound) return;
			bound = true;
			wsService.on("message.created", onMessage);
		});
		function onMessage(data: any) {
			if (data.topic_id !== tid) return;
			messageCount += 1; // instant feedback
			if (participantsDebounce) clearTimeout(participantsDebounce);
			participantsDebounce = setTimeout(() => {
				// perf(2026-10-25): the participants rollup holds a 60s window —
				// an un-bumped reload inside it would be swallowed.
				import("$lib/services/api").then(({ bumpParticipantsCache }) => {
					const sid = typeof topic.stream === "object" ? topic.stream?.id : topic.stream_id;
					if (sid) bumpParticipantsCache(sid);
					void loadParticipants();
				});
			}, 2000);
		}
		return () => {
			bound = true;
			import("$lib/services/websocket").then(({ wsService }) => {
				wsService.off("message.created", onMessage);
			});
		};
	});

	async function loadParticipants() {
		if (topic.topic_type === "dm") return; // no host-stream rollup for DMs
		const sid =
			typeof topic.stream === "object" ? topic.stream?.id : topic.stream_id;
		if (!sid) return;
		try {
			const res = await streamsApi.getParticipants(sid);
			const info = res.topics[topic.id];
			participants = info?.participants || [];
			messageCount = info?.message_count || 0;
		} catch (e) {
			console.error("Failed to load participants:", e);
		}
	}

	// ── Derived meta ──────────────────────────────────────────────────

	/** ── OptionMenu item arrays (shared menu panel — OptionMenu.svelte) ── */
	const assigneeItems = $derived.by(() => {
		const items: OptionMenuItem[] = [
			{ value: "", label: "— Unassigned", selected: !topic.assignee_id },
		];
		for (const u of users) {
			items.push({ value: u.id, label: u.name, selected: u.id === topic.assignee_id });
		}
		return items;
	});

	const userById = $derived.by(() => {
		const map = new Map<string, { id: string; name: string; email?: string }>();
		for (const u of users) map.set(u.id, u);
		return map;
	});

	function displayName(id: string | null | undefined): string {
		if (!id) return "";
		return userById.get(id)?.name || "Unknown";
	}

	type Avatar = { id: string; name: string; active: boolean; title: string };

	const participantAvatars = $derived.by(() => {
		const map = new Map<string, Avatar>();
		const ACTIVE_MS = 24 * 60 * 60 * 1000;
		const isActive = (iso?: string | null) =>
			iso ? Date.now() - new Date(iso).getTime() < ACTIVE_MS : false;

		const assigneeId =
			typeof topic.assignee === "object" && topic.assignee
				? topic.assignee.id
				: topic.assignee_id;
		if (assigneeId) {
			map.set(assigneeId, {
				id: assigneeId,
				name: displayName(assigneeId),
				active: false,
				title: `${displayName(assigneeId)} · assignee`,
			});
		}

		const sorted = [...participants].sort(
			(a, b) =>
				new Date(b.last_active_at || 0).getTime() -
				new Date(a.last_active_at || 0).getTime(),
		);
		for (const p of sorted) {
			const existing = map.get(p.id);
			if (existing) {
				if (isActive(p.last_active_at)) existing.active = true;
				continue;
			}
			map.set(p.id, {
				id: p.id,
				name: p.name,
				active: isActive(p.last_active_at),
				title: `${p.name}${isActive(p.last_active_at) ? " · active" : ""}`,
			});
		}

		const reporterId =
			typeof topic.reporter === "object" && topic.reporter
				? topic.reporter.id
				: topic.reporter_id;
		if (reporterId && !map.has(reporterId)) {
			map.set(reporterId, {
				id: reporterId,
				name: displayName(reporterId),
				active: false,
				title: `${displayName(reporterId)} · reporter`,
			});
		}
		return [...map.values()];
	});

	const visibleAvatars = $derived(participantAvatars.slice(0, 4));
	const extraAvatars = $derived(
		participantAvatars.length - visibleAvatars.length,
	);

	// ── Actions ───────────────────────────────────────────────────────

	async function saveTopicField(field: string, value: any) {
		try {
			// House path (topicsApi.update) — bumps the coalesced getAll cache.
			// The old raw-fetch left the topics list cache stale, so the next
			// sidebar refetch rolled the WS-corrected badge back (the "sidebar
			// progress only updates after two clicks" bug).
			const updated = await topicsApi.update(topic.id, { [field]: value });

			// Local state from the authoritative response — the backend may
			// have LINKED the sibling field (status ⇄ progress), so apply
			// both, not just the edited one. The subject rides along too: the
			// rename input (notes included) relied on the WS echo to refresh
			// the header, which left the old title on screen until the event
			// landed (or forever, with the socket down).
			(topic as any).status = updated.status;
			(topic as any).progress = updated.progress;
			if (typeof updated.subject === "string" && updated.subject) {
				(topic as any).subject = updated.subject;
			}
			menu.openMenu = null;
		} catch (e: any) {
			console.error(`Failed to update ${field}:`, e);
		}
	}

	// ── Due date / time helpers ───────────────────────────────────────
	// (display/color helpers live in topic-header-helpers.ts; the inline
	// editor's visibility is `edit.editingDue` in topic-header-state)

	/** Open the due-date editor — keyboard `d` (topic verbs) reaches this
	    through a bind:this ref from the topic page. */
	export function openDueEditor(): void {
		edit.editingDue = true;
	}

	function closeMenus() {
		menu.openMenu = null;
	}

	// ── MOBILE HEADER (≤767px) ────────────────────────────────────────
	// ONE primary row: presence · call · ⋮ kebab. Everything low-priority
	// (participants, assignee, priority/progress/status, sprint, due,
	// edit, full view) collapses INTO the kebab sheet — expand-in-place
	// sections, never deleted: every desktop action stays one tap away.
	// Desktop (≥768px) keeps the original multi-cluster bar untouched.
	let mobileMenuOpen = $state(false);
	let mobileKebabTrigger = $state<HTMLButtonElement | null>(null);
	let mobilePick = $state<
		"assignee" | "priority" | "progress" | "status" | "sprint" | "due" | null
	>(null);

	function toggleMobilePick(pick: NonNullable<typeof mobilePick>) {
		mobilePick = mobilePick === pick ? null : pick;
	}

	// Same write paths as the desktop pickers (topicsApi.update*), applied
	// locally so the header re-renders instantly.
	async function saveMobileStatus(status: string) {
		edit.isSaving = true;
		try {
			await topicsApi.updateStatus(topic.id, status as Topic["status"]);
			(topic as any).status = status as Topic["status"];
			if (status === "completed") (topic as any).progress = "complete";
			mobilePick = null;
		} catch (e) {
			console.error("Failed to update status:", e);
		} finally {
			edit.isSaving = false;
		}
	}

	async function assignMobileSprint(sprintId: string | null) {
		try {
			const ok = await topicsApi.assignTopicToSprint(topic.id, sprintId);
			if (ok) {
				(topic as any).sprint_id = sprintId;
				mobilePick = null;
			}
		} catch (e) {
			console.error("Failed to update sprint:", e);
		}
	}

	function saveMobileDue(event: Event) {
		const value = (event.currentTarget as HTMLInputElement).value;
		void saveTopicField("due_date", value || null);
		mobilePick = null;
	}

	// Business rule (2026-10 mandate): a CHECKED-IN task locks progress.
	const progressLocked = $derived(normalizeStatus(topic.status) === "checked-in");

	// Shared status vocabulary (custom per-stream workflows win) — the
	// mobile sheet's Status section mirrors the title row's trio.
	const customStatuses = $derived(
		streamStatuses.get(
			typeof topic.stream === "object" ? topic.stream?.id : topic.stream_id,
		),
	);
	const mobileStatusOptions = $derived.by(() => {
		if (customStatuses && customStatuses.length > 0) {
			return customStatuses.map((s) => ({
				value: s.value,
				label: s.label,
				emoji: s.emoji || "🏷️",
				selected: s.value === topic.status,
			}));
		}
		return STATUS_ORDER.map((s) => ({
			value: s,
			...STATUS_META[s],
			selected: s === normalizeStatus(topic.status),
		}));
	});
</script>

  {#snippet barCluster()}
    <!-- WHO — presence, participants, assignee -->
    <div class="hdr-group">
      <!-- Live presence: who is viewing right now (compact chip, no extra row) -->
      {#if viewers.length > 0}
        <div
          class="presence-chip"
          title="Viewing now: {viewers.map((v) => v.name).join(', ')}"
        >
          <span class="presence-pulse"></span>
          <span class="presence-avatars">
            {#each viewers.slice(0, 3) as v (v.user_id)}
              <span
                class="presence-avatar"
                style="background: {getAvatarColor(v.user_id)}"
              >{getInitialsFromName(v.name)}</span>
            {/each}
            {#if viewers.length > 3}
              <span class="presence-avatar more">+{viewers.length - 3}</span>
            {/if}
          </span>
        </div>
      {/if}

      <!-- Participants (assignee, messagers, reporter) with active dots -->
      <div class="people" title="Participants" onclick={(e) => e.stopPropagation()}>
        {#each visibleAvatars as p (p.id)}
          <div
            class="avatar"
            class:active={p.active}
            title={p.title}
            style="background: {p.name ? '#6E56CF' : '#4B5563'}"
          >{getInitialsFromName(p.name)}</div>
        {/each}
        {#if extraAvatars > 0}
          <div class="avatar more" title="{extraAvatars} more">+{extraAvatars}</div>
        {/if}
      </div>

      		<!-- Assignee pick -->
      		<!-- Assignee pick (notes carry no assignment) -->
      		{#if !hideTaskChrome}
      		<div class="menu-anchor assignee-anchor" onclick={(e) => e.stopPropagation()}>
        <button
          bind:this={menu.assigneeTrigger}
          class="assignee-btn icon-only"
          onclick={() => (menu.openMenu = menu.openMenu === "assignee" ? null : "assignee")}
          title={topic.assignee_id ? `Assignee: ${displayName(topic.assignee_id)}` : "Assign someone (@)"}
        >
          {#if topic.assignee_id}
            <UserAvatar
              name={displayName(topic.assignee_id)}
              avatarUrl={users.find((u) => u.id === topic.assignee_id)?.avatarUrl}
              size={18}
              colorKey={topic.assignee_id}
            />
          {:else}
            <span class="assignee-at" aria-hidden="true">@</span>
          {/if}
        </button>
        <OptionMenu
          open={menu.openMenu === "assignee"}
          trigger={menu.assigneeTrigger}
          onclose={closeMenus}
          items={assigneeItems}
          maxHeight={260}
          onpick={(v) => saveTopicField("assignee_id", v === "" ? null : v)}
        >
          {#snippet item(opt, active)}
            <button
              type="button"
              class="sf-menu-item"
              class:selected={opt.selected}
              role="option"
              aria-selected={opt.selected}
              data-active={active}
              onclick={() => (opt.value === "" ? saveTopicField("assignee_id", null) : saveTopicField("assignee_id", opt.value))}
            >
              {#if opt.value !== ""}
                {@const u = users.find((x) => x.id === opt.value)}
                <UserAvatar name={u?.name} avatarUrl={u?.avatarUrl} size={18} colorKey={opt.value} />
              {/if}
              {opt.label}
              {#if opt.selected}<span class="check">✓</span>{/if}
            </button>
          {/snippet}
        </OptionMenu>
      </div>
      {/if}
    </div>

    	{#if !hideTaskChrome}
    	<div class="task-state-wrap">
    		<span class="hdr-sep" aria-hidden="true"></span>

    		<!-- TASK STATE — blocker · sprint · due
    		     (topic/TopicHeaderTaskState.svelte; openDueEditor() flips
    		     edit.editingDue which shows the inline date input there) -->
    		<TopicHeaderTaskState
    		  {topic}
    		  {menu}
    		  {edit}
    		  {blockers}
    		  {streamSprint}
    		  saveField={saveTopicField}
    		/>
    	</div>
    	{/if}

    <span class="hdr-sep" aria-hidden="true"></span>

    <!-- ACTIVITY — chat volume + last update, behind the ⋯ toggle -->
    <div class="hdr-group activity-group">
      {#if activityExpanded}
        <span
          class="meta-chip static"
          title="{messageCount} message{messageCount === 1 ? '' : 's'} in this topic"
        ><span class="ph ph-chat-circle"></span>{messageCount > 0 ? messageCount : ""}</span>

        <span class="updated" title={isoChipTitle(topic.updated_at)}>{timeAgo(topic.updated_at)}</span>
      {/if}
      <button
        class="activity-toggle"
        class:expanded={activityExpanded}
        onclick={toggleActivity}
        title={activityExpanded ? "Hide activity details" : activitySummary}
        aria-expanded={activityExpanded}
        aria-label={activitySummary}
      ><span class="ph ph-dots-three"></span></button>
    </div>

    <span class="hdr-sep" aria-hidden="true"></span>

    <!-- ACTIONS — call · edit · details · expand toggle (things that open or change the topic) -->
    <div class="hdr-group">
      <TopicHeaderCallControls {topic} {call} />

      <button class="edit-btn" onclick={() => showEditModal = true} title="Edit topic">
        <span class="ph ph-pencil-simple"></span>
      </button>
    </div>
  {/snippet}

  {#snippet mobileCluster()}
    <!-- WHO — live presence only (participants/assignee live in the sheet) -->
    {#if viewers.length > 0}
      <div
        class="presence-chip"
        title="Viewing now: {viewers.map((v) => v.name).join(', ')}"
      >
        <span class="presence-pulse"></span>
        <span class="presence-avatars">
          {#each viewers.slice(0, 3) as v (v.user_id)}
            <span
              class="presence-avatar"
              style="background: {getAvatarColor(v.user_id)}"
            >{getInitialsFromName(v.name)}</span>
          {/each}
          {#if viewers.length > 3}
            <span class="presence-avatar more">+{viewers.length - 3}</span>
          {/if}
        </span>
      </div>
    {/if}
    <!-- ACTIONS — the call button stays one tap away on mobile -->
    <TopicHeaderCallControls {topic} {call} />
  {/snippet}

<div class="topic-header">
  <div class="hdr-bar">
  <TopicHeaderTitleRow
    {topic}
    {menu}
    {edit}
    {onBack}
    {accordionOpen}
    toggleAccordion={() => (accordionOpen = !accordionOpen)}
    onToggleDetail={() => onToggleDetail?.()}
    saveField={saveTopicField}
  />

    <!-- The bar's right cluster (WHO · STATE · ACTIVITY · ACTIONS) as a
       snippet: rendered IN THE BAR while the accordion is collapsed and
       INSIDE the expanded accordion when open — one markup, two homes. -->

  {#if !isDm && !hideTaskChrome}
  <div class="topic-header-right">
    {#if viewport.isMobile}
      <!-- MOBILE (≤767px): one row — presence · call · ⋮ kebab. The
           low-priority chrome (participants, pickers, edit, activity)
           collapses into the kebab sheet below; task details stay
           reachable via the title tap and the sheet's details row. -->
      {#if !accordionOpen}
        {@render mobileCluster()}
      {/if}
      <button
        bind:this={mobileKebabTrigger}
        class="kebab-btn"
        aria-label="More topic actions"
        aria-expanded={mobileMenuOpen}
        onclick={() => (mobileMenuOpen = !mobileMenuOpen)}
      ><span class="ph ph-dots-three-outline-vertical"></span></button>
    {:else}
    <!-- Accordion expanded: the whole cluster moves INTO the panel —
         the bar keeps only the title and the realtime light -->
    {#if !accordionOpen}
      {@render barCluster()}
    {/if}
    {/if}

    <!-- Realtime health — quiet trailing light at the edge (not task state) -->
    <div class="status-indicator" title={connected ? "Realtime connected" : "Realtime disconnected"}>
      <span class="{connected ? 'status-dot connected' : 'status-dot disconnected'}"></span>
    </div>
  </div>
  {:else if isDm}
  <!-- DM bar (2026-11): call controls when LiveKit is configured, then
       the conversation menu (close / delete for me / delete for everyone). -->
  <div class="dm-header-actions">
    {#if callsAvailable}
      <TopicHeaderCallControls {topic} {call} variant="dm" />
    {/if}
    <TopicHeaderDmActions topicId={topic.id} />
  </div>
  {/if}
  </div>

  {#if !isDm && !hideTaskChrome && accordionOpen}
  <!-- TOPIC DETAIL ACCORDION — frosted drop-down (markup/CSS/receipts in
       topic/TopicHeaderAccordion.svelte). The bar cluster snippet is
       passed through: one markup, two homes (bar + accordion). -->
  <TopicHeaderAccordion
    {topic}
    {viewers}
    {blockers}
    {messageCount}
    {participantAvatars}
    {extraAvatars}
    {users}
    {sprintName}
    onMaximize={() => (showFullView = true)}
    onCollapse={() => (accordionOpen = false)}
    {barCluster}
  />
  {/if}

  <TaskFullView
    bind:open={showFullView}
    topicId={topic.id}
    {topic}
    {viewers}
  />

  {#if showEditModal}
    <TopicEditModal
      topicId={topic.id}
      isOpen={showEditModal}
      onClose={() => showEditModal = false}
      onSave={() => showEditModal = false}
    />
  {/if}

  {#if viewport.isMobile && !isDm && !hideTaskChrome}
    <!-- MOBILE KEBAB SHEET — every action the desktop bar cluster carries,
         one tap away. Sections expand in place (no nested popovers);
         rows are ≥ 40px and the sheet fits a 360px viewport (Popover's
         own mobile cap + the sheet width below). -->
    <Popover
      bind:open={mobileMenuOpen}
      trigger={mobileKebabTrigger}
      align="right"
      onclose={() => (mobilePick = null)}
    >
      <div class="mobile-sheet">
        <div class="m-sheet-title">{topic.subject}</div>

        {#if !hideTaskChrome}
          <button
            class="m-row"
            onclick={() => {
              mobileMenuOpen = false;
              accordionOpen = !accordionOpen;
            }}
          >
            <i class="ph ph-text-aa"></i>
            <span>{accordionOpen ? "Hide task details" : "Task details"}</span>
            <i class="ph ph-caret-right m-caret"></i>
          </button>
        {/if}
        {#if !hideTaskChrome}
          <button class="m-row" onclick={() => { mobileMenuOpen = false; showFullView = true; }}>
            <i class="ph ph-arrows-out"></i><span>Full task view</span>
          </button>
        {/if}
        <button class="m-row" onclick={() => { mobileMenuOpen = false; showEditModal = true; }}>
          <i class="ph ph-pencil-simple"></i><span>Edit topic</span>
        </button>
        {#if !hideTaskChrome && blockers.length > 0}
          <button class="m-row m-danger" onclick={() => { mobileMenuOpen = false; showFullView = true; }}>
            <i class="ph ph-prohibit"></i>
            <span>{blockers.length} blocker{blockers.length === 1 ? "" : "s"}</span>
          </button>
        {/if}

        <div class="m-sep"></div>

        {#if !hideTaskChrome}
          <!-- Assignee -->
          <button
            class="m-row"
            class:open={mobilePick === "assignee"}
            onclick={() => toggleMobilePick("assignee")}
          >
            <i class="ph ph-user"></i>
            <span class="m-label">Assignee</span>
            <span class="m-value">{topic.assignee_id ? displayName(topic.assignee_id) : "—"}</span>
            <i class="ph ph-caret-down m-caret" class:flip={mobilePick === "assignee"}></i>
          </button>
          {#if mobilePick === "assignee"}
            <div class="m-options">
              {#each assigneeItems as opt (opt.value)}
                <button
                  class="m-opt"
                  class:selected={opt.selected}
                  onclick={() => {
                    void saveTopicField("assignee_id", opt.value === "" ? null : opt.value);
                    mobilePick = null;
                  }}
                >
                  {#if opt.value !== ""}
                    {@const u = users.find((x) => x.id === opt.value)}
                    <UserAvatar name={u?.name} avatarUrl={u?.avatarUrl} size={18} colorKey={opt.value} />
                  {/if}
                  {opt.label}
                  {#if opt.selected}<span class="check">✓</span>{/if}
                </button>
              {/each}
            </div>
          {/if}

          <!-- Priority (dot = the same swatch the priority badges use) -->
          <button
            class="m-row"
            class:open={mobilePick === "priority"}
            onclick={() => toggleMobilePick("priority")}
          >
            <i class="ph ph-flag"></i>
            <span class="m-label">Priority</span>
            <span class="m-value">{priorityInfoOf(topic).label}</span>
            <i class="ph ph-caret-down m-caret" class:flip={mobilePick === "priority"}></i>
          </button>
          {#if mobilePick === "priority"}
            <div class="m-options">
              {#each PRIORITY_ORDER as p (p)}
                <button
                  class="m-opt"
                  class:selected={p === normalizePriority(topic.priority)}
                  onclick={() => { void saveTopicField("priority", p); mobilePick = null; }}
                >
                  <span class="m-dot" style="background: {PRIORITY_META[p].color}"></span>
                  {PRIORITY_META[p].label}
                  {#if p === normalizePriority(topic.priority)}<span class="check">✓</span>{/if}
                </button>
              {/each}
            </div>
          {/if}

          <!-- Progress (locked while checked-in — 2026-10 mandate) -->
          <button
            class="m-row"
            class:open={mobilePick === "progress"}
            disabled={progressLocked}
            onclick={() => toggleMobilePick("progress")}
          >
            <i class="ph ph-circle-dashed"></i>
            <span class="m-label">Progress</span>
            <span class="m-value">{progressInfoOf(topic).label}{progressLocked ? " · locked" : ""}</span>
            <i class="ph ph-caret-down m-caret" class:flip={mobilePick === "progress"}></i>
          </button>
          {#if mobilePick === "progress"}
            <div class="m-options">
              {#each PROGRESS_ORDER as pr (pr)}
                <button
                  class="m-opt"
                  class:selected={pr === normalizeProgress(topic.progress)}
                  onclick={() => { void saveTopicField("progress", pr); mobilePick = null; }}
                >
                  <span>{PROGRESS_META[pr].emoji}</span>
                  {PROGRESS_META[pr].label}
                  {#if pr === normalizeProgress(topic.progress)}<span class="check">✓</span>{/if}
                </button>
              {/each}
            </div>
          {/if}

          <!-- Status -->
          <button
            class="m-row"
            class:open={mobilePick === "status"}
            onclick={() => toggleMobilePick("status")}
          >
            <i class="ph ph-check-circle"></i>
            <span class="m-label">Status</span>
            <span class="m-value">{statusInfoOf(topic, customStatuses).label}</span>
            <i class="ph ph-caret-down m-caret" class:flip={mobilePick === "status"}></i>
          </button>
          {#if mobilePick === "status"}
            <div class="m-options">
              {#each mobileStatusOptions as opt (opt.value)}
                <button
                  class="m-opt"
                  class:selected={opt.selected}
                  onclick={() => { void saveMobileStatus(opt.value); }}
                >
                  {#if opt.emoji?.startsWith("ph")}
                    <i class={opt.emoji}></i>
                  {:else}
                    <span>{opt.emoji}</span>
                  {/if}
                  {opt.label}
                  {#if opt.selected}<span class="check">✓</span>{/if}
                </button>
              {/each}
            </div>
          {/if}

          <!-- Sprint (quick toggle against the stream's active sprint) -->
          <button
            class="m-row"
            class:open={mobilePick === "sprint"}
            onclick={() => toggleMobilePick("sprint")}
          >
            <i class="ph ph-person-simple-run"></i>
            <span class="m-label">Sprint</span>
            <span class="m-value">{sprintName || (topic.sprint_id ? "In a sprint" : "No sprint")}</span>
            <i class="ph ph-caret-down m-caret" class:flip={mobilePick === "sprint"}></i>
          </button>
          {#if mobilePick === "sprint"}
            <div class="m-options">
              {#if streamSprint}
                {@const activeSprint = streamSprint}
                <button
                  class="m-opt"
                  class:selected={topic.sprint_id === activeSprint.sprint_id}
                  onclick={() => {
                    void assignMobileSprint(
                      topic.sprint_id === activeSprint.sprint_id ? null : activeSprint.sprint_id,
                    );
                  }}
                >
                  <i class="ph ph-person-simple-run"></i>
                  {activeSprint.name}
                  {#if topic.sprint_id === activeSprint.sprint_id}<span class="check">✓</span>{/if}
                </button>
              {:else}
                <span class="m-empty">No active sprint in this stream</span>
              {/if}
              {#if topic.sprint_id && streamSprint && topic.sprint_id !== streamSprint.sprint_id}
                <button class="m-opt" onclick={() => { void assignMobileSprint(null); }}>
                  — Remove from sprint
                </button>
              {/if}
            </div>
          {/if}
        {/if}

        <!-- Due date (inline date input — the desktop chip's editor) -->
        <button
          class="m-row"
          class:open={mobilePick === "due"}
          onclick={() => toggleMobilePick("due")}
        >
          <i class="ph ph-calendar"></i>
          <span class="m-label">Due</span>
          <span class="m-value" style={topic.due_date ? `color: ${dueColor(topic)}` : ""}>
            {topic.due_date ? new Date(topic.due_date).toLocaleDateString() : "—"}
          </span>
          <i class="ph ph-caret-down m-caret" class:flip={mobilePick === "due"}></i>
        </button>
        {#if mobilePick === "due"}
          <div class="m-options">
            <input
              type="date"
              class="m-date-input"
              value={topic.due_date ? topic.due_date.slice(0, 10) : ""}
              onchange={saveMobileDue}
            />
          </div>
        {/if}

        <!-- Activity summary (the desktop ⋯ chip's info, informational) -->
        <div class="m-meta">{activitySummary}</div>
      </div>
    </Popover>
  {/if}
</div>

<style>
  .topic-header {
	    position: relative;
	    z-index: 30; /* keep dropdown menus above the chat area */
	    background: var(--bg-surface);
	    /* No bottom rule — the floating horizontal line under the (former)
	       description row is gone; the chat area draws its own border. */
	    padding: 5px 10px;
	    display: flex;
	    flex-direction: column;
	    gap: 3px;
	    flex-shrink: 0;
	    /* RESPONSIVE (2026-12-18): the header lives in a flex column that
	       can shrink to ~350px on a medium screen (sidebar open + the task
	       inspector docked) — the viewport cannot see that squeeze, so the
	       header is its own query CONTAINER and the chrome collapses by the
	       width it actually has. */
	    container-type: inline-size;
  }

  .hdr-bar {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    min-width: 0;
  }

  .topic-header-right {
    display: flex;
    align-items: center;
    gap: 8px;
    /* shrinkable so the clusters inside wrap within the available
       width instead of overflowing the header bar on narrow panes */
    flex-shrink: 1;
    min-width: 0;
    flex-wrap: wrap;
    justify-content: flex-end;
  }

  /* DM bar right cluster: call controls + the conversation menu */
  .dm-header-actions {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
  }

  /* Meta chips */
  .meta-chip {
    background: transparent;
    border: 1px solid var(--border-subtle);
    border-radius: 5px;
    padding: 2px 5px;
    font-size: 11px;
    cursor: pointer;
    color: var(--text-secondary);
    line-height: 1.3;
    transition: border-color 0.15s;
    white-space: nowrap;
  }
  /* the static activity chip keeps the icon and value on one line */
  .meta-chip.static {
    display: inline-flex;
    align-items: center;
    gap: 3px;
  }
  .meta-chip .ph {
    font-size: 11px;
  }
  .meta-chip:hover { border-color: var(--accent); }

  /* Right side is organized into labeled clusters separated by hairline
     rules — WHO (presence/people/assignee) · STATE (blocker/sprint/due) ·
     ACTIVITY (messages/updated) · ACTIONS (call/edit/details), with the
     realtime light trailing at the edge. Groups wrap as units, never
     scattering their members across lines. */
  .hdr-group {
    display: flex;
    align-items: center;
    gap: 6px;
    flex-shrink: 0;
  }
  .hdr-sep {
    width: 1px;
    height: 16px;
    background: var(--border-subtle);
    flex-shrink: 0;
  }
  .meta-chip.static { cursor: default; color: var(--text-primary); }
  .meta-chip.static:hover { border-color: var(--border-subtle); }
  /* Live presence chip */
  .presence-chip {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 2px 6px 2px 5px;
    border: 1px solid color-mix(in srgb, #34d399 35%, transparent);
    border-radius: 999px;
    background: color-mix(in srgb, #34d399 8%, transparent);
    flex-shrink: 0;
  }
  .presence-pulse {
    width: 6px;
    height: 6px;
    border-radius: 50%;
    background: #34d399;
    box-shadow: 0 0 6px #34d399;
    animation: presence-pulse 2s ease-in-out infinite;
    flex-shrink: 0;
  }
  @keyframes presence-pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: 0.4; }
  }
  .presence-avatars { display: inline-flex; align-items: center; }
  .presence-avatar {
    width: 16px;
    height: 16px;
    border-radius: 50%;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 7px;
    font-weight: 700;
    color: #fff;
    border: 1.5px solid var(--bg-surface);
    box-sizing: border-box;
  }
  .presence-avatar + .presence-avatar { margin-left: -5px; }
  .presence-avatar.more {
    background: var(--bg-elevated);
    color: var(--text-tertiary);
    font-size: 6.5px;
  }

  /* People */
  .people { display: flex; align-items: center; }
  .people .avatar:not(:first-child),
  .people .avatar.more { margin-left: -6px; }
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
    padding: 1px 8px 1px 2px;
    cursor: pointer;
    color: var(--text-tertiary);
    transition: border-color 0.15s;
  }
  /* icon-only assignee: @ when unassigned, avatar when assigned */
  .assignee-btn.icon-only {
    padding: 1px;
    width: 22px;
    height: 22px;
    justify-content: center;
    gap: 0;
  }
  .assignee-at {
    font-size: 12px;
    font-weight: var(--font-semibold, 600);
    line-height: 1;
    color: var(--text-tertiary);
  }
  .assignee-btn:hover .assignee-at { color: var(--accent); }
  .assignee-btn:hover { border-color: var(--accent); }
  .assignee-btn .avatar.assigned { border-color: transparent; width: 18px; height: 18px; font-size: 9px; }
  .updated {
    font-size: 9.5px;
    color: var(--text-tertiary);
    white-space: nowrap;
  }

  /* ⋯ collapse toggle for the activity chips (default collapsed) */
  .activity-group { gap: 4px; }
  .activity-toggle {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    color: var(--text-tertiary);
    cursor: pointer;
    font-size: 12px;
    line-height: 1;
    padding: 2px 5px;
    transition: all 0.15s;
  }
  .activity-toggle:hover {
    border-color: var(--border-subtle);
    color: var(--text-primary);
  }
  .activity-toggle.expanded {
    border-color: var(--border-subtle);
    color: var(--text-secondary);
  }

  /* Dropdown menus */
  .menu-anchor { position: relative; display: inline-flex; }
  .status-indicator {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  .status-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    display: inline-block;
  }
  .status-dot.connected {
    background: #34d399;
    box-shadow: 0 0 8px rgba(52, 211, 153, 0.4);
  }
  .status-dot.disconnected { background: #8b8fa3; }

  .edit-btn {
    background: transparent;
    border: 1px solid var(--border-default);
    color: var(--text-tertiary);
    font-size: 13px;
    cursor: pointer;
    padding: 4px 8px;
    border-radius: 6px;
    transition: all 0.15s;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    line-height: 1;
  }
  .edit-btn:hover {
    background: var(--bg-highlight);
    color: var(--text-primary);
    border-color: var(--accent);
  }

  @media (max-width: 767px) {
    /* ONE primary row: the title row (left) flexes/truncates, the right
       cluster (presence · call · ⋮) never wraps and never shrinks. */
    .hdr-bar { flex-wrap: nowrap; gap: 2px; }
    .topic-header {
      padding: 3px 8px;
      gap: 2px;
    }
    .topic-header-right {
      flex-wrap: nowrap;
      flex-shrink: 0;
      justify-content: flex-end;
      margin-left: auto;
      gap: 2px;
    }
    .dm-header-actions { gap: 2px; }

    /* ⋮ kebab — the single overflow entry point (≥40px target) */
    .kebab-btn {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: var(--tap-min);
      height: var(--tap-min);
      background: transparent;
      border: 1px solid transparent;
      border-radius: 6px;
      color: var(--text-secondary);
      font-size: 17px;
      cursor: pointer;
      flex-shrink: 0;
      transition: border-color 0.15s, color 0.15s;
    }
    .kebab-btn:hover,
    .kebab-btn[aria-expanded="true"] {
      border-color: var(--border-subtle);
      color: var(--text-primary);
    }

    /* Call buttons (TopicHeaderCallControls' own styles are untouched —
       this only guarantees the touch target) + DM header buttons. */
    .hdr-bar :global(.call-actions .call-btn),
    .dm-header-actions :global(button) {
      min-width: var(--tap-min);
      min-height: var(--tap-min);
    }

    /* Compact presence chip (non-interactive) */
    .presence-chip { padding: 2px 5px; }

    /* ── Kebab sheet — expand-in-place actions ─────────────────── */
    .mobile-sheet { width: min(320px, calc(100vw - 32px)); }
    .m-sheet-title {
      padding: 8px 10px 6px;
      font-size: 12px;
      font-weight: 600;
      color: var(--text-secondary);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      border-bottom: 1px solid var(--border-subtle);
      margin-bottom: 4px;
    }
    .m-row {
      display: flex;
      align-items: center;
      gap: 8px;
      width: 100%;
      min-height: var(--tap-min);
      padding: 4px 10px;
      background: transparent;
      border: none;
      border-radius: 5px;
      color: var(--text-secondary);
      font-size: 13px;
      font-family: inherit;
      text-align: left;
      cursor: pointer;
    }
    .m-row .ph { font-size: 14px; color: var(--text-tertiary); flex-shrink: 0; }
    .m-row:hover:not(:disabled),
    .m-row.open { background: var(--bg-highlight); color: var(--text-primary); }
    .m-row:disabled { opacity: 0.45; cursor: not-allowed; }
    .m-row.m-danger,
    .m-row.m-danger .ph { color: var(--status-blocked, #f43f5e); }
    .m-label { flex: 1; min-width: 0; }
    .m-value {
      color: var(--text-tertiary);
      font-size: 11.5px;
      max-width: 110px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .m-caret { margin-left: auto; font-size: 10px; transition: transform 0.15s; }
    .m-caret.flip { transform: rotate(180deg); }
    .m-options {
      display: flex;
      flex-direction: column;
      padding: 0 4px 4px;
    }
    .m-opt {
      display: flex;
      align-items: center;
      gap: 8px;
      width: 100%;
      min-height: var(--tap-min);
      padding: 4px 10px 4px 18px;
      background: transparent;
      border: none;
      border-radius: 5px;
      color: var(--text-secondary);
      font-size: 12.5px;
      font-family: inherit;
      text-align: left;
      cursor: pointer;
    }
    .m-opt:hover { background: var(--bg-highlight); color: var(--text-primary); }
    .m-opt.selected { color: var(--text-primary); font-weight: 600; }
    .m-opt .check { margin-left: auto; color: var(--accent); }
    .m-dot { width: 8px; height: 8px; border-radius: 50%; flex-shrink: 0; }
    .m-empty {
      padding: 6px 18px;
      font-size: 11px;
      color: var(--text-tertiary);
      font-style: italic;
    }
    .m-sep { height: 1px; background: var(--border-subtle); margin: 4px 0; }
    .m-date-input {
      margin: 4px 10px;
      padding: 8px 10px;
      width: calc(100% - 20px);
      background: var(--bg-deepest);
      border: 1px solid var(--accent);
      border-radius: 5px;
      color: var(--text-primary);
      font-family: inherit;
      font-size: 13px;
    }
    .m-meta {
      padding: 6px 10px 8px;
      font-size: 10.5px;
      color: var(--text-tertiary);
      border-top: 1px dashed var(--border-subtle);
      margin-top: 4px;
    }
  }

  /* ── RESPONSIVE COLLAPSE (2026-12-18) — LAST in the sheet so it wins
	   the cascade against the base rules above (equal specificity, later
	   source order). Desktop only (≥768px): phones keep their own tested
	   kebab-sheet layout untouched. As the header's REAL width shrinks
	   (its container is .topic-header above):
	   · ≤700px — drop the WHO extras (presence/participants/assignee),
	     the activity dots and the edit pencil; separators go with them.
	     The bar keeps title · task state · CALL CONTROLS · realtime light.
	   · ≤480px — also drop task state; the title row collapses to
	     back · accordion chevron · title · call · light (TitleRow owns
	     its half of this contract). */
  .task-state-wrap { display: contents; }
  @container (max-width: 700px) {
	  @media (min-width: 768px) {
		  .presence-chip,
		  .people,
		  .assignee-anchor,
		  .activity-group,
		  .edit-btn,
		  .hdr-sep { display: none; }
	  }
  }
  @container (max-width: 480px) {
	  @media (min-width: 768px) {
		  .task-state-wrap { display: none; }
	  }
  }
</style>
