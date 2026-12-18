<!--
	TopicHeaderTitleRow.svelte — the header's LEFT side: back button,
	stream badge (name + logo), the priority/progress/status emoji
	triggers (direct-pick menus) and the subject title + inline rename.

	The most menu-coupled fragment: the shared TopicHeaderMenuState /
	TopicHeaderEditState instances are passed in (instances live in
	TopicHeader.svelte, created before any effect reads them), and field
	writes go through the parent's `saveField` (the same PATCH used by the
	bar cluster). Clicking the task title toggles the accordion — the
	open state itself stays in TopicHeader (the accordion mounts on it).
-->
<script lang="ts">
	import { streamStatuses } from "$lib/services/stream-statuses.svelte";
	import {
		PRIORITY_META,
		PRIORITY_ORDER,
		PROGRESS_META,
		PROGRESS_ORDER,
		STATUS_META,
		STATUS_ORDER,
		normalizePriority,
		normalizeProgress,
		normalizeStatus,
	} from "$lib/utils/emoji-utils";
	import { hueFromId } from "$lib/utils/identity";
	import { topicsApi } from "$lib/services/api";
	import { viewport } from "$lib/utils/viewport.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import OptionMenu, { type OptionMenuItem } from "$lib/components/OptionMenu.svelte";
	import type { Stream, Topic } from "$lib/types";
	import type { TopicHeaderMenuState, TopicHeaderEditState } from "./topic-header-state.svelte";
	import {
		statusInfoOf,
		priorityInfoOf,
		progressInfoOf,
	} from "./topic-header-helpers";

	interface Props {
		topic: Topic;
		menu: TopicHeaderMenuState;
		edit: TopicHeaderEditState;
		onBack?: () => void;
		accordionOpen: boolean;
		toggleAccordion: () => void;
		/** Open the topic detail DOCK (the shared DetailPanel — same as the
		 *  board's card click). Provided by TopicHeader; when absent the
		 *  title falls back to the accordion toggle. */
		onToggleDetail?: () => void;
		/** The header's PATCH-a-field action (shared with the bar cluster). */
		saveField: (field: string, value: any) => Promise<void>;
	}

	let {
		topic,
		menu,
		edit,
		onBack,
		accordionOpen,
		toggleAccordion,
		onToggleDetail,
		saveField,
	}: Props = $props();

	// DMs are conversations, not task surfaces — the emoji trio is hidden
	// and the title shows the other participant instead of the uuid-pair.
	const isDm = $derived(topic.topic_type === "dm");

	// Draft NOTES (2026-10): task meta does not apply — the emoji trio is
	// hidden and the note glyph marks the thread as a draft.
	const isNote = $derived(topic.topic_type === "note");

	// SIMPLE topics (Stream Options 2026-11): chat only, no task fields,
	// never convertible to tasks — the 💬 glyph replaces the emoji trio
	// (no "converts to task" affordance, unlike notes).
	const isSimple = $derived(topic.topic_type === "simple");

	let isEditingSubject = $state(false);
	let subjectText = $state(topic.subject);

	// DM threads have a uuid-pair subject — display the other participant.
	let dmDisplayName = $state<string | null>(null);
	let dmPeerAvatar = $state<string | null>(null);
	let dmPeerId = $state<string | null>(null);
	$effect(() => {
		if (topic.topic_type !== "dm") {
			dmDisplayName = null;
			dmPeerAvatar = null;
			dmPeerId = null;
			return;
		}
		// perf(2026-10-25 boot-burst): resolve the peer from the SAME coalesced
		// users list the header already loads (the peer id rides the topic
		// payload) — this used to pull the whole /api/dms list a second time
		// in the same boot (the sidebar's loadDms already fetches it). Works
		// for hidden threads too; the mention list merges the bots, so
		// Sprinty DMs resolve as well.
		let cancelled = false;
		(async () => {
			try {
				const { fetchUsers } = await import("$lib/utils/mentions");
				const users = await fetchUsers();
				if (cancelled) return;
				const meId = (() => {
					try {
						return JSON.parse(localStorage.getItem("user") || "{}")?.id ?? "";
					} catch {
						return "";
					}
				})();
				const peerId =
					String(topic.reporter_id) === String(meId)
						? String(topic.assignee_id)
						: String(topic.reporter_id);
				dmPeerId = peerId || null;
				const peer = users.find((u) => String(u.id) === peerId);
				dmDisplayName = peer?.name || peer?.email || null;
				dmPeerAvatar = peer?.avatarUrl ?? null;
			} catch {
				/* keep fallback */
			}
		})();
		return () => {
			cancelled = true;
		};
	});

	// ── Stream identity for the header badge (name + logo) ──
	// Realtime topic payloads serialize `stream: null` (to_schema never
	// embeds StreamInfo), so remember the last known identity — otherwise
	// every socket update (status/priority click, rename…) would blank the
	// badge until the next full page load.
	let lastStream = $state<Stream | null>(null);
	$effect(() => {
		if (topic.stream) lastStream = topic.stream;
	});
	// DMs route under the hidden host stream that has no browsable page —
	// the badge (and its logo) never renders there.
	const headerStream = $derived(isDm ? null : (topic.stream ?? lastStream));

	// ── Derived meta ──────────────────────────────────────────────────

	// Custom per-stream workflow wins over the global vocabulary.
	$effect(() => {
		streamStatuses.ensure();
	});
	const customStatuses = $derived(
		streamStatuses.get(
			typeof topic.stream === "object" ? topic.stream?.id : topic.stream_id,
		),
	);
	const statusOptions = $derived.by(() => {
		if (customStatuses && customStatuses.length > 0) {
			return customStatuses.map((s) => ({
				value: s.value,
				label: s.label,
				emoji: s.emoji || "🏷️",
				color: s.color || "#6E56CF",
			}));
		}
		return STATUS_ORDER.map((s) => ({ value: s, ...STATUS_META[s] }));
	});

	// Business rule (2026-10 user mandate): a CHECKED-IN task's progress is
	// locked — the progress button (and its picker rows) disable.
	const progressLocked = $derived(normalizeStatus(topic.status) === "checked-in");

	/** ── OptionMenu item arrays (shared menu panel — OptionMenu.svelte) ──
	 *  ALL THREE are $derived: plain consts captured the mount-time
	 *  topic and the ✓ never moved off the initial value (the "check
	 *  mark stuck on Normal/middle row" bug — picking Urgent kept
	 *  highlighting Normal forever). */
	const priorityItems = $derived.by(
		(): OptionMenuItem[] =>
			// Dot color = the SAME swatch the priority borders/badges use
			// (PRIORITY_META) — the old emoji circles spoke a different
			// palette (user mandate 2026-10).
			PRIORITY_ORDER.map((p) => ({
				value: p,
				label: PRIORITY_META[p].label,
				color: PRIORITY_META[p].color,
				selected: p === normalizePriority(topic.priority),
			})),
	);

	const progressItems = $derived.by(
		(): OptionMenuItem[] =>
			PROGRESS_ORDER.map((pr) => ({
				value: pr,
				label: PROGRESS_META[pr].label,
				emoji: PROGRESS_META[pr].emoji,
				// checked-in locks progress (button + menu rows)
				disabled: progressLocked,
				selected: pr === normalizeProgress(topic.progress),
			})),
	);

	const statusMenuItems = $derived.by(
		(): OptionMenuItem[] =>
			// 2026-10 user mandate: no colored dot here — the palette is
			// identical to the priority colors, so the rows read as
			// "priority circles". The status emoji carries the state.
			statusOptions.map((info) => ({
				value: info.value,
				label: info.label,
				emoji: info.emoji,
				selected: info.value === topic.status,
			})),
	);

	const statusInfo = $derived(statusInfoOf(topic, customStatuses));
	const priorityInfo = $derived(priorityInfoOf(topic));
	const progressInfo = $derived(progressInfoOf(topic));

	/** Left-click on the progress emoji advances to the NEXT progress
	    state (wraps); the full picker stays on right-click.
	    CHECKED-IN tasks lock progress (user mandate 2026-10). */
	async function cycleProgress() {
		if (edit.isSaving || progressLocked) return;
		const current = normalizeProgress(topic.progress);
		const idx = PROGRESS_ORDER.indexOf(current);
		const next = PROGRESS_ORDER[(idx + 1) % PROGRESS_ORDER.length] ?? PROGRESS_ORDER[0];
		await saveField("progress", next);
	}

	async function saveStatusPick(status: string) {
		edit.isSaving = true;
		try {
			await topicsApi.updateStatus(topic.id, status as Topic["status"]);
			normalizeProps(status);
			menu.openMenu = null;
		} catch (e) {
			console.error("Failed to update status:", e);
		} finally {
			edit.isSaving = false;
		}
	}

	function normalizeProps(status: string) {
		// Business rule: completed tasks are 100% done (backend enforces too)
		topic.status = status as Topic["status"];
		if (status === "completed") (topic as any).progress = "complete";
	}

	function cycleStatus() {
		const currentStatus = normalizeStatus(topic.status);
		const currentIndex = STATUS_ORDER.indexOf(currentStatus);
		const nextIndex = (currentIndex + 1) % STATUS_ORDER.length;
		saveStatusPick(STATUS_ORDER[nextIndex]);
	}

	function saveSubject() {
		if (!subjectText.trim() || subjectText === topic.subject) {
			isEditingSubject = false;
			return;
		}
		saveField("subject", subjectText.trim());
		isEditingSubject = false;
	}

	function handleSubjectKeyDown(e: KeyboardEvent) {
		if (e.key === "Enter") {
			e.preventDefault();
			saveSubject();
		} else if (e.key === "Escape") {
			e.preventDefault();
			subjectText = topic.subject;
			isEditingSubject = false;
		}
	}

	function closeMenus() {
		menu.openMenu = null;
	}
