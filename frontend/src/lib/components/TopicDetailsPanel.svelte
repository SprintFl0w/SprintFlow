<script lang="ts">
import { getApiUrl } from "$lib/api/config";
import { topicsApi } from "$lib/services/api";
import { wsService } from "$lib/services/websocket";
import TopicRelations from "$lib/components/TopicRelations.svelte";
import TopicAttachments from "$lib/components/TopicAttachments.svelte";
import { renderMarkdown } from "$lib/utils/markdown";
import { viewport } from "$lib/utils/viewport.svelte";
import { normalizeProgress, normalizeStatus, PRIORITY_META, PROGRESS_META, STATUS_META } from "$lib/utils/emoji-utils";
import { dtProgressPercent } from "$lib/components/panel/userlist-helpers";
import DescriptionComposer from "$lib/components/DescriptionComposer.svelte";
import type { Topic } from "$lib/types";

interface Props {
	topicId: string;
	onClose: () => void;
}

let { topicId, onClose }: Props = $props();

let topic = $state<Topic | null>(null);
let activities = $state<any[]>([]);
let loading = $state(true);
const progressMeta = $derived(topic ? PROGRESS_META[normalizeProgress(topic.progress)] : undefined);
const statusMeta = $derived(topic ? STATUS_META[normalizeStatus(topic.status)] : undefined);
const priorityMeta = $derived(topic ? PRIORITY_META[topic.priority] : undefined);

$effect(() => {
	loadTopic();
	loadActivities();
});

async function loadTopic() {
	try {
		// Cached service call (perf 2026-10): dedupes against the topic page
		// and the layout's access probe — the panel reopens from its persisted
		// pref at boot, where this used to be a third raw GET /topics/{id}.
		topic = await topicsApi.getById(topicId);
	} catch (e) {
		console.error("Failed to load topic:", e);
	} finally {
		loading = false;
	}
}

async function loadActivities() {
	try {
		const token = localStorage.getItem("token");
		const headers: Record<string, string> = {};
		if (token) headers["Authorization"] = `Bearer ${token}`;

		const res = await fetch(getApiUrl(`/activities/topics/${topicId}`), {
			headers,
		});
		if (res.ok) {
			activities = await res.json();
		}
	} catch (e) {
		console.error("Failed to load activities:", e);
	}
}

function getStatusColor(status: string): string {
	const colors: Record<string, string> = {
		new: "#FBBF24",
		in_progress: "#FB923C",
		checked_in: "#60A5FA",
		completed: "#34D399",
		blocked: "#F87171",
	};
	return colors[status] || "#8B8FA3";
}

function getPriorityColor(priority: string): string {
	// Same palette as PRIORITY_META (emoji circle colors) — see emoji-utils.
	const colors: Record<string, string> = {
		urgent: "#F44336",
		high: "#FFCC32",
		normal: "#1976D2",
		low: "#7CB342",
		trivial: "#E0E0E0",
	};
	return colors[priority] || "#8B8FA3";
}

function getActivityIcon(activityType: string): string {
	const icons: Record<string, string> = {
		field_update: "✎",
		status_changed: "🔄",
		created: "✨",
		comment: "💬",
		assigned: "🙋",
	};
	return icons[activityType] || "•";
}

function formatActivityText(activity: any): string {
	const field = activity.field_changed || activity.activity_type;
	const prettyField = String(field).replace(/_/g, " ");
	if (activity.old_value != null || activity.new_value != null) {
		return `${prettyField}: ${activity.old_value ?? "—"} → ${activity.new_value ?? "—"}`;
	}
	return prettyField;
}

// ── INLINE DESCRIPTION EDIT (2026-12 user spec) ──────────────────────
// Markdown preview · hover pencil (top) → CodeMirror editor · changed
// draft shows a save icon on hover. Attachments ride the markdown body.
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
		topic = { ...(topic as Topic), description: descDraft.trim() };
		descEditing = false;
		descDraft = "";
	} catch (e) {
		console.error("Failed to save description:", e);
	} finally {
		descSaving = false;
	}
}
</script>

