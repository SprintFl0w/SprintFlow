<script lang="ts">
import { page } from "$app/stores";
import { untrack } from "svelte";
import { getApiUrl } from "$lib/api/config";
import ChatBox from "$lib/components/ChatBox.svelte";
import DescriptionComposer from "$lib/components/DescriptionComposer.svelte";
import TranscriptActions from "$lib/components/TranscriptActions.svelte";
	import TopicRelations from "$lib/components/TopicRelations.svelte";
import SprintDocDashboard from "$lib/components/SprintDocDashboard.svelte";
import TopicEditModal from "$lib/components/TopicEditModal.svelte";
import TopicHeader from "$lib/components/TopicHeader.svelte";
import { topicsApi } from "$lib/services/api";
import { streamTopicLabel } from "$lib/utils/compose-context";
import { wsService } from "$lib/services/websocket";
import { topicListStore } from "$lib/stores/topic-list-store";
import type { Topic } from "$lib/types";
import {
	getPriorityEmoji,
	getStatusEmoji,
	getTopicEmojis,
} from "$lib/utils/emoji-utils";
import { renderMarkdown } from "$lib/utils/markdown";

let topic = $state<Topic | null>(null);
let loading = $state(true);
let showDetailPanel = $state(false);
// TopicHeader handle — keyboard `d` (due editor) reaches it through here.
let topicHeaderRef: { openDueEditor(): void } | null = $state(null);
let descExpanded = $state(false);
// The <!-- sprint:scope --> tail is dashboard-internal data: excluded from
// display and preserved verbatim across description edits.
const SCOPE_MARKER = "<!-- sprint:scope -->";
// Display = head only: the scope tail renders as literal litter in the panel.
const displayDesc = $derived((topic?.description ?? "").split(SCOPE_MARKER)[0].trim());
// Long hub-doc descriptions duplicate the live sprint dashboard — clamp them.
const isLongDesc = $derived(displayDesc.length > 240);

// Inline description editing, in the sidebar only (moved out of the sprint
// dashboard). Description lives in the doc's first message; the dedicated
// PATCH /topics/{id}/description endpoint replaces its content, so the
// scope tail is split off before editing and re-appended on save.
let editingDesc = $state(false);
let descDraft = $state("");
let descTail = $state("");
let savingDesc = $state(false);
// Detached uploads staged by the description composer — claimed onto the
// description's first message by the save call.
let descAttachmentIds = $state<string[]>([]);

function startDescEdit() {
	const full = topic?.description ?? "";
	const idx = full.indexOf(SCOPE_MARKER);
	descDraft = (idx === -1 ? full : full.slice(0, idx)).trim();
	descTail = idx === -1 ? "" : full.slice(idx);
	descAttachmentIds = [];
	descExpanded = true;
	editingDesc = true;
}

function cancelDescEdit() {
	editingDesc = false;
}

async function saveDescEdit() {
	if (!topic || savingDesc) return;
	savingDesc = true;
	try {
		const token = localStorage.getItem("token");
		const headers: Record<string, string> = { "Content-Type": "application/json" };
		if (token) headers["Authorization"] = `Bearer ${token}`;
		const head = descDraft.trim();
		const content = descTail
			? `${head}\n\n${descTail}`.replace(/\n{3,}/g, "\n\n")
			: head;
		const res = await fetch(getApiUrl(`/topics/${topicId}/description`), {
			method: "PATCH",
			headers,
			body: JSON.stringify({
				content,
				...(descAttachmentIds.length > 0 ? { attachment_ids: descAttachmentIds } : {}),
			}),
		});
		if (res.ok) {
			topic.description = content;
			descAttachmentIds = [];
			editingDesc = false;
		} else {
			console.error("Failed to save description:", res.status, await res.text());
		}
	} catch (e) {
		console.error("Failed to save description:", e);
	} finally {
		savingDesc = false;
	}
}
let showEditModal = $state(false);

// F2: who is viewing this topic right now (from presence heartbeats)
let presenceViewers = $state<Array<{ user_id: string; name: string }>>([]);

