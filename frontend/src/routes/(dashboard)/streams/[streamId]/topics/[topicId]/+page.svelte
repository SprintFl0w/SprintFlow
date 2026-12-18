<script lang="ts">
import { page } from "$app/stores";
import { untrack } from "svelte";
import { getApiUrl } from "$lib/api/config";
import ChatBox from "$lib/components/ChatBox.svelte";
import TranscriptActions from "$lib/components/TranscriptActions.svelte";
import SprintDocDashboard from "$lib/components/SprintDocDashboard.svelte";
import TopicEditModal from "$lib/components/TopicEditModal.svelte";
import TopicHeader from "$lib/components/TopicHeader.svelte";
import { topicsApi } from "$lib/services/api";
import { wsService } from "$lib/services/websocket";
import { topicListStore } from "$lib/stores/topic-list-store";
import type { Topic } from "$lib/types";

let topic = $state<Topic | null>(null);
let loading = $state(true);
// TopicHeader handle — keyboard `d` (due editor) reaches it through here.
let topicHeaderRef: { openDueEditor(): void } | null = $state(null);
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
      onToggleDetail={() => document.dispatchEvent(new CustomEvent("toggle-detail-panel"))}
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

  /* The topic's detail panel lives at the DASHBOARD LAYOUT level now
     (shared DetailPanel — the same one the board's card-click shows).
     The chat page owns only the chat. */

  .error {
    text-align: center;
    padding: 40px;
    color: var(--status-blocked);
  }

  @media (max-width: 767px) {
    .topic-body { position: relative; }
  }
</style>
