<script lang="ts">
import TopicHeader from "$lib/components/TopicHeader.svelte";
import SprintyAvatar from "$lib/components/SprintyAvatar.svelte";
import EmptyState from "$lib/components/EmptyState.svelte";
import { getApiUrl } from "$lib/api/config";
import { messagesApi } from "$lib/services/api";
import { wsService } from "$lib/services/websocket";
import { createKeyboardList, isTypingTarget } from "$lib/utils/keyboard-list.svelte";
import { registerKeyboardSurface } from "$lib/utils/keyboard-mode.svelte";
import type { Message, Topic } from "$lib/types";
import { renderMarkdown } from "$lib/utils/markdown";
import { mermaidEnhance } from "$lib/utils/mermaid-action";
import { isoChipTitle } from "$lib/utils/date-chip";
import RoleBadges from "$lib/components/RoleBadges.svelte";

/** True when a message was authored by a bot (Sprinty) rather than a human. */
function isBotMessage(message: Message): boolean {
	return message.sender_type === "bot" || message.sender_type === "system" || message.sender?.is_bot === true;
}

/** Current user id (same localStorage pattern as ChatBox) — powers the
 * "mentions you" promotion on message rows. */
const currentUserId = (() => {
	try {
		return JSON.parse(localStorage.getItem("user") || "{}")?.id || "";
	} catch {
		return "";
	}
})();

/** True when the message's raw markdown mentions the current user
 * ([Name](user:<uuid>) is what the composer inserts). */
function mentionsMe(message: Message): boolean {
	return (
		!!currentUserId &&
		message.sender_id !== currentUserId &&
		(message.content ?? "").includes(`(user:${currentUserId})`)
	);
}

// Stream owner — powers the OWNER role badge on message senders.
let streamOwnerId = $state<string | null>(null);
$effect(() => {
	const sid = streamId;
	if (!sid) return;
	let cancelled = false;
	import("$lib/services/api").then(({ streamsApi }) =>
		streamsApi
			.getById(sid)
			.then((s) => {
				if (!cancelled) streamOwnerId = s.owner_id ?? null;
			})
			.catch(() => {}),
	);
	return () => {
		cancelled = true;
	};
});

function senderIsSuperuser(m: Message): boolean {
	return !!(m.sender?.is_superuser || m.sender?.isSuperuser);
}

let topic: Topic | null = $state(null);
let loadingTopic = $state(false);

interface Props {
	topicId: string | null;
	streamId: string | null;
	token: string | null;
}

let { topicId, streamId, token }: Props = $props();

let messages = $state<Message[]>([]);
let messageInput = $state("");
let connected = $state(false);
let loading = $state(false);
let typingUsers = $state<string[]>([]);
let typingTimeout: number | null = null;
let messagesContainer: HTMLDivElement | null = $state(null);
let inputEl: HTMLTextAreaElement | null = $state(null);

// ── Normal-mode navigation (same conventions as the lobby feed) ──
// ↑/↓ or j/k walk the message list (enters at the NEWEST message),
// gg/G jump to the ends, 5j/3k counted moves, Enter/i focus the
// composer, Esc clears the selection — routed through the central
// keyboard router (keyboard-mode.svelte.ts).
const kbList = createKeyboardList<Message>({
	items: () => messages,
	// ↑/↓ CYCLE through the whole feed like the lobby/chat (user pref)
	wrap: true,
	onOpen: () => inputEl?.focus(),
	rowSelector: "[data-kb-row]",
});
const kbIndex = $derived(kbList.index);

$effect(() => {
	if (!topicId) return;
	return registerKeyboardSurface({
		id: "dashboard-topic",
		priority: 10,
		consume: (e) => {
			if (isTypingTarget(e.target)) return false;
			const plain = !e.metaKey && !e.ctrlKey && !e.altKey;
			if (plain && kbList.index < 0) {
				// chat convention: ↑/↓ from nothing enter at the NEWEST message
				if (e.key === "ArrowUp" || e.key === "ArrowDown" || e.key === "k" || e.key === "j") {
					e.preventDefault();
					kbList.selectLast();
					return true;
				}
			}
			if (plain && e.key === "i") {
				e.preventDefault();
				inputEl?.focus();
				return true;
			}
			return kbList.consume(e);
		},
	});
});

