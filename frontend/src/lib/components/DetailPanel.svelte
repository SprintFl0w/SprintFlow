<script lang="ts">
import { onMount } from "svelte";
import { getApiUrl } from "$lib/api/config";
import { renderMarkdown } from "$lib/utils/markdown";
import { topicsApi } from "$lib/services/api";
import TopicAttachments from "./TopicAttachments.svelte";
import TopicEditModal from "./TopicEditModal.svelte";
import DescriptionComposer from "./DescriptionComposer.svelte";

interface Props {
	topicId: string | null;
	collapsed?: boolean;
}

import UserAvatar from "$lib/components/UserAvatar.svelte";

let { topicId, collapsed: initialCollapsed = false }: Props = $props();

let topic = $state<any>(null);
let loading = $state(false);
let showActivity = $state(true);
let collapsed = $state(initialCollapsed);
let showEditModal = $state(false);

async function loadTopic() {
	if (!topicId) {
		topic = null;
		return;
	}

	loading = true;
	try {
		const token = localStorage.getItem("token");
		const headers: Record<string, string> = {};
		if (token) headers["Authorization"] = `Bearer ${token}`;

		const res = await fetch(getApiUrl(`/topics/${topicId}`), { headers });
		if (res.ok) {
			topic = await res.json();
		}
	} catch (e) {
		console.error("Failed to load topic:", e);
	} finally {
		loading = false;
	}
}

function handleEdit() {
	showEditModal = true;
}

function handleCloseModal() {
	showEditModal = false;
}

function handleSaveTopic() {
	showEditModal = false;
	loadTopic(); // Reload to get updated data
}

// ── INLINE DESCRIPTION EDIT (2026-12 user spec) ──────────────────────
// The description renders as markdown; hovering reveals a pencil (top) →
// the CodeMirror editor. A changed draft shows a save icon on hover.
let descEditing = $state(false);
let descDraft = $state("");
let descSaving = $state(false);
const descDirty = $derived(descDraft !== ((topic?.description as string) ?? ""));

function startDescEdit() {
	descDraft = (topic?.description as string) ?? "";
	descEditing = true;
}

function cancelDescEdit() {
	descEditing = false;
	descDraft = "";
}

async function saveDesc() {
	if (!topicId || !descDirty || descSaving) return;
	descSaving = true;
	try {
		await topicsApi.updateDescription(topicId, descDraft.trim());
		topic = { ...topic, description: descDraft.trim() };
		descEditing = false;
		descDraft = "";
	} catch (e) {
		console.error("Failed to save description:", e);
	} finally {
		descSaving = false;
	}
}

onMount(() => {
	loadTopic();
});

$effect(() => {
	loadTopic();
});

function toggleCollapse() {
	collapsed = !collapsed;
}

function getStatusPillClass(status: string): string {
	const map: Record<string, string> = {
		new: "status-new",
		started: "status-in-progress",
		"in-progress": "status-in-progress",
		"checked-in": "status-checked-in",
		completed: "status-completed",
		blocked: "status-blocked",
		cancelled: "status-cancelled",
		deployed: "status-deployed",
	};
	return `pill-pill-status-${map[status] || "new"}`;
}

function getPriorityColor(priority: string): string {
	const map: Record<string, string> = {
		urgent: "var(--priority-urgent)",
		high: "var(--priority-high)",
		normal: "var(--priority-normal)",
		low: "var(--priority-low)",
		trivial: "var(--priority-trivial)",
	};
	return map[priority] || "var(--priority-normal)";
}

function formatDateTime(dateStr: string | null): string {
	if (!dateStr) return "Not set";
	return new Date(dateStr).toLocaleString();
}

/** avatar_url off a User-object assignee/reporter (string ids have none) */
function userAvatar(person: any): string | null {
	return person && typeof person === "object" ? person.avatar_url ?? null : null;
}
</script>

