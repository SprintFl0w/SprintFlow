<script lang="ts">
	import { onDestroy, onMount } from "svelte";
	import type { MentionSuggestion, ReplyCandidate, TriggerToken } from "$lib/utils/mentions";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import {
		buildReplyCandidates,
		findTriggerAtCursor,
		getSuggestionsForTrigger,
		insertTriggerSuggestion,
	} from "$lib/utils/mentions";
	import type { ComposerTextInput } from "$lib/utils/composer-input";

	interface Props {
		textarea: ComposerTextInput | null;
		/** The ELEMENT the input/keydown listeners attach to — defaults to the
		 *  textarea itself. CM composers pass their host div so capture-phase
		 *  keydown intercepts BEFORE CodeMirror's target-phase keymap. */
		eventTarget?: HTMLElement | null;
		/** The compose pill — the dialog SNAPS OUT of it: base pinned to the
		 *  pill's top edge (2026-12 user spec), instead of caret-following
		 *  (which jumped per line and read as random). */
		anchorEl?: HTMLElement | null;
		/** Loaded messages of the surrounding feed — powers the `>>` reply
		 *  picker. Omitted (descriptions without a feed) → `>>` won't trigger. */
		replyMessages?: () => Array<{
			id: string;
			content: string | null;
			sender?: { name?: string | null; email?: string | null } | null;
			sender_type?: string | null;
			created_at: string;
		}>;
		/** Short-id maps of the same feed — picked `>>refs` resolve in it. */
		replyMaps?: () => import("$lib/utils/chat-refs").ShortIdMaps | null | undefined;
		onMentionInserted?: (mention: {
			name: string;
			type: string;
			id: string;
		}) => void;
	}

	let { textarea, eventTarget, anchorEl, replyMessages, replyMaps, onMentionInserted }: Props = $props();

	/** One normalized picker row — same shape for every trigger kind. */
	interface SuggestionRow {
		key: string;
		kind: "user" | "team" | "stream" | "topic" | "reply";
		id: string;
		/** Primary label. */
		name: string;
		/** Secondary line (email / stream context / message snippet). */
		sub: string;
		/** Stream emoji identity (stream/topic rows). */
		icon: string | null;
		avatarUrl?: string | null;
		raw: MentionSuggestion | ReplyCandidate;
	}

	let rows = $state<SuggestionRow[]>([]);
	let emptyLabel = $state("");
	let selectedIndex = $state(-1);
	let isOpen = $state(false);
	let trigger = $state<TriggerToken | null>(null);
	let loading = $state(false);

	// Position the dropdown
	let dropdownX = $state(0);
	let dropdownY = $state(0);
	/** ≥0: render `bottom` (viewport-fixed) instead of `top` — snapped mode. */
	let dropdownBottom = $state(-1);
	let dropdownMaxHeight = $state(300);

	// Guards against out-of-order async suggestion responses while typing
	let requestSeq = 0;

	/**
	 * A freshly inserted `>>shortid ` leaves a re-triggerable tail — the
	 * input event the insertion dispatches must NOT re-open the picker
	 * (it would swallow the very next Enter, which should SEND). One
	 * scan is suppressed; real keystrokes after the ref behave normally.
	 */
	let suppressNextScan = false;

	/** Minimum vertical room (px) required to open the dropdown below the caret. */
	const DROPDOWN_MIN_SPACE = 240;
	const DROPDOWN_GAP = 6;

	/**
	 * Caret viewport coordinates via a mirror element — the old `chars/40`
	 * guess misplaced (and viewport-clipped) the dropdown in the floating
	 * composer.
	 */
	function getCaretPoint(
		ta: ComposerTextInput,
		index: number,
	): { x: number; y: number; height: number } {
		const probe: HTMLElement = (ta as ComposerTextInput & { element?: HTMLElement }).element ?? (ta as unknown as HTMLElement);
		const style = window.getComputedStyle(probe);
		const mirror = document.createElement("div");
		const props = [
			"boxSizing", "width", "paddingTop", "paddingRight", "paddingBottom", "paddingLeft",
			"borderTopStyle", "borderRightStyle", "borderBottomStyle", "borderLeftStyle",
			"borderTopWidth", "borderRightWidth", "borderBottomWidth", "borderLeftWidth",
			"fontStyle", "fontVariant", "fontWeight", "fontStretch", "fontSize",
			"fontSizeAdjust", "lineHeight", "fontFamily", "textAlign", "textTransform",
			"textIndent", "letterSpacing", "wordSpacing", "tabSize", "whiteSpace",
			"wordBreak", "overflowWrap", "wordWrap",
		] as const;
		for (const prop of props) {
			mirror.style[prop] = style[prop];
		}
		Object.assign(mirror.style, {
			position: "fixed",
			top: `${ta.getBoundingClientRect().top}px`,
			left: `${ta.getBoundingClientRect().left}px`,
			height: "auto",
			minHeight: "0",
			overflow: "hidden",
			visibility: "hidden",
			pointerEvents: "none",
			zIndex: "-1",
		});

		mirror.textContent = ta.value.substring(0, index);
		const span = document.createElement("span");
		// trailing dot keeps the caret span on the last line for empty tails
		span.textContent = ta.value.substring(index) || ".";
		mirror.appendChild(span);
		document.body.appendChild(mirror);

		const rect = ta.getBoundingClientRect();
		const point = {
			x: rect.left
				+ parseFloat(style.borderLeftWidth || "0")
				+ span.offsetLeft
				- probe.scrollLeft,
			y: rect.top
				+ parseFloat(style.borderTopWidth || "0")
				+ span.offsetTop
				- probe.scrollTop,
			height: span.offsetHeight || parseFloat(style.lineHeight || "20") || 20,
		};
		mirror.remove();
		return point;
	}

	function placeDropdown(ta: ComposerTextInput, mentionStart: number) {
		// SNAPPED PLACEMENT (2026-12 user spec): with a compose pill anchor the
		// dialog's BASE pins to the pill's TOP edge — deterministic, never
		// overlaps the pill, never jitters per caret line. Height is content-
		// driven, so we position via CSS `bottom` (viewport-fixed), not top.
		if (anchorEl?.isConnected) {
			const rect = anchorEl.getBoundingClientRect();
			dropdownY = -1; // sentinel: the template renders `bottom`, not `top`
			dropdownBottom = Math.round(window.innerHeight - rect.top + DROPDOWN_GAP);
			dropdownMaxHeight = Math.max(140, Math.min(300, rect.top - DROPDOWN_GAP - 16));
			dropdownX = Math.round(Math.max(8, Math.min(rect.left + 4, window.innerWidth - 468)));
			return;
		}
		const caret = getCaretPoint(ta, mentionStart);
		const spaceBelow = window.innerHeight - (caret.y + caret.height);
		if (spaceBelow >= DROPDOWN_MIN_SPACE) {
			// open below the caret
			dropdownX = caret.x;
			dropdownY = caret.y + caret.height + DROPDOWN_GAP;
			dropdownMaxHeight = Math.min(300, window.innerHeight - dropdownY - 12);
		} else {
			// flip above the caret (composer sits at the viewport bottom)
			const room = caret.y - DROPDOWN_GAP - 12;
			const height = Math.max(140, Math.min(300, room));
			dropdownX = caret.x;
			dropdownY = caret.y - height - DROPDOWN_GAP;
			dropdownMaxHeight = height;
		}
		// The popup can grow to its CSS max-width, not just its 250px minimum.
		// Reserve that width so long suggestions remain inside the viewport.
		const maxWidth = Math.min(460, window.innerWidth - 16);
		dropdownX = Math.max(8, Math.min(dropdownX, window.innerWidth - maxWidth - 8));
	}

	function closePicker() {
		isOpen = false;
		rows = [];
		emptyLabel = "";
		trigger = null;
	}

	function suggestionRows(results: MentionSuggestion[]): SuggestionRow[] {
		return results.map((s, i) => {
			if (s.type === "user") {
				return {
					key: `user:${s.id}:${i}`,
					kind: "user" as const,
					id: s.id,
					name: s.name,
					sub: s.email || "",
					icon: null,
					avatarUrl: s.avatarUrl ?? null,
					raw: s,
				};
			}
			if (s.type === "team") {
				return { key: `team:${s.id}:${i}`, kind: "team" as const, id: s.id, name: s.name, sub: "", icon: null, raw: s };
			}
			if (s.type === "stream") {
				return {
					key: `stream:${s.id}:${i}`,
					kind: "stream" as const,
					id: s.id,
					name: s.name,
					sub: `#${s.slug}`,
					icon: s.icon ?? null,
					raw: s,
				};
			}
			return {
				key: `topic:${s.id}:${i}`,
				kind: "topic" as const,
				id: s.id,
				name: s.subject,
				sub: `${s.streamIcon ? s.streamIcon + " " : ""}${s.streamName}`,
				icon: s.streamIcon ?? null,
				raw: s,
			};
		});
	}

	function replyRows(candidates: ReplyCandidate[]): SuggestionRow[] {
		return candidates.map((c, i) => ({
			key: `reply:${c.id}:${i}`,
			kind: "reply" as const,
			id: c.id,
			name: `#${c.shortId} · ${c.sender}`,
			sub: c.snippet,
			icon: null,
			raw: c,
		}));
	}

	async function handleInput() {
		if (!textarea) return;

		if (suppressNextScan) {
			suppressNextScan = false;
			closePicker();
			return;
		}

		const token = findTriggerAtCursor(textarea);

		if (!token) {
			closePicker();
			return;
		}

		trigger = token;
		const seq = ++requestSeq;

		// The `>>` picker is synchronous over the loaded feed — no fetch,
		// no flicker. Mention kinds hit the API-backed suggestion caches.
		if (token.kind === "reply") {
			const source = replyMessages?.() ?? [];
			const candidates = buildReplyCandidates(source, replyMaps?.() ?? null);
			const q = token.text.trim().toLowerCase();
			const filtered = q
				? candidates.filter((c) => c.searchText.includes(q))
				: candidates;
			// A non-empty query that matches nothing closes the picker —
			// otherwise every keystroke typed after an existing `>>ref`
			// would keep popping an empty "no match" hint.
			if (q && filtered.length === 0) {
				closePicker();
				return;
			}
			rows = replyRows(filtered.slice(0, 12));
			emptyLabel = source.length === 0 ? "No messages loaded yet" : "No recent messages";
			selectedIndex = -1;
			isOpen = true; // empty query opens the hint/list
			if (textarea) placeDropdown(textarea, token.start);
			return;
		}

		loading = true;
		try {
			const results = await getSuggestionsForTrigger(token);
			if (seq !== requestSeq) return; // a newer keystroke already answered

			rows = suggestionRows(results);
			emptyLabel = "";
			selectedIndex = -1;
			isOpen = rows.length > 0;

			// Calculate dropdown position from the real caret location
			if (textarea && trigger) placeDropdown(textarea, trigger.start);
		} catch (error) {
			console.error("Failed to fetch suggestions:", error);
			if (seq === requestSeq) closePicker();
		} finally {
			if (seq === requestSeq) loading = false;
		}
	}

	function handleKeyDown(e: KeyboardEvent) {
		if (!isOpen) return;

		// The `>>` picker stays open while empty (hint row) — only mention
		// kinds with zero rows let keys fall through to the composer.
		if (rows.length === 0) {
			if (trigger?.kind === "reply" && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
				e.preventDefault();
				e.stopImmediatePropagation();
			}
			return;
		}

		if (e.key === "ArrowDown") {
			e.preventDefault();
			e.stopImmediatePropagation();
			selectedIndex = Math.min(selectedIndex + 1, rows.length - 1);
		} else if (e.key === "ArrowUp") {
			e.preventDefault();
			e.stopImmediatePropagation();
			selectedIndex = Math.max(selectedIndex - 1, 0);
		} else if (e.key === "Enter" || e.key === "Tab") {
			e.preventDefault();
			// Tab/Enter complete the highlighted row, or the first match when
			// nothing is highlighted yet — mirrors the slash-command composer.
			const picked = rows[selectedIndex] ?? rows[0];
			e.stopImmediatePropagation(); // Enter must not also send the message
			insertSuggestion(picked);
		} else if (e.key === "Escape") {
			e.preventDefault();
			e.stopImmediatePropagation();
			closePicker();
		}
	}

	function insertSuggestion(row: SuggestionRow) {
		if (!textarea || !trigger) return;

		if (row.kind === "reply") suppressNextScan = true;
		insertTriggerSuggestion(textarea, trigger, row.raw);

		closePicker();

		onMentionInserted?.({
			name: row.name,
			type: row.kind,
			id: row.id,
		});
	}

	// Track textarea events. The element is captured BEFORE the cleanup is
	// returned: the textarea can unmount mid-session (voice-capture swaps the
	// pill body for the recording bar), re-running this effect with
	// `textarea === null` — a cleanup that read the CURRENT value would crash
	// on null.removeEventListener instead of detaching the old listeners.
	$effect(() => {
		const el = eventTarget ?? textarea;
		if (!el) return;

		el.addEventListener("input", handleInput as EventListener);
		el.addEventListener("keydown", handleKeyDown as EventListener, true);

		return () => {
			el.removeEventListener("input", handleInput as EventListener);
			el.removeEventListener("keydown", handleKeyDown as EventListener, true);
		};
	});

	/* Native <dialog> in the top layer: same caret-anchored coords, immune
	   to ancestor stacking traps. Modeless show() keeps focus in the
	   composer, so its arrow/enter/escape handling still drives this list. */
	let mentionDialog = $state<HTMLDialogElement | null>(null);

	$effect(() => {
		if (!mentionDialog) return;
		if (isOpen && !mentionDialog.open) {
			const prev = document.activeElement as HTMLElement | null;
			mentionDialog.show();
			// show() hijacks focus — the caret must stay in the composer
			if (prev && document.contains(prev)) prev.focus({ preventScroll: true });
		} else if (!isOpen && mentionDialog.open) {
			mentionDialog.close();
		}
	});

	function handleDialogCancel(e: Event) {
		// Esc is owned by the composer's key handler; keep the dialog open
		// and let that path close it (prevents double-close flicker).
		e.preventDefault();
	}