async function loadTopic() {
	if (!topicId) {
		topic = null;
		loadingTopic = false;
		return;
	}

	loadingTopic = true;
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
		loadingTopic = false;
	}
}

// (Re)load whenever the topic changes — single effect, no duplicate onMount
$effect(() => {
	if (topicId) {
		messages = [];
		loading = true;
		loadTopic();
		loadMessages();
	}
});

async function loadMessages() {
	if (!topicId) return;

	loading = true;
	try {
		// Backend returns the newest page, newest-first; display ascending.
		const page = await messagesApi.getByTopic(topicId);
		messages = [...page.items].sort(
			(a, b) =>
				new Date(a.created_at).getTime() - new Date(b.created_at).getTime(),
		);
	} catch (e) {
		console.error("Failed to load messages:", e);
	} finally {
		loading = false;
	}
}

function handleTyping() {
	if (!topicId || !streamId) return;

	wsService.sendTyping(topicId, streamId, true);

	if (typingTimeout) {
		clearTimeout(typingTimeout);
	}

	typingTimeout = window.setTimeout(() => {
		wsService.sendTyping(topicId, streamId, false);
	}, 2000);
}

async function handleSendMessage() {
	if (!messageInput.trim() || !topicId) return;

	const content = messageInput;
	messageInput = "";

	try {
		// Include stream_id in the payload if available
		await messagesApi.create(topicId, content, false, streamId ?? undefined);

		// Messages will be received via WebSocket listener
		await loadMessages();
	} catch (error: any) {
		console.error("Failed to send message:", error);
	}
}

function handleKeyDown(e: KeyboardEvent) {
	if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
		e.preventDefault();
		handleSendMessage();
	}
}

function formatTime(dateStr: string): string {
	const date = new Date(dateStr);
	const now = new Date();
	const diff = now.getTime() - date.getTime();

	if (diff < 60000) return "just now";
	if (diff < 3600000) return `${Math.floor(diff / 60000)}m ago`;
	if (diff < 86400000) return `${Math.floor(diff / 3600000)}h ago`;
	return date.toLocaleDateString();
}

function getSenderInitials(userId: string): string {
	return userId?.slice(0, 2).toUpperCase() || "U";
}

function getSenderColor(userId: string): string {
	const colors = ["#6E56CF", "#FB923C", "#60A5FA", "#34D399", "#F87171"];
	const hash = userId?.split("").reduce((a, b) => a + b.charCodeAt(0), 0) || 0;
	return colors[hash % colors.length];
}

$effect(() => {
	if (messagesContainer) {
		messagesContainer.scrollTo({
			top: messagesContainer.scrollHeight,
			behavior: 'smooth'
		});
	}
});
</script>