{#if !topicId}
  <div class="no-selection">
    <div class="no-selection-icon">📋</div>
    <p class="text-secondary">Select a topic to view details</p>
  </div>
{:else if loading}
  <div class="loading">
    <div class="loading-text">Loading...</div>
  </div>
{:else if topic}
  <div class="detail-panel" class:collapsed={collapsed}>
    <!-- Collapse Toggle Button -->
    <button class="collapse-toggle" onclick={toggleCollapse} aria-label={collapsed ? 'Expand panel' : 'Collapse panel'}>
      {collapsed ? '◀' : '▶'}
    </button>

    {#if !collapsed}
      <!-- Header -->
      <div class="detail-header">
        <div class="topic-emojis-header">
          {@html topic.subject.split(' ').slice(0, 3).join('')}
        </div>
        <div class="header-row">
          <h2 class="detail-title">{topic.subject}</h2>
          <button class="edit-btn" onclick={handleEdit} aria-label="Edit topic">
            <span class="edit-icon">✏️</span>
            Edit
          </button>
        </div>
        <div class="detail-id mono">{topic.id?.slice(0, 8)}</div>
      </div>

      <div class="detail-divider"></div>

      <!-- Description — markdown preview · hover pencil edits inline
           (attachments ride the markdown body via the composer) -->
      <div class="detail-section desc-section">
        <div class="detail-section-title">Description</div>
        {#if descEditing}
          <DescriptionComposer
            bind:value={descDraft}
            topicId={topicId}
            rows={4}
            disabled={descSaving}
            advanced
            ariaLabel="Topic description"
            placeholder="Describe this task — markdown supported"
          />
          <div class="desc-hoverbar" class:visible={descDirty && !descSaving}>
            <button
              class="desc-hover-icon"
              class:dirty={descDirty && !descSaving}
              disabled={descSaving || !descDirty}
              onclick={saveDesc}
              title={descSaving ? "Saving…" : "Save description"}
              aria-label="Save description"
            >
              <i class="ph {descSaving ? 'ph-spinner-gap' : 'ph-floppy-disk'}"></i>
            </button>
          </div>
          <div class="desc-inline-actions">
            <button class="desc-btn primary" disabled={descSaving || !descDirty} onclick={saveDesc}>
              {descSaving ? "Saving…" : "Save"}
            </button>
            <button class="desc-btn" onclick={cancelDescEdit}>Cancel</button>
          </div>
        {:else if topic.description}
          <div class="desc-preview-wrap">
            <div class="description-content md-gfm">{@html renderMarkdown(topic.description)}</div>
            <div class="desc-hoverbar">
              <button class="desc-hover-icon" onclick={startDescEdit} title="Edit description" aria-label="Edit description">
                <i class="ph ph-pencil-simple"></i>
              </button>
            </div>
          </div>
        {:else}
          <button class="desc-btn add-desc" onclick={startDescEdit}>＋ Write a description</button>
        {/if}
      </div>

      <!-- Status & Priority -->
      <div class="detail-section">
        <div class="detail-section-title">Status & Priority</div>
        <div class="detail-grid">
          <div class="detail-field">
            <div class="detail-field-label">Status</div>
            <span class={getStatusPillClass(topic.status)}>
              {topic.status?.replace('-', ' ')}
            </span>
          </div>
          <div class="detail-field">
            <div class="detail-field-label">Priority</div>
            <span class="pill" style="color: {getPriorityColor(topic.priority)}">
              {topic.priority || 'Not set'}
            </span>
          </div>
        </div>
      </div>

      <!-- Progress -->
      <div class="detail-section">
        <div class="detail-section-title">Progress</div>
        <div class="progress-container">
          <div class="progress-bar">
            <div class="progress-fill" style="width: {topic.progress || 0}%"></div>
          </div>
          <span class="progress-text">{topic.progress || 0}%</span>
        </div>
      </div>

      <!-- Assignee -->
      <div class="detail-section">
        <div class="detail-section-title">Assignee</div>
        <div class="detail-field-value">
          {#if topic.assignee}
            <UserAvatar name={topic.assignee.name || 'User'} avatarUrl={userAvatar(topic.assignee)} size={22} colorKey={topic.assignee.id ?? topic.assignee_id} profileUser={{ id: topic.assignee.id ?? topic.assignee_id, name: topic.assignee.name, avatar_url: userAvatar(topic.assignee) }} />
            <span>{topic.assignee.name || 'User'}</span>
          {:else}
            <span class="text-muted">Unassigned</span>
          {/if}
        </div>
      </div>

      <!-- Due Date -->
      <div class="detail-section">
        <div class="detail-section-title">Due Date</div>
        <div class="detail-field-value">
          <span class="{topic.due_date ? '' : 'text-muted'}">{topic.due_date ? formatDateTime(topic.due_date) : 'Not set'}</span>
        </div>
      </div>

      <!-- Created Date -->
      <div class="detail-section">
        <div class="detail-section-title">Created</div>
        <div class="detail-field-value">
          <span>{formatDateTime(topic.created_at)}</span>
        </div>
      </div>

      <!-- Updated Date -->
      <div class="detail-section">
        <div class="detail-section-title">Updated</div>
        <div class="detail-field-value">
          <span>{formatDateTime(topic.updated_at)}</span>
        </div>
      </div>

      <!-- Tags -->
      <div class="detail-section">
        <div class="detail-section-title">Tags</div>
        <div class="detail-tags">
          {#if topic.tags && topic.tags.length > 0}
            {#each topic.tags as tag}
              <span class="tag tag-accent">{tag}</span>
            {/each}
          {:else}
            <span class="text-muted">No tags</span>
          {/if}
        </div>
      </div>

      <!-- Attachments — the task's OWN files (shared component, also on
           the topic page's Task Details panel). -->
      <div class="detail-section">
        <TopicAttachments {topicId} />
      </div>

      <!-- Stream -->
      {#if topic.stream}
        <div class="detail-section">
          <div class="detail-section-title">Stream</div>
          <div class="detail-field-value">
            <span>{topic.stream.name || topic.stream}</span>
          </div>
        </div>
      {/if}

      <!-- Activity -->
      {#if showActivity}
        <div class="detail-divider"></div>
        <div class="detail-section">
          <div class="detail-section-title">Activity</div>
          <div class="activity-list">
            <div class="activity-item">
              <div class="activity-avatar" style="background: var(--accent)">U</div>
              <div class="activity-content">
                <div class="activity-text"><strong>Created</strong> this topic</div>
                <div class="activity-time">{formatDateTime(topic.created_at)}</div>
              </div>
            </div>
            <div class="activity-item">
              <div class="activity-avatar" style="background: var(--accent)">U</div>
              <div class="activity-content">
                <div class="activity-text"><strong>Status changed</strong> to {topic.status}</div>
                <div class="activity-time">{formatDateTime(topic.updated_at)}</div>
              </div>
            </div>
          </div>
        </div>
      {/if}
    {/if}
  </div>
  {:else}
    <div class="error">
      <div class="error-icon ph ph-warning"></div>
      <p class="text-secondary">Failed to load topic</p>
    </div>
  {/if}

  <!-- Edit Modal -->
  {#if showEditModal && topicId}
    <TopicEditModal
      topicId={topicId}
      isOpen={showEditModal}
      onClose={handleCloseModal}
      onSave={handleSaveTopic}
    />
  {/if}

<style>
  .detail-panel {
    display: flex;
    flex-direction: column;
    height: 100%;
    overflow-y: auto;
    transition: width 0.3s ease;
    position: relative;
  }

  .detail-panel.collapsed {
    width: 48px;
    overflow: hidden;
  }

  .collapse-toggle {
    position: absolute;
    top: 8px;
    right: 8px;
    background: var(--bg-elevated);
    border: 1px solid var(--border-default);
    color: var(--text-tertiary);
    font-size: 11px;
    padding: 4px 8px;
    border-radius: 4px;
    cursor: pointer;
    z-index: 10;
    transition: all 0.15s;
  }

  .collapse-toggle:hover {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }

  .no-selection, .loading, .error {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    height: 100%;
    text-align: center;
    color: var(--text-tertiary);
    padding: var(--xl);
  }

  .no-selection-icon, .error-icon {
    font-size: 31px;
    margin-bottom: var(--md);
  }

  .loading-text, .error-message {
    font-size: var(--text-body-sm);
  }

  .detail-header {
    padding: var(--lg);
    padding-bottom: 0;
  }

  .topic-emojis-header {
    margin-bottom: var(--xs);
  }

  .header-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: var(--sm);
  }

  .detail-title {
    font-size: var(--text-h2);
    font-weight: var(--font-semibold);
    color: var(--text-primary);
    margin-bottom: var(--xxs);
    line-height: 1.3;
    flex: 1;
  }

  .edit-btn {
    display: flex;
    align-items: center;
    gap: 4px;
    background: var(--bg-highlight);
    border: 1px solid var(--border-subtle);
    color: var(--text-secondary);
    font-size: 11px;
    font-weight: 600;
    padding: 6px 12px;
    border-radius: 6px;
    cursor: pointer;
    transition: all 0.15s;
  }

  .edit-btn:hover {
    background: var(--accent);
    color: var(--text-primary);
    border-color: var(--accent);
  }

  .edit-icon {
    font-size: 13px;
  }

  .detail-id {
    font-size: var(--text-label-sm);
    color: var(--accent);
    font-weight: var(--font-semibold);
  }

  .detail-divider {
    height: 1px;
    background: var(--border-subtle);
    margin: 0 var(--lg) var(--lg);
  }

  .detail-section {
    padding: 0 var(--lg);
    margin-bottom: var(--lg);
  }

  .detail-section-title {
    font-size: var(--text-label-sm);
    font-weight: var(--font-semibold);
    color: var(--text-tertiary);
    text-transform: uppercase;
    letter-spacing: 0.05em;
    margin-bottom: var(--sm);
  }

  .detail-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: var(--md);
  }

  .detail-field {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .detail-field-label {
    font-size: 9.5px;
    color: var(--text-tertiary);
    font-weight: var(--font-semibold);
  }

  .detail-field-value {
    font-size: var(--text-body-sm);
    color: var(--text-primary);
    display: flex;
    align-items: center;
    gap: var(--xs);
  }

  .text-muted {
    color: var(--text-tertiary);
    font-style: italic;
  }

  .detail-tags {
    display: flex;
    flex-wrap: wrap;
    gap: var(--xs);
  }

  .tag {
    background: var(--tag-bg);
    color: var(--text-secondary);
    font-size: var(--text-label-sm);
    font-weight: 500;
    border-radius: var(--rounded-full);
    padding: 2px 8px;
    display: inline-flex;
    align-items: center;
    gap: 2px;
  }

  .tag-accent {
    background: var(--tag-bg-accent);
    color: var(--tag-text-accent);
  }

  .progress-container {
    display: flex;
    align-items: center;
    gap: var(--md);
  }

  .progress-bar {
    flex: 1;
    height: 4px;
    background: var(--bg-highlight);
    border-radius: var(--rounded-full);
    overflow: hidden;
  }

  .progress-fill {
    height: 100%;
    background: var(--status-in-progress);
    border-radius: var(--rounded-full);
    transition: width 0.3s ease;
  }

  .progress-text {
    font-size: var(--text-body-sm);
    color: var(--text-secondary);
    min-width: 40px;
  }

  .activity-list {
    display: flex;
    flex-direction: column;
    gap: var(--sm);
  }

  .activity-item {
    display: flex;
    gap: var(--sm);
    padding: var(--sm) 0;
  }

  .activity-avatar {
    width: 20px;
    height: 20px;
    border-radius: var(--rounded-full);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 8px;
    font-weight: var(--font-semibold);
    color: white;
    flex-shrink: 0;
  }

  .activity-content {
    flex: 1;
    min-width: 0;
  }

  .activity-text {
    color: var(--text-secondary);
    line-height: 1.4;
    font-size: var(--text-body-sm);
  }

  .activity-text strong {
    color: var(--text-primary);
    font-weight: var(--font-medium);
  }

  .activity-time {
    color: var(--text-tertiary);
    font-size: 9.5px;
    margin-top: 2px;
  }

  .description-content {
    font-size: var(--text-body-sm);
    color: var(--text-secondary);
    line-height: 1.6;
  }

  /* ── inline description edit chrome (2026-12) ── */
  .desc-section {
    position: relative;
  }
  .desc-preview-wrap {
    position: relative;
  }
  .desc-hoverbar {
    position: absolute;
    top: -2px;
    right: 0;
    display: flex;
    gap: 4px;
    opacity: 0;
    pointer-events: none;
    transition: opacity 0.12s ease;
    z-index: 2;
  }
  .desc-preview-wrap:hover .desc-hoverbar,
  .desc-section:has(.desc-inline-actions) .desc-hoverbar.visible {
    opacity: 1;
    pointer-events: auto;
  }
  .desc-hover-icon {
    background: var(--bg-elevated);
    border: 1px solid var(--border-default);
    border-radius: 5px;
    color: var(--text-secondary);
    font-size: 12px;
    line-height: 1;
    padding: 4px 6px;
    cursor: pointer;
    display: flex;
    align-items: center;
  }
  .desc-hover-icon:hover {
    color: var(--text-primary);
    border-color: var(--accent);
  }
  .desc-hover-icon.dirty {
    color: var(--accent);
    border-color: var(--accent);
  }
  .desc-hover-icon:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }
  .desc-inline-actions {
    display: flex;
    gap: 8px;
    margin-top: 8px;
  }
  .desc-btn {
    background: var(--bg-elevated);
    border: 1px solid var(--border-default);
    border-radius: 5px;
    color: var(--text-secondary);
    font-size: 11px;
    padding: 4px 12px;
    cursor: pointer;
  }
  .desc-btn:hover {
    color: var(--text-primary);
    border-color: var(--accent);
  }
  .desc-btn.primary {
    background: var(--accent);
    border-color: var(--accent);
    color: #fff;
    font-weight: 600;
  }
  .desc-btn.add-desc {
    border-style: dashed;
  }
  @media (max-width: 767px) {
    .desc-hoverbar { opacity: 1; pointer-events: auto; }
    .desc-hover-icon {
      min-width: var(--tap-min, 40px);
      min-height: var(--tap-min, 40px);
      justify-content: center;
    }
    .desc-btn { min-height: var(--tap-min, 40px); }
  }

  .description-content :global(.task-list-item) {
    list-style: none;
  }

  .description-content :global(pre) {
    background: var(--bg-highlight);
    border-radius: var(--rounded-md);
    padding: var(--sm) var(--md);
    overflow-x: auto;
    font-size: var(--text-body-sm);
  }

  .description-content :global(code) {
    font-family: var(--font-mono);
    font-size: var(--text-body-sm);
  }

  .description-content :global(blockquote) {
    border-left: 3px solid var(--border-subtle);
    padding-left: var(--md);
    margin-left: 0;
    color: var(--text-tertiary);
  }

  .description-content :global(img) {
    max-width: 100%;
    border-radius: var(--rounded-md);
  }

  .description-content :global(h1),
  .description-content :global(h2),
  .description-content :global(h3) {
    color: var(--text-primary);
    font-weight: var(--font-semibold);
    margin-top: var(--md);
    margin-bottom: var(--xs);
  }

  .description-content :global(ul:not(.task-list)),
  .description-content :global(ol) {
    padding-left: var(--lg);
    margin: var(--sm) 0;
  }

  .description-content :global(li) {
    margin-bottom: var(--xxs);
  }
</style>
