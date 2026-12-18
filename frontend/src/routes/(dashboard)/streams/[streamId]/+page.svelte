<script lang="ts">
  import { goto } from "$app/navigation";
  import { page } from "$app/stores";
  import { fly } from "svelte/transition";
  import { untrack } from "svelte";
  import { getApiUrl } from "$lib/api/config";
  import { streamIconClass } from "$lib/utils/stream-icon";
  import CreateTopicModal from "$lib/components/CreateTopicModal.svelte";
  import OptionMenu, { type OptionMenuItem } from "$lib/components/OptionMenu.svelte";
  import SprintStrip from "$lib/components/SprintStrip.svelte";
  import StreamLobby from "$lib/components/StreamLobby.svelte";
  import ReadingRoom from "$lib/components/ReadingRoom.svelte";
  import ImageCropModal from "$lib/components/ImageCropModal.svelte";
  import EditStreamModal from "$lib/components/EditStreamModal.svelte";
  import Modal from "$lib/components/Modal.svelte";
  import StreamTaskBoard from "./StreamTaskBoard.svelte";
  import { bumpSprintCaches, streamsApi } from "$lib/services/api";
  import { mediaApi } from "$lib/services/api";
  import { getSessionUser, getSessionUserId } from "$lib/services/session";
  import { confirmDialog, alertDialog } from "$lib/services/dialogs.svelte";
  import { streamStatuses } from "$lib/services/stream-statuses.svelte";
  import type {
    Stream,
    Topic,
    TopicParticipantsInfo,
  } from "$lib/types";
  import { fetchUsers } from "$lib/utils/mentions";
  import { hueFromId } from "$lib/utils/identity";
  import {
    loadSortPreference,
    type SortConfig,
    type SortDirection,
    saveSortPreference,
  } from "$lib/utils/sorting";
  import { renderMarkdown } from "$lib/utils/markdown";
  import { createStreamViewState } from "./stream-view-state.svelte";
  import { createStreamBoardState } from "./stream-board-state.svelte";
  import { Term } from "$lib/services/vocabulary";
  import { computeLobbyStats, sprintDaysLeft, sprintRange } from "./stream-board-helpers";

  let streamId = $derived($page.params.streamId);

  if (!streamId) {
    goto("/dashboard");
  }

  let stream = $state<Stream | null>(null);
  let allTopics = $state<Topic[]>([]);
  let filteredTopics = $state<Topic[]>([]);
  let loading = $state(true);
  let loadStreamRetried = false;
  // Full stream editing dialog (2026-10) — replaces the inline rename strip.
  let showEditModal = $state(false);
  function handleStreamEdited(updated: Stream) {
    stream = updated;
    streamStatuses.set(String(streamId), updated.statuses ?? null);
  }

  // Stream logo upload (owner/superuser only) — cropped/auto-resized image via mediaApi
  let streamLogoInput: HTMLInputElement | null = $state(null);
  let uploadingStreamLogo = $state(false);
  /** Picked file waiting in the crop editor (rect/circle, ≤ 512px out). */
  let pendingStreamLogoCrop = $state<File | null>(null);
  const isStreamOwner = $derived(Boolean(
    stream &&
      (() => {
        const me = getSessionUser() as { id?: string; isSuperuser?: boolean; is_superuser?: boolean } | null;
        if (!me) return false;
        return Boolean(me.isSuperuser || me.is_superuser || (me.id && String(stream?.owner_id ?? "") === String(me.id)));
      })(),
  ));

  async function handleStreamLogoChange(event: Event) {
    const input = event.target as HTMLInputElement;
    const file = input.files?.[0];
    input.value = "";
    if (!file || !stream) return;
    // images go through the crop editor first (rect default, circle
    // available) and leave it auto-resized to ≤ 512px
    if (file.type.startsWith("image/")) {
      pendingStreamLogoCrop = file;
      return;
    }
    await uploadStreamLogoFile(file);
  }

  async function uploadStreamLogoFile(file: File) {
    if (!stream) return;
    uploadingStreamLogo = true;
    try {
      const { url } = await mediaApi.uploadStreamLogo(stream.id, file);
      stream = { ...stream, logo_url: url };
    } catch (e: any) {
      console.error("Stream logo upload failed:", e);
      void alertDialog({
        title: "Upload failed",
        message: e?.message || "Failed to upload stream logo",
        tone: "error",
      });
    } finally {
      uploadingStreamLogo = false;
    }
  }

  async function removeStreamLogo() {
    if (!stream) return;
    try {
      await mediaApi.deleteStreamLogo(stream.id);
      stream = { ...stream, logo_url: null };
    } catch (e: any) {
      console.error("Stream logo removal failed:", e);
    }
  }

  // Sorting state
  let sortConfig = $state<SortConfig>(loadSortPreference());
  // "User's Recent" context: my user id (the visited map lives in the
  // board module now).
  const myUserId = getSessionUserId();

  // Workspace users (assignee picker + avatar names)
  let users = $state<Array<{ id: string; name: string; email?: string }>>([]);

  // Per-topic participants + message counts (from the batched endpoint)
  let participantsInfo = $state<Record<string, TopicParticipantsInfo>>({});

  // Create topic modal state
  let showCreateModal = $state(false);


  // F7: lobby ⇄ tasks view switching (lobby/tasks/reading) lives in
  // ./stream-view-state.svelte.ts — resolution order preserved verbatim:
  // Routing: `?view=tasks` / `?view=reading` are explicit; the bare route opens the REMEMBERED surface (first visit → Lobby).
  // Stream Options (2026-11): the gates getter folds the stream's surface
  // availability in — no Tasks button in simple mode, no Lobby when
  // lobbyEnabled=false; requested-but-disabled surfaces fall back.
  const viewState = createStreamViewState(() =>
    stream
      ? { simple: stream.mode === "simple", lobbyEnabled: stream.lobby_enabled !== false }
      : null,
  );
  const view = $derived(viewState.view);
  const setView = viewState.setView;

  // ── Stream Options gates (2026-11) ──
  // simple mode: chat-only stream — no Tasks surface/SprintStrip/header
  // task stats, and the ＋ flow creates simple topics only.
  // lobbyEnabled=false: soft-hide the Lobby surface everywhere.
  const isSimpleMode = $derived(stream?.mode === "simple");
  const lobbyOn = $derived(stream?.lobby_enabled !== false);

  // The stream lands AFTER mount (async getById) — coerce a remembered/
  // explicit view that the gates forbid (e.g. remembered=tasks on a
  // simple stream → lobby, or reading when the lobby is off). No pref
  // write, no URL rewrite: it's a fallback, not a choice.
  $effect(() => {
    viewState.coerceToGates(
      stream
        ? { simple: stream.mode === "simple", lobbyEnabled: stream.lobby_enabled !== false }
        : null,
    );
  });

  // GTD bulk-selection menu surface (the sprint OptionMenu is page-local UI)
  let bulkSprintMenu = $state(false);
  let bulkSprintTrigger: HTMLButtonElement | null = $state(null);

  // ── Multi-select → GROUP (2026-12, BasKet-style) ─────────────────────
  // "Group" opens the picker: choose ONE selected task as the leader, or
  // type a name to create a NEW parent topic. Everything selected then
  // files under it (parent_topic_id) — the group shows nested on the
  // board + sidebar and drags as one everywhere.
  let groupPickerOpen = $state(false);
  let groupLeaderId = $state<string | null>(null);
  let groupNewName = $state("");
  let groupBusy = $state(false);

  const groupChoices = $derived.by(() => {
    const byId = new Map(board.allTopics.map((t) => [t.id, t]));
    return board.selectedIds
      .map((id) => byId.get(id))
      .filter((t): t is Topic => Boolean(t));
  });

  function openGroupPicker() {
    groupLeaderId = board.selectedIds.length === 1 ? board.selectedIds[0] : null;
    groupNewName = "";
    groupPickerOpen = true;
  }

  async function applyGrouping() {
    if (groupBusy || !groupLeaderId && !groupNewName.trim()) return;
    groupBusy = true;
    try {
      if (groupNewName.trim()) {
        await board.bulkGroupUnderNewParent(groupNewName.trim());
      } else if (groupLeaderId) {
        await board.bulkGroupUnderLeader(groupLeaderId);
      }
      groupPickerOpen = false;
    } finally {
      groupBusy = false;
    }
  }

  // Mobile (≤767px) kebab: the low-priority header chrome — mark-all-read,
  // edit and delete — folds into ONE ⋮ menu (the .mobile-only trigger in
  // the header). Desktop keeps its own buttons; nothing is removed, just
  // one call away instead of six 24px icons in a phone header.
  let kebabMenuOpen = $state(false);
  let kebabTrigger: HTMLButtonElement | null = $state(null);
  const kebabItems = $derived.by(() => {
    const items: OptionMenuItem[] = [];
    if (board.streamUnreadTotal > 0) {
      items.push({
        value: "readall",
        label: `Mark all read (${board.streamUnreadTotal > 99 ? "99+" : board.streamUnreadTotal} unread)`,
        emoji: "ph ph-checks",
        disabled: board.readAllBusy,
      });
    }
    items.push({ value: "edit", label: "Edit stream…", emoji: "✎" });
    items.push({ value: "delete", label: "Delete project…", emoji: "🗑" });
    return items;
  });
  function handleKebabPick(value: string) {
    kebabMenuOpen = false;
    if (value === "readall") void board.markStreamRead();
    else if (value === "edit") showEditModal = true;
    else if (value === "delete") void deleteStream();
  }

  // ── Board domain factory (2026-10 extraction): topics + paging, pins,
  // sprints, the group-by cluster, TaskFilterBar glue, per-group pagination,
  // GTD bulk selection and read-all live in ./stream-board-state.svelte.ts.
  const board = createStreamBoardState({
    streamId: () => streamId ?? "",
    myUserId: myUserId ?? "",
    getUsers: () => users,
    getSortConfig: () => sortConfig,
    isTasksView: () => view === "tasks",
    // Stream Options (2026-11): simple-mode streams are chat-only — the
    // board never fetches its group pages for them (boot-budget rule:
    // no wasted requests for an unreachable view).
    isSimpleStream: () => stream?.mode === "simple",
    // Sprint kill switch (2026-11-16): disabled streams skip the sprint
    // stats + doc-unread fetches (the strip renders the whisper only).
    sprintsDisabled: () => stream?.sprints_disabled === true,
  });
  // Board verbs are reached through `board.*` — destructuring the state
  // container would only capture its initial shape (svelte/e(state_referenced_locally)).

  // Status groups rendered as sections. A stream's custom workflow
  // (stream.statuses) replaces the global vocabulary when present.
  $effect(() => {
    streamStatuses.ensure();
  });

  // Board keyboard layer (quick keys, `gl`/`gt`, quick call) lives in
  // StreamTaskBoard.svelte — it is mounted only while the tasks view shows.
  // The StreamLobby `sf-stream-view` DOM-event contract lives in
  // ./stream-view-state.svelte.ts.

  /** F7: lobby rail rollup (server-paginated total + loaded-topic states). */
  const lobbyStats = $derived(computeLobbyStats(board.allTopics, board.totalTopics));

  // Pending self-retry handle — cleared on destroy so the timer can never
  // fire after the page is gone (the old bare setTimeout survived unmount/
  // navigation and kept calling the API — stray extra boot-burst requests).
  let loadStreamRetryTimer: ReturnType<typeof setTimeout> | null = null;

  async function loadStream() {
    if (!streamId) return;
    try {
      // Cached service call (perf 2026-10): coalesces with the layout's
      // access probe — one GET /streams/{id} per boot instead of two.
      const data = await streamsApi.getById(streamId);
      stream = data;
      // Write the stream's own workflow into the shared statuses cache —
      // reliable even when the bulk streams fetch hiccups at boot.
      streamStatuses.set(String(streamId), data.statuses ?? null);
    } catch (e) {
      console.error("Failed to load stream:", e);
      // One delayed self-retry: the post-login request burst can transiently
      // fail proxied fetches; without a retry the custom status workflow
      // (and stream header) never loads until a manual refresh.
      if (!loadStreamRetried) {
        loadStreamRetried = true;
        loadStreamRetryTimer = setTimeout(() => void loadStream(), 1500);
      }
    } finally {
      loading = false;
    }
  }

  $effect(() => {
    if (streamId) {
      // ⚠ untrack (flood fix 2026-10-22): loadSprints' isSimpleStream gate
      // reads `stream` synchronously, which put `stream` in THIS effect's
      // deps. Every loadStream resolution then re-ran the whole boot burst:
      // Svelte wraps each object assignment in a NEW proxy ($.set's
      // should_proxy), so `stream = data` never compares equal and the
      // effect re-fired forever — re-sending the UNCACHED reads (pins,
      // unread summary, users) ~500×/s (109k requests in 26s observed) and
      // wedging every browser connection with pending pins calls.
      // `streamId` above still re-runs us on navigation; nothing in the
      // boot set legitimately depends on `stream` (it lands after mount).
      untrack(() => {
        loadStream();
        board.loadTopics();
        loadParticipants();
        fetchUsers().then((list) => (users = list));
        setupWebSocketListeners();
      });
    }
  });

  // Destroy-only effect (no reactive deps): drop a pending retry when the
  // component unmounts — never schedule past death either (the only caller
  // left alive is the timer itself, which this clears).
  $effect(() => {
    return () => {
      if (loadStreamRetryTimer) {
        clearTimeout(loadStreamRetryTimer);
        loadStreamRetryTimer = null;
      }
    };
  });

  // Per-topic participants + message counts (one batched request)
  async function loadParticipants() {
    if (!streamId) return;
    try {
      const res = await streamsApi.getParticipants(streamId);
      participantsInfo = res.topics || {};
    } catch (e) {
      console.error("Failed to load participants:", e);
    }
  }


  let participantsDebounce: ReturnType<typeof setTimeout> | null = null;
  function scheduleParticipantsRefresh() {
    if (participantsDebounce) clearTimeout(participantsDebounce);
    participantsDebounce = setTimeout(() => {
      // perf(2026-10-25): the participants rollup holds a 60s window now —
      // an un-bumped event reload inside it would be swallowed.
      import("$lib/services/api").then(({ bumpParticipantsCache }) => {
        if (streamId) bumpParticipantsCache(streamId);
        void loadParticipants();
      });
    }, 2000);
  }

  // Realtime: merge topic payloads; refresh participants on message activity
  let wsListenersBound = false;
  async function setupWebSocketListeners() {
    if (wsListenersBound) return;
    wsListenersBound = true;
    const { wsService } = await import("$lib/services/websocket");

    function applyTopicPayload(topic: any, isNew = false) {
      if (!topic?.id || topic.stream_id !== streamId) return;
      if (isNew) {
        // a task arrived: merge it AND let its group page pick it up
        board.applyTopicUpdate(topic);
        board.scheduleStructuralRefresh();
      } else {
        // patches + a debounced refresh when the change moves the task
        // between groups (status / sprint membership)
        board.handleTopicUpdated(topic.id, topic);
      }
    }

    wsService.on("topic.created", (data: any) => applyTopicPayload(data.topic, true));
    wsService.on("topic.updated", (data: any) => applyTopicPayload(data.topic));
    wsService.on("topic.status_changed", (data: any) =>
      applyTopicPayload(data.topic),
    );
    wsService.on("topic.sprint_changed", (data: any) => {
      // Bulk moves broadcast ONLY this event (no full topic payload) —
      // without it the board never hears a sprint move made elsewhere
      // (another tab/user) and cards sit frozen in the old sprint. The
      // patch rides handleTopicUpdated: pool merge + debounced group
      // refresh moves the card between sections live.
      if (data.topic_id && data.stream_id === streamId) {
        board.handleTopicUpdated(data.topic_id, {
          id: data.topic_id,
          sprint_id: data.sprint_id ?? null,
        });
      }
    });
    wsService.on("topic.deleted", (data: any) => {
      if (data.topic_id) {
        board.forgetTopic(data.topic_id);
      }
    });
    wsService.on("topic.moved", (data: any) => {
      // F7 v3: /move — drop the topic when it left this project, take it in
      // when it arrived (the authoritative topic payload rides the event).
      if (data.old_stream_id === streamId) {
        board.transferOutTopic(data.topic_id);
      } else if (data.new_stream_id === streamId && data.topic) {
        board.transferInTopic(data.topic);
      }
    });
    wsService.on("message.created", (data: any) => {
      if (data.stream_id === streamId) {
        scheduleParticipantsRefresh();
        // sprint scope-doc badges (2026-11): honest debounced recompute
        board.scheduleDocUnreadRefresh();
      }
    });
    wsService.on("message.deleted", (data: any) => {
      // the event rides on stream:{id} channels — without the stream check a
      // delete ANYWHERE re-bumped this stream's rollup cache + refetch
      if (data?.stream_id === streamId) scheduleParticipantsRefresh();
    });
    // A scope doc was read (this tab via mark-read, another tab/session via
    // the personal-channel topic.read) — drop that sprint badge locally.
    wsService.on("topic.read", (data: any) => {
      if (data?.stream_id === streamId) board.clearTopicDocUnread(data.topic_id);
    });
    // Read-all from ANOTHER surface of mine (sidebar/dashboard/other tab) —
    // clear this page's unread chips without a refetch.
    wsService.on("stream.read_all", (data: any) => {
      if (data?.stream_id === streamId) {
        board.clearAllUnreadLocally();
        board.clearAllDocUnread();
      }
    });
    // Sprint planning (2026-10): the sprint lifecycle changed somewhere —
    // re-read the list (+ per-sprint stats) and refresh the group pages.
    // ⚠ bump the 60s sprint cache FIRST — without it the coalescer swallows
    // the reload and a sprint planned in ANOTHER tab/user's session never
    // appears on this board (reproduced: plan in tab B → tab A shows
    // nothing until a manual reload).
    const sprintChanged = (data: any) => {
      // SYNCHRONOUS bump — an async import would resolve after loadSprints()
      // started its fetch and the coalescer would serve the stale list.
      bumpSprintCaches(data?.stream_id ?? streamId);
      void board.loadSprints();
      board.scheduleStructuralRefresh();
    };
    wsService.on("sprint.started", sprintChanged);
    wsService.on("sprint.updated", sprintChanged);
    wsService.on("sprint.closed", sprintChanged);
    wsService.on("sprint.planned", sprintChanged);
    wsService.on("sprint.deleted", sprintChanged);
  }




  function handleSortChange(
    option: "hot" | "recent" | "status" | "updated" | "activity" | "progress",
    direction?: SortDirection,
  ) {
    // explicit direction: the board's unread badge flips the sort to
    // Hot + desc in one go (unread-first only reads right descending)
    sortConfig = direction
      ? { ...sortConfig, option, direction }
      : { ...sortConfig, option };
    saveSortPreference(sortConfig);
  }

  function handleDirectionToggle() {
    sortConfig = {
      ...sortConfig,
      direction: sortConfig.direction === "asc" ? "desc" : "asc",
    };
    saveSortPreference(sortConfig);
  }



  async function deleteStream() {
    if (
      !(await confirmDialog({
        title: "Delete stream",
        message: "Are you sure you want to delete this stream? This cannot be undone.",
        confirmText: "Delete",
        danger: true,
      }))
    )
      return;

    try {
      const token = localStorage.getItem("token");
      const headers: Record<string, string> = {};
      if (token) headers["Authorization"] = `Bearer ${token}`;

      const res = await fetch(getApiUrl(`/streams/${streamId}`), {
        method: "DELETE",
        headers,
      });

      if (res.ok) {
        goto("/dashboard");
      }
    } catch (e) {
      console.error("Failed to delete stream:", e);
    }
  }

  function handleCreateSuccess(topicId: string) {
    // Reload sprints/pins AND let the group pages pick the new task up
    board.loadTopics();
    board.scheduleStructuralRefresh();
    import("$lib/services/api").then(({ bumpParticipantsCache }) => {
      // the rollup gains a per-topic row for the new task — bump the window
      if (streamId) bumpParticipantsCache(streamId);
      void loadParticipants();
    });
    showCreateModal = false;
  }