<div class="topic-view">
  {#if !topicId}
    <!-- No topic selected state -->
    <div class="no-topic-state">
      <div class="no-topic-icon">💬</div>
      <h2 class="text-h2">Select a topic to start chatting</h2>
      <p class="text-secondary">Choose a topic from the sidebar or create a new one</p>
    </div>
  {:else if loading}
    <!-- Loading state -->
    <div class="loading-state">
      <div class="loading-text">Loading messages...</div>
    </div>
  {:else if messages.length === 0}
    <!-- Empty state -->
    <EmptyState icon="📝" title="No messages yet" subtitle="Be the first to send a message in this topic" />
    {:else}
    {#if topic}
      <TopicHeader {topic} {connected} />
    {:else}
      <div class="topic-header">
        <div class="topic-header-left">
          <span class="topic-title">Loading topic...</span>
        </div>
        <div class="topic-header-right">
          <div class="status-indicator">
            <span class="{connected ? 'status-dot connected' : 'status-dot disconnected'}"></span>
            <span class="status-text">{connected ? 'Connected' : 'Disconnected'}</span>
          </div>
        </div>
      </div>
    {/if}

    <!-- Messages container with Edge Reveal animation -->
    <div class="messages-container" bind:this={messagesContainer}>
      {#each messages as message, i (message.id)}
        <div
          class="message {i % 2 === 0 ? 'message-odd' : 'message-even'}"
          class:bot={isBotMessage(message)}
          class:mentioned={mentionsMe(message)}
          class:kbsel={kbIndex === i}
          data-kb-row
          data-kb-index={i}
          data-message-id={message.id}
        >
          <div class="message-avatar" style="background: transparent; {isBotMessage(message) ? 'padding: 0;' : ''}">
            {#if isBotMessage(message)}
              <SprintyAvatar size={34} title="Sprinty — system bot" />
            {:else}
              {getSenderInitials(message.sender_id)}
            {/if}
          </div>
          <div class="message-body">
            <div class="message-header">
              {#if isBotMessage(message)}
                <span class="message-sender bot-name">{message.sender?.name || 'Sprinty'}</span>
                <span class="bot-badge" title="Automated system message">BOT</span>
              {:else}
                <!-- Role badges on their own line ABOVE the sender name
                     (same language as ChatBox) -->
                <RoleBadges
                  userId={message.sender_id}
                  isSuperuser={senderIsSuperuser(message)}
                  {streamOwnerId}
                />
                <span class="message-sender">{message.sender?.name || `User ${message.sender_id?.slice(0, 8)}`}</span>
              {/if}
              {#if mentionsMe(message)}
                <span class="mention-you" title="This message mentioned you">@ you</span>
              {/if}
              <span class="message-time" title={isoChipTitle(message.created_at)}>{formatTime(message.created_at)}</span>
              {#if message.is_first_message}
                <span class="pill pill-status-new">Task Description</span>
              {/if}
            </div>
            <div class="message-content" use:mermaidEnhance>
              {@html renderMarkdown(message.content)}
            </div>
            {#if message.is_edited}
              <span class="message-edited">(edited)</span>
            {/if}
            {#if i === messages.length - 1 || messages[i + 1]?.sender_id !== message.sender_id}
              <div class="message-reactions">
                <span class="reaction">👍 3</span>
                <span class="reaction">🔥 2</span>
              </div>
            {/if}
          </div>
        </div>
      {/each}

      {#if typingUsers.length > 0}
        <div class="typing-indicator">
          {typingUsers.length === 1 
            ? 'Someone is typing...' 
            : 'Multiple people are typing...'}
        </div>
      {/if}
    </div>

      <!-- Message input -->
      <div class="message-input-container">
        <div class="input-wrapper">
          <textarea
            class="message-input"
            placeholder="Type a message or /help for commands..."
            bind:value={messageInput}
            bind:this={inputEl}
            oninput={handleTyping}
            onkeydown={handleKeyDown}
            rows={1}
          ></textarea>
          <button 
            class="send-btn"
            disabled={!messageInput.trim()}
            onclick={handleSendMessage}
          >
            <svg width="16" height="16" viewBox="0 0 16 16" fill="currentColor">
              <path d="M2.5 1.5l11 6-11 6V1.5z"/>
            </svg>
          </button>
        </div>
        <div class="input-hint">
          <span><kbd>Enter</kbd> to send</span>
          <span><kbd>Shift+Enter</kbd> for new line</span>
          <span><kbd>/</kbd> for commands</span>
          <span class="hint-sep"></span>
          <span><kbd>↑</kbd> select msg</span>
          <span><kbd>i</kbd> composer</span>
          <span><kbd>?</kbd> all keys</span>
        </div>
      </div>
  {/if}
</div>

<style>
  .topic-view {
    flex: 1;
    display: flex;
    flex-direction: column;
    background: var(--bg-deep);
    min-width: 0;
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
    .topic-view {
      animation: none;
    }
  }

  /* Message animations - Smooth fade and gentle rise with stagger */
  .message {
    opacity: 0;
    animation: messageFadeIn 0.25s ease-out backwards;
  }

  @keyframes messageFadeIn {
    0% {
      opacity: 0;
      transform: translateY(8px);
    }
    100% {
      opacity: 1;
      transform: translateY(0);
    }
  }

  /* No Topic State */
  .no-topic-state {
    flex: 1;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    text-align: center;
    color: var(--text-tertiary);
    padding: var(--xxl);
  }

  .no-topic-icon {
    font-size: 47px;
    margin-bottom: var(--lg);
  }

  .no-topic-state h2 {
    margin-bottom: var(--sm);
    color: var(--text-primary);
  }

  .no-topic-state p {
    font-size: var(--text-body-sm);
  }

  /* Loading State */
  .loading-state {
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    color: var(--text-tertiary);
  }

  /* Empty State — shared EmptyState component */

  /* Messages Container */
  .messages-container {
    flex: 1;
    overflow-y: auto;
    padding: var(--lg);
    display: flex;
    flex-direction: column;
  }

  /* Message Styles */
  .message {
    display: flex;
    gap: var(--md);
    padding: 8px 0;
  }

  .message-odd {
    background: var(--bg-surface);
    border-radius: var(--rounded-md) var(--rounded-md) var(--rounded-md) var(--rounded-sm);
    padding: var(--md) var(--lg);
    margin: 4px 0;
  }

  .message-even {
    background: transparent;
    padding: 8px 0;
  }

  .message-avatar {
    width: 32px;
    height: 32px;
    border-radius: var(--rounded-full);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 12px;
    font-weight: var(--font-semibold);
    color: white;
    flex-shrink: 0;
    margin-top: 2px;
  }

  .message-body {
    flex: 1;
    min-width: 0;
  }

  .message-header {
    display: flex;
    align-items: baseline;
    gap: var(--sm);
    row-gap: 1px;
    flex-wrap: wrap;
    margin-bottom: 4px;
  }

  /* Role badges take a full-width line ABOVE the sender name */
  .message-header > :global(.role-badges) {
    flex-basis: 100%;
  }

  .message-sender {
    font-size: var(--text-body-sm);
    font-weight: var(--font-medium);
    color: var(--text-primary);
  }

  /* Bots DEMOTE — neutral rail, secondary name, outline badge (matches
     ChatBox); system output must not out-shout human messages */
  .bot-name {
    color: var(--text-secondary);
  }

  .bot-badge {
    font-size: 9px;
    font-weight: 600;
    letter-spacing: 0.06em;
    color: var(--text-tertiary);
    background: transparent;
    border: 1px solid var(--border-default);
    border-radius: 4px;
    padding: 0.5px 5px;
    line-height: 1.5;
    text-transform: uppercase;
  }

  .message.bot .message-content {
    border-left: 3px solid var(--border-default);
    border-radius: 4px 8px 8px 4px;
    padding: 8px 10px;
  }

  /* PROMOTED: a message that mentions the current user gets the accent
     rail + faint tint (the signal the bots gave back) */
  .message.mentioned .message-content {
    border-left: 3px solid var(--accent);
    background: color-mix(in srgb, var(--accent) 7%, transparent);
  }

  .mention-you {
    font-size: 9px;
    font-weight: 700;
    letter-spacing: 0.05em;
    /* mention token, NOT --accent — same reason as .mention-badge-user */
    color: var(--mention-user, #c084fc);
    background: color-mix(in srgb, var(--mention-user, #c084fc) 14%, transparent);
    border: 1px solid color-mix(in srgb, var(--mention-user, #c084fc) 55%, transparent);
    border-radius: 4px;
    padding: 0.5px 5px;
    line-height: 1.5;
    white-space: nowrap;
  }

  .message-time {
    font-size: 10.5px;
    color: var(--text-tertiary);
  }

  .message-content {
    font-size: var(--text-body-sm);
    line-height: 1.57;
    color: var(--text-primary);
    word-wrap: break-word;
  }

  .message-edited {
    font-size: 9.5px;
    color: var(--text-tertiary);
    font-style: italic;
    margin-left: var(--xs);
  }

  .message-reactions {
    display: flex;
    gap: 4px;
    margin-top: 6px;
    flex-wrap: wrap;
  }

  .reaction {
    background: var(--tag-bg);
    color: var(--text-secondary);
    font-size: 11px;
    border-radius: var(--rounded-full);
    padding: 2px 8px;
    display: inline-flex;
    align-items: center;
    gap: 2px;
    cursor: pointer;
    transition: background 0.15s;
  }

  .reaction:hover {
    background: var(--bg-highlight);
  }

  /* Typing Indicator */
  .typing-indicator {
    font-size: var(--text-body-sm);
    color: var(--text-tertiary);
    font-style: italic;
    padding: var(--xs) var(--lg);
  }

  /* Topic Header */
  .topic-header {
    background: var(--bg-surface);
    border-bottom: 1px solid var(--border-subtle);
    padding: 10px 20px;
    display: flex;
    align-items: center;
    gap: 14px;
    flex-shrink: 0;
  }

  .topic-header-left {
    display: flex;
    align-items: center;
    gap: 10px;
    flex: 1;
  }

  .topic-emojis {
    font-size: 14px;
    display: flex;
    gap: 3px;
  }

  .topic-title {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-primary);
  }

  .topic-header-right {
    flex-shrink: 0;
  }

  /* Message Input */
  .message-input-container {
    background: var(--bg-surface);
    border-top: 1px solid var(--border-subtle);
    padding: var(--md) var(--lg);
    flex-shrink: 0;
  }

  .input-wrapper {
    display: flex;
    align-items: flex-end;
    gap: var(--md);
  }

  .message-input {
    flex: 1;
    background: var(--bg-deep);
    border: 1px solid var(--border-default);
    border-radius: var(--rounded-sm);
    padding: 10px 14px;
    color: var(--text-primary);
    font-size: var(--text-body-sm);
    resize: none;
    min-height: 40px;
    max-height: 200px;
    outline: none;
    line-height: 1.5;
  }

  .message-input:focus {
    border-color: var(--accent);
  }

  .message-input::placeholder {
    color: var(--text-tertiary);
  }

  .send-btn {
    width: 44px;
    height: 44px;
    background: var(--accent);
    border: none;
    border-radius: var(--rounded-sm);
    color: white;
    display: flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    flex-shrink: 0;
    transition: background 0.15s;
  }

  .send-btn:hover:not(:disabled) {
    background: var(--accent-hover);
  }

  .send-btn:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }

  .input-status {
    font-size: 9.5px;
    color: var(--text-tertiary);
    margin-top: 6px;
    display: flex;
    align-items: center;
    gap: var(--md);
  }

  .status-indicator {
    display: flex;
    align-items: center;
    gap: 4px;
  }

  .status-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    display: inline-block;
  }

  .status-dot.connected {
    background: #34D399;
    box-shadow: 0 0 6px rgba(52, 211, 153, 0.6);
  }

  .status-dot.disconnected {
    background: #8B8FA3;
  }

  .status-text {
    font-size: 9.5px;
    color: var(--text-tertiary);
    font-weight: var(--font-medium);
  }

  .input-hint {
    font-size: 9.5px;
    color: var(--text-tertiary);
    margin-top: 8px;
    display: flex;
    gap: 12px;
    justify-content: center;
    align-items: center;
  }

  .hint-sep {
    width: 1px;
    height: 12px;
    background: var(--border-default);
  }

  /* Normal-mode selection highlight (router-driven ↑/↓/j/k) */
  .message.kbsel {
    background: var(--bg-highlight);
    outline: 1px solid var(--accent);
    outline-offset: -1px;
    border-radius: var(--rounded-sm);
  }

  .input-hint kbd {
    background: var(--bg-highlight);
    padding: 2px 6px;
    border-radius: 3px;
    font-size: 8.5px;
    border: 1px solid var(--border-default);
  }

  .status-indicator {
    display: flex;
    align-items: center;
    gap: 6px;
    font-size: 9.5px;
    color: var(--text-tertiary);
  }

  .status-dot {
    width: 8px;
    height: 8px;
    border-radius: 50%;
    display: inline-block;
  }

  .status-dot.connected {
    background: #34D399;
    box-shadow: 0 0 8px rgba(52, 211, 153, 0.4);
  }

  .status-dot.disconnected {
    background: #8B8FA3;
  }

  .status-text {
    font-size: 9.5px;
    color: var(--text-tertiary);
    font-weight: 500;
  }

  /* ── MOBILE (≤767px) — full-width rows, 14–15px body, thumb-size send ── */
  @media (max-width: 767px) {
    .messages-container { padding: 10px 10px 16px; }
    .message { gap: 8px; padding: 6px 0; }
    .message-avatar { width: 32px; height: 32px; font-size: 11px; }
    .message-odd { padding: 8px 10px; margin: 2px 0; }
    .message-content { font-size: 14px; }
    .message-input-container { padding: 8px 10px; padding-bottom: max(8px, var(--safe-bottom)); }
    .message-input { min-height: 44px; padding: 10px 12px; }
    .input-hint { display: none; }
  }
</style>
