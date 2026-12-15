<script lang="ts">
import { browser } from "$app/environment";
import { page } from "$app/stores";
import { getApiUrl } from "$lib/api/config";
import { topicScopedCommands, matchSlashCommands, exactSlashCommand, completeSlashCommand, parseAskCommand } from "$lib/utils/chat-commands";
import { askSprinty } from "$lib/services/ask-sprinty";
import CreateStreamModal from "./CreateStreamModal.svelte";
import CreateTopicModal from "./CreateTopicModal.svelte";
import SprintyAvatar from "./SprintyAvatar.svelte";
import { streamIsSimple } from "$lib/services/stream-options";
import { requestCaptureFocus } from "$lib/utils/capture-focus";

interface Command {
	id: string;
	name: string;
	description: string;
	icon: string;
	category: string;
	action: () => void;
}

let { isOpen, onClose }: { isOpen: boolean; onClose: () => void } = $props();

let query = $state("");
let selectedIndex = $state(0);
let slashSelected = $state(0);
let showCreateTopic = $state(false);
let showCreateStream = $state(false);
let slashResult = $state<string | null>(null);
let slashRunning = $state(false);

// Slash-command mode: typing "/" lists runnable chat commands with the
// current page context (topic page → task commands, stream page → project).
let slashMode = $derived(query.trim().startsWith("/"));
let slashMatches = $derived(matchSlashCommands(query));

const currentTopicId = $derived(($page.params as any)?.topicId as string | undefined);
const currentStreamId = $derived(($page.params as any)?.streamId as string | undefined);

// Stream Options (2026-11): "New Topic" launched ON a simple-mode stream
// must create a 💬 simple topic — resolve the current stream's mode while
// the palette is open (coalesced getById cache, USER-ACTION path only —
// never a boot request) and hand the modal forceSimple.
let currentStreamIsSimple = $state(false);
$effect(() => {
	if (!isOpen || !currentStreamId) {
		currentStreamIsSimple = false;
		return;
	}
	let cancelled = false;
	streamIsSimple(currentStreamId).then((simple) => {
		if (!cancelled) currentStreamIsSimple = simple;
	});
	return () => {
		cancelled = true;
	};
});

async function executeSlash(content: string) {
	if (slashRunning) return;
	slashRunning = true;
	slashResult = null;
	try {
		// Client-handled "/ask <question>": straight to the Sprinty DM with a
		// fresh session (services/ask-sprinty.ts) — the omnibar has no topic
		// to post into, so the browser composes the DM like the command menu.
		const askQuestion = parseAskCommand(content);
		if (askQuestion) {
			try {
				await askSprinty(askQuestion);
				slashResult = "Sent to Sprinty — the reply lands in your Sprinty DM";
			} catch (e: any) {
				console.error("Ask Sprinty failed:", e);
				slashResult = `⚠️ ${e?.message || "Could not reach Sprinty."}`;
			}
			query = "";
			return;
		}

		const token = localStorage.getItem("token");
		const headers: Record<string, string> = { "Content-Type": "application/json" };
		if (token) headers["Authorization"] = `Bearer ${token}`;

		const cmdName = content.trim().split(/\s/)[0];
		const body: Record<string, unknown> = { content };
		if (currentTopicId) body.topic_id = currentTopicId;
		else if (currentStreamId) body.stream_id = currentStreamId;
		if (topicScopedCommands.has(cmdName) && !currentTopicId) {
			slashResult = "⚠️ Open a task chat to run task commands (or use /task <title> here)";
			return;
		}

		const res = await fetch(getApiUrl("/messages/commands"), {
			method: "POST",
			headers,
			body: JSON.stringify(body),
		});
		const data = await res.json();
		// result text may carry markdown emphasis — show it plainly here
		slashResult = (data.result || (data.ok ? "Done" : "Command failed")).replace(/\*\*/g, "");
		query = "";
	} catch (e) {
		console.error("Command failed:", e);
		slashResult = "⚠️ Command failed — is the server reachable?";
	} finally {
		slashRunning = false;
	}
}

function fillSlash(cmd: { name: string; params: string; example: string }) {
	// Complete the command name (args are shown as a hint in the subtitle).
	query = completeSlashCommand(cmd);
}

// Import goto for navigation
import { goto } from "$app/navigation";

