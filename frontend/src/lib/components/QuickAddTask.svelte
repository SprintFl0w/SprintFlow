<script lang="ts">
	/**
	 * QuickAddTask — the task board's capture bar (2026-10 overhaul).
	 *
	 * One sticky bar, TWO destinations, picked by a compact switch:
	 *
	 *   ⌖ Task    (default) — GTD capture, unchanged: type a task, Enter
	 *   ↦ captured; the composer stays focused for task after task; paste
	 *   a multi-line list → one task per line. Inline tokens:
	 *     !urgent !high !normal !low   → priority   (!! / ! shorthand)
	 *     @name                        → assignee
	 *     due:today|tomorrow|friday|YYYY-MM-DD → due date
	 *
	 *   🐾 Sprinty — the same bar reaches the assistant: Enter sends the
	 *   draft (multi-line briefs welcome, one message) into the user's
	 *   Sprinty DM as a FRESH session (services/ask-sprinty.ts — every send
	 *   starts its own SprintySession, then posts, and the agent dispatches
	 *   automatically). The receipt line links into the DM thread.
	 */
	import {
		parseQuickTask,
		splitTaskLines,
		type QuickAddUser,
	} from "$lib/utils/gtd";
	import { topicsApi } from "$lib/services/api";
	import { streamIsSimple } from "$lib/services/stream-options";
	import { askSprinty } from "$lib/services/ask-sprinty";
	import { goto } from "$app/navigation";
	import Spinner from "$lib/components/Spinner.svelte";
	import { streamTopicLabel } from "$lib/utils/compose-context";
	import { Term } from "$lib/services/vocabulary";
	import type { Topic } from "$lib/types";

	interface Props {
		streamId: string;
		/** Stream display name — the capture bar's placeholder breadcrumb. */
		streamName?: string;
		users: QuickAddUser[];
		onCreated: (topic: Topic) => void;
		/** Classroom lessons-as-tasks: when set, every captured task is
		 *  created as an assignment UNDER this lesson (parent_topic_id). */
		parentTopicId?: string | null;
		/** The chevron asks the HOST to collapse/expand the whole head
		 *  (capture row + filter row) — the board owns that layout. */
		onCollapseToggle?: (collapsed: boolean) => void;
	}

	let {
		streamId,
		streamName = "",
		users,
		onCreated,
		parentTopicId = null,
		onCollapseToggle,
	}: Props = $props();

	type Destination = "task" | "sprinty";
	let destination = $state<Destination>("task");

	let inputEl: HTMLTextAreaElement | null = $state(null);
	let value = $state("");
	let capturing = $state(false);
	let capturedCount = $state(0);
	let capturedFlash = $state(false);
	let errorText = $state("");
	let expanded = $state(false);
	/** Collapse toggle (2026-12 user ask: "should be toggleable to hide") —
	 *  persisted; a click on the slim strip re-expands. */
	let collapsed = $state(false);

	// Sprinty receipt: the DM topic the last ask landed in (powers the
	// "Open thread" link) + a flash flag with its own timer.
	let sentTopicId = $state<string | null>(null);
	let sentStreamId = $state<string | null>(null);
	let sentFlash = $state(false);
	let sentTimer: ReturnType<typeof setTimeout> | null = null;

	const isSprinty = $derived(destination === "sprinty");
	/** Placeholders say WHERE the capture lands ("Stream › Topic" house
	 *  breadcrumb): the board's stream for tasks, the Sprinty DM otherwise.
	 *  Classroom vocabulary (2026-12): "assignment" when the edition is on. */
	const taskPlaceholder = $derived(
		streamName
			? `${Term("add task")} in ${streamName} — Enter creates it, keep typing to capture more…`
			: `${Term("add task")} and press Enter — keep typing to capture more…`,
	);
	const sprintyPlaceholder = `${streamTopicLabel("Direct Messages", "Sprinty")} — ask anything, Enter sends (fresh session)…`;
	const preview = $derived(
		isSprinty
			? { usedTokens: [] as string[], subject: "", tags: [] as string[] }
			: parseQuickTask(value, users),
	);

	function handleKeydown(e: KeyboardEvent) {
		if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
			// Enter captures (one task per line in Task mode); Shift+Enter adds
			// a line so several tasks / a multi-line brief can be written first.
			e.preventDefault();
			void capture();
		} else if (e.key === "Escape") {
			value = "";
			expanded = false;
			inputEl?.blur();
		}
	}

	/** Focus the quick-add textarea — board normal mode's `o`/`i` reach this
	    through a bind:this ref. */
	export function focusInput(): void {
		expanded = true;
		inputEl?.focus();
	}

	/** Auto-grow the textarea to fit its (multi-line) content. */
	function autoGrow() {
		if (!inputEl) return;
		inputEl.style.height = "auto";
		inputEl.style.height = `${Math.min(inputEl.scrollHeight, 160)}px`;
	}

	// Captures serialize through this chain so rapid-fire Enters never drop
	// a task and never overlap — the composer is immediately free for the
	// next note while earlier POSTs finish in the background.
	let captureQueue: Promise<void> = Promise.resolve();

	function capture() {
		if (isSprinty) {
			const text = value.trim();
			if (!text || capturing) return;
			value = "";
			autoGrow();
			captureQueue = captureQueue.then(() => runSprintySend(text));
			return;
		}
		const lines = splitTaskLines(value);
		if (lines.length === 0) return;
		// take the text out right away — typing continues seamlessly
		value = "";
		autoGrow();
		captureQueue = captureQueue.then(() => runCapture(lines));
	}

	async function runSprintySend(text: string) {
		capturing = true;
		errorText = "";
		try {
			// Asked-from scoping (2026-10): the ask rides the CURRENT stream so
			// Sprinty's stream-scoped tools (tasks, sprints, docs) default to
			// this board's project — not the hidden DM host stream.
			const result = await askSprinty(text, { contextStreamId: streamId || null });
			sentTopicId = result.topicId;
			sentStreamId = result.streamId;
			sentFlash = true;
			if (sentTimer) clearTimeout(sentTimer);
			sentTimer = setTimeout(() => (sentFlash = false), 6000);
		} catch (e: any) {
			// put the draft back — nothing was lost
			errorText = e?.message || "Could not reach Sprinty.";
			value = value ? `${text}\n${value}` : text;
			autoGrow();
			inputEl?.focus();
		} finally {
			capturing = false;
		}
	}

	async function runCapture(lines: string[]) {
		capturing = true;
		errorText = "";
		const failedLines: string[] = [];
		let okCount = 0;

		// Stream Options (2026-11): a simple-mode stream refuses plain task
		// creation server-side — capture 💬 simple chat topics instead (no
		// !priority/@assignee/due: tokens; they carry no task semantics).
		// Resolved per capture (cache hit on the open stream; user-action
		// path only). NOTE: this bar is mounted on the task board only —
		// unreachable in simple mode today — this keeps the POST honest if
		// the bar is ever remounted on a stream page.
		const simple = await streamIsSimple(streamId);

		for (const line of lines) {
			const parsed = parseQuickTask(line, users);
			if (!parsed.subject) continue;
			try {
				const topic = simple
					? await topicsApi.create(streamId, parsed.subject, {
							topic_type: "simple",
						})
					: await topicsApi.create(streamId, parsed.subject, {
							priority: parsed.priority,
							assignee_id: parsed.assigneeId,
							// parser emits YYYY-MM-DD; api layer normalizes to tz-aware
							due_date: parsed.dueDate,
							// `[tag1,tag2]` bracket groups (2026-10 tagging UI)
							tags:
								parsed.tags.length > 0
									? parsed.tags
									: parentTopicId
										? ["lesson"]
										: undefined,
							// classroom: capture straight INTO the lesson (subtask);
							// tagged "lesson" so the general tag filter finds it
							parent_topic_id: parentTopicId ?? undefined,
						});
				onCreated(topic);
				okCount += 1;
			} catch (e) {
				console.error("Quick add failed for line:", line, e);
				failedLines.push(line);
			}
		}

		if (failedLines.length > 0) {
			errorText = "Some tasks couldn't be captured — they're back in the composer.";
			value = value ? `${failedLines.join("\n")}\n${value}` : failedLines.join("\n");
			autoGrow();
			inputEl?.focus();
		}
		if (okCount > 0) {
			capturedCount += okCount;
			flashCaptured();
		}
		capturing = false;
	}

	let flashTimer: ReturnType<typeof setTimeout> | null = null;
	function flashCaptured() {
		capturedFlash = true;
		if (flashTimer) clearTimeout(flashTimer);
		flashTimer = setTimeout(() => (capturedFlash = false), 1800);
	}

	function removeToken(token: string) {
		// click a preview chip to strip that token back out of the input
		const pattern = new RegExp(
			`(\\s|^)${token.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?=\\s|$)`,
			"i",
		);
		value = value.replace(pattern, " ").replace(/\s{2,}/g, " ").trim();
	}

	function openThread() {
		if (sentTopicId) {
			void goto(
				sentStreamId
					? `/streams/${sentStreamId}/topics/${sentTopicId}`
					: `/dashboard`,
			);
		}
	}