// F0/F2: mark the topic read and keep presence alive while viewing.
// The heartbeat rides the single omni connection (storm prevention rule);
// mark-read uses the dedicated REST endpoint (authoritative unread state).
$effect(() => {
	if (!topicId) return;

	// mark read on open (server advances to the latest message)
	topicsApi.markRead(topicId);

	// presence: heartbeat immediately + every 15s; server TTL is 60s
	wsService.sendPresenceHeartbeat(topicId);
	const heartbeat = setInterval(() => wsService.sendPresenceHeartbeat(topicId), 15000);

	// any message arriving in this topic clears unread again
	const onMessageCreated = (data: any) => {
		if (data.topic_id === topicId && document.visibilityState === "visible") {
			topicsApi.markRead(topicId, data.message_id);
		}
	};
	const onPresence = (data: any) => {
		if (data.topic_id === topicId) {
			presenceViewers = data.viewers ?? [];
		}
	};
	wsService.on("message.created", onMessageCreated);
	wsService.on("topic.presence.updated", onPresence);

	return () => {
		clearInterval(heartbeat);
		wsService.off("message.created", onMessageCreated);
		wsService.off("topic.presence.updated", onPresence);
	};
});

let streamId = $derived($page.params.streamId as string);
let topicId = $derived($page.params.topicId as string);

// Setup WebSocket listener for real-time updates
function setupWebSocketListener() {
	const handler = async (data: any) => {
		if (data.topic_id !== topicId) return;

		// perf(topic-visit 2026-10-22): the old markForRefetch here re-walked
		// the stream's WHOLE sidebar topic list on every topic.updated of the
		// open topic (14 x 100-item pages on a 1400-topic stream — on agent
		// topics, every run touch). Redundant: sidebar-data registers its own
		// topic.updated handler and patches the tree from the same payload;
		// its refetch path is for payload-less events only.

		// Apply the full topic payload from the event when available;
		// otherwise fetch the complete topic from the REST API.
		if (data.topic?.id) {
			topic = data.topic;
		} else {
			try {
				const token = localStorage.getItem("token");
				const headers: Record<string, string> = {};
				if (token) headers["Authorization"] = `Bearer ${token}`;

				const res = await fetch(getApiUrl(`/topics/${data.topic_id}`), {
					headers,
				});
				if (res.ok) {
					topic = await res.json();
				}
			} catch (err) {
				console.error("[Topic Page] Failed to refetch topic:", err);
			}
		}
	};

	wsService.on("topic.updated", handler);
	wsService.on("topic.status_changed", handler);
	wsService.on("topic.sprint_changed", handler);

	return () => {
		wsService.off("topic.updated", handler);
		wsService.off("topic.status_changed", handler);
		wsService.off("topic.sprint_changed", handler);
	};
}

// (Re)register listeners while the component is alive; the effect
// re-runs when topicId changes so handlers never go stale.
$effect(() => {
	const cleanup = setupWebSocketListener();
	return cleanup;
});

// FIRST-PAINT-ONLY loading gate (2026-12 user report — "switching topics
// briefly reloads the whole chat and wipes the composer"): the old
// loadTopic set `loading = true` on EVERY run, and the template gates the
// WHOLE page (ChatBox + composer included) on it — so every topic↔topic /
// DM↔topic route switch destroyed the mounted chat and any text being
// written. Now only a topic-less boot shows the spinner; refetches and
// switches update the page IN PLACE (the previous topic renders until the
// new payload lands — the same one-flush behavior ChatBox already has).
async function loadTopic(id: string) {
	// ⚠️ `topic` is read untracked by the caller: this gate must not leak
	// into the load effect's deps (proxy assignment would re-run it forever
	// — the request-flood lesson).
	if (!topic) loading = true;
	const requestedId = id;
	try {
		// Cached service call (perf 2026-10): dedupes against the layout's
		// access probe and the details panel — one GET /topics/{id} per boot.
		const fetched = await topicsApi.getById(id);
		// a rapid switch may have moved on while this was in flight — never
		// apply a stale payload over a newer route
		if (requestedId === topicId) topic = fetched;
	} catch (e: any) {
		console.error("Exception loading topic:", e);
		// a failed load for the CURRENT id clears only a STALE rendered
		// topic so the error state can show; a failure on the
		// already-rendered topic keeps the page up (transient blips must
		// not blank the chat)
		if (requestedId === topicId && topic?.id !== requestedId) topic = null;
	} finally {
		if (requestedId === topicId) loading = false;
	}
}

// Only load topic initially, not on every state change
$effect(() => {
	const id = topicId; // the ONE tracked dependency (route param)
	untrack(() => void loadTopic(id));
});

