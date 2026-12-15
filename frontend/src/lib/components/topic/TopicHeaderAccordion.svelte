<!--
	TopicHeaderAccordion.svelte — the TOPIC DETAIL ACCORDION (2026-10-01):
	the frosted drop-down under the header bar, capped at 33% viewport
	height (single scroll). MINI version of the maximized view: markdown
	description + link options on the left, the topic metadata SIDEBAR in
	detail on the right (who / state / activity — same content as the
	TaskFullView sidebar). The Maximize button opens the full-page dialog
	(owned by TopicHeader — the dialog outlives a collapse).

	The bar cluster (WHO · TASK STATE · ACTIVITY · ACTIONS) is passed in as
	a snippet and rendered in `.acc-cluster`: one markup, two homes (bar
	while collapsed, here while expanded).

	Admin read receipts ("Read by" section) load here: mounted only while
	the accordion is open (the parent gates mounting on `accordionOpen`),
	so the load fires on open, once per topic.
-->
<script lang="ts">
	import { getSessionUser } from "$lib/services/session";
	import { topicsApi, type TopicRelationEntry } from "$lib/services/api";
	import { dockedTopic } from "$lib/services/docked-topic.svelte";
	import { openUserListTab } from "$lib/stores/user-list";
	import TopicRelations from "$lib/components/TopicRelations.svelte";
	import TopicEditModal from "$lib/components/TopicEditModal.svelte";
	import MarkdownRenderer from "$lib/components/MarkdownRenderer.svelte";
	import type { Topic } from "$lib/types";
	import type { MentionUser } from "$lib/utils/mentions";
	import { getInitialsFromName } from "$lib/utils/emoji-utils";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import { streamStatuses } from "$lib/services/stream-statuses.svelte";
	import {
		getAvatarColor,
		dueColor,
		receiptIcon,
		receiptTitle,
		timeAgo,
		statusInfoOf,
		priorityInfoOf,
		progressInfoOf,
		type ReceiptRow,
	} from "./topic-header-helpers";
	import type { Snippet } from "svelte";

	type Avatar = { id: string; name: string; active: boolean; title: string };

	interface Props {
		topic: Topic;
		viewers: Array<{ user_id: string; name: string }>;
		blockers: TopicRelationEntry[];
		messageCount: number;
		participantAvatars: Avatar[];
		extraAvatars: number;
		users: MentionUser[];
		sprintName: string | null;
		onMaximize: () => void;
		onCollapse: () => void;
		/** The bar cluster — rendered in .acc-cluster while expanded. */
		barCluster: Snippet;
	}

	let {
		topic,
		viewers,
		blockers,
		messageCount,
		participantAvatars,
		extraAvatars,
		users,
		sprintName,
		onMaximize,
		onCollapse,
		barCluster,
	}: Props = $props();

	// 2026-10 user ask: the top-expanded panel carries ALL editable
	// functions too — the ✎ opens the full edit dialog; the topic updates
	// flow back through the realtime topic.updated handlers in the header.
	let showEditModal = $state(false);

	const inAnySprint = $derived(!!topic.sprint_id);

	// State vocabulary — the shared store is hydrated by the title row's
	// ensure() effect; custom per-stream workflows win over global ones.
	const customStatuses = $derived(
		streamStatuses.get(
			typeof topic.stream === "object" ? topic.stream?.id : topic.stream_id,
		),
	);
	const statusInfo = $derived(statusInfoOf(topic, customStatuses));
	const priorityInfo = $derived(priorityInfoOf(topic));
	const progressInfo = $derived(progressInfoOf(topic));

	function nameOf(id: string | null | undefined): string {
		if (!id) return "";
		return users.find((u) => u.id === id)?.name || "Unknown";
	}

	/** Dock this topic into the right panel's Topic tab (tabbed dock:
	 *  Topic / Users / Activities) and open the panel on it. */
	function dockToSidebar() {
		dockedTopic.dock(topic);
		openUserListTab("topic");
	}

	// ── Admin read receipts ("Read by" section) ─────────────────────────
	// Superuser / stream-owner only (the server 404s anyone else, and DMs
	// are refused outright — private conversations stay private). Loaded
	// once per topic when the accordion opens. Row shape (ReceiptRow)
	// + icon/title helpers live in topic-header-helpers.ts.
	const canSeeReceipts = $derived(Boolean(getSessionUser()?.isSuperuser));
	let receipts = $state<ReceiptRow[] | null>(null);
	let receiptsLoading = $state(false);
	let receiptsTopicId: string | null = null;

	async function loadReceipts() {
		const tid = topic.id;
		if (receiptsTopicId === tid || receiptsLoading) return;
		receiptsLoading = true;
		try {
			const res = await topicsApi.readReceipts(tid);
			receiptsTopicId = tid;
			receipts = res?.receipts ?? [];
		} finally {
			receiptsLoading = false;
		}
	}

	$effect(() => {
		// This component is mounted only while the accordion is open
		// (parent: `{#if !isDm && accordionOpen}`) — one load per open.
		if (canSeeReceipts) void loadReceipts();
	});