</script>

<div class="topic-header-left">
    {#if onBack}
      <!-- Mobile: icon-only back (the stream crumb is hidden ≤767px —
           the label would crowd the one-line title row) -->
      <button class="back-btn" onclick={onBack} aria-label="Back">
        {viewport.isMobile ? "←" : "← Back"}
      </button>
    {/if}
    {#if headerStream}
      <!-- DM host stream has no browsable page — no crumb link in DMs -->
      <a href="/streams/{headerStream.id}" class="stream-badge" title="View stream: {headerStream.name}">
        <!-- Stream logo at the stream name: uploaded logo, or the stream's
             own hue chip (same identity language as the stream page header
             and the sidebar rail). -->
        <span class="stream-logo" style="--chip-h: {hueFromId(headerStream.id)}" aria-hidden="true">
          {#if headerStream.logo_url}
            <img class="stream-logo-img" src={headerStream.logo_url} alt="" loading="lazy" />
          {:else}
            <span class="stream-logo-fallback">💬</span>
          {/if}
        </span>
        <span class="stream-name">{headerStream.name}</span>
      </a>
    {/if}

    <!-- Emoji triggers: priority, progress, status (direct-pick menus).
         Draft notes carry no task meta — the note glyph replaces the trio.
         Simple topics (Stream Options 2026-11) carry the 💬 glyph instead
         — chat only, no task fields, no convert path. -->
    {#if isNote}
      <span class="note-glyph" title="Draft note — task commands convert it into a task">
        <span class="ph ph-note-pencil" aria-hidden="true"></span>
      </span>
    {:else if isSimple}
      <span class="note-glyph simple-glyph" title="Simple topic — chat only, no task fields">
        <span class="ph ph-chat-circle-text" aria-hidden="true"></span>
      </span>
    {/if}
    {#if !isDm && !isNote && !isSimple}
    <div class="topic-emojis" onclick={(e) => e.stopPropagation()}>
      <div class="menu-anchor">
        <button
          bind:this={menu.priorityTrigger}
          class="emoji-btn"
          onclick={() => (menu.openMenu = menu.openMenu === "priority" ? null : "priority")}
          title="Priority: {priorityInfo.label}"
          disabled={edit.isSaving}
        >{priorityInfo.emoji}</button>
        <OptionMenu
          open={menu.openMenu === "priority"}
          trigger={menu.priorityTrigger}
          onclose={closeMenus}
          items={priorityItems}
          onpick={(v) => saveField("priority", v)}
        />
      </div>

      <div class="menu-anchor">
        <button
          bind:this={menu.progressTrigger}
          class="emoji-btn"
          class:locked={progressLocked}
          onclick={cycleProgress}
          oncontextmenu={(e) => {
            e.preventDefault();
            if (progressLocked) return;
            menu.openMenu = menu.openMenu === "progress" ? null : "progress";
          }}
          title={progressLocked
            ? `Progress: ${progressInfo.label} — locked while the task is checked in`
            : `Progress: ${progressInfo.label} — click to advance, right-click for options`}
          disabled={edit.isSaving || progressLocked}
        >{progressInfo.emoji}</button>
        <OptionMenu
          open={menu.openMenu === "progress"}
          trigger={menu.progressTrigger}
          onclose={closeMenus}
          items={progressItems}
          onpick={(v) => saveField("progress", v)}
        />
      </div>

      <div class="menu-anchor">
        <button
          bind:this={menu.statusTrigger}
          class="emoji-btn"
          onclick={() => (menu.openMenu = menu.openMenu === "status" ? null : "status")}
          title="Status: {statusInfo.label}"
          disabled={edit.isSaving}
        >{statusInfo.emoji}</button>
        <OptionMenu
          open={menu.openMenu === "status"}
          trigger={menu.statusTrigger}
          onclose={closeMenus}
          items={statusMenuItems}
          onpick={(v) => saveStatusPick(v)}
        />
      </div>
    </div>

    {/if}
    {#if isEditingSubject}
      <input
        type="text"
        class="inline-edit-input"
        bind:value={subjectText}
        onkeydown={handleSubjectKeyDown}
        autofocus
      />
    {:else}
      {#if topic.topic_type === "dm" && dmPeerAvatar}
        <UserAvatar name={dmDisplayName} avatarUrl={dmPeerAvatar} size={20} colorKey={dmPeerId} profileUser={{ id: dmPeerId ?? dmPeerAvatar, name: dmDisplayName, avatar_url: dmPeerAvatar }} profileCtx={{ topicId: topic.id }} />
      {/if}
      <!-- Clicking the CURRENT TOPIC opens the detail DOCK (the board's
           exact panel — attachments/videos included, 2026-12-17). The
           accordion keeps its own chevron beside the title. -->
      <span
        class="topic-title"
        onclick={() => (onToggleDetail ? onToggleDetail() : toggleAccordion())}
        title={isSimple ? topic.subject : "Show topic content"}
      >
        {#if topic.topic_type === "dm"}{dmDisplayName || "Direct message"}{:else}{topic.subject}{/if}
      </span>
      {#if !isDm && !isNote && !isSimple}
        <button
          class="icon-btn subtle accordion-chev"
          title={accordionOpen ? "Hide task details" : "Task details"}
          aria-label={accordionOpen ? "Hide task details" : "Show task details"}
          onclick={toggleAccordion}
        ><span class="ph {accordionOpen ? 'ph-caret-up' : 'ph-caret-down'}"></span></button>
      {/if}
      <button
        class="icon-btn subtle"
        title="Rename"
        onclick={() => { subjectText = topic.subject; isEditingSubject = true; }}
      ><span class="ph ph-pencil-simple"></span></button>
    {/if}
</div>

<style>
  .back-btn {
    background: transparent;
    border: none;
    color: var(--accent);
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    padding: 4px 8px;
    border-radius: 4px;
    transition: background 0.15s;
  }
  .back-btn:hover { background: var(--bg-highlight); }

  .topic-header-left {
    display: flex;
    align-items: center;
    gap: 10px;
    flex: 1;
    min-width: 260px;
  }

  .stream-badge {
    display: flex;
    align-items: center;
    padding: 2px 6px;
    background: var(--bg-elevated);
    border-radius: 4px;
    text-decoration: none;
    color: var(--text-secondary);
    font-size: 11px;
    font-weight: 500;
    transition: background 0.15s, color 0.15s;
    flex-shrink: 0;
  }
  .stream-badge:hover { background: var(--bg-highlight); color: var(--text-primary); }
  .stream-name {
    max-width: 120px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* Stream logo slot inside the badge — uploaded logo over the stream's
     UUID-hue chip (16px: big enough to read the glyph, small enough to
     stay a crumb). Mirrors the stream page header at 34px. */
  .stream-logo {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    overflow: hidden;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    flex-shrink: 0;
    margin-right: 4px;
  }
  .stream-logo-img {
    width: 100%;
    height: 100%;
    object-fit: contain;
    border-radius: 4px;
    border: 1px solid hsl(var(--chip-h, 220) 58% 38%);
    box-sizing: border-box;
  }
  .stream-logo-fallback {
    width: 100%;
    height: 100%;
    display: flex;
    align-items: center;
    justify-content: center;
    background: hsl(var(--chip-h, 220) 58% 38%);
    font-size: 9px;
    line-height: 1;
  }

  /* Emoji trigger group (priority / progress / status) — compact cluster */
  .topic-emojis {
    display: flex;
    align-items: center;
    gap: 0;
    flex-shrink: 0;
  }
  /* Draft note glyph — occupies the emoji trio's slot so the title row
     rhythm stays identical between a note and a task. */
  .note-glyph {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    width: 22px;
    height: 22px;
    flex-shrink: 0;
    border-radius: 6px;
    background: color-mix(in srgb, var(--accent) 14%, transparent);
    color: var(--accent);
    font-size: 14px;
    line-height: 1;
    margin-right: 4px;
  }

  /* SIMPLE variant — same slot as the note glyph, chat-green tint
     (Stream Options 2026-11). */
  .note-glyph.simple-glyph {
    background: color-mix(in srgb, var(--status-completed, #34d399) 16%, transparent);
    color: var(--status-completed, #34d399);
  }
  .emoji-btn {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 6px;
    font-size: 14px;
    line-height: 1;
    padding: 3px 2px;
    cursor: pointer;
    transition: background 0.15s, border-color 0.15s, transform 0.15s;
  }
  .emoji-btn:hover {
    background: var(--bg-highlight);
    transform: scale(1.12);
  }
  .emoji-btn:disabled { opacity: 0.6; cursor: default; }
  /* checked-in progress lock — same dim, explicit "no" cursor */
  .emoji-btn.locked:disabled { cursor: not-allowed; }

  .topic-title {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-primary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    cursor: pointer;
    transition: color 0.15s;
  }
  .topic-title:hover { color: var(--accent); }

  .inline-edit-input {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-primary);
    background: var(--bg-elevated);
    border: 1px solid var(--accent);
    border-radius: 4px;
    padding: 2px 8px;
    width: 100%;
    min-width: 150px;
    outline: none;
  }

  .icon-btn.subtle {
    background: transparent;
    border: none;
    color: var(--text-tertiary);
    cursor: pointer;
    font-size: 10px;
    padding: 2px;
    opacity: 0;
    transition: opacity 0.15s;
    flex-shrink: 0;
  }
  .topic-header-left:hover .icon-btn.subtle { opacity: 1; }

  .menu-anchor { position: relative; display: inline-flex; }

  /* ── RESPONSIVE TITLE ROW (2026-12-18) — desktop-narrow columns only
	   (≥768px viewport; phones keep their own tested layout). The query
	   container is TopicHeader's .topic-header — the header's real width,
	   not the viewport, decides. ≤700px the row just relaxes its min-width;
	   ≤480px the title bar collapses to back · chevron · title · call ·
	   light — the user's "hide the title bar, keep the call button" ask. */
  @container (max-width: 700px) {
	  @media (min-width: 768px) {
		  .topic-header-left { min-width: 0; }
	  }
  }
  @container (max-width: 480px) {
	  @media (min-width: 768px) {
		  .topic-header-left { min-width: 0; }
		  .stream-badge,
		  .topic-emojis,
		  .note-glyph { display: none; }
		  .topic-header-left .icon-btn.subtle { display: none; }
		  /* the details accordion stays reachable — one visible affordance */
		  .topic-header-left .accordion-chev {
			  display: inline-flex;
			  opacity: 1;
		  }
	  }
  }

  @media (max-width: 767px) {
    /* The stream crumb, the emoji trio
       (priority/progress/status pickers) and the rename pencil are
       low-priority here and collapse into the header's ⋮ kebab sheet —
       nothing is deleted, just one call away instead of in the bar. */
    .topic-header-left {
      min-width: 0;
      flex: 1;
      flex-wrap: nowrap;
      gap: 2px;
    }
    .back-btn {
      flex-shrink: 0;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: var(--tap-min);
      height: var(--tap-min);
      padding: 0;
      font-size: 16px;
      line-height: 1;
    }
    .stream-badge { display: none; }
    .topic-emojis { display: none; }
    .icon-btn.subtle { display: none; }
    .note-glyph { width: 28px; height: 28px; margin-right: 0; }
    .topic-title {
      font-size: 14px;
      white-space: normal;
      overflow-wrap: anywhere;
      min-width: 0;
      line-height: 1.35;
      /* the tap that toggles the details accordion — give it height */
      padding: 8px 0;
      min-height: var(--tap-min);
      display: inline-flex;
      align-items: center;
    }
    .inline-edit-input { min-width: 0; flex: 1; }
  }
</style>