</script>

{#if isOpen}
  <dialog
    bind:this={mentionDialog}
    class="mention-autocomplete"
    role="listbox"
    aria-label="Quick mention suggestions"
    style="left: {dropdownX}px; {dropdownBottom >= 0 ? `bottom: ${dropdownBottom}px;` : `top: ${dropdownY}px;`} max-height: {dropdownMaxHeight}px;"
    oncancel={handleDialogCancel}
  >
    {#if loading}
      <div class="mention-loading">Loading...</div>
    {:else if rows.length === 0}
      <div class="mention-loading mention-empty">{emptyLabel}</div>
    {:else}
      {#each rows as row, index (row.key)}
        <div
          class="mention-suggestion {index === selectedIndex ? 'selected' : ''}"
          role="option"
          aria-selected={index === selectedIndex}
          tabindex="-1"
          onmousedown={(e) => {
            // keep composer focus (a plain click would blur the textarea)
            e.preventDefault();
            insertSuggestion(row);
          }}
        >
          <span class="mention-icon">
            {#if row.kind === 'user'}
              <UserAvatar name={row.name} avatarUrl={row.avatarUrl} size={20} colorKey={row.id} />
            {:else if row.kind === 'team'}
              👥
            {:else if row.kind === 'stream'}
              <span class="mention-place">{row.icon || '#'}</span>
            {:else if row.kind === 'topic'}
              <span class="mention-place">{row.icon || '▤'}</span>
            {:else}
              <span class="mention-ref">»</span>
            {/if}
          </span>
          <span class="mention-main">
            <span class="mention-name">{row.name}</span>
            {#if row.sub}
              <span class="mention-sub">{row.sub}</span>
            {/if}
          </span>
          {#if row.kind === 'user'}
            <span class="mention-badge user-badge">User</span>
          {:else if row.kind === 'team'}
            <span class="mention-badge team-badge">Team</span>
          {:else if row.kind === 'stream'}
            <span class="mention-badge stream-badge">Stream</span>
          {:else if row.kind === 'topic'}
            <span class="mention-badge topic-badge">Topic</span>
          {:else}
            <span class="mention-badge reply-badge">Msg</span>
          {/if}
        </div>
      {/each}
    {/if}
  </dialog>
{/if}

<style>
  .mention-autocomplete {
    position: fixed;
    inset: auto;
    margin: 0;
    padding: 0;
    pointer-events: auto;
    /* OPAQUE popup rule (2026-10) — alpha-1 popover tint per theme */
    background: var(--popover-tint, var(--bg-surface));
    border: 1px solid var(--border-default);
    border-radius: 8px;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.4);
    overflow-y: auto;
    z-index: 1000;
    min-width: 250px;
    max-width: min(460px, calc(100vw - 16px));
    animation: slideDown 0.15s ease-out;
  }

  @keyframes slideDown {
    from {
      opacity: 0;
      transform: translateY(-10px);
    }
    to {
      opacity: 1;
      transform: translateY(0);
    }
  }

  .mention-loading {
    padding: 12px 16px;
    color: var(--text-tertiary);
    font-size: 12px;
    text-align: center;
  }

  .mention-empty {
    text-align: left;
    font-style: italic;
  }

  .mention-suggestion {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 14px;
    cursor: pointer;
    transition: background 0.1s;
    border-bottom: 1px solid var(--border-subtle);
  }

  .mention-suggestion:last-child {
    border-bottom: none;
  }

  .mention-suggestion:hover,
  .mention-suggestion.selected {
    background: var(--bg-highlight);
  }

  .mention-icon {
    font-size: 15px;
    width: 24px;
    text-align: center;
    flex-shrink: 0;
  }

  .mention-place {
    font-size: 13px;
    line-height: 1;
  }

  .mention-ref {
    font-weight: 700;
    color: var(--accent);
    font-size: 14px;
    line-height: 1;
  }

  /* Primary label with its secondary line wrapped so long message
     snippets ellipsize instead of stretching the popup. */
  .mention-main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }

  .mention-name {
    font-weight: 500;
    color: var(--text-primary);
    font-size: 13px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  @media (max-width: 767px) {
    .mention-name {
      white-space: normal;
      overflow: visible;
      overflow-wrap: anywhere;
    }
  }

  .mention-sub {
    font-size: 10.5px;
    color: var(--text-tertiary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .mention-badge {
    font-size: 9.5px;
    padding: 2px 6px;
    border-radius: 4px;
    font-weight: 600;
    text-transform: uppercase;
    flex-shrink: 0;
  }

  .user-badge {
    background: rgba(110, 86, 207, 0.2);
    color: #818cf8;
    border: 1px solid rgba(110, 86, 207, 0.3);
  }

  .team-badge {
    background: rgba(52, 211, 153, 0.2);
    color: #34d399;
    border: 1px solid rgba(52, 211, 153, 0.3);
  }

  .stream-badge {
    background: rgba(56, 132, 255, 0.2);
    color: #60a5fa;
    border: 1px solid rgba(56, 132, 255, 0.3);
  }

  .topic-badge {
    background: rgba(251, 146, 60, 0.2);
    color: #fb923c;
    border: 1px solid rgba(251, 146, 60, 0.3);
  }

  .reply-badge {
    background: rgba(148, 148, 168, 0.18);
    color: var(--text-secondary);
    border: 1px solid var(--border-default);
  }
</style>