</script>

<div
  class="quick-add"
  class:expanded={expanded || value.length > 0}
  class:sprinty={isSprinty}
>
  <div class="capture-row">
    <!-- Collapse toggle (2026-12): the chevron hides the WHOLE capture
         row AND the filter toolbar row (both live in the board's sticky
         head) — the board head collapses to just the group chips. The
         event bubbles to the board via `onCollapseToggle`. -->
    <button
      type="button"
      class="collapse-btn"
      class:closed={collapsed}
      onclick={() => onCollapseToggle?.(!collapsed)}
      title={collapsed ? "Show capture & filters" : "Hide capture & filters"}
      aria-label={collapsed ? "Show capture bar" : "Hide capture bar"}
    >
      <span class="ph ph-caret-up" aria-hidden="true"></span>
    </button>
    <!-- Destination switch: what Enter does with this bar's content -->
    <div class="dest-switch" role="tablist" aria-label="Capture destination">
      <button
        type="button"
        class="dest-btn"
        class:active={!isSprinty}
        role="tab"
        aria-selected={!isSprinty}
        onclick={() => (destination = "task")}
        title="Capture tasks on this board (Enter creates them)"
      >
        <span class="ph ph-plus-circle" aria-hidden="true"></span>Task
      </button>
      <button
        type="button"
        class="dest-btn dest-sprinty"
        class:active={isSprinty}
        role="tab"
        aria-selected={isSprinty}
        onclick={() => (destination = "sprinty")}
        title="Send to Sprinty — each send starts its own session in your Sprinty DM, scoped to this stream"
      >
        <span class="ph ph-paw-print" aria-hidden="true"></span>Sprinty
      </button>
    </div>

    <textarea
      class="capture-input"
      rows="1"
      bind:this={inputEl}
      bind:value
      onkeydown={handleKeydown}
      oninput={autoGrow}
      onfocus={() => (expanded = true)}
      onblur={() => (expanded = value.length > 0)}
      placeholder={isSprinty ? sprintyPlaceholder : taskPlaceholder}
      aria-label={isSprinty ? "Ask Sprinty" : "Quick add task"}
    ></textarea>
    {#if capturing}
      <Spinner size={12} stroke={2} />
    {:else if value.trim()}
      {#if isSprinty}
        <button class="capture-btn sprinty-send" onclick={capture} title="Send to Sprinty (Enter)">
          <span class="ph ph-paper-plane-tilt" aria-hidden="true"></span>Send ⏎
        </button>
      {:else}
        <button class="capture-btn" onclick={capture} title="Capture (Enter)">
          Capture ⏎
        </button>
      {/if}
    {/if}
  </div>

  {#if !isSprinty && (preview.usedTokens.length > 0 || preview.subject)}
    <div class="preview-row">
      {#each preview.usedTokens as token (token)}
        <button
          class="preview-chip"
          title="Click to remove"
          onclick={() => removeToken(token)}
        >
          {#if token.startsWith("[")}🏷{:else if token.toLowerCase().startsWith("@")}👤{:else if token.toLowerCase().startsWith("due:")}📅{:else}🔺{/if}
          {token.toLowerCase().startsWith("due:")
            ? token.slice(4)
            : token.toLowerCase()}
          <span class="chip-x">✕</span>
        </button>
      {/each}
      {#if preview.subject}
        <span class="preview-subject" title={preview.subject}
          >{preview.subject}</span
        >
      {/if}
    </div>
  {/if}

  <!-- Fixed-height status strip. Swapping hints / flash / error inside a
       reserved space so the bar never changes height — a mid-click reflow
       here used to shift the task list and swallow checkbox clicks. -->
  <div
    class="quick-add-status"
    class:show={errorText || (capturedFlash && capturedCount > 0) || sentFlash || expanded}
  >
    {#if errorText}
      <span class="capture-error">{errorText}</span>
    {:else if sentFlash && sentTopicId}
      <span class="sprinty-receipt">
        <span class="ph ph-paw-print"></span>
        Sent to Sprinty — the reply lands in your Sprinty DM
        <button type="button" class="receipt-open" onclick={openThread}>
          Open thread <span class="ph ph-arrow-up-right"></span>
        </button>
      </span>
    {:else if capturedFlash && capturedCount > 0}
      <span class="capture-flash">
        ✓ {capturedCount} task{capturedCount === 1 ? "" : "s"} captured
      </span>
    {:else if expanded && !value.trim()}
      <span class="capture-hints">
        {#if isSprinty}
          <span><kbd>⏎</kbd> send · one message, multi-line briefs welcome</span>
          <span><kbd>scoped</kbd> Sprinty works in THIS stream's context</span>
          <span><kbd>fresh session</kbd> every send starts its own Sprinty session</span>
          <span><kbd>reply</kbd> arrives in your Sprinty DM (+ notification)</span>
        {:else}
          <span><kbd>!urgent</kbd> priority</span>
          <span><kbd>@name</kbd> assignee</span>
          <span><kbd>due:tomorrow</kbd> due date</span>
          <span><kbd>[tag1,tag2]</kbd> tags</span>
          <span><kbd>⏎</kbd> capture · paste a list for one task per line</span>
        {/if}
      </span>
    {/if}
  </div>
</div>

<style>
  .quick-add {
    /* Frosted glass (2026-09-29): the theme's translucent surface +
       backdrop blur. The sticky head keeps the board stacking-contained
       below the bar, so rows blur out behind instead of painting over.
       On classic themes --bg-surface is opaque — look unchanged.
       The blur rides a ::before carrier (see frost-base.css for the
       pattern): this box holds the capture <input>, and an element-level
       backdrop-filter made that text a compositing surface — plus a
       containing block for anything fixed rendered inside the composer.
       2026-12 user ask: STAND OUT — the accent-tinted surface + a soft
       accent glow make the capture bar read as THE primary input, and
       the board can collapse it to a slim one-line strip (hideable). */
    position: relative;
    isolation: isolate; /* keeps the carrier above the tint, below the row */
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 8px;
    padding: 4px 10px;
    margin-bottom: 0;
    transition: border-color 0.15s, box-shadow 0.15s;
  }

  .quick-add::before {
    content: "";
    position: absolute;
    inset: 0;
    z-index: -1;
    pointer-events: none;
    border-radius: inherit;
    -webkit-backdrop-filter: blur(12px) saturate(1.15);
    backdrop-filter: blur(12px) saturate(1.15);
  }

  .quick-add:focus-within {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-dim);
  }

  /* Sprinty mode tints the frame toward the assistant accent */
  .quick-add.sprinty:focus-within {
    border-color: var(--accent);
    box-shadow: 0 0 0 3px var(--accent-dim);
  }

  .capture-row {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  /* ── Collapse toggle ────────────────────────────────────────────────── */
  .collapse-btn {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 18px;
    height: 18px;
    flex-shrink: 0;
    background: none;
    border: none;
    color: var(--text-tertiary);
    cursor: pointer;
    font-size: 11px;
    transition: color 0.15s, transform 0.15s;
  }
  .collapse-btn:hover { color: var(--text-primary); }
  .collapse-btn.closed { transform: rotate(180deg); }

  /* ── Destination switch (Task | Sprinty) ─────────────────────────── */
  .dest-switch {
    display: inline-flex;
    align-items: center;
    gap: 2px;
    background: var(--bg-deep);
    border: 1px solid var(--border-subtle);
    border-radius: 7px;
    padding: 2px;
    flex-shrink: 0;
  }

  .dest-btn {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    border: none;
    background: transparent;
    color: var(--text-tertiary);
    font-size: 10px;
    font-weight: var(--font-semibold, 600);
    padding: 3px 8px;
    border-radius: 5px;
    cursor: pointer;
    transition: color 0.15s, background 0.15s, box-shadow 0.15s;
    white-space: nowrap;
  }

  .dest-btn .ph {
    font-size: 11px;
  }

  .dest-btn:hover {
    color: var(--text-secondary);
  }

  .dest-btn.active {
    background: var(--bg-highlight);
    color: var(--text-primary);
    box-shadow: inset 0 0 0 1px var(--border-subtle);
  }

  .dest-btn.dest-sprinty.active {
    color: var(--accent);
    background: var(--accent-dim);
    box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 40%, transparent);
  }

  .capture-icon {
    color: var(--accent);
    font-size: 15px;
    font-weight: 600;
    flex-shrink: 0;
  }

  .capture-input {
    flex: 1;
    background: transparent;
    border: none;
    outline: none;
    color: var(--text-primary);
    font-size: 12.5px;
    padding: 3px 0;
    font-family: inherit;
    line-height: 1.5;
    resize: none;
    overflow: hidden;
    min-height: 25px;
  }

  .capture-input::placeholder {
    color: var(--text-tertiary);
  }

  .capture-btn {
    background: var(--accent);
    color: white;
    border: none;
    border-radius: 5px;
    font-size: 10.5px;
    font-weight: 600;
    padding: 4px 10px;
    cursor: pointer;
    flex-shrink: 0;
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }

  .capture-btn:hover {
    background: var(--accent-hover);
  }

  .capture-btn .ph {
    font-size: 11px;
  }

  .preview-row {
    display: flex;
    align-items: center;
    gap: 6px;
    padding: 2px 0 4px 24px;
    flex-wrap: wrap;
    min-width: 0;
  }

  .preview-chip {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    background: var(--accent-dim);
    border: 1px solid var(--accent);
    color: var(--accent);
    border-radius: 999px;
    font-size: 9.5px;
    font-weight: 600;
    padding: 1.5px 8px;
    cursor: pointer;
  }

  @media (max-width: 767px) {
    .preview-chip { max-width: 100%; min-width: 0; overflow-wrap: anywhere; text-align: left; }
    .preview-chip .chip-x { flex-shrink: 0; }
  }

  .chip-x {
    opacity: 0.6;
    font-size: 8px;
  }

  .preview-chip:hover .chip-x {
    opacity: 1;
  }

  .preview-subject {
    font-size: 11px;
    color: var(--text-tertiary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
  }

  /* Reserved strip: constant height, content swaps inside — no reflow */
  .quick-add-status {
    min-height: 15px;
    padding: 0 0 1px 24px;
    display: flex;
    align-items: center;
    overflow: hidden;
  }

  .capture-error {
    font-size: 10.5px;
    color: var(--status-blocked);
  }

  @media (max-width: 767px) {
    .capture-error { min-width: 0; overflow-wrap: anywhere; }
  }

  .capture-flash {
    font-size: 10.5px;
    color: var(--accent);
    animation: flashIn 0.2s ease-out;
  }

  @keyframes flashIn {
    from {
      opacity: 0;
      transform: translateY(-4px);
    }
    to {
      opacity: 1;
      transform: translateY(0);
    }
  }

  /* Sprinty receipt: paw + copy + Open thread link */
  .sprinty-receipt {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 10.5px;
    color: var(--accent);
    animation: flashIn 0.2s ease-out;
    min-width: 0;
  }

  .sprinty-receipt .ph {
    font-size: 11px;
  }

  .receipt-open {
    background: transparent;
    border: 1px solid color-mix(in srgb, var(--accent) 40%, transparent);
    color: var(--accent);
    border-radius: 4px;
    font-size: 9.5px;
    font-weight: var(--font-semibold, 600);
    padding: 1.5px 7px;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 3px;
    flex-shrink: 0;
    transition: background 0.15s, color 0.15s;
  }

  .receipt-open:hover {
    background: var(--accent-dim);
  }

  .receipt-open .ph {
    font-size: 9px;
  }

  .capture-hints {
    display: flex;
    flex-wrap: wrap;
    gap: 12px;
    font-size: 9.5px;
    color: var(--text-tertiary);
  }

  .capture-hints kbd {
    background: var(--bg-highlight);
    border: 1px solid var(--border-subtle);
    border-radius: 3px;
    padding: 0.5px 4px;
    font-size: 9px;
    font-family: inherit;
  }
</style>