let commands = $state<Command[]>([
	{
		id: "new-topic",
		name: "New Topic",
		// Stream Options (2026-11): on a simple-mode stream this opens the
		// modal pre-set to 💬 Simple (chat only) — the description stays
		// honest for both modes.
		description: "Create a new topic — task or 💬 simple chat",
		icon: "+",
		category: "Commands",
		action: () => {
			showCreateTopic = true;
		},
	},
	{
		id: "new-stream",
		name: "New Stream",
		description: "Create a new stream",
		icon: "➕",
		category: "Commands",
		action: () => {
			showCreateStream = true;
		},
	},
	{
		id: "capture-here",
		name: "Capture a task here",
		// BasKet-style inbox capture (2026-12): while a stream is open, focus
		// its capture composer WITHOUT leaving the current scroll/selection.
		description: "Focus the open stream's capture bar (tasks view)",
		icon: "⌨",
		category: "Commands",
		action: () => {
			// Any open stream qualifies (its id is in the route params —
			// currentStreamId is the palette's own $page.params derived).
			if (!currentStreamId) return;
			requestCaptureFocus();
			onClose();
		},
	},
	{
		id: "dashboard",
		name: "Go to Dashboard",
		description: "View all tasks",
		icon: "📊",
		category: "Navigation",
		action: () => {
			goto("/dashboard");
		},
	},
	{
		id: "search",
		name: "Search Messages & Topics",
		description: "Full-text search across all streams",
		icon: "🔍",
		category: "Commands",
		action: () => {
			const q = query.trim();
			goto(q ? `/search?q=${encodeURIComponent(q)}` : "/search");
		},
	},
]);

let filteredCommands = $state<Command[]>([]);

$effect(() => {
	if (query.trim() === "") {
		filteredCommands = commands;
	} else {
		const q = query.toLowerCase();
		filteredCommands = commands.filter(
			(cmd) =>
				cmd.name.toLowerCase().includes(q) ||
				cmd.description.toLowerCase().includes(q),
		);
	}
	selectedIndex = 0;
	slashSelected = 0;
});

function handleKeydown(e: KeyboardEvent) {
	if (!isOpen) return;

	if (e.key === "Escape") {
		onClose();
	} else if (e.key === "ArrowDown") {
		e.preventDefault();
		if (slashMode && slashMatches.length > 0) {
			slashSelected = Math.min(slashSelected + 1, slashMatches.length - 1);
		} else if (!slashMode) {
			selectedIndex = Math.min(selectedIndex + 1, filteredCommands.length - 1);
		}
	} else if (e.key === "ArrowUp") {
		e.preventDefault();
		if (slashMode) {
			slashSelected = Math.max(slashSelected - 1, 0);
		} else {
			selectedIndex = Math.max(selectedIndex - 1, 0);
		}
	} else if (e.key === "Tab") {
		// Tab completes the highlighted (or first) slash match into the input.
		if (slashMode && slashMatches.length > 0) {
			e.preventDefault();
			const cmd = slashMatches[slashSelected] ?? slashMatches[0];
			query = completeSlashCommand(cmd);
			slashSelected = 0;
		}
	} else if (e.key === "Enter") {
		e.preventDefault();
		if (slashMode) {
			if (exactSlashCommand(query)) {
				// Complete command name → run it with whatever args were typed.
				executeSlash(query.trim());
			} else if (slashMatches.length > 0) {
				// Partial command → complete instead of failing as unknown.
				const cmd = slashMatches[slashSelected] ?? slashMatches[0];
				query = completeSlashCommand(cmd);
				slashSelected = 0;
			} else {
				executeSlash(query.trim());
			}
			return;
		}
		if (filteredCommands[selectedIndex]) {
			filteredCommands[selectedIndex].action();
			// ALWAYS drop the palette (2026-11): a command that opens the New
			// Topic / New Stream dialog used to leave the palette's native
			// <dialog> in the top layer ABOVE the fresh modal ("New Topic
			// stuck under the command palette"). The modals render OUTSIDE
			// the `isOpen` gate below, so closing the palette never unmounts
			// them — exactly one top-layer dialog remains, and a modal that
			// was ALREADY open underneath (Ctrl+K while creating) is
			// revealed instead of being buried again.
			onClose();
			return;
		}
		// Free text with no command match → full-text message search.
		if (query.trim() && !slashMode) {
			goto(`/search?q=${encodeURIComponent(query.trim())}`);
			onClose();
		}
	}
}

$effect(() => {
	if (browser && isOpen) {
		window.addEventListener("keydown", handleKeydown);
		return () => window.removeEventListener("keydown", handleKeydown);
	}
});

/* Native <dialog>: showModal() lifts the palette into the top layer —
   no ancestor stacking context can bury it (frost themes trap fixed
   divs). Esc closes natively via oncancel; backdrop clicks close via
   the onclick target check. */
let cmdDialog = $state<HTMLDialogElement | null>(null);
let cmdInput: HTMLInputElement | null = null;