<!-- Off-canvas band (≤1024px): the panel is a right-hand overlay drawer —
     the dim backdrop tap closes it. Desktop (≥1025px) keeps the docked
     380px column. -->
{#if viewport.isOverlayChrome}
  <button class="drawer-backdrop" aria-label="Close panel" onclick={onClose}></button>
{/if}
<div class="topic-details-panel">
  <div class="panel-header">
    <h2>Task Details</h2>
    <button class="close-btn" onclick={onClose} aria-label="Close panel">
      ✕
    </button>
  </div>

  {#if loading}
    <div class="loading">Loading...</div>
  {:else if topic}
    <div class="topic-info">
      <div class="topic-subject">{topic.subject}</div>
      
      <div class="topic-meta-section">
        <div class="meta-row">
          <span class="meta-label">Status:</span>
          <span class="meta-value" style="color: {statusMeta?.color || getStatusColor(topic.status)}">
            {statusMeta?.label || topic.status || 'Not set'}
          </span>
        </div>
        
        <div class="meta-row">
          <span class="meta-label">Priority:</span>
          <span class="meta-value" style="color: {priorityMeta?.color || getPriorityColor(topic.priority)}">
            {priorityMeta?.label || topic.priority || 'Not set'}
          </span>
        </div>
        
        <div class="meta-row">
          <span class="meta-label">Progress:</span>
          <div class="progress-bar" aria-hidden="true"><div class="progress-fill" style="width: {dtProgressPercent(topic)}%"></div></div>
          <span class="meta-value">{progressMeta ? `${progressMeta.emoji} ${progressMeta.label}` : topic.progress || 'Not set'}</span>
        </div>
        
        <div class="meta-row">
          <span class="meta-label">Assignee:</span>
          <span class="meta-value">{typeof topic.assignee === 'string' ? topic.assignee : topic.assignee?.name || topic.assignee?.email || 'Unassigned'}</span>
        </div>
        
        <div class="meta-row">
          <span class="meta-label">Due Date:</span>
          <span class="meta-value">{topic.due_date ? new Date(topic.due_date).toLocaleDateString() : 'Not set'}</span>
        </div>
        
        {#if topic.stream}
        <div class="meta-row">
          <span class="meta-label">Stream:</span>
          <span class="meta-value">{topic.stream.name}</span>
        </div>
        {/if}
        
        {#if topic.tags && topic.tags.length > 0}
        <div class="meta-row">
          <span class="meta-label">Tags:</span>
          <div class="tags-container">
            {#each topic.tags as tag}
              <span class="tag">{tag}</span>
            {/each}
          </div>
        </div>
        {:else}
        <div class="meta-row">
          <span class="meta-label">Tags:</span>
          <span class="meta-value text-muted">No tags</span>
        </div>
        {/if}
        
        {#if topic.reporter}
        <div class="meta-row">
          <span class="meta-label">Reporter:</span>
          <span class="meta-value">{typeof topic.reporter === "string" ? topic.reporter : topic.reporter.name || topic.reporter.email}</span>
        </div>
        {/if}
        
        <div class="meta-row">
          <span class="meta-label">Created:</span>
          <span class="meta-value">{new Date(topic.created_at).toLocaleString()}</span>
        </div>
        
        <div class="meta-row">
          <span class="meta-label">Updated:</span>
          <span class="meta-value">{new Date(topic.updated_at).toLocaleString()}</span>
        </div>
      </div>
      
      <!-- Description — markdown preview · hover pencil edits inline -->
      <div class="description-section desc-editable">
        <h3>Description</h3>
        {#if descEditing}
          <DescriptionComposer
            bind:value={descDraft}
            {topicId}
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
          <!-- GFM markdown, same renderer as the chat/topic surfaces -->
          <div class="desc-preview-wrap">
            <div class="description-content md-gfm">
              <!-- eslint-disable-next-line svelte/no-at-html-tags -- markdown is rendered with escaping -->
              {@html renderMarkdown(topic.description)}
            </div>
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

      <!-- The task's OWN files — bind to topic_id, not the thread -->
      <TopicAttachments {topicId} />

      <TopicRelations {topicId} />

    {#if activities.length > 0}
    <div class="activities-section">
      <h3>Activity History</h3>
      <div class="activities-list">
        {#each activities as activity}
        <div class="activity-item">
          <div class="activity-icon">{getActivityIcon(activity.activity_type)}</div>
          <div class="activity-content">
            <div class="activity-text">{formatActivityText(activity)}</div>
            <div class="activity-time">{new Date(activity.created_at).toLocaleString()}</div>
          </div>
        </div>
        {/each}
      </div>
    </div>
    {/if}
    </div>
  {:else}
    <div class="error">Topic not found</div>
  {/if}
</div>

<style>
  .topic-details-panel {
    width: 380px;
    min-width: 380px;
    background: var(--bg-surface);
    border-left: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    height: 100%;
    overflow: hidden;
  }

  .panel-header {
    padding: 16px 20px;
    border-bottom: 1px solid var(--border-subtle);
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  .panel-header h2 {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-tertiary);
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin: 0;
  }

  .close-btn {
    background: none;
    border: none;
    color: var(--text-tertiary);
    font-size: 17px;
    cursor: pointer;
    padding: 4px 8px;
    border-radius: 4px;
    transition: background 0.15s;
  }

  .close-btn:hover {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }

  .loading {
    padding: 40px;
    text-align: center;
    color: var(--text-tertiary);
  }

  .topic-info {
    flex: 1;
    overflow-y: auto;
    padding: 20px;
  }

  .topic-subject {
    font-size: 17px;
    font-weight: 600;
    color: var(--text-primary);
    margin-bottom: 20px;
    line-height: 1.4;
  }

  .topic-meta-section {
    margin-bottom: 24px;
  }

  .meta-row {
    display: flex;
    align-items: center;
    gap: 12px;
    margin-bottom: 12px;
    font-size: 12px;
  }

  .meta-label {
    color: var(--text-tertiary);
    font-weight: 500;
    min-width: 80px;
  }

  .meta-value {
    color: var(--text-secondary);
    flex: 1;
  }
  
  .text-muted {
    color: var(--text-tertiary);
    font-style: italic;
  }
  
  .tags-container {
    display: flex;
    gap: 6px;
    flex-wrap: wrap;
    flex: 1;
  }
  
  .tag {
    background: var(--tag-bg);
    color: var(--text-secondary);
    padding: 2px 8px;
    border-radius: var(--rounded-full);
    font-size: 10px;
    font-weight: 500;
  }

  .progress-bar { flex: 1; height: 6px; background: var(--bg-highlight); border-radius: 3px; overflow: hidden; }
  .progress-fill { height: 100%; background: var(--accent); transition: width 0.3s; }

  .description-section {
    margin-bottom: 24px;
  }

  /* ── inline description edit chrome (2026-12) ── */
  .desc-editable {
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
  .desc-editable:has(.desc-inline-actions) .desc-hoverbar.visible {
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

  .description-section h3 {
    font-size: 11px;
    font-weight: 600;
    color: var(--text-tertiary);
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 12px;
  }

  .description-content {
    font-size: 12px;
    color: var(--text-secondary);
    line-height: 1.6;
  }

  .relations-section {
    margin-top: 18px;
    padding-top: 12px;
    border-top: 1px solid var(--border-subtle);
  }
  .relations-section h3 {
    font-size: 12px;
    font-weight: 600;
    color: var(--text-secondary);
    margin: 0 0 8px;
  }
  .relations-empty {
    font-size: 11.5px;
    color: var(--text-tertiary);
    margin: 0 0 8px;
  }
  .relation-row {
    display: flex;
    align-items: center;
    gap: 8px;
    font-size: 12px;
    padding: 5px 0;
  }
  .relation-badge {
    font-size: 10px;
    font-weight: 700;
    border-radius: 4px;
    padding: 1px 6px;
    flex-shrink: 0;
  }
  .relation-badge.out {
    background: var(--accent-dim, rgba(110, 86, 207, 0.15));
    color: var(--accent);
    border: 1px solid var(--accent);
  }
  .relation-badge.in {
    background: var(--bg-highlight);
    color: var(--text-secondary);
    border: 1px solid var(--border-default);
  }
  .relation-badge.in.danger {
    color: var(--status-blocked, #f43f5e);
    border-color: var(--status-blocked, #f43f5e);
    background: rgba(244, 63, 94, 0.08);
  }
  .relation-subject {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    color: var(--text-primary);
    min-width: 0;
    flex: 1;
  }
  .relation-status {
    font-size: 10px;
    color: var(--text-tertiary);
    flex-shrink: 0;
  }
  .relation-remove {
    background: transparent;
    border: none;
    color: var(--text-tertiary);
    cursor: pointer;
    font-size: 11px;
    padding: 2px 5px;
    border-radius: 4px;
    flex-shrink: 0;
  }
  .relation-remove:hover:not(:disabled) {
    color: var(--status-blocked, #f43f5e);
    background: rgba(244, 63, 94, 0.08);
  }
  .relation-add-btn {
    margin-top: 6px;
    background: transparent;
    border: 1px dashed var(--border-default);
    border-radius: 6px;
    color: var(--text-secondary);
    font-size: 11.5px;
    padding: 5px 10px;
    cursor: pointer;
  }
  .relation-add-btn:hover {
    border-color: var(--accent);
    color: var(--accent);
  }
  .relation-add-form {
    margin-top: 8px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .relation-choice {
    display: flex;
    gap: 4px;
    flex-wrap: wrap;
  }
  .choice-btn {
    background: transparent;
    border: 1px solid var(--border-subtle);
    border-radius: 999px;
    color: var(--text-secondary);
    font-size: 10.5px;
    padding: 3px 9px;
    cursor: pointer;
  }
  .choice-btn.active {
    border-color: var(--accent);
    color: var(--accent);
    background: var(--accent-dim, rgba(110, 86, 207, 0.12));
  }
  .relation-search {
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    color: var(--text-primary);
    font-size: 12px;
    padding: 6px 9px;
    outline: none;
  }
  .relation-search:focus {
    border-color: var(--accent);
  }
  .relation-result {
    display: flex;
    align-items: center;
    gap: 8px;
    background: var(--bg-surface);
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
    color: var(--text-primary);
    font-size: 12px;
    padding: 6px 9px;
    cursor: pointer;
    text-align: left;
  }
  .relation-result:hover:not(:disabled) {
    border-color: var(--accent);
  }
  .relation-result:disabled {
    opacity: 0.6;
    cursor: default;
  }
  .relation-form-actions {
    display: flex;
    justify-content: flex-end;
  }
  .relation-cancel {
    background: transparent;
    border: none;
    color: var(--text-tertiary);
    font-size: 11px;
    cursor: pointer;
  }
  .relation-cancel:hover {
    color: var(--text-primary);
  }
  .relation-error {
    font-size: 11px;
    color: var(--status-blocked, #f43f5e);
    margin: 6px 0 0;
  }

  .activities-section {
    border-top: 1px solid var(--border-subtle);
    padding-top: 20px;
  }

  .activities-section h3 {
    font-size: 11px;
    font-weight: 600;
    color: var(--text-tertiary);
    text-transform: uppercase;
    letter-spacing: 0.06em;
    margin-bottom: 16px;
  }

  .activities-list {
    display: flex;
    flex-direction: column;
    gap: 12px;
  }

  .activity-item {
    display: flex;
    gap: 12px;
    font-size: 11px;
  }

  .activity-icon {
    font-size: 15px;
    width: 24px;
    text-align: center;
  }

  .activity-content {
    flex: 1;
  }

  .activity-text {
    color: var(--text-secondary);
    margin-bottom: 4px;
  }

  .activity-time {
    font-size: 9.5px;
    color: var(--text-tertiary);
  }

  .error {
    padding: 40px;
    text-align: center;
    color: var(--status-blocked);
  }

  /* ── Mobile (≤767px): RIGHT-HAND OVERLAY DRAWER ──────────────────────
     Out of the shell's flex row (position: fixed) so the chat stays
     full-width; slides in from the right over a dim backdrop (tap =
     close). Desktop keeps the docked 380px column. */
  .drawer-backdrop {
    display: none;
  }

  @media (max-width: 1024px) {
    .drawer-backdrop {
      display: block;
      position: fixed;
      inset: 0;
      z-index: 499;
      border: none;
      padding: 0;
      background: rgba(0, 0, 0, 0.55);
      animation: tdp-backdrop-in 0.25s ease-out;
      cursor: pointer;
    }

    @keyframes tdp-backdrop-in {
      from { opacity: 0; }
      to { opacity: 1; }
    }

    .topic-details-panel {
      position: fixed;
      top: 0;
      bottom: 0;
      right: 0;
      width: min(88vw, 360px);
      min-width: 0;
      height: 100dvh;
      z-index: 500;
      box-shadow: -16px 0 40px rgba(0, 0, 0, 0.55);
      padding-top: var(--safe-top, 0px);
      padding-bottom: var(--safe-bottom, 0px);
    }

    .panel-header {
      padding: 6px 8px 6px 16px;
    }

    .panel-header h2 {
      font-size: 12px;
    }

    .close-btn {
      width: var(--tap-min, 40px);
      height: var(--tap-min, 40px);
      font-size: 17px;
    }

    .topic-info { padding: 16px; }
    .topic-subject { font-size: 16px; margin-bottom: 14px; }
    .meta-row { font-size: 13px; }
    .meta-label { min-width: 72px; }
    .meta-value { min-width: 0; overflow-wrap: anywhere; }
    .progress-bar { flex: 0 0 44px; }
    .description-content { font-size: 14px; }
    .relation-search { min-height: 40px; font-size: 16px; }
    .choice-btn, .relation-result { min-height: 36px; }
    .activities-section { padding-top: 14px; }
    .activity-item { font-size: 12px; }
  }

  @media (min-width: 1025px) {
    /* Belt + suspenders: the backdrop only mounts in the off-canvas band. */
    .drawer-backdrop { display: none !important; }
  }
</style>