</script>

{#if loading}
  <div class="loading">Loading stream...</div>
{:else if stream}
  <div class="stream-view" style="view-transition-name: stream-content">
    <div class="stream-view-header">
      <div class="stream-logo-wrap" style="--chip-h: {hueFromId(stream.id)}">
        {#if stream.logo_url}
          <img class="stream-logo-img" src={stream.logo_url} alt={`${stream.name} logo`} />
        {:else}
          <!-- phosphor icon fallback sits on the stream's own UUID hue tile
               (legacy stored emojis map via streamIconClass) -->
          <div class="stream-icon {streamIconClass(stream.icon) || 'ph ph-chats-circle'}" aria-hidden="true"></div>
        {/if}
        {#if isStreamOwner}
          <button
            type="button"
            class="stream-logo-edit"
            onclick={() => streamLogoInput?.click()}
            title="Upload stream logo (SVG or PNG)"
            disabled={uploadingStreamLogo}
          >
            <i class="ph ph-{uploadingStreamLogo ? 'spinner-gap' : 'camera'}"></i>
          </button>
          <input
            bind:this={streamLogoInput}
            type="file"
            accept="image/svg+xml,image/png"
            style="display:none"
            onchange={handleStreamLogoChange}
            aria-label="Upload stream logo"
          />
          {#if stream.logo_url}
            <button type="button" class="stream-logo-remove" onclick={removeStreamLogo} title="Remove logo">
              <i class="ph ph-x"></i>
            </button>
          {/if}
        {/if}
      </div>

      <div class="stream-info">
          <h1 class="stream-name">{stream.name}</h1>
          {#if stream.description}
            <div class="stream-desc-wrap">
              <span class="stream-desc-inline">{stream.description}</span>
              <!-- Description composers accept markdown (images/files) — the
                   hover card renders it; the inline hint stays one line. -->
              <div class="stream-desc-pop" role="tooltip">
                <!-- eslint-disable-next-line svelte/no-at-html-tags -- markdown rendered with escaping -->
                {@html renderMarkdown(stream.description)}
              </div>
            </div>
          {/if}
          <!-- Simple-mode streams are chat-only — no task stats line
               (Stream Options 2026-11). -->
          {#if !isSimpleMode}
            <span class="stream-stats-inline" title="Tasks in this project">
              {board.totalTopics} tasks · {board.allTopics.filter(
                (t) => t.status === "in_progress" || t.status === "in-progress",
              ).length} in progress · {board.allTopics.filter(
                (t) => t.status === "completed",
              ).length} done
            </span>
          {/if}
        </div>
        <div class="stream-actions">
          <!-- F7: lobby ⇄ tasks switcher; stream overhaul adds the Reading Room.
               Stream Options (2026-11): no Tasks button in simple mode; the
               Lobby button hides when lobbyEnabled=false (soft-hide). -->
          <div class="view-switcher" role="tablist" aria-label="Stream view">
            {#if lobbyOn}
              <button
                class="vw"
                class:active={view === "lobby"}
                role="tab"
                aria-selected={view === "lobby"}
                aria-label="Lobby"
                onclick={() => setView("lobby")}
                title="Bird's-eye activity feed for this stream"
              >
                <i class="ph ph-eye"></i> <span class="vw-label">{Term("lobby")}</span>
              </button>
            {/if}
            {#if !isSimpleMode}
              <button
                class="vw"
                class:active={view === "tasks"}
                role="tab"
                aria-selected={view === "tasks"}
                aria-label="Tasks"
                onclick={() => setView("tasks")}
                title="Grouped task list"
              >
                <i class="ph ph-list"></i> <span class="vw-label">Tasks</span>
              </button>
            {/if}
            <button
              class="vw"
              class:active={view === "reading"}
              role="tab"
              aria-selected={view === "reading"}
              aria-label="Reading room"
              onclick={() => setView("reading")}
              title="Documents, files, links and saved messages — browsable in one place"
            >
              <i class="ph ph-books"></i> <span class="vw-label">Reading room</span>
            </button>
          </div>
          {#if board.streamUnreadTotal > 0}
            <!-- Read-all (2026-10): everything unread in THIS stream, one
                 click — matches the sidebar/dashboard affordance -->
            <button
              class="top-btn icon-only readall-btn hide-mobile"
              onclick={board.markStreamRead}
              disabled={board.readAllBusy}
              title="Mark all read ({board.streamUnreadTotal > 99 ? '99+' : board.streamUnreadTotal} unread)"
              aria-label="Mark all messages in this stream as read"
            >
              <i class="ph {board.readAllBusy ? 'ph-circle-notch spin' : 'ph-checks'}"></i>
            </button>
          {/if}
          <button
            class="top-btn icon-only hide-mobile"
            onclick={() => (showEditModal = true)}
            title="Edit this stream — name, description, visibility, workflow"
          >
            ✎
          </button>
          <button
            class="top-btn icon-only"
            onclick={() => (showCreateModal = true)}
            title={isSimpleMode ? "New topic" : "New task with full details"}
          >
            ＋
          </button>
          <button
            class="top-btn icon-only top-btn-danger hide-mobile"
            onclick={deleteStream}
            title="Delete this project"
          >
            🗑
          </button>
          <!-- Mobile kebab (≤767px): read-all / edit / delete live in here
               so the phone header carries only ＋ and ⋮. Desktop hides it. -->
          <div class="kebab-anchor mobile-only">
            <button
              bind:this={kebabTrigger}
              class="top-btn icon-only"
              onclick={() => (kebabMenuOpen = !kebabMenuOpen)}
              title="More stream actions"
              aria-label="More stream actions"
              aria-expanded={kebabMenuOpen}
            >
              ⋮
            </button>
            <OptionMenu
              open={kebabMenuOpen}
              trigger={kebabTrigger}
              align="right"
              items={kebabItems}
              onclose={() => (kebabMenuOpen = false)}
              onpick={handleKebabPick}
            />
          </div>
        </div>
    </div>

    <!-- Sprint strip: the stream's active sprint + the sprint planner (both views).
         V3: phones get the board toolbar's LAZY sprint panel instead (mounted
         only while open — no duplicate fetches), so this desktop instance is
         hidden ≤767px via the global utility. Stream Options (2026-11):
         simple-mode streams have no sprints — the strip never renders there.
         The strip itself collapses when the stream disabled sprints. -->
    {#if !isSimpleMode}
      <div class="hide-mobile">
        <!-- canManage: sprint automation toggles are a stream-owner/SU lever -->
        <SprintStrip
          streamId={streamId!}
          {board}
          canManage={isStreamOwner}
          sprintsDisabled={stream?.sprints_disabled === true}
        />
      </div>
    {/if}

    {#if view === "lobby"}
      <!-- F7 Stream Lobby: bird's-eye feed of every child-topic activity -->
      <StreamLobby
        streamId={streamId!}
        streamName={stream?.name ?? ""}
        topics={board.allTopics}
        stats={lobbyStats}
        participantsInfo={participantsInfo}
        {stream}
      />
    {:else if view === "reading"}
      <!-- Stream overhaul: the stream's reading room -->
      <ReadingRoom streamId={streamId!} />
    {:else}
      <!-- Task board (2026-10 extraction): markup + scoped CSS live in
           StreamTaskBoard.svelte; board data in stream-board-state.svelte.ts -->
      <StreamTaskBoard
        streamId={streamId!}
        streamName={stream?.name ?? ""}
        {board}
        {users}
        {participantsInfo}
        {sortConfig}
        {setView}
        canManage={isStreamOwner}
        sprintsDisabled={stream?.sprints_disabled === true}
        onSortChange={handleSortChange}
        onDirectionToggle={handleDirectionToggle}
        onQuickCreated={board.handleQuickCreated}
      />
    {/if}
  </div>

  <!-- Bulk action bar: mark many tasks in one go -->
  {#if board.selectionMode}
    <div class="bulk-bar" transition:fly={{ y: 24, duration: 180 }}>
      <span class="bulk-count"
        >{board.selectedIds.length} selected</span
      >
      <span class="bulk-sep"></span>
      <button
        class="bulk-btn bulk-complete"
        disabled={board.bulkBusy || board.selectedIds.length === 0}
        onclick={() => board.bulkSetStatus("completed")}
        title="Mark all selected as completed"
      >
        ✓ Complete
      </button>
      <button
        class="bulk-btn"
        disabled={board.bulkBusy || board.selectedIds.length === 0}
        onclick={() => board.bulkSetStatus("in_progress")}
        title="Reopen all selected tasks"
      >
        ↩ Reopen
      </button>
      <div class="bulk-sprint-anchor">
        <button
          bind:this={bulkSprintTrigger}
          class="bulk-btn"
          disabled={board.bulkBusy || board.selectedIds.length === 0}
          onclick={() => (bulkSprintMenu = !bulkSprintMenu)}
          title="Add all selected tasks to a sprint"
        >
          ⚡ Sprint
        </button>
        <!-- was a hand-rolled .menu with NO styles anywhere (unstyled
             in-flow buttons) — the shared OptionMenu fixes it and adds
             keyboard nav; Popover flips it above the bottom bar. -->
        <OptionMenu
          open={bulkSprintMenu}
          trigger={bulkSprintTrigger}
          align="right"
          items={board.bulkSprintItems}
          onclose={() => (bulkSprintMenu = false)}
          onpick={(v) => { bulkSprintMenu = false; board.bulkAssignSprint(v === "__none__" ? null : v); }}
        />
      </div>
      <!-- 2026-12: file every selected task under a leader — BasKet-style
           group formation from the selection mode. -->
      <button
        class="bulk-btn"
        disabled={board.bulkBusy || board.selectedIds.length === 0}
        onclick={openGroupPicker}
        title="File all selected tasks under a group leader (or a new parent topic)"
      >
        ⊕ Group
      </button>
      <button
        class="bulk-btn bulk-danger"
        disabled={board.bulkBusy || board.selectedIds.length === 0}
        onclick={board.bulkDelete}
        title="Delete all selected tasks"
      >
        🗑 Delete
      </button>
      <span class="bulk-sep"></span>
      <button class="bulk-btn bulk-cancel" onclick={board.exitSelectionMode}>✕</button>
    </div>
  {/if}

  <!-- Group picker: choose the leader (radio) or name a NEW parent topic.
       Modal per the no-native-dialogs rule; opaque surface. -->
  {#if groupPickerOpen}
    <Modal onclose={() => (groupPickerOpen = false)}>
      <div class="group-picker">
        <h3>Group {board.selectedIds.length} task{board.selectedIds.length === 1 ? "" : "s"}</h3>
        <p class="group-hint">
          Pick the <strong>group leader</strong> — everything else files under it.
          Or type a name to create a <strong>new parent topic</strong> instead.
        </p>
        <div class="group-choices" role="radiogroup" aria-label="Group leader">
          {#each groupChoices as choice (choice.id)}
            <label class="group-choice" class:picked={groupLeaderId === choice.id && !groupNewName.trim()}>
              <input
                type="radio"
                name="group-leader"
                checked={groupLeaderId === choice.id}
                onchange={() => { groupLeaderId = choice.id; groupNewName = ""; }}
              />
              <span class="choice-title">{choice.subject}</span>
            </label>
          {/each}
        </div>
        <div class="group-new">
          <label for="group-new-name">…or new parent topic</label>
          <input
            id="group-new-name"
            type="text"
            placeholder="e.g. Q1 launch"
            bind:value={groupNewName}
            oninput={() => { if (groupNewName.trim()) groupLeaderId = null; }}
          />
        </div>
        <div class="group-actions">
          <button class="group-btn" onclick={() => (groupPickerOpen = false)} disabled={groupBusy}>Cancel</button>
          <button
            class="group-btn group-confirm"
            onclick={applyGrouping}
            disabled={groupBusy || (!groupLeaderId && !groupNewName.trim())}
          >
            {groupBusy ? "Grouping…" : groupNewName.trim() ? "Create & file" : "File under leader"}
          </button>
        </div>
      </div>
    </Modal>
  {/if}

  {#if showCreateModal}
    <CreateTopicModal
      isOpen={showCreateModal}
      streamId={streamId ?? null}
      forceSimple={isSimpleMode}
      onClose={() => (showCreateModal = false)}
      onSuccess={handleCreateSuccess}
      wide={false}
    />
  {/if}

  <!-- Full stream editing dialog (2026-10 overhaul) — identity (name,
       description, icon), visibility + team management, the custom status
       workflow and the danger zone (archive/delete) -->
  {#if showEditModal && stream}
    <EditStreamModal
      isOpen={showEditModal}
      {stream}
      onClose={() => (showEditModal = false)}
      onSuccess={handleStreamEdited}
      onDeleted={() => goto("/dashboard")}
    />
  {/if}

{:else}
  <div class="error">Stream not found</div>
{/if}

<style>
  .loading {
    text-align: center;
    padding: 60px;
    color: var(--text-tertiary);
    font-size: 12px;
  }

  .stream-view {
    display: flex;
    flex-direction: column;
    height: 100%;
    overflow: hidden;
    /* RESPONSIVE (2026-12-18): this column gets squeezed by the sidebar,
       the user panel and the call dock — the VIEWPORT cannot see it. It
       is its own query container (`streamview`) so the header and the
       sprint strip can collapse by the width they ACTUALLY have. Width
       comes from the flex row (never from content) — no containment loop. */
    container: streamview / inline-size;
    /* One quiet entrance for the whole view — the route crossfade
       (View Transitions) handles the swap, this just settles it in. */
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
    .stream-view {
      animation: none;
    }
  }

  .stream-view-header {
    background: var(--bg-surface);
    border-bottom: 1px solid var(--border-subtle);
    padding: 8px 16px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .stream-logo-wrap {
    position: relative;
    width: 34px;
    height: 34px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: center;
  }

  .stream-logo-img {
    width: 34px;
    height: 34px;
    object-fit: contain;
    border-radius: 8px;
    /* custom logos get a ring in the stream's own UUID hue */
    border: 2px solid hsl(var(--chip-h, 220) 58% 38%);
    box-sizing: border-box;
  }

  .stream-logo-edit,
  .stream-logo-remove {
    position: absolute;
    right: -6px;
    bottom: -6px;
    width: 18px;
    height: 18px;
    border-radius: var(--rounded-full);
    border: 2px solid var(--bg-deep);
    background: var(--accent);
    color: white;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 9px;
    cursor: pointer;
    padding: 0;
    opacity: 0;
    transition: opacity 0.15s;
  }

  .stream-logo-remove {
    right: auto;
    left: -6px;
    background: var(--text-tertiary);
  }

  .stream-logo-wrap:hover .stream-logo-edit,
  .stream-logo-wrap:hover .stream-logo-remove {
    opacity: 1;
  }

  .stream-icon {
    /* unique color per stream — the emoji sits on a tile in the hue
       derived from the stream's UUID (same language as the sidebar
       rail chips, so the entity reads as the same color everywhere) */
    width: 34px;
    height: 34px;
    border-radius: 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    background: hsl(var(--chip-h, 220) 58% 38%);
    font-size: 16px;
    flex-shrink: 0;
    line-height: 1;
  }

  .stream-info {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: baseline;
    gap: 8px;
    overflow: hidden;
  }

  .stream-name {
    font-size: 13px;
    font-weight: 600;
    color: var(--text-primary);
    white-space: nowrap;
    /* Shrinkable (2026-12-18): was flex-shrink: 0 — a long name pushed
       the actions row off the right edge on a squeezed column. It now
       ellipsizes like every other title in the app. */
    flex: 0 1 auto;
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .stream-desc-wrap {
    position: relative;
    min-width: 0;
    display: inline-flex;
  }

  .stream-desc-inline {
    font-size: 10.5px;
    color: var(--text-tertiary);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    min-width: 0;
    cursor: default;
  }

  /* Rendered markdown (images/files) lives in a hover card — the header
     row stays one line tall. OPAQUE surface (popup-opacity mandate). */
  .stream-desc-pop {
    display: none;
    position: absolute;
    top: calc(100% + 6px);
    left: 0;
    z-index: 30;
    width: min(460px, 72vw);
    max-height: 320px;
    overflow-y: auto;
    background: var(--popover-tint, var(--bg-surface));
    border: 1px solid var(--border-default);
    border-radius: 8px;
    box-shadow: 0 12px 32px rgb(0 0 0 / 0.28);
    padding: 10px 12px;
    font-size: 11.5px;
    color: var(--text-secondary);
  }
  .stream-desc-pop :global(img) {
    max-width: 100%;
    border-radius: 6px;
  }
  .stream-desc-pop :global(p) {
    margin: 0 0 6px;
  }
  .stream-desc-pop :global(p:last-child) {
    margin-bottom: 0;
  }
  .stream-desc-wrap:hover .stream-desc-pop,
  .stream-desc-wrap:focus-within .stream-desc-pop {
    display: block;
  }

  .stream-stats-inline {
    font-size: 10px;
    color: var(--text-tertiary);
    white-space: nowrap;
    flex-shrink: 0;
    margin-left: auto;
  }

  .stream-actions {
    display: flex;
    gap: 4px;
    flex-shrink: 0;
    align-items: center;
  }

  /* F7: lobby ⇄ tasks switcher (header actions) */
  .view-switcher {
    display: flex;
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    padding: 2px;
    margin-right: 4px;
  }

  .vw {
    display: flex;
    align-items: center;
    gap: 5px;
    padding: 3px 10px;
    border-radius: 4px;
    font-size: 10.5px;
    font-weight: 500;
    color: var(--text-secondary);
    background: transparent;
    border: 1px solid transparent;
    transition: all 0.15s;
    cursor: pointer;
  }

  .vw:hover {
    color: var(--text-primary);
  }

  .vw i {
    font-size: 11.5px;
  }

  .vw.active {
    background: var(--accent-dim);
    border-color: var(--border-focus);
    color: var(--tag-text-accent);
    font-weight: 700;
  }

  .top-btn {
    padding: 3px 9px;
    border-radius: 4px;
    font-size: 10.5px;
    font-weight: 500;
    cursor: pointer;
    display: flex;
    align-items: center;
    gap: 5px;
    transition: all 0.15s;
    border: 1px solid var(--border-default);
    color: var(--text-secondary);
    background: transparent;
  }

  .top-btn:hover {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }

  .top-btn.icon-only {
    font-size: 11.5px;
    padding: 3px 7px;
  }

  .top-btn-primary {
    color: var(--accent);
    border-color: var(--accent);
  }

  .top-btn-primary:hover {
    background: var(--accent);
    color: white;
  }

  /* Destructive but RARE: stays quiet like the other top buttons — red
     appears only on hover, right before the click lands. A permanently
     red button reads as "urgent" every glance, for an action used ~never. */
  .top-btn-danger {
    color: var(--text-tertiary);
    border-color: var(--border-default);
  }

  .top-btn-danger:hover {
    background: var(--status-blocked);
    border-color: var(--status-blocked);
    color: white;
  }

  /* Read-all (2026-10): accent-tinted while unread exists, gone at 0 */
  .top-btn.readall-btn {
    color: var(--accent);
    border-color: color-mix(in srgb, var(--accent) 45%, transparent);
  }

  .top-btn.readall-btn:hover:not(:disabled) {
    background: var(--accent);
    color: white;
  }

  .top-btn.readall-btn:disabled {
    opacity: 0.6;
    cursor: default;
  }

  .spin {
    animation: readall-rotate 0.9s linear infinite;
  }

  @keyframes readall-rotate {
    to { transform: rotate(360deg); }
  }

  @media (prefers-reduced-motion: reduce) {
    .spin {
      animation: none;
    }
  }

  /* Bulk action bar (selection mode) */
  .bulk-bar {
    position: fixed;
    left: 50%;
    bottom: 22px;
    transform: translateX(-50%);
    display: flex;
    align-items: center;
    gap: 8px;
    background: var(--bg-elevated);
    border: 1px solid var(--accent);
    border-radius: 999px;
    padding: 8px 14px;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.45);
    z-index: 500;
  }

  .bulk-sprint-anchor {
    position: relative;
  }

  .bulk-count {
    font-size: 11.5px;
    font-weight: 600;
    color: var(--accent);
    white-space: nowrap;
  }

  .bulk-sep {
    width: 1px;
    height: 16px;
    background: var(--border-default);
  }

  .bulk-btn {
    background: transparent;
    border: none;
    color: var(--text-secondary);
    font-size: 11px;
    font-weight: 500;
    padding: 4px 8px;
    border-radius: 6px;
    cursor: pointer;
    white-space: nowrap;
    transition: background 0.12s, color 0.12s;
  }

  .bulk-btn:hover:not(:disabled) {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }

  .bulk-btn:disabled {
    opacity: 0.45;
    cursor: default;
  }

  .bulk-complete {
    color: var(--accent);
    font-weight: 600;
  }

  .bulk-danger {
    color: var(--status-blocked);
  }

  .bulk-cancel {
    font-size: 12px;
  }

  /* ── Group picker (multi-select → group, 2026-12) ─────────────────── */
  .group-picker {
    min-width: 340px;
    max-width: 440px;
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .group-picker h3 {
    margin: 0;
    font-size: 15px;
    color: var(--text-primary);
  }
  .group-hint {
    margin: 0;
    font-size: 12px;
    color: var(--text-secondary);
    line-height: 1.45;
  }
  .group-choices {
    max-height: 220px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }
  .group-choice {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 6px 8px;
    border-radius: 6px;
    cursor: pointer;
    font-size: 12.5px;
    color: var(--text-primary);
  }
  .group-choice:hover {
    background: var(--bg-highlight);
  }
  .group-choice.picked {
    background: color-mix(in srgb, var(--accent) 12%, transparent);
  }
  .choice-title {
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  .group-new {
    display: flex;
    flex-direction: column;
    gap: 4px;
    font-size: 12px;
    color: var(--text-secondary);
  }
  .group-new input {
    background: var(--bg-input, var(--bg-surface));
    border: 1px solid var(--border-default);
    border-radius: 6px;
    color: var(--text-primary);
    padding: 7px 10px;
    font-size: 12.5px;
    outline: none;
  }
  .group-new input:focus {
    border-color: var(--accent);
  }
  .group-actions {
    display: flex;
    justify-content: flex-end;
    gap: 8px;
  }
  .group-btn {
    background: transparent;
    border: 1px solid var(--border-default);
    border-radius: 6px;
    color: var(--text-secondary);
    font-size: 12px;
    padding: 6px 12px;
    cursor: pointer;
  }
  .group-btn:hover:not(:disabled) {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }
  .group-btn:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .group-confirm {
    background: var(--accent);
    border-color: var(--accent);
    color: var(--accent-contrast, #fff);
    font-weight: 600;
  }
  .group-confirm:hover:not(:disabled) {
    color: var(--accent-contrast, #fff);
    filter: brightness(1.08);
  }


  .error {
    text-align: center;
    padding: 60px;
    color: var(--status-blocked);
    font-size: 12px;
  }

  @media (max-width: 767px) {
    /* Give the stream name a full row and keep actions together below it. */
    .stream-view-header {
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      padding: 8px 10px;
    }
    .stream-logo-wrap,
    .stream-logo-img,
    .stream-icon {
      width: 28px;
      height: 28px;
    }
    .stream-logo-img { border-radius: 6px; }
    /* Hover-revealed owner overlays can never reveal on touch and would
       dead-tap invisibly — logo editing lives in the edit dialog. */
    .stream-logo-edit,
    .stream-logo-remove { display: none; }
    .stream-info {
      flex: 1;
      min-width: 0;
      flex-wrap: nowrap;
    }
    .stream-name {
      font-size: 15px;
      min-width: 0;
      flex: 0 1 auto;
      overflow: visible;
      white-space: normal;
      overflow-wrap: anywhere;
    }
    /* V2 chrome diet: the description lives in Edit stream and the task
       stats live on desktop + the section counts. */
    .stream-desc-wrap,
    .stream-stats-inline { display: none; }

    .stream-actions { display: flex; width: 100%; min-width: 0; }
    .view-switcher { flex-shrink: 0; margin-right: auto; padding: 2px; }
    .vw {
      flex-shrink: 0;
      justify-content: center;
      /* 36px squares: at 360px the row is 28 + 3×36 + 2×40 + gaps ≈ 254px,
         leaving the name ~85px of ellipsised space — 40px tabs would
         overflow the smallest common phone. */
      min-width: 36px;
      min-height: 36px;
      padding: 0;
      font-size: 13px;
    }
    .vw i { font-size: 14px; }
    /* Icon-only tabs on phones (the span renders inline on desktop). */
    .vw-label { display: none; }
    .top-btn {
      flex-shrink: 0;
      min-height: var(--tap-min, 40px);
      padding: 6px 12px;
      font-size: 12px;
    }
    .top-btn.icon-only {
      min-width: var(--tap-min, 40px);
      justify-content: center;
      padding: 6px 0;
    }
    .kebab-anchor { position: relative; display: inline-flex; flex-shrink: 0; }

    /* Bulk bar: ONE horizontally scrollable row (never wraps), clear of
       the home-indicator safe area. */
    .bulk-bar {
      left: 8px;
      right: 8px;
      transform: none;
      max-width: none;
      flex-wrap: nowrap;
      overflow-x: auto;
      scrollbar-width: none;
      -webkit-overflow-scrolling: touch;
      bottom: calc(14px + var(--safe-bottom, 0px));
      padding: 6px 8px;
      border-radius: 12px;
    }
    .bulk-bar::-webkit-scrollbar { display: none; }
    .bulk-btn { min-height: var(--tap-min, 40px); font-size: 12px; }
    .bulk-count { font-size: 12px; }
  }

  /* ── MEDIUM-BAND COLLAPSE (2026-12-18) — LAST in the sheet so it wins
     the cascade. Desktop only (≥768px viewport): phones keep their own
     tested layout. Keyed to the .stream-view container's REAL width
     (content-box; the sidebar/panels squeeze it well before the viewport):
     ≤880px the name row sheds the nowrap stats + hover description (they
     clip mid-word there — info needs ≈400px and the actions ≈410px).
     The name, view switcher and the ＋/✎/🗑 actions survive. */
  @container streamview (max-width: 880px) {
    @media (min-width: 768px) {
      .stream-stats-inline,
      .stream-desc-wrap { display: none; }
    }
  }
</style>

{#if pendingStreamLogoCrop}
  <ImageCropModal
    file={pendingStreamLogoCrop}
    title="Set stream logo"
    shape="rect"
    maxSize={512}
    confirmLabel="Crop & set logo"
    secondaryLabel="Use original"
    busy={uploadingStreamLogo}
    onconfirm={(cropped) => {
      pendingStreamLogoCrop = null;
      void uploadStreamLogoFile(cropped);
    }}
    onuseoriginal={(original) => {
      pendingStreamLogoCrop = null;
      void uploadStreamLogoFile(original);
    }}
    oncancel={() => (pendingStreamLogoCrop = null)}
  />
{/if}