</script>

<div class="hdr-accordion">
  <div class="acc-head">
    <span class="acc-title"><span class="ph ph-text-aa"></span> Task details</span>
    <div class="acc-actions">
      <button
        class="acc-btn"
        onclick={() => (showEditModal = true)}
        title="Edit topic"
        aria-label="Edit topic"
      ><span class="ph ph-pencil-simple"></span> Edit</button>
      <button
        class="acc-btn"
        onclick={onMaximize}
        title="Open full task view (description · links · activity)"
      ><span class="ph ph-arrows-out"></span> Maximize</button>
      <button
        class="acc-btn"
        onclick={dockToSidebar}
        title="Dock this topic to the sidebar (Topic tab)"
      ><span class="ph ph-sidebar"></span> Dock</button>
      <button
        class="acc-btn icon"
        onclick={onCollapse}
        title="Collapse"
        aria-label="Collapse task details"
      ><span class="ph ph-caret-up"></span></button>
    </div>
  </div>
  <!-- The bar cluster lives HERE while expanded (moved out of the bar) -->
  <div class="acc-cluster">
    {@render barCluster()}
  </div>
  <div class="acc-body">
    <div class="acc-main">
      <div class="acc-row">
        <span class="acc-tag">Description</span>
        {#if topic.description}
          <!-- ALWAYS markdown — MarkdownRenderer = the shared .md-gfm
               GFM sheet (tables, task checkboxes, alerts) everywhere -->
          <div class="acc-desc-scroll">
            <MarkdownRenderer content={topic.description} class="acc-desc-md" />
          </div>
        {:else}
          <div class="acc-desc empty">No description yet — add one in the edit dialog.</div>
        {/if}
      </div>
      <div class="acc-row links">
        <span class="acc-tag">Links</span>
        <TopicRelations topicId={topic.id} compact />
      </div>
    </div>

    <!-- METADATA SIDEBAR — the cluster in detail, like maximized mode -->
    <aside class="acc-side">
      <div class="acc-side-section">
        <h4>Who</h4>
        <div class="acc-meta-row">
          <i class="ph ph-user" title="Assignee"></i>
          {#if topic.assignee_id}
            <span class="acc-mini-avatar" style="background: {getAvatarColor(topic.assignee_id)}">{getInitialsFromName(nameOf(topic.assignee_id))}</span>
            <span class="acc-meta-value">{nameOf(topic.assignee_id)}</span>
          {:else}
            <span class="acc-meta-value muted">Unassigned</span>
          {/if}
        </div>
        {#if topic.reporter_id}
          <div class="acc-meta-row">
            <i class="ph ph-user" title="Reporter"></i>
            <span class="acc-mini-avatar" style="background: {getAvatarColor(topic.reporter_id)}">{getInitialsFromName(nameOf(topic.reporter_id))}</span>
            <span class="acc-meta-value">{nameOf(topic.reporter_id)}</span>
          </div>
        {/if}
        {#if participantAvatars.length > 0}
          <div class="acc-meta-row top">
            <i class="ph ph-users" title="Participants"></i>
            <div class="acc-meta-stack">
              {#each participantAvatars.slice(0, 6) as p (p.id)}
                <div class="acc-person">
                  <span class="acc-mini-avatar" style="background: {getAvatarColor(p.id)}">{getInitialsFromName(p.name)}</span>
                  <span class="acc-meta-value" title={p.title}>{p.name}{p.active ? " · active" : ""}</span>
                </div>
              {/each}
              {#if extraAvatars > 0}
                <span class="acc-meta-value muted">+{extraAvatars} more</span>
              {/if}
            </div>
          </div>
        {/if}
        {#if viewers.length > 0}
          <div class="acc-meta-row">
            <i class="ph ph-eye" title="Viewing now"></i>
            <span class="acc-meta-value">{viewers.map((v) => v.name).join(", ")}</span>
          </div>
        {/if}
      </div>

      {#if canSeeReceipts}
        <!-- ADMIN READ RECEIPTS — who read this topic (superuser/owner;
             the server refuses DMs and strangers with 404). -->
        <div class="acc-side-section">
          <h4>Read by</h4>
          {#if receiptsLoading && !receipts}
            <div class="acc-meta-row"><span class="acc-meta-value muted">Loading…</span></div>
          {:else if receipts && receipts.length > 0}
            {#each receipts as r (r.user_id)}
              <div class="acc-meta-row">
                <i class="ph {receiptIcon(r.status)}" title={receiptTitle(r)}></i>
                <span class="acc-mini-avatar" style="background: {getAvatarColor(r.user_id)}">{getInitialsFromName(r.name || "?")}</span>
                <span class="acc-meta-value" title={receiptTitle(r)}>
                  {r.name || "Unknown"}{r.role !== "member" ? ` · ${r.role}` : ""}
                  {#if r.status === "read"}
                    <span class="receipt-when" title={r.last_read_at || ""}>· {timeAgo(r.last_read_at || topic.created_at)}</span>
                  {/if}
                </span>
              </div>
            {/each}
          {:else}
            <div class="acc-meta-row"><span class="acc-meta-value muted">No readers yet.</span></div>
          {/if}
        </div>
      {/if}

      <div class="acc-side-section">
        <h4>State</h4>
        <div class="acc-meta-row">
          <i class="ph ph-flag" title="Priority"></i>
          <span class="acc-meta-value">{priorityInfo.emoji} {priorityInfo.label}</span>
        </div>
        <div class="acc-meta-row">
          <i class="ph ph-circle-dashed" title="Progress"></i>
          <span class="acc-meta-value">{progressInfo.emoji} {progressInfo.label}</span>
        </div>
        <div class="acc-meta-row">
          <i class="ph ph-check-circle" title="Status"></i>
          <span class="acc-meta-value">{statusInfo.emoji} {statusInfo.label}</span>
        </div>
        <div class="acc-meta-row">
          <i class="ph ph-person-simple-run" title="Sprint"></i>
          <span class="acc-meta-value" class:muted={!inAnySprint}>
            {sprintName || (inAnySprint ? "In a sprint" : "No sprint")}
          </span>
        </div>
        <div class="acc-meta-row">
          <i class="ph ph-calendar" title="Due date"></i>
          <span
            class="acc-meta-value"
            class:muted={!topic.due_date}
            style={topic.due_date ? `color: ${dueColor(topic)}` : ""}
            title={topic.due_date ? isoChipTitle(topic.due_date) : ""}
          >{topic.due_date ? new Date(topic.due_date).toLocaleDateString() : "No due date"}</span>
        </div>
        {#if blockers.length > 0}
          <div class="acc-meta-row">
            <i class="ph ph-prohibit" title="Blocked by"></i>
            <span class="acc-meta-value danger">⛔ {blockers.length} blocker{blockers.length === 1 ? "" : "s"}</span>
          </div>
        {/if}
      </div>

      <div class="acc-side-section">
        <h4>Activity</h4>
        <div class="acc-meta-row">
          <i class="ph ph-chat-circle" title="Messages"></i>
          <span class="acc-meta-value">{messageCount} message{messageCount === 1 ? "" : "s"}</span>
        </div>
        <div class="acc-meta-row">
          <i class="ph ph-clock" title="Created"></i>
          <span class="acc-meta-value" title={isoChipTitle(topic.created_at)}>{timeAgo(topic.created_at)}</span>
        </div>
        <div class="acc-meta-row">
          <i class="ph ph-arrows-counter-clockwise" title="Updated"></i>
          <span class="acc-meta-value" title={isoChipTitle(topic.updated_at)}>{timeAgo(topic.updated_at)}</span>
        </div>
      </div>
    </aside>
  </div>
</div>

{#if showEditModal}
	<TopicEditModal
		topicId={topic.id}
		isOpen={showEditModal}
		onClose={() => (showEditModal = false)}
		onSave={() => (showEditModal = false)}
	/>
{/if}

<style>
  /* ── Topic detail accordion — FROSTED GLASS, 33% cap ────────────
     Translucent theme tint + backdrop blur, house frost pattern
     (blur lives on a ::before carrier so the text stays on the page
     layer with full subpixel anti-aliasing). Capped at 33% of the
     viewport height; the BODY is the single scroll container — the
     metadata sidebar never scrolls on its own. */
  .hdr-accordion {
    position: relative;
    border: 1px solid var(--border-subtle);
    border-radius: 8px;
    display: flex;
    flex-direction: column;
    max-height: 33vh;
    background: color-mix(in srgb, var(--bg-surface) 66%, transparent);
    isolation: isolate;
  }
  .hdr-accordion::before {
    content: "";
    position: absolute;
    inset: 0;
    z-index: -1;
    pointer-events: none;
    border-radius: inherit;
    backdrop-filter: blur(12px) saturate(1.15);
    -webkit-backdrop-filter: blur(12px) saturate(1.15);
  }
  .acc-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    padding: 7px 10px 6px;
    flex-shrink: 0;
  }
  .acc-title {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    font-size: 10px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    color: var(--text-tertiary);
  }
  .acc-title .ph { font-size: 11px; }
  .acc-actions {
    display: flex;
    align-items: center;
    gap: 4px;
    flex-shrink: 0;
  }
  .acc-btn {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    background: transparent;
    border: 1px solid var(--border-subtle);
    border-radius: 5px;
    color: var(--text-secondary);
    font-size: 10.5px;
    font-weight: 600;
    padding: 3px 8px;
    cursor: pointer;
    transition: all 0.15s;
  }
  .acc-btn .ph { font-size: 11px; }
  .acc-btn:hover {
    border-color: var(--accent);
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 10%, transparent);
  }
  /* The single scroll: description + links + metadata sidebar together.
     overscroll-behavior: contain — hitting the end of the drop-down must
     NEVER chain into the messages pane behind it (the "dual scroll":
     drop-down content scrolling the whole pane). */
  .acc-body {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
    display: grid;
    grid-template-columns: minmax(0, 1fr) 250px;
    /* 2026-10 user ask: the SIDEBAR items get their own scroll — the row
       is capped to the body height and each pane scrolls independently
       (main | side), like an IDE. Long side fields no longer push the
       links row down / off. The old "one scroll" note is superseded. */
    grid-template-rows: minmax(0, 1fr);
    gap: 10px;
    padding: 0 10px 10px;
  }
  .acc-main {
    display: flex;
    flex-direction: column;
    gap: 8px;
    overflow-y: auto;
    min-width: 0;
  }
  .acc-row {
    display: flex;
    align-items: flex-start;
    gap: 10px;
    min-width: 0;
  }
  .acc-row.links { align-items: center; }
  .acc-tag {
    flex-shrink: 0;
    width: 78px;
    padding-top: 2px;
    font-size: 9.5px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    color: var(--text-tertiary);
  }
  .acc-desc-scroll {
    flex: 1;
    min-width: 0;
    /* ⚠️ NO own max-height/overflow here — the .acc-body above is the ONE
       scroll container of the drop-down. A second nested scroll (26vh cap)
       produced the ugly dual-scrollbar pair: the description scrolled
       inside the panel that itself scrolled. Long documents simply make
       the whole body scroll (capped at 33vh) together with the sidebar. */
    padding-right: 4px;
  }
  /* MarkdownRenderer root — the shared .md-gfm sheet styles the elements */
  .acc-desc-scroll :global(.markdown-content) {
    font-size: 12px;
    line-height: 1.55;
    color: var(--text-secondary);
    overflow-wrap: anywhere;
  }
  .acc-desc.empty {
    font-style: italic;
    color: var(--text-tertiary);
    display: block;
  }

  /* Metadata sidebar — the cluster in detail (like maximized mode) */
  .acc-side {
    border-left: 1px solid var(--border-subtle);
    padding-left: 10px;
    display: flex;
    flex-direction: column;
    gap: 10px;
    min-width: 0;
    /* Its OWN scroll: side fields never stretch the shared row. */
    overflow-y: auto;
    min-height: 0;
  }
  .acc-side-section h4 {
    margin: 0 0 4px;
    font-size: 9.5px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    color: var(--text-tertiary);
  }
  .acc-meta-row {
    display: flex;
    align-items: center;
    gap: 7px;
    padding: 2px 0;
    font-size: 11.5px;
    color: var(--text-secondary);
  }
  .acc-meta-row.top { align-items: flex-start; }
  .acc-meta-row .ph {
    font-size: 12px;
    color: var(--text-tertiary);
    flex-shrink: 0;
    width: 14px;
    text-align: center;
  }
  .acc-meta-value {
    color: var(--text-primary);
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .acc-meta-value.muted { color: var(--text-tertiary); font-style: italic; }
  .acc-meta-value.danger { color: var(--status-blocked, #f43f5e); font-style: normal; }

  /* Admin read receipts — ✓ read · 👁 catching up · ◌ not opened */
  .acc-meta-row .ph.receipt-read { color: var(--status-completed, #34d399); }
  .acc-meta-row .ph.receipt-partial { color: #fbbf24; }
  .acc-meta-row .ph.receipt-unread { color: var(--text-tertiary); }
  .receipt-when {
    color: var(--text-tertiary);
    font-size: 10px;
  }
  .acc-meta-stack {
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 0;
    flex: 1;
  }
  .acc-person {
    display: flex;
    align-items: center;
    gap: 6px;
    min-width: 0;
  }
  .acc-mini-avatar {
    width: 16px;
    height: 16px;
    border-radius: 50%;
    color: #fff;
    font-size: 7.5px;
    font-weight: 700;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
  }

  /* The moved bar cluster, hosted inside the expanded accordion */
  .acc-cluster {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: wrap;
    padding: 0 10px 8px;
    border-bottom: 1px dashed var(--border-subtle);
    flex-shrink: 0;
  }

  @media (max-width: 767px) {
    /* MOBILE sheet: the accordion is the header's expanded sheet — give it
       room (desktop keeps the 33vh cap) and ≥40px controls. */
    .hdr-accordion { max-height: min(62dvh, calc(100dvh - 132px)); }
    .acc-head { flex-wrap: wrap; gap: 2px; padding: 4px 8px 4px; }
    .acc-actions { gap: 4px; flex-wrap: wrap; flex-shrink: 1; min-width: 0; }
    .acc-btn {
      min-height: var(--tap-min);
      padding: 6px 10px;
      font-size: 11.5px;
    }
    .acc-btn.icon { width: var(--tap-min); padding: 0; justify-content: center; }
    .acc-title { font-size: 10.5px; }
    .acc-body { display: block; }
    .acc-main, .acc-side { overflow: visible; }
    .acc-row { flex-direction: column; gap: 4px; }
    .acc-tag { width: auto; }
    .acc-desc-scroll :global(.markdown-content) { font-size: 14px; line-height: 1.55; }
    .acc-meta-row { font-size: 12.5px; }
    .acc-mini-avatar { width: 18px; height: 18px; font-size: 8px; }
    .acc-side { border-left: 0; border-top: 1px solid var(--border-subtle); margin-top: 10px; padding: 8px 0 0; }
    .acc-cluster { gap: 2px; }
  }
</style>