$effect(() => {
	if (browser && isOpen && cmdDialog && !cmdDialog.open) {
		cmdDialog.showModal();
		// autofocus is unreliable inside dialogs — focus explicitly
		requestAnimationFrame(() => cmdInput?.focus());
	}
});

function handleCommandClick(cmd: Command) {
	cmd.action();
	// always close (see the Enter handler) — modal commands keep their
	// dialogs mounted outside the isOpen gate
	onClose();
}
</script>

{#if isOpen}
  <dialog
    bind:this={cmdDialog}
    class="cmd-dialog"
    oncancel={(e) => { e.preventDefault(); onClose(); }}
    onclick={(e) => { if (e.target === cmdDialog) onClose(); }}
  >
    <div class="cmd-palette" onclick={(e) => e.stopPropagation()}>
      <div class="cmd-search">
        <span class="cmd-search-icon ph ph-magnifying-glass"></span>
        <input
          type="text"
          class="cmd-input"
          placeholder="Search commands, tasks, streams..."
          bind:value={query}
          bind:this={cmdInput}
        />
        <span class="cmd-esc">Esc</span>
      </div>
      
      <div class="cmd-results">
        {#if slashRunning}
          <div class="cmd-empty">Running…</div>
        {:else if slashResult}
          <div class="cmd-slash-result" onclick={() => (slashResult = null)}>
            <span class="cmd-sprinty-chip"><SprintyAvatar size={18} title="Sprinty" /></span>
            <span class="cmd-slash-text">{slashResult}</span>
          </div>
          <div class="cmd-hint-row">Type another command or press Esc</div>
        {:else if slashMode}
          {#if slashMatches.length === 0}
            {#if exactSlashCommand(query)}
              <div class="cmd-hint-row">Press Enter to run — runs in {currentTopicId ? "this task" : currentStreamId ? "this project" : "global context"}</div>
            {:else}
              <div class="cmd-empty">Unknown command — /help for the list</div>
            {/if}
          {:else}
            {#each slashMatches as cmd, i}
              <div
                class="cmd-item {i === slashSelected ? 'selected' : ''}"
                onclick={() => fillSlash(cmd)}
                role="button"
                tabindex="0"
              >
                <div class="cmd-item-icon">⌘</div>
                <div class="cmd-item-content">
                  <div class="cmd-item-title">{cmd.name} {cmd.params}</div>
                  <div class="cmd-item-sub">{cmd.description} · e.g. {cmd.example}</div>
                </div>
              </div>
            {/each}
            <div class="cmd-hint-row"><kbd>Tab</kbd> to complete — Enter runs in {currentTopicId ? "this task" : currentStreamId ? "this project" : "global context"}</div>
          {/if}
        {:else if filteredCommands.length === 0}
          <div class="cmd-empty">No results found</div>
        {:else}
          {#each filteredCommands as cmd, i}
            <div 
              class="cmd-item {i === selectedIndex ? 'selected' : ''}"
              onclick={() => handleCommandClick(cmd)}
              role="button"
              tabindex="0"
            >
              <div class="cmd-item-icon">{cmd.icon}</div>
              <div class="cmd-item-content">
                <div class="cmd-item-title">{cmd.name}</div>
                <div class="cmd-item-sub">{cmd.description}</div>
              </div>
            </div>
          {/each}
        {/if}
      </div>
      
      <div class="cmd-footer">
        <div class="cmd-keys">
          <span class="cmd-key"><kbd>↑</kbd><kbd>↓</kbd> to navigate</span>
          <span class="cmd-key"><kbd>Tab</kbd> to complete</span>
          <span class="cmd-key"><kbd>Enter</kbd> to select</span>
        </div>
      </div>
    </div>
  </dialog>
{/if}

<!-- Launch-on-command modals live OUTSIDE the palette's `isOpen` gate:
     picking "New Topic"/"New Stream" closes the palette while these keep
     their own native <dialog> in the top layer (2026-11 stacking fix). -->
{#if showCreateTopic}
  <CreateTopicModal
    isOpen={showCreateTopic}
    streamId={currentStreamId ?? null}
    forceSimple={currentStreamIsSimple}
    onClose={() => showCreateTopic = false}
    onSuccess={(topicId, newStreamId) => {
      showCreateTopic = false;
      if (newStreamId) {
        goto(`/streams/${newStreamId}/topics/${topicId}`);
      } else {
        goto("/dashboard");
      }
    }}
  />
{/if}

{#if showCreateStream}
  <CreateStreamModal
    isOpen={showCreateStream}
    onClose={() => showCreateStream = false}
    onSuccess={(streamId) => {
      showCreateStream = false;
      goto(`/streams/${streamId}`);
    }}
  />
{/if}

<style>
  /* Native dialog hosting the palette: fixed, top-aligned like the old
     overlay; the ::backdrop replaces .cmd-overlay's dim layer */
  .cmd-dialog {
    position: fixed;
    inset: 0;
    margin: 0;
    padding: 15vh 16px 16px;
    border: none;
    background: transparent;
    display: flex;
    align-items: flex-start;
    justify-content: center;
    max-width: none;
    max-height: none;
    width: 100%;
    height: 100%;
    overflow: visible;
  }

  dialog.cmd-dialog::backdrop {
    background: rgba(0, 0, 0, 0.75);
  }

  .cmd-palette {
    /* OPAQUE popup rule (2026-10): palettes never show the page through */
    background: var(--popover-tint, var(--bg-elevated));
    border: 1px solid var(--border-default);
    border-radius: 10px;
    width: 520px;
    max-height: 380px;
    overflow: hidden;
    box-shadow: 0 12px 48px rgba(0, 0, 0, 0.5);
    display: flex;
    flex-direction: column;
  }
  
  .cmd-search {
    padding: 12px 16px;
    border-bottom: 1px solid var(--border-subtle);
    display: flex;
    align-items: center;
    gap: 10px;
  }
  
  .cmd-search-icon {
    color: var(--text-tertiary);
    font-size: 13px;
  }
  
  .cmd-input {
    flex: 1;
    background: transparent;
    border: none;
    color: var(--text-primary);
    font-size: 13px;
    outline: none;
  }
  
  .cmd-input::placeholder {
    color: var(--text-tertiary);
  }
  
  .cmd-esc {
    background: var(--bg-highlight);
    color: var(--text-tertiary);
    padding: 2px 8px;
    border-radius: 4px;
    font-size: 10px;
  }
  
  .cmd-icon {
    font-size: 17px;
    line-height: 1;
  }
  
  .cmd-results {
    flex: 1;
    overflow-y: auto;
    padding: 6px;
  }
  
  .cmd-slash-result {
    display: flex;
    align-items: flex-start;
    gap: 8px;
    padding: 10px 14px;
    font-size: 11.5px;
    color: var(--text-primary);
    background: var(--bg-highlight);
    border-left: 3px solid var(--accent);
    border-radius: 6px;
    margin: 6px 10px;
    white-space: pre-wrap;
    cursor: pointer;
  }

  .cmd-sprinty-chip {
    display: inline-flex;
    flex-shrink: 0;
    margin-top: 1px;
  }

  .cmd-slash-text {
    flex: 1;
    min-width: 0;
  }

  .cmd-hint-row {
    padding: 4px 14px 8px;
    font-size: 9.5px;
    color: var(--text-tertiary);
  }

  .cmd-empty {
    padding: 20px;
    text-align: center;
    color: var(--text-tertiary);
  }
  
  .cmd-item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 7px 10px;
    border-radius: 5px;
    cursor: pointer;
  }
  
  .cmd-item:hover,
  .cmd-item.selected {
    background: var(--bg-highlight);
  }
  
  .cmd-item-icon {
    width: 28px;
    height: 28px;
    border-radius: 4px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 13px;
    flex-shrink: 0;
  }
  
  .cmd-item-content {
    flex: 1;
    min-width: 0;
  }
  
  .cmd-item-title {
    font-size: 12px;
    color: var(--text-primary);
  }
  
  .cmd-item-sub {
    font-size: 10px;
    color: var(--text-tertiary);
  }
  
  .cmd-footer {
    padding: 8px 16px;
    border-top: 1px solid var(--border-subtle);
    display: flex;
    align-items: center;
    justify-content: space-between;
    font-size: 10px;
    color: var(--text-tertiary);
  }
  
  .cmd-keys {
    display: flex;
    gap: 12px;
  }
  
  .cmd-key {
    display: flex;
    align-items: center;
    gap: 5px;
  }
  
  kbd {
    background: var(--bg-highlight);
    padding: 1px 5px;
    border-radius: 3px;
    font-size: 9.5px;
    color: var(--text-tertiary);
  }

  @media (max-width: 767px) {
    .cmd-dialog { padding: 8dvh 12px 12px; height: 100dvh; }
    .cmd-palette { width: 100%; min-width: 0; max-height: 80dvh; }
    .cmd-input { min-width: 0; }
    .cmd-slash-text, .cmd-item-title, .cmd-item-sub, .cmd-hint-row { min-width: 0; overflow-wrap: anywhere; }
  }
</style>