async function refreshTopic() {
	try {
		const token = localStorage.getItem("token");
		const headers: Record<string, string> = {};
		if (token) headers["Authorization"] = `Bearer ${token}`;

		const res = await fetch(getApiUrl(`/topics/${topicId}`), { headers });
		if (res.ok) {
			topic = await res.json();
			console.log("✅ Topic refreshed after edit");
		}
	} catch (e: any) {
		console.error("Failed to refresh topic:", e);
	}
}

function getInitials(userId: string): string {
	return userId.slice(0, 2).toUpperCase();
}

// Description composer placeholder opens with WHERE you are: "Stream › Topic".
const descContext = $derived(streamTopicLabel(topic?.stream?.name, topic?.subject));
const descPlaceholder = $derived(
	descContext
		? `${descContext} — describe this topic: what it's for, context, links…`
		: "Describe this topic — what it's for, context, links…",
);

function getAvatarColor(userId: string): string {
	const colors = ["#6E56CF", "#FB923C", "#60A5FA", "#34D399", "#F87171"];
	const hash = userId.split("").reduce((a, b) => a + b.charCodeAt(0), 0);
	return colors[hash % colors.length];
}

function formatDateTime(dateStr: string): string {
	return new Date(dateStr).toLocaleDateString();
}
</script>

