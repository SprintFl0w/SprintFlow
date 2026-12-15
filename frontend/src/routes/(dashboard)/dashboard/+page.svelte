<script lang="ts">
import { browser } from "$app/environment";
import { goto } from "$app/navigation";
import { getApiUrl } from "$lib/api/config";
import DashboardHome from "$lib/components/dashboard/DashboardHome.svelte";
import { sprintyTopicId } from "$lib/stores/sprinty-topic";
import type { User } from "$lib/types";

interface Props {
	user: User;
	token: string;
}

let { user, token }: Props = $props();

// Layout state
let selectedStream = $state<string | null>(null);

// Ask Sprinty: once the hero resolves the assistant DM thread, publish its
// topic id to the shared store — the (dashboard) root layout owns the omni
// socket and adds the channel to the path (one extra connect at boot).
function handleSprintyTopic(topicId: string) {
	sprintyTopicId.set(topicId);
}

// Query params for inline actions
let mode = $state<string | null>(null);
let searchQuery = $state<string | null>(null);

// Creation form state
let showCreateStreamForm = $state(false);
let showCreateTopicForm = $state(false);
let newStreamName = $state("");
let newStreamDescription = $state("");
let newTopicName = $state("");
let newTopicContent = $state("");

// Command palette state

$effect(() => {
	const url = new URL(window.location.href);
	mode = url.searchParams.get("mode");
	searchQuery = url.searchParams.get("search");

	// Handle creation mode
	if (mode === "create-stream") {
		showCreateStreamForm = true;
		// Clear the mode from URL
		const newUrl = new URL(window.location.href);
		newUrl.searchParams.delete("mode");
		window.history.replaceState({}, "", newUrl);
	} else if (mode === "create-topic" && selectedStream) {
		showCreateTopicForm = true;
		const newUrl = new URL(window.location.href);
		newUrl.searchParams.delete("mode");
		window.history.replaceState({}, "", newUrl);
	}
});

// Handle stream creation
async function createStream() {
	if (!newStreamName.trim()) return;

	try {
		const res = await fetch(getApiUrl("/streams"), {
			method: "POST",
			headers: {
				"Content-Type": "application/json",
				Authorization: `Bearer ${token}`,
			},
			body: JSON.stringify({
				name: newStreamName,
				description: newStreamDescription,
				is_private: false,
			}),
		});

		if (res.ok) {
			const stream = await res.json();
			showCreateStreamForm = false;
			newStreamName = "";
			newStreamDescription = "";
			// Navigate to the new stream
			goto(`/streams/${stream.id}`);
		}
	} catch (e) {
		console.error("Failed to create stream:", e);
	}
}

// Handle topic creation
async function createTopic() {
	if (!newTopicName.trim() || !selectedStream) return;

	try {
		// Stream Options (2026-11): a simple-mode stream refuses plain task
		// creation server-side — post the 💬 simple chat topic instead.
		// (Currently unreachable: nothing assigns selectedStream yet — this
		// keeps the POST honest if the quick form is ever wired up.)
		const { streamIsSimple } = await import("$lib/services/stream-options");
		const simple = await streamIsSimple(selectedStream);

		const res = await fetch(getApiUrl("/topics"), {
			method: "POST",
			headers: {
				"Content-Type": "application/json",
				Authorization: `Bearer ${token}`,
			},
			body: JSON.stringify({
				stream_id: selectedStream,
				subject: newTopicName,
				content: newTopicContent,
				...(simple ? { topic_type: "simple" } : {}),
			}),
		});

		if (res.ok) {
			const topic = await res.json();
			showCreateTopicForm = false;
			newTopicName = "";
			newTopicContent = "";
			// Navigate to the new topic
			goto(`/streams/${selectedStream}/topics/${topic.id}`);
		}
	} catch (e) {
		console.error("Failed to create topic:", e);
	}
}

// Toggle detail panel (persisted across reloads)
// Get current stream ID from URL
function getCurrentStreamId(): string | null {
	if (browser) {
		const path = window.location.pathname;
		const match = path.match(/\/streams\/([^/]+)/);
		return match ? match[1] : null;
	}
	return null;
}

</script>

<div class="dashboard-page">
  <!-- Dashboard home: Ask Sprinty hero, My Work, stats rail (+ admin pulse).
       The app chrome (Sidebar/TopBar/dock/banner) is owned by the
       (dashboard) root layout and persists across navigations. -->
  <DashboardHome onSprintyTopic={handleSprintyTopic} />
</div>

<style>
  /* Page root — lives inside the hoisted shell's scrollable content area. */
  .dashboard-page {
    height: 100%;
    overflow-y: auto;
    background: var(--bg-deep);
    color: var(--text-primary);
    animation: viewEnter 0.22s ease-out backwards;
  }

  @keyframes viewEnter {
    from {
      opacity: 0;
      transform: translateY(6px);
    }
    to {
      opacity: 1;
      transform: none;
    }
  }

  @media (prefers-reduced-motion: reduce) {
    .dashboard-page {
      animation: none;
    }
  }
</style>