{#if loading}
  <div class="loading">Loading topic...</div>
{:else if topic}
  <div class="topic-page-container" style="view-transition-name: topic-content">
    <TopicHeader
      bind:this={topicHeaderRef}
      {topic}
      connected={true}
      viewers={presenceViewers}
      onToggleDetail={() => showDetailPanel = !showDetailPanel}
      showDetail={showDetailPanel}
    />

    <!-- F6: sprint doc dashboard renders inside the left column, below -->

  {#if showEditModal}
    <TopicEditModal
      topicId={topicId}
      isOpen={showEditModal}
      onClose={() => showEditModal = false}
      onSave={async () => {
        showEditModal = false;
        await refreshTopic();
      }}
    />
  {/if}

    <div class="topic-body">
      <div class="main-column">
        <!-- F6: sprint doc dashboard when this topic is a sprint hub doc -->
        <SprintDocDashboard {streamId} {topicId} topicType={topic?.topic_type ?? null} />

        <!-- Voice→task: summarize / action-items / convert on transcript docs -->
        {#if (topic.topic_type ?? "task") === "transcript"}
          <TranscriptActions
            {topicId}
            {streamId}
            onConverted={() => void refreshTopic()}
          />
        {/if}

        <div class="messages-container">
          <ChatBox
            {streamId}
            {topicId}
            {topic}
            topicActions={{
              due: () => topicHeaderRef?.openDueEditor(),
              updated: () => void refreshTopic(),
            }}
          />
        </div>
      </div>

      {#if showDetailPanel}
        <div class="detail-panel">
          <div class="panel-header">
            <h2>Task Details</h2>
          </div>

          <div class="panel-content">
            <div class="detail-section">
              <div class="detail-label">Progress</div>
              <div class="progress-wrapper">
                <div class="progress-bar">
                  <div class="progress-fill" style="width: {topic.progress || 0}%"></div>
                </div>
                <span class="progress-text">{topic.progress || 0}%</span>
              </div>
            </div>

            <div class="modal-divider"></div>

            <TopicRelations {topicId} />

            <div class="modal-divider"></div>

            <div class="detail-grid">
              <div class="detail-field">
                <div class="field-label">Priority</div>
                <div class="field-value">
                  {getPriorityEmoji(topic.priority)} {topic.priority || 'Normal'}
                </div>
              </div>
              
              <div class="detail-field">
                <div class="field-label">Status</div>
                <div class="field-value">
                  {getStatusEmoji(topic.status)} {topic.status || 'New'}
                </div>
              </div>

              {#if topic.assignee}
                <div class="detail-field">
                  <div class="field-label">Assignee</div>
                  <div class="field-value">
                    <span class="avatar-xs" style="background: {getAvatarColor(topic.assignee_id || '')}">
                      {getInitials(topic.assignee_id || 'user')}
                    </span>
                    {topic.assignee}
                  </div>
                </div>
              {/if}

              {#if topic.due_date}
                <div class="detail-field">
                  <div class="field-label">Due Date</div>
                  <div class="field-value">📅 {formatDateTime(topic.due_date)}</div>
                </div>
              {/if}
            </div>

            <div class="modal-divider"></div>

            <div class="detail-section">
              <div class="detail-label">
                Description
                {#if !editingDesc}
                  <button
                    class="desc-edit-btn"
                    onclick={startDescEdit}
                    title="Edit description"
                    aria-label="Edit description"
                  >✎</button>
                {/if}
              </div>
              {#if editingDesc}
                <DescriptionComposer
                  bind:value={descDraft}
                  bind:attachmentIds={descAttachmentIds}
                  rows={7}
                  disabled={savingDesc}
                  ariaLabel="Description"
                  placeholder={descPlaceholder}
                />
                <div class="desc-edit-actions">
                  <button class="desc-save" onclick={saveDescEdit} disabled={savingDesc}>
                    {savingDesc ? "Saving…" : "Save"}
                  </button>
                  <button class="desc-cancel" onclick={cancelDescEdit} disabled={savingDesc}>Cancel</button>
                </div>
              {:else if displayDesc}
                <!-- Hub-doc descriptions duplicate the live sprint dashboard
                     above — clamp them behind a Show more expander. -->
                <div
                  class="detail-text markdown-content md-gfm"
                  class:clamped={isLongDesc && !descExpanded}
                >{@html renderMarkdown(displayDesc)}</div>
                {#if isLongDesc}
                  <button class="desc-toggle" onclick={() => (descExpanded = !descExpanded)}>
                    {descExpanded ? "Show less" : "Show more"}
                  </button>
                {/if}
              {:else}
                <div class="detail-empty">No description yet — click ✎ to add one.</div>
              {/if}
            </div>

            {#if topic.acceptance_criteria}
              <div class="detail-section">
                <div class="detail-label">Acceptance Criteria</div>
                <div class="criteria-list">
                  {#each topic.acceptance_criteria as criterion}
                    <div class="criteria-item">
                      <span class="criteria-check {criterion.checked ? 'checked' : ''}">
                        {#if criterion.checked}✓{/if}
                      </span>
                      <span class="criteria-text">{criterion.text}</span>
                    </div>
                  {/each}
                </div>
              </div>
            {/if}

            {#if topic.tags && topic.tags.length > 0}
              <div class="detail-section">
                <div class="detail-label">Tags</div>
                <div class="tags-container">
                  {#each topic.tags as tag}
                    <span class="tag">{tag}</span>
                  {/each}
                </div>
              </div>
            {/if}
          </div>
        </div>
      {/if}
    </div>
  </div>
{:else}
  <div class="error">Topic not found</div>
{/if}

<style>
  .loading {
    text-align: center;
    padding: 40px;
    color: var(--text-tertiary);
  }

  .topic-page-container {
    display: flex;
    flex-direction: column;
    height: 100%;
    overflow: hidden;
  }

  .topic-header {
    background: var(--bg-surface);
    border-bottom: 1px solid var(--border-subtle);
    padding: 10px 20px;
    display: flex;
    align-items: center;
    gap: 14px;
    flex-shrink: 0;
  }

  .header-left {
    display: flex;
    align-items: center;
    gap: 10px;
    flex: 1;
    min-width: 0;
  }

  .back-link {
    font-size: 12px;
    font-weight: 500;
    color: var(--accent);
    text-decoration: none;
    white-space: nowrap;
  }

  .back-link:hover {
    text-decoration: underline;
  }

  .stream-badge {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 3px 10px;
    background: var(--bg-highlight);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    font-size: 11px;
    font-weight: 500;
    color: var(--text-secondary);
    text-decoration: none;
    white-space: nowrap;
    cursor: pointer;
    transition: all 0.15s ease;
    flex-shrink: 0;
  }

  .stream-badge:hover {
    background: var(--bg-elevated);
    border-color: var(--accent);
    color: var(--text-primary);
  }

  .stream-badge:active {
    transform: scale(0.97);
  }

  .stream-name {
    line-height: 1;
  }

  .topic-emojis-header {
    font-size: 14px;
    display: flex;
    flex-shrink: 0;
  }

  .emoji-priority,
  .emoji-progress,
  .emoji-status {
    display: inline-block;
    line-height: 1;
  }

  .topic-title {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-primary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    margin: 0;
  }

  .header-right {
    flex-shrink: 0;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  
  .edit-header-btn {
    background: transparent;
    border: 1px solid var(--border-default);
    color: var(--text-tertiary);
    font-size: 15px;
    cursor: pointer;
    padding: 6px 10px;
    border-radius: 6px;
    transition: all 0.15s;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    line-height: 1;
  }
  
  .edit-header-btn:hover {
    background: var(--bg-highlight);
    color: var(--text-primary);
    border-color: var(--accent);
  }
  
  .panel-toggle {
    background: transparent;
    border: 1px solid var(--border-default);
    border-radius: 4px;
    padding: 4px 8px;
    font-size: 12px;
    color: var(--text-secondary);
    cursor: pointer;
    transition: all 0.15s;
  }
  
  .panel-toggle:hover {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }

  .topic-body {
    flex: 1;
    display: flex;
    min-height: 0;
    overflow: hidden;
  }

  /* Left column: sprint dashboard stacked above the chat, detail panel
     spans the full body height on the right. */
  .main-column {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    min-height: 0;
    overflow: hidden;
  }

  .messages-container {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
  }

  .detail-panel {
    width: 380px;
    min-width: 380px;
    background: var(--bg-surface);
    border-left: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    flex-shrink: 0;
  }

  .panel-header {
    padding: 12px 16px;
    border-bottom: 1px solid var(--border-subtle);
  }

  .panel-header h2 {
    font-size: 12px;
    font-weight: 600;
    color: var(--text-primary);
    margin: 0;
  }

  .panel-content {
    flex: 1;
    overflow-y: auto;
    padding: 16px;
  }

  .detail-section {
    margin-bottom: 14px;
  }

  .detail-label {
    font-size: 10px;
    font-weight: 600;
    color: var(--text-tertiary);
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: 5px;
    display: flex;
    align-items: center;
    gap: 6px;
  }

  .detail-text {
    font-size: 11px;
    line-height: 1.5;
    color: var(--text-primary);
  }
  .detail-text.clamped {
    max-height: 68px; /* ~4 lines */
    overflow: hidden;
    mask-image: linear-gradient(to bottom, #000 65%, transparent 100%);
  }
  .desc-toggle {
    background: transparent;
    border: none;
    color: var(--accent);
    font-size: 10.5px;
    cursor: pointer;
    padding: 4px 0 0;
  }
  .desc-toggle:hover {
    text-decoration: underline;
  }
  .desc-edit-btn {
    background: transparent;
    border: none;
    color: var(--text-tertiary);
    cursor: pointer;
    font-size: 10px;
    padding: 1px 3px;
    border-radius: 3px;
    line-height: 1;
    opacity: 0.75;
    transition: all 0.15s;
  }
  .desc-edit-btn:hover {
    color: var(--accent);
    background: var(--bg-highlight);
    opacity: 1;
  }
  .desc-edit-actions {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-top: 6px;
  }
  .desc-save {
    background: var(--accent);
    border: none;
    color: #fff;
    font-size: 10.5px;
    font-weight: 600;
    padding: 4px 12px;
    border-radius: 5px;
    cursor: pointer;
  }
  .desc-save:hover:not(:disabled) {
    background: var(--accent-hover);
  }
  .desc-save:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
  .desc-cancel {
    background: transparent;
    border: none;
    color: var(--text-tertiary);
    font-size: 10.5px;
    cursor: pointer;
    padding: 4px 6px;
  }
  .desc-cancel:hover {
    color: var(--text-primary);
  }
  .detail-empty {
    font-size: 10.5px;
    color: var(--text-tertiary);
    font-style: italic;
  }

  :global(.markdown-content) {
    font-size: 11px;
    line-height: 1.6;
    color: var(--text-primary);
  }

  :global(.markdown-content h1),
  :global(.markdown-content h2),
  :global(.markdown-content h3),
  :global(.markdown-content h4),
  :global(.markdown-content h5),
  :global(.markdown-content h6) {
    font-size: 12px;
    font-weight: 600;
    margin-top: 12px;
    margin-bottom: 8px;
    color: var(--text-primary);
  }

  :global(.markdown-content h1) { font-size: 13px; }
  :global(.markdown-content h2) { font-size: 12.5px; }
  :global(.markdown-content h3) { font-size: 12px; }

  :global(.markdown-content p) {
    margin: 8px 0;
    font-size: 11px;
  }

  :global(.markdown-content ul),
  :global(.markdown-content ol) {
    margin: 8px 0;
    padding-left: 20px;
    font-size: 11px;
  }

  :global(.markdown-content li) {
    margin: 4px 0;
    font-size: 11px;
  }

  :global(.markdown-content code) {
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 10px;
    background: var(--bg-highlight);
    padding: 2px 6px;
    border-radius: 4px;
    color: var(--text-secondary);
  }

  :global(.markdown-content pre) {
    background: var(--bg-highlight);
    padding: 10px;
    border-radius: 6px;
    overflow-x: auto;
    margin: 10px 0;
  }

  :global(.markdown-content pre code) {
    background: none;
    padding: 0;
    font-size: 10px;
    line-height: 1.4;
  }

  :global(.markdown-content blockquote) {
    border-left: 3px solid var(--accent);
    padding-left: 12px;
    margin: 10px 0;
    color: var(--text-secondary);
    font-size: 11px;
    font-style: italic;
  }

  :global(.markdown-content table) {
    width: 100%;
    border-collapse: collapse;
    margin: 10px 0;
    font-size: 11px;
  }

  :global(.markdown-content th),
  :global(.markdown-content td) {
    border: 1px solid var(--border-subtle);
    padding: 6px 10px;
    text-align: left;
  }

  :global(.markdown-content th) {
    background: var(--bg-highlight);
    font-weight: 600;
  }

  :global(.markdown-content hr) {
    border: none;
    border-top: 1px solid var(--border-subtle);
    margin: 12px 0;
  }

  :global(.markdown-content a) {
    color: var(--accent);
    text-decoration: none;
  }

  :global(.markdown-content a:hover) {
    text-decoration: underline;
  }

  /* Task list styling for markdown */
  :global(.task-list) {
    margin: 8px 0;
  }

  :global(.task-list-item) {
    margin: 4px 0;
    font-size: 11px;
    display: flex;
    align-items: flex-start;
    gap: 8px;
  }

  :global(.task-checkbox) {
    width: 16px;
    height: 16px;
    margin-top: 2px;
    flex-shrink: 0;
  }

  .progress-wrapper {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .progress-bar {
    flex: 1;
    height: 3px;
    background: var(--bg-highlight);
    border-radius: 9999px;
    overflow: hidden;
  }

  .progress-fill {
    height: 100%;
    background: var(--status-completed);
    border-radius: 9999px;
    transition: width 0.3s;
  }

  .progress-text {
    font-size: 10px;
    color: var(--text-tertiary);
    min-width: 35px;
  }

  .detail-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
  }

  .detail-field {
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .field-value {
    font-size: 11.5px;
    color: var(--text-primary);
    display: flex;
    align-items: center;
    gap: 6px;
  }

  .criteria-list {
    display: flex;
    flex-direction: column;
    gap: 5px;
  }

  .criteria-item {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    font-size: 11.5px;
    color: var(--text-secondary);
  }

  .criteria-check {
    width: 16px;
    height: 16px;
    border: 1.5px solid var(--border-default);
    border-radius: 3px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 9.5px;
    margin-top: 1px;
    cursor: pointer;
    transition: all 0.15s;
    color: var(--bg-deep);
  }

  .criteria-check.checked {
    background: #34D399;
    border-color: #34D399;
    color: var(--bg-deep);
  }

  .tags-container {
    display: flex;
    flex-wrap: wrap;
    gap: 6px;
  }

  .tag {
    background: var(--bg-highlight);
    color: var(--text-tertiary);
    padding: 2px 8px;
    border-radius: 4px;
    font-size: 10px;
  }

  .modal-divider {
    height: 1px;
    background: var(--border-subtle);
    margin: 14px 0;
  }

  .avatar-xs {
    width: 16px;
    height: 16px;
    border-radius: 50%;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 7px;
    font-weight: 600;
    color: white;
    margin-right: 4px;
  }

  .error {
    text-align: center;
    padding: 40px;
    color: var(--status-blocked);
  }

  @media (max-width: 767px) {
    .topic-body { position: relative; }
    .detail-panel { position: absolute; inset: 0 0 0 auto; z-index: 20; width: min(380px, 100%); min-width: 0; }
    .panel-content { min-height: 0; padding: 12px; }
  }
</style>
