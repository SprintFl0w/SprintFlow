<script lang="ts">
	/**
	 * Sidebar — the app's left navigation pane (expanded tree + collapsed
	 * rail with hover flyout). Modularized (2026-10, no behavior change):
	 * `sidebar/sidebar-state.svelte.ts` (reactive UI state class),
	 * `sidebar/sidebar-data.svelte.ts` (data controller + WS handlers),
	 * `sidebar/sidebar-groups.ts` (pure helpers) and the
	 * SidebarStreamRow/StreamTree/DmSection/AdminSection/Rail children
	 * (each carrying its own scoped styles).
	 *
	 * The frost pane on `.sidebar` is composed by the ::before carrier
	 * below (NEVER a backdrop-filter on the element) — do not move it.
	 */
	import { goto } from "$app/navigation";
	import { clearMobileSession, isNativeSession } from "$lib/services/native/secure-session";
	import { getApiUrl } from "$lib/api/config";
	import { onDestroy, onMount, tick, untrack } from "svelte";
	import { flip } from "svelte/animate";
	import { cubicOut } from "svelte/easing";
	import { fade, fly } from "svelte/transition";
	import { page } from "$app/state";
	import sprintflowLogo from "$lib/assets/Sprintflow.png";
	import { streamsApi } from "$lib/services/api";
	import { promptDialog } from "$lib/services/dialogs.svelte";
	import { dmPolicy } from "$lib/services/dm-policy.svelte";
	import { presenceStore, type PresenceStatus } from "$lib/services/presence.svelte";
	import { settingsStore } from "$lib/utils/sound";
	import CreateStreamModal from "$lib/components/CreateStreamModal.svelte";
	import OptionMenu from "$lib/components/OptionMenu.svelte";
	import type { OptionMenuItem } from "$lib/components/OptionMenu.svelte";
	import SidebarUserBar from "$lib/components/sidebar/SidebarUserBar.svelte";
	import SidebarStreamRow from "$lib/components/sidebar/SidebarStreamRow.svelte";
	import SidebarStreamTree from "$lib/components/sidebar/SidebarStreamTree.svelte";
	import SidebarDmSection from "$lib/components/sidebar/SidebarDmSection.svelte";
	import SidebarNotesSection from "$lib/components/sidebar/SidebarNotesSection.svelte";
	import SidebarAdminSection from "$lib/components/sidebar/SidebarAdminSection.svelte";
	import SidebarRail from "$lib/components/sidebar/SidebarRail.svelte";
	import { mobileShell } from "$lib/stores/mobile-shell.svelte";
	import { viewport } from "$lib/utils/viewport.svelte";
	import { desktopUiMode } from "$lib/utils/ui-mode.svelte";
	import { topicListStore } from "$lib/stores/topic-list-store";
	import { registerKeyboardSurface, getKeyboardZone, setKeyboardZone } from "$lib/utils/keyboard-mode.svelte";
	import { isTypingTarget } from "$lib/utils/keyboard-list.svelte";
	import { MAX_VISIBLE_STREAMS, STREAM_SORTS, resolveStreamView, type StreamSortKey, type StreamView, type StreamViewGates, type TopicSortKey } from "./sidebar/sidebar-groups";
	import { Term, term } from "$lib/services/vocabulary";
	import { SidebarUiState } from "./sidebar/sidebar-state.svelte";
	import { SidebarData } from "./sidebar/sidebar-data.svelte";
	import { SidebarKeyWalker } from "./sidebar/sidebar-keyboard";
	import { PING_DELAY_MS, REDUCE_MOTION, REORDER_MS, findActiveRow, glideScrollToTop, pingArrival, treeReveal } from "./sidebar/sidebar-wayfinding";

	interface Props {
		currentStreamId?: string | undefined;
		currentTopicId?: string | undefined;
	}

	let { currentStreamId, currentTopicId }: Props = $props();

	// ── state + data controllers (one instance per sidebar mount) ──
	const ui = new SidebarUiState();
	const data = new SidebarData({
		currentStreamId: () => currentStreamId ?? null,
		activeViewingTopicId,
		applyStreamSort: (streamId, topics) => ui.applyStreamSort(streamId, topics),
		showDmError: (message) => ui.showDmError(message),
		ui,
	});

	// Register WebSocket listeners exactly once for this component instance
	if (typeof window !== "undefined") {
		void data.setupWebSocketListeners();
	}

	/** The topic the user is actively looking at right now (topic page or lobby). */
	function activeViewingTopicId(): string | null {
		if (currentTopicId) return currentTopicId;
		// the lobby surface = the bare route resolving to the lobby view
		if (currentStreamId && resolveStreamView(page.url.searchParams.get("view"), streamViewGates(currentStreamId)) === "lobby") {
			return data.lobbyTopic(currentStreamId)?.id ?? null;
		}
		return null;
	}

	// ── Stream Options gates (2026-11) ── the sidebar's surface resolution
	// mirrors the stream page's: a simple-mode stream never resolves to
	// "tasks", a lobby-disabled stream never to "lobby".
	function streamViewGates(streamId: string | null): StreamViewGates | null {
		if (!streamId) return null;
		const s = data.streams.find((st) => st.id === streamId);
		if (!s) return null;
		return { simple: s.mode === "simple", lobbyEnabled: s.lobby_enabled !== false };
	}

	// ── Stream surface rows (2026-10): Lobby / Task Board / Reading Room ──
	// Active-state resolution mirrors the stream page (2026-11 routing):
	// an explicit `?view=tasks` / `?view=reading` param wins; the bare
	// route lands on the REMEMBERED surface (first visit → Lobby).
	function activeSurfaceFor(streamId: string): StreamView | null {
		if (currentStreamId !== streamId || currentTopicId) return null;
		return resolveStreamView(page.url.searchParams.get("view"), streamViewGates(streamId));
	}

	/** Effective accordion state: user intent wins over the defaults
	 *  (active stream + live-call streams open). */
	function streamTreeOpen(streamId: string): boolean {
		return ui.treeOpen(streamId, currentStreamId === streamId, data.streamHasLiveCall(streamId));
	}

	/** Tree accordion — CLOSE animation (2026-10-30 user ask: the old `fly`
	 *  "ended abruptly": it only faded the CONTENT while the wrapper's
	 *  HEIGHT snapped in one frame, so the space collapsed abruptly at the
	 *  end of the close). This animates the wrapper's height 1 → 0, so the
	 *  rows below glide up and the final keyframe lands exactly at zero —
	 *  nothing snaps. The OPEN/reveal half is `use:treeReveal`
	 *  (sidebar-wayfinding.ts), which also owns the async-growth case: the
	 *  tree mounts before `loadTopics` lands, and a mount-time transition
	 *  would measure the stub height and let the loaded rows snap in.
	 *  Height interpolation is native CSS here (one @keyframes — the css()
	 *  callback only samples keyframes, no per-frame JS), and opacity
	 *  finishes at 80% so the last frames are pure height.
	 *  ⚠️ Svelte 5 REMOVED function `duration` params (the runtime computes
	 *  `options.duration * progress` → NaN → element.animate throws and the
	 *  outro strands the element forever — the "tree cannot be toggled on
	 *  topic routes" bug). Parametrize off the node inside a CUSTOM
	 *  transition, exactly as documented there. */
	const treeSlide = (node: Element) => {
		const html = node as HTMLElement;
		// `.tree-slide` is display:flow-root and the reveal action keeps an
		// explicit height synced to the inner content — offsetHeight already
		// includes the inner margins; do NOT mutate styles here (the action
		// owns overflow:hidden on this element).
		const height = html.offsetHeight || html.scrollHeight || 0;
		return {
			duration: REDUCE_MOTION ? 0 : Math.min(320, 160 + Math.min(height, 800) * 0.2),
			easing: cubicOut,
			css: (t: number) =>
				`height: ${(height * t).toFixed(1)}px; opacity: ${Math.min(1, t * 1.25).toFixed(3)}; overflow: hidden;`,
		};
	};

	// ── Stream-name click (2026-10 user ask) ─────────────────────────────
	// Clicking the stream NAME activates the stream:
	//   · the CURRENT stream's name TOGGLES its tree (open → close, close →
	//     solo-open) — the muscle memory from the old header toggle;
	//   · any other stream's name navigates there and SOLO-OPENS its tree
	//     (collapse every other open tree), then scrolls the row into view
	//     and focuses it.
	// The chevron keeps its plain toggle.
	async function activateStream(streamId: string): Promise<void> {
		if (currentStreamId === streamId) {
			if (streamTreeOpen(streamId)) {
				ui.collapseStream(streamId);
			} else {
				ui.soloExpand(streamId, openStreamTreeIds());
			}
		} else {
			ui.soloExpand(streamId, openStreamTreeIds());
			void goto(`/streams/${streamId}`);
		}

		// "top" wayfinding already glides the lifted row under the pins —
		// don't fight that animation with a second scroll. In "inplace" mode
		// nothing else scrolls, so bring the row into view here.
		const focusRow = () => {
			const row = rootEl?.querySelector<HTMLAnchorElement>(
				`.stream-entry a[href="/streams/${streamId}"]`,
			);
			if (!row) return;
			row.focus({ preventScroll: true });
			if ($settingsStore.sidebar_stream_open !== "top") {
				row.scrollIntoView({ block: "nearest" });
			}
		};
		await tick();
		requestAnimationFrame(focusRow);
	}

	function openStreamTreeIds(): string[] {
		const ids: string[] = [];
		for (const s of data.streams) {
			if (streamTreeOpen(s.id)) ids.push(s.id);
		}
		return ids;
	}

	// Hot-sort interaction hold: ANY click (sidebar rows, topic-header menus
	// on the open topic page — capture phase sees them all) refreshes a
	// rolling hold so live data updates never yank rows out from under the
	// cursor. The order re-applies once, animated, when the hold lapses
	// (see sidebar-data.holdSort).
	const holdSortOnInteraction = () => data.holdSort();
	document.addEventListener("click", holdSortOnInteraction, { capture: true });
	onDestroy(() => document.removeEventListener("click", holdSortOnInteraction, { capture: true }));

	onMount(async () => {
		await data.loadCurrentUser();
		await data.loadStreams();
		await data.loadDms();
		void data.loadSelfNotes();
		// normally a no-op: loadDms() already learned the policy from the list
		// payload. Only a failed list leaves it unresolved and costs a request.
		void dmPolicy.load();
	});

	// A DM thread reappeared for me: `dmsApi.open` cleared my close/delete
	// tombstones server-side (opening a conversation is an explicit unhide)
	// — refetch the sidebar's DM list so the row comes back everywhere.
	const onDmListChanged = () => void data.loadDms();
	document.addEventListener("sf-dm-list-changed", onDmListChanged);
	onDestroy(() => document.removeEventListener("sf-dm-list-changed", onDmListChanged));

	// Settings → Account saved a new display name/username: the section
	// already mirrors the response into the session store — re-read it here
	// so the user bar + rail show the new name without a page refresh.
	const onProfileUpdated = () => void data.loadCurrentUser();
	document.addEventListener("sf-profile-updated", onProfileUpdated);
	onDestroy(() => document.removeEventListener("sf-profile-updated", onProfileUpdated));

	// Watch for token changes to reload user data
	$effect(() => {
		const token = localStorage.getItem("token");
		if (token) {
			void data.loadCurrentUser();
		} else {
			data.currentUser = null;
		}
	});

	// Every OPEN tree (the active stream, a manually expanded chevron, a
	// live-call stream) gets its own sprint archive; opening a tree later picks
	// it up reactively. Cached per stream — WS sprint events refetch the
	// affected stream explicitly.
	$effect(() => {
		for (const s of data.streams) {
			if (streamTreeOpen(s.id) && !(s.id in data.sprintsByStream)) {
				void data.loadSprints(s.id);
			}
		}
	});

	// Lazy per-stream topic lists (perf 2026-10 boot burst): ONLY the active
	// stream loads eagerly (sidebar-data.loadStreams); every OTHER tree pulls
	// its list here, the moment it is EXPANDED — chevron, name-click
	// solo-expand, live-call auto-open and the deep-link reveal all land in
	// `streamTreeOpen`. Idempotent per stream: a fetched list stays keyed in
	// `topicsByStream` (even an empty failure result), so this never loops,
	// and the per-stream service coalescer dedupes overlapping fetches.
	$effect(() => {
		for (const s of data.streams) {
			// hasTopics covers loaded AND in-flight walks — re-running this
			// effect mid-walk (data.streams refresh) used to mark the walk
			// dirty and force a whole second pagination walk
			if (streamTreeOpen(s.id) && !data.hasTopics(s.id)) {
				void data.loadTopics(s.id);
			}
		}
	});

	const handleSearch = () => ui.applySearch(ui.searchQuery, data.streams);

	// ── STREAMS header ⋮ menu (2026-11 user ask): filter · sort · new ──
	let streamsMenuTrigger: HTMLElement | null = $state(null);
	let streamsMenuOpen = $state(false);

	const streamMenuItems = $derived.by<OptionMenuItem[]>(() => {
		const items: OptionMenuItem[] = [
			{
				value: "filter",
				label: ui.showStreamFilter || ui.searchQuery ? "Hide stream filter" : "Filter streams",
				emoji: "ph ph-magnifying-glass",
			},
		];
		for (const opt of STREAM_SORTS) {
			items.push({
				value: `sort:${opt.key}`,
				label: `Sort: ${opt.label}`,
				selected: ui.streamSort === opt.key,
			});
		}
		items.push({ value: "new", label: `New ${term("stream")}`, emoji: "ph ph-plus" });
		return items;
	});

	function pickStreamsMenu(value: string): void {
		streamsMenuOpen = false;
		if (value === "filter") {
			ui.showStreamFilter = !ui.showStreamFilter;
			if (!ui.showStreamFilter && ui.searchQuery) {
				ui.searchQuery = "";
				handleSearch();
			}
			return;
		}
		if (value.startsWith("sort:")) {
			ui.setStreamSort(value.slice(5) as StreamSortKey);
			return;
		}
		if (value === "new") ui.showCreateStream = true;
	}

	// ── Rail stream chip (2026-12 user ask) ──────────────────────────────
	// Clicking a rail stream icon does NOT close the popout: it jumps to the
	// stream AND switches the popout sidebar to that stream — the tree
	// solo-expands (same rule as a stream-name click), the row is focused,
	// and the flyout stays open through the navigation (keepFlyoutOnNav
	// shields exactly one path change from the closer below). The flyout
	// still lingers closed once the pointer moves away — it is a hover
	// surface, not a pinned pane.
	async function activateStreamFromRail(streamId: string): Promise<void> {
		if (currentStreamId !== streamId) {
			ui.keepFlyoutOnNav = true;
			void goto(`/streams/${streamId}`);
		}
		ui.keepFlyoutOpen();
		ui.soloExpand(streamId, openStreamTreeIds());
		await tick();
		requestAnimationFrame(() => {
			const row = rootEl?.querySelector<HTMLAnchorElement>(
				`.stream-entry a[href="/streams/${streamId}"]`,
			);
			if (!row) return;
			row.focus({ preventScroll: true });
			row.scrollIntoView({ block: "nearest" });
		});
	}

	// ── Sidebar close/open animation (2026-11 user ask) ──────────────────
	// The pane's width glides between the 264px tree and the 56px rail (CSS
	// transition on .sidebar) while the incoming branch plays the built-in
	// `in:fly`. Both toggles route through here for a single doc point.
	function collapseSidebar(): void {
		ui.setSidebarCollapsed(true);
	}
	function expandSidebar(): void {
		ui.expandFromRail();
	}

	// A density switch re-docks the rail to the new mode's default
	// (compact/minimal docked, expert expanded) — an explicit toggle inside
	// a mode sticks until the next switch (see sidebar-state).
	$effect(() => {
		ui.applyUiModeDefault($desktopUiMode);
	});

	// ── width drag (desktop expanded): 264→512, persisted on release ──
	// Pointer capture keeps the drag alive outside the handle; the width
	// transition is suppressed while dragging (`.resizing`) so the pane
	// tracks the pointer 1:1.
	let resizing = $state(false);
	let resizerEl = $state<HTMLDivElement | null>(null);
	let resizeStartX = 0;
	let resizeStartW = 0;

	function startResize(e: PointerEvent): void {
		if (viewport.isMobile || viewport.isTablet) return;
		resizing = true;
		resizeStartX = e.clientX;
		resizeStartW = ui.sidebarWidth;
		resizerEl?.setPointerCapture(e.pointerId);
	}

	function onResizeMove(e: PointerEvent): void {
		if (!resizing) return;
		ui.resizeSidebar(resizeStartW + (e.clientX - resizeStartX));
	}

	function endResize(e: PointerEvent): void {
		if (!resizing) return;
		resizing = false;
		try {
			resizerEl?.releasePointerCapture(e.pointerId);
		} catch {
			/* pointer already released */
		}
		ui.persistSidebarWidth();
	}

	function resetSidebarWidth(): void {
		ui.resetSidebarWidth();
	}

	// ── Off-canvas drawer (≤1024px: phones + the tablet band) ──
	// The rail is a DESKTOP affordance; on phones the sidebar is an
	// off-canvas drawer that always shows the full tree. The tablet band
	// (768–1024px) keeps the 56px rail in flow but overlays the FULL tree
	// as a drawer when the hamburger opens it — a permanent 264px column
	// plus a 240px members panel squeezed the chat to ~350px at 857px.
	// The backdrop tap, any navigation, and the ✕ in the org header all
	// close it.
	const tabletDrawerOpen = $derived(
		viewport.isTablet && !viewport.isMobile && mobileShell.sidebarOpen,
	);
	const railMode = $derived(
		(ui.sidebarCollapsed || viewport.isTablet) && !viewport.isMobile && !tabletDrawerOpen,
	);

	// ── stream filter (F2, demoted into the STREAMS section header) ──

	/** Tiny focus action for the demoted filter input. */
	function autofocus(node: HTMLInputElement) {
		node.focus();
	}

	async function handleLogout() {
		// Revoke the SERVER session first (the cookie-based refresh token):
		// without this call the token family stayed valid after "logout",
		// and the timesheet auto check-out hook (org switch
		// auto_checkout_on_logout) never fired. Best-effort — a failed
		// revoke must never trap the user in the app. Native sessions
		// revoke through clearMobileSession below instead.
		if (!isNativeSession()) {
			try {
				await fetch(getApiUrl("/access/logout"), { method: "POST", credentials: "include" });
			} catch (err) {
				console.error("Could not reach the logout endpoint", err);
			}
		}
		await clearMobileSession().catch((err) => console.error("Could not revoke mobile session", err));
		localStorage.removeItem("token");
		localStorage.removeItem("user");
		goto("/login");
	}

	// Avatar uploads (SidebarUserBar) mirror the new URL into localStorage;
	// refresh this Sidebar's copy so the avatar renders immediately.
	function handleAvatarChanged(url: string | null) {
		if (data.currentUser) {
			data.currentUser = { ...data.currentUser, avatar_url: url };
		}
	}

	// ── per-stream topic sort (rendered inside each expanded stream tree) ──
	// Preference bookkeeping lives on the ui state; the topics themselves
	// are re-sorted by the data controller.
	function handleSortChange(streamId: string, option: TopicSortKey): void {
		ui.changeSort(streamId, option);
		data.resortStream(streamId);
	}

	function handleDirectionToggle(streamId: string): void {
		ui.toggleSortDirection(streamId);
		data.resortStream(streamId);
	}

	// ── Read-all per stream (2026-10) ────────────────────────────────────────
	// One click catches the caller up on an ENTIRE stream (server-side bulk
	// watermark advance) and clears every local badge for it in the same
	// instant. The server also broadcasts `stream.read_all` on the caller's
	// personal channel — the data controller's listener makes OTHER tabs (and
	// the dashboard unread card) clear without a refetch.
	async function markStreamRead(streamId: string): Promise<void> {
		if (ui.readAllBusy[streamId]) return;
		ui.setReadAllBusy(streamId, true);
		try {
			const result = await streamsApi.markAllRead(streamId);
			// optimistic local clear — even if the request failed, the badges
			// stay honest because the server event will not arrive
			if (result) data.clearStreamUnreadLocally(streamId);
		} finally {
			ui.setReadAllBusy(streamId, false);
		}
	}

	// Subscribe to topicListStore for refetch triggers
	$effect(() => {
		const unsubscribe = topicListStore.subscribe((store) => {
			if (currentStreamId && store.streamsNeedingRefetch.has(currentStreamId)) {
				data.needsRefetch = true;
			}
		});

		return () => {
			unsubscribe();
		};
	});

	// Effect that triggers refetch when needsRefetch flag is set
	$effect(() => {
		if (data.needsRefetch && currentStreamId && data.isVisibleStream(currentStreamId)) {
			data.loadTopics(currentStreamId).then(() => {
				data.needsRefetch = false;
				topicListStore.clearRefetch(currentStreamId);
			});
		}
	});

	// Effect that loads topics when currentStreamId changes (sprints ride the
	// open-trees effect above — the active stream's tree is always open).
	// perf(topic-visit 2026-10-22): SKIP streams whose tree is already
	// loaded — this effect re-ran on every topic navigation and re-walked
	// the stream's WHOLE topic list (14 pages x ~11 kB on a 1400-topic
	// stream, twice per visit). Cached trees stay honest via the WS patch
	// handlers + the explicit needsRefetch path.
	// DM lifecycle (2026-10-25): never walk the hidden DM host stream —
	// the DM tree renders from the dms list, not the host's topics.
	$effect(() => {
		if (
			currentStreamId &&
			data.isVisibleStream(currentStreamId) &&
			!data.hasTopics(currentStreamId)
		) {
			console.log("[Sidebar] Stream changed to:", currentStreamId);
			void data.loadTopics(currentStreamId);
		}
	});

	// Opening a topic (or the lobby view) marks it read server-side — clear
	// its badge locally in the same instant instead of waiting for a refetch.
	$effect(() => {
		if (currentTopicId) {
			data.clearUnread(currentTopicId);
		} else if (currentStreamId && resolveStreamView(page.url.searchParams.get("view"), streamViewGates(currentStreamId)) === "lobby") {
			const lobby = data.lobbyTopic(currentStreamId);
			if (lobby) data.clearUnread(lobby.id);
		}
	});

	// 3-state user presence for the user bar: the presence store (idle-aware,
	// event-fed) wins; the raw socket state is the fallback until hydration.
	const myPresenceStatus = $derived<PresenceStatus>(
		data.currentUser
			? (presenceStore.statuses[data.currentUser.id] ?? (data.wsOnline ? "online" : "offline"))
			: "offline",
	);
	/** Streams the plain (non-searching) sidebar shows: personally muted ones
	 *  stay out of the way (personal mute, 2026-10). Searching still reaches
	 *  them — the filter result is the only place a muted stream surfaces. */
	const unmutedStreams = $derived(data.streams.filter((s) => !s.is_muted));

	const sortedStreams = $derived.by(() => {
		// Searching searches EVERYTHING (muted streams included); the plain
		// list hides the muted ones.
		const source = ui.searchQuery.trim() ? ui.filteredStreams : unmutedStreams;
		const list = [...source];
		const ts = (v: string | null | undefined) => (v ? new Date(v).getTime() : 0);
		switch (ui.streamSort) {
			case "created":
				list.sort((a, b) => ts(a.created_at) - ts(b.created_at));
				break;
			case "tasks":
				// Open (incomplete) tasks — the badge the row now shows
				list.sort((a, b) => data.streamOpenTasks(b.id) - data.streamOpenTasks(a.id));
				break;
			case "sprints":
				list.sort((a, b) => (b.active_sprint_count ?? 0) - (a.active_sprint_count ?? 0));
				break;
			default:
				// Activity: newest message wins; streams never active fall back to
				// their own updated_at so fresh streams still surface.
				list.sort(
					(a, b) =>
						ts(b.last_activity_at ?? b.updated_at) - ts(a.last_activity_at ?? a.updated_at),
				);
		}
		// Pinned streams float to the top (pin time order), whatever the sort.
		// Stability within the pinned group: array sort above is stable, and the
		// filter below preserves it; is_pinned from the server + local toggles.
		const pinned = list.filter((s) => s.is_pinned);
		const rest = list.filter((s) => !s.is_pinned);
		const ordered = [...pinned, ...rest];
		// Wayfinding: the stream you are inside always stays right after the
		// pins, whatever sort mode is active — UNLESS the user chose the
		// "expand in place" behavior, where the list keeps its order and the
		// sidebar scrolls to the row instead (see the wayfinding scroll effect).
		if (currentStreamId && $settingsStore.sidebar_stream_open === "top") {
			const idx = ordered.findIndex((s) => s.id === currentStreamId);
			if (idx > pinned.length - 1 && idx > 0) {
				const [active] = ordered.splice(idx, 1);
				ordered.splice(pinned.length, 0, active);
			}
		}
		return ordered;
	});

	function getVisibleStreams() {
		if (ui.showMoreStreams) return sortedStreams;
		return sortedStreams.slice(0, MAX_VISIBLE_STREAMS);
	}

	/** "See more streams" ? badge (2026-10 user request): the collapsed list
	 * hides whole streams, but every row in `data.streams` carries the
	 * server unread rollup (GET /api/streams). When any HIDDEN stream still
	 * has unread, a small "?" pill on the see-more link says more mail
	 * lives below — deliberately NOT a total (the hidden topics aren't
	 * loaded, so no honest number exists). */
	const moreStreamsHaveUnread = $derived(
		!ui.showMoreStreams &&
			data.streams.length > MAX_VISIBLE_STREAMS &&
			sortedStreams.slice(MAX_VISIBLE_STREAMS).some((s) => (s.unread_count ?? 0) > 0),
	);

	// ── smooth reorder (2026-10) ──
	// "Move to top" lifts the clicked stream: the reorder is FLIP-animated
	// (animate:flip on each stream's wrapper) and the viewport glides to the
	// top over the SAME duration, so both motions land together. Respects
	// prefers-reduced-motion — everything snaps instantly (see
	// sidebar-wayfinding.ts).

	/** Capture the scroll position BEFORE the reorder mutates the list (the
	 *  post-update effect would otherwise read a clamped value). */
	// ⚠️ declared BEFORE the $effect.pre below: Svelte 5 runs effects
	// inline during component init, so a later `let` would be a TDZ error
	// ("Cannot access 'rootEl' before initialization").
	let rootEl: HTMLElement | null = $state(null);
	let lastWayfindingStream: string | null = null;
	let wayfindingScrollStart = 0;
	$effect.pre(() => {
		const sid = currentStreamId;
		if (!sid) {
			lastWayfindingStream = null;
			wayfindingScrollStart = 0;
			return;
		}
		if (sid === lastWayfindingStream) return;
		lastWayfindingStream = sid;
		const root = rootEl;
		wayfindingScrollStart = root
			? (root.querySelector<HTMLElement>(".sidebar-content")?.scrollTop ??
				root.querySelector<HTMLElement>(".rail")?.scrollTop ??
				0)
			: 0;
	});

	/** Open-behavior wayfinding: the active stream row must be VISIBLE right
	 *  after navigation. "top" glides the list back to the top (the lifted row
	 *  sits right below the pins); "inplace" scrolls the active row into view
	 *  where it stands. Only fires on an actual stream CHANGE — never on
	 *  unrelated re-renders or when the user flips the preference. On topic/
	 *  DM/lobby surfaces the route-sync below owns the arrival scroll (it
	 *  targets the finer-grained row AFTER this glide settles) — the stream
	 *  row ping here is only for bare stream surfaces (tasks/reading), where
	 *  the stream row IS the destination. */
	$effect(() => {
		const behavior = $settingsStore.sidebar_stream_open;
		const sid = currentStreamId;
		if (!sid) return;
		const root = rootEl;
		if (!root) return;
		// bare stream surface = no topic route and NOT the lobby view.
		// ⚠️ UNTRACKED: this effect must keep its original dependency set
		// (open-behavior + streamId + root) so it fires ONLY on a stream
		// change — tracking the topic id would re-run it on every same-stream
		// topic navigation and re-glide from a stale captured position
		// (the list jumping to top on every topic click).
		const onTopicSurface = untrack(
			() =>
				!!currentTopicId ||
				resolveStreamView(page.url.searchParams.get("view"), streamViewGates(sid)) === "lobby",
		);
		const pingStreamRow = () => {
			if (onTopicSurface) return; // route-sync pings the finer row
			pingArrival(
				root.querySelector(
					root.classList.contains("rail-mode")
						? `.rail-item[href="/streams/${sid}"]`
						: `.stream-entry a[href="/streams/${sid}"]`,
				),
			);
		};
		if (behavior === "top") {
			// start the glide in the SAME frame the FLIP lift starts (this effect
			// runs in the update flush, right beside the animate directive), so
			// the reorder slide and the viewport glide land together
			if (root.classList.contains("rail-mode")) {
				const rail = root.querySelector<HTMLElement>(".rail");
				if (rail) glideScrollToTop(rail, REORDER_MS, untrack(() => wayfindingScrollStart));
			} else {
				const content = root.querySelector<HTMLElement>(".sidebar-content");
				if (content) glideScrollToTop(content, REORDER_MS, untrack(() => wayfindingScrollStart));
			}
			untrack(() => (wayfindingScrollStart = 0));
			pingStreamRow();
			return;
		}
		// inplace: wait for the (order-unchanged) layout to settle, then walk
		// the scroll to the active row
		requestAnimationFrame(() =>
			requestAnimationFrame(() => {
				const rowSel = `.stream-entry a[href="/streams/${sid}"]`;
				if (root.classList.contains("rail-mode")) {
					const rail = root.querySelector<HTMLElement>(".rail");
					const chip = rail?.querySelector(`.rail-item[href="/streams/${sid}"]`);
					chip?.scrollIntoView({ block: "nearest" });
					pingArrival(chip);
					return;
				}
				const content = root.querySelector<HTMLElement>(".sidebar-content");
				const row = content?.querySelector(rowSel);
				row?.scrollIntoView({ block: "nearest" });
				pingArrival(row);
			}),
		);
	});

	// ── Route → sidebar FULL sync (deep-link mandate, 2026-10) ──────────
	// A notification/omnibox deep link lands straight on
	// /streams/{sid}/topics/{tid}. Highlighting the stream row alone is not
	// enough — the sidebar must show WHERE the route is: tree open (even if
	// the user collapsed it earlier), the topic's group expanded past its
	// default collapse (COMPLETED/NOTES/CANCELLED/TRANSCRIPTS start
	// collapsed), the group's see-more cap lifted when the row sits beyond
	// the visible slice, and the active row scrolled into view. One-way
	// route-wins reveal ON ARRIVAL: forceTreeOpen + reveal + scroll fire
	// once per (stream, topic) surface — later data refreshes (live
	// reorders, the click sort-hold) must NOT re-run them, or they would
	// re-open a tree the user just collapsed by clicking the stream name
	// (the "cannot toggle on topic/lobby routes" bug).
	let lastSurface: { sid: string; tid: string; revealed: boolean } | null = null;
	$effect(() => {
		const sid = currentStreamId;
		if (!sid) {
			lastSurface = null;
			return;
		}
		// The lobby view has no topicId param — its surface row lives in the
		// tree too, so the same route-wins tree-open applies. Surface state is
		// decided by the ROUTE (page.url is never transient): `lobbyTopic` can
		// be undefined for a tick mid data-refresh, and clearing the memory on
		// that transient null re-flagged the surface as "new" after every
		// refresh — re-opening a tree the user had just collapsed. The memory
		// write lives at the isNew gate itself: the lobby topic is in NO
		// sidebar group, so `located` stays null on lobby routes and a write
		// deferred to the reveal would never happen.
		// lobby surface = the bare route resolving to the lobby view
		const onTopicSurface = !!currentTopicId || resolveStreamView(page.url.searchParams.get("view"), streamViewGates(currentStreamId)) === "lobby";
		if (!sid || !onTopicSurface) {
			lastSurface = null;
			return;
		}
		const tid = currentTopicId ?? (data.lobbyTopic(sid)?.id ?? null);
		if (!tid) return; // lobby surface, topic id not loaded yet — next run reveals
		const isNewSurface =
			!lastSurface || lastSurface.sid !== sid || lastSurface.tid !== tid;
		if (isNewSurface) {
			lastSurface = { sid, tid, revealed: false };
			ui.forceTreeOpen(sid);
		}
		// Arrival wayfinding (2026-10-30 user ask: "find out where I am"):
		// after the reveal, the ACTIVE row is scrolled into view and pinged.
		// Rows that live OUTSIDE the tree groups — DM threads, self notes, a
		// non-active sprint's scope doc and the lobby surface toggle — have
		// no group to reveal (`locateTopicInGroups` returns null) and fall
		// through to findActiveRow; their lists may still be loading, so an
		// unmatched query just waits for the next data change to retry.
		void data.dmThreads.length;
		void data.selfNotes.length;
		const located = data.locateTopicInGroups(sid, tid);
		const surface = lastSurface;
		if (!surface || surface.revealed) return;
		// 2026-10-30: sprint topics reveal through their OWN subtree — the
		// reveal expands the sprint (and its folded COMPLETED when the row
		// is a completed task), not just the SPRINTS group.
		if (located?.sprintId) ui.revealSprintTopic(sid, located.sprintId, located.index, !!located.inCompleted);
		else if (located) ui.revealTopicRow(sid, located.group, located.index);
		// ⚠️ The scroll must land AFTER the "top" wayfinding glide: that glide
		// keeps writing scrollTop every frame for REORDER_MS (and the FLIP
		// lift is still settling), so a reveal scroll fired a frame or two in
		// was overwritten — the deep-linked row ended up BELOW the fold again
		// (the exact "user cannot find where he is" report). Sequencing the
		// arrival scroll behind the glide+flip window makes it the last
		// writer. (+50ms floor also beats the inplace branch's double-rAF
		// stream-row scroll under prefers-reduced-motion, where REORDER_MS
		// collapses to 0.)
		const settleMs = REORDER_MS + 50;
		void tick().then(() => {
			requestAnimationFrame(() =>
				setTimeout(() => {
					// a newer surface may have replaced this one mid-settle
					if (lastSurface !== surface) return;
					const row = located
						? rootEl?.querySelector(`.topic-link[href="/streams/${sid}/topics/${tid}"]`)
						: findActiveRow(rootEl, sid, currentTopicId ?? null);
					if (!row) return; // not rendered yet — a later data change retries
					surface.revealed = true;
					row.scrollIntoView({ block: "nearest" });
					// the ping starts at PING_DELAY_MS from navigation, past the
					// FLIP/glide/tree-fly paint window (see pingArrival)
					pingArrival(row, Math.max(0, PING_DELAY_MS - settleMs));
				}, settleMs),
			);
		});
	});

	// ── Normal-mode sidebar navigation (FALLBACK surface) ────────────────
	// With no content surface consuming the arrows (dashboard home, admin
	// pages…), ↑/↓ or j/k walk the visible stream/topic rows, Enter opens
	// the highlighted row, Esc clears. Priority −5 keeps every content
	// list (board, chat, lobby, inbox…) in front of the sidebar.
	const walker = new SidebarKeyWalker(() => rootEl);
	// Reactive zone read for the pane highlight ring
	const zone = $derived(getKeyboardZone());

	$effect(() => {
		return registerKeyboardSurface({
			id: "sidebar",
			priority: -5,
			zone: "left",
			consume: (e) => {
				if (isTypingTarget(e.target)) return false;
				if (e.metaKey || e.ctrlKey || e.altKey) return false;
				// `[` toggles the sidebar focus zone (vim pane jump). Works from
				// ANY page — the router boosts this surface while zone=left.
				if (e.key === "[") {
					e.preventDefault();
					setKeyboardZone(getKeyboardZone() === "left" ? "main" : "left");
					return true;
				}
				if (e.key === "ArrowDown" || e.key === "j") {
					e.preventDefault();
					return walker.move(1);
				}
				if (e.key === "ArrowUp" || e.key === "k") {
					e.preventDefault();
					return walker.move(-1);
				}
				if (e.key === "Enter") return walker.open();
				if (e.key === "Escape") {
					if (walker.hasActive) {
						walker.clear();
						return true;
					}
				}
				return false;
			},
		});
	});

	// Flyout dismissal at window level (state machine lives on the ui class).
	function onWindowPointerDown(event: PointerEvent): void {
		ui.onWindowPointerDown(event, rootEl);
	}

	function onWindowKeydown(event: KeyboardEvent): void {
		ui.onWindowKeydown(event);
	}

	// Any navigation (flyout link, ⌘K, keyboard) drops the flyout — safety net.
	// ⚠️ flyoutOpen must be read UNTRACKED: making it a dependency would re-run
	// this effect the moment the flyout opens and instantly close it again.
	// ⚠️ EXCEPTION (2026-12): a rail STREAM chip navigation keeps the popout
	// open — the chip sets `keepFlyoutOnNav` and this closer consumes it for
	// that ONE navigation (the popout switches to the stream's tree instead).
	$effect(() => {
		const path = page.url.pathname;
		untrack(() => {
			if (ui.flyoutOpen) {
				if (ui.keepFlyoutOnNav) {
					ui.keepFlyoutOnNav = false;
				} else {
					ui.closeFlyoutNow();
				}
			}
			// Off-canvas drawer: every navigation closes it (the user picked
			// a destination — get the content back on screen).
			if (viewport.isOverlayChrome) mobileShell.closeSidebar();
		});
		void path;
	});
</script>

<!-- Flyout dismissal at window level: outside click + Escape. -->
<svelte:window onpointerdown={onWindowPointerDown} onkeydown={onWindowKeydown} />

<!-- Mobile drawer backdrop — a sibling of .sidebar so it can cover the
     whole viewport while the pane slides over the content. -->
{#if viewport.isOverlayChrome && mobileShell.sidebarOpen}
  <div
    class="drawer-backdrop"
    transition:fade={{ duration: 160 }}
    onclick={() => mobileShell.closeSidebar()}
    aria-hidden="true"
  ></div>
{/if}

<div
  class="sidebar"
  class:kb-zone={zone === "left"}
  class:rail-mode={railMode}
  class:mobile-drawer={viewport.isMobile || tabletDrawerOpen}
  class:drawer-open={viewport.isOverlayChrome && mobileShell.sidebarOpen}
  class:resizing
  style="--sidebar-w: {ui.sidebarWidth}px"
  bind:this={rootEl}
>
  {#snippet sidebarBody()}
  <!-- Streams Section (F2: search demoted into the section header) -->
  <div class="sidebar-section">
    <div class="section-header">
      <span class="section-title">{Term("streams").toUpperCase()}</span>
      <span class="section-header-tools">
        <!-- ONE vertical ⋮ menu (2026-11 user ask): the filter / sort / new
             affordances collapsed out of the horizontal header row. -->
        <button
          bind:this={streamsMenuTrigger}
          class="section-tool-btn streams-menu-btn"
          class:on={streamsMenuOpen}
          onclick={() => (streamsMenuOpen = !streamsMenuOpen)}
          title="Stream actions — filter · sort · new"
          aria-label="Stream actions"
          aria-expanded={streamsMenuOpen}
        >
          <span class="ph ph-dots-three-vertical" aria-hidden="true"></span>
        </button>
        <OptionMenu
          open={streamsMenuOpen}
          trigger={streamsMenuTrigger}
          onclose={() => (streamsMenuOpen = false)}
          items={streamMenuItems}
          align="right"
          onpick={pickStreamsMenu}
        />
      </span>
    </div>
    {#if ui.showStreamFilter || ui.searchQuery}
      <div class="stream-filter-row">
        <span class="ph ph-magnifying-glass filter-icon" aria-hidden="true"></span>
        <input
          type="text"
          class="stream-filter-input"
          placeholder="Filter streams…  (⌘K for everything else)"
          bind:value={ui.searchQuery}
          oninput={handleSearch}
          use:autofocus
          onkeydown={(e) => {
            if (e.key === "Escape") {
              ui.searchQuery = "";
              handleSearch();
              ui.showStreamFilter = false;
            }
          }}
        />
      </div>
    {/if}

      <div class="stream-list">
        {#if data.loaded && data.streams.length === 0}
          <div class="empty-state">No streams available</div>
        {:else if data.loaded && unmutedStreams.length === 0 && !ui.searchQuery.trim()}
          <!-- everything this user can see is personally muted — the filter
               above is the way back -->
          <div class="empty-state">All streams muted</div>
        {:else}
          {#each getVisibleStreams() as stream (stream.id)}
            <!-- FLIP wrapper: the whole unit (row + open tree) glides to its
                 new position when the order changes (move-to-top lift).
                 `active` = the stream you are inside: the WHOLE group (row
                 + every child row) wears one panel tint + a full-height
                 accent bar so the tree can never read as if its children
                 (group captions, topic rows) belong to the stream
                 underneath. `tree-open` = merely expanded: fainter neutral
                 panel, no accent. -->
            <div
              class="stream-group"
              class:active={currentStreamId === stream.id}
              class:tree-open={streamTreeOpen(stream.id)}
              animate:flip={{ duration: REORDER_MS, easing: cubicOut }}
            >
              <SidebarStreamRow
                stream={stream}
                current={currentStreamId === stream.id}
                treeOpen={streamTreeOpen(stream.id)}
                unread={data.streamBadgeUnread(stream.id)}
                busy={ui.readAllBusy[stream.id]}
                onActivate={() => activateStream(stream.id)}
                onToggleTree={() => ui.toggleStreamExpanded(stream.id, currentStreamId === stream.id, data.streamHasLiveCall(stream.id))}
                onReadAll={() => markStreamRead(stream.id)}
                onPin={() => data.toggleStreamPin(stream.id)}
                onMute={() => data.toggleStreamMute(stream.id)}
              />
              <!-- Topics under this stream — per-stream accordion (F4): the
                   active stream, any manually expanded stream, and any
                   stream with a live call all show their tree. The slide
                   transition restores the open/close animation the old
                   .status-group-content slideDown used to give (lost in
                   the 271143c CSS purge) — and now CLOSES smoothly too. -->
              {#if streamTreeOpen(stream.id)}
                <div class="tree-slide" use:treeReveal out:treeSlide>
                  <SidebarStreamTree
                  stream={stream}
                  {currentTopicId}
                  activeSurface={activeSurfaceFor(stream.id)}
                  sprints={data.streamSprints(stream.id)}
                  activeSprint={data.activeSprintFor(stream.id)}
                  sprintTasks={(sprintId) => data.sprintTasksFor(stream.id, sprintId)}
                  sprintCompleted={(sprintId) => data.sprintCompletedFor(stream.id, sprintId)}
                  lessons={data.groupParentsFor(stream.id)}
                  lessonAssignments={(lessonId) => data.lessonAssignmentsFor(stream.id, lessonId)}
                  backlogTopics={data.backlogSidebarTopicsFor(stream.id)}
                  completedTopics={data.completedSidebarTopicsFor(stream.id)}
                  noteTopics={data.noteTopicsFor(stream.id)}
                  simpleTopics={data.simpleTopicsFor(stream.id)}
                  cancelledTopics={data.cancelledSidebarTopicsFor(stream.id)}
                  transcripts={data.transcriptTopicsFor(stream.id)}
                  sortValue={ui.activeTopicSortFor(stream.id)}
                  sortDirVisible={ui.streamSortDirVisible(stream.id)}
                  sortDir={ui.streamSortPrefFor(stream.id)?.direction}
                  treeUnread={data.streamUnread(stream.id)}
                  lobbyUnread={data.lobbyTopic(stream.id)?.unread_count ?? 0}
                  docUnread={(topicId) => data.docUnreadFor(stream.id, topicId)}
                  unreadOnly={data.streamUnreadOnly(stream.id)}
                  onToggleUnread={() => data.toggleSidebarUnread(stream.id)}
                  {ui}
                  onSortChange={(option) => handleSortChange(stream.id, option)}
                  onDirectionToggle={() => handleDirectionToggle(stream.id)}
                />
                </div>
              {/if}
            </div>
          {/each}

          {#if data.streams.length > MAX_VISIBLE_STREAMS}
            <button type="button" class="see-more-streams" onclick={() => ui.toggleMoreStreams()}>
              {#if ui.showMoreStreams}
                Show less streams
              {:else}
                See more streams ({data.streams.length - MAX_VISIBLE_STREAMS} more)
                {#if moreStreamsHaveUnread}
                  <!-- presence only, never a total: the hidden streams' topics
                       are not loaded, so no honest count exists — "?" tells
                       the user unread mail lives below the fold -->
                  <span class="see-more-unread" title="Unread messages in the hidden streams — show them">?</span>
                {/if}
              {/if}
            </button>
          {/if}
        {/if}
      </div>
    </div>

  <SidebarDmSection
    dmThreads={data.dmThreads}
    {currentTopicId}
    dmError={ui.dmError}
    onMessageSprinty={() => data.startDmFromBot()}
    onNoteToSelf={async () => {
      const subject = await promptDialog({
        title: "Note to self",
        message: "Name this note — it stays private to you.",
        placeholder: "Note to self",
        maxLength: 200,
      });
      if (subject === null) return; // cancelled
      await data.createSelfNote(subject || undefined);
    }}
  />

  <SidebarNotesSection notes={data.selfNotes} {currentTopicId} />

  <SidebarAdminSection isAdmin={!!data.currentUser?.isSuperuser} />
  {/snippet}

  {#if railMode}
    <div class="branch-host branch-rail" in:fly={{ x: -10, duration: 160, easing: cubicOut }}>
      <SidebarRail
        streams={data.streams}
        {sortedStreams}
        dmThreads={data.dmThreads}
        currentUser={data.currentUser}
        {currentStreamId}
        {currentTopicId}
        wsOnline={data.wsOnline}
        {ui}
        unreadFor={(streamId) => data.streamUnread(streamId)}
        body={sidebarBody}
        onExpand={expandSidebar}
        onActivateStream={activateStreamFromRail}
      />
    </div>
  {:else}
    <!-- ── Expanded sidebar body ── -->
    <div class="branch-host branch-expanded" in:fly={{ x: -10, duration: 160, easing: cubicOut }}>
    <div class="org-header">
      <img class="org-logo" src={sprintflowLogo} alt="SprintFlow" />
      <!-- Off-canvas drawer: the ✕ that closes it (mirrors the hamburger).
           Rendered only while a drawer is open (CSS-gated, both bands). -->
      <button
        class="rail-toggle-btn drawer-close-btn"
        onclick={() => mobileShell.closeSidebar()}
        title="Close navigation"
        aria-label="Close navigation"
      >
        <span class="ph ph-x" aria-hidden="true"></span>
      </button>
      <div class="org-name">SprintFlow</div>
      <!-- Collapse only makes sense where the pane is a permanent column
           (≥1025px): the tablet band forces the rail in flow and opens the
           tree as a drawer, so the toggle would be a no-op there. -->
      <button
        class="rail-toggle-btn hide-mobile medium-hide"
        onclick={collapseSidebar}
        title="Collapse sidebar"
        aria-label="Collapse sidebar"
      >
        <span class="ph ph-sidebar-simple" aria-hidden="true"></span>
      </button>
    </div>
    <div class="sidebar-content">
      {@render sidebarBody()}
    </div>

    <!-- User Bar (extracted component — P2-3) -->
    <SidebarUserBar
      user={data.currentUser}
      status={myPresenceStatus}
      onAvatarChanged={handleAvatarChanged}
      onOpenPalette={() => document.dispatchEvent(new CustomEvent("open-command-palette"))}
      onOpenShortcuts={() => document.dispatchEvent(new CustomEvent("open-keyboard-help"))}
      onOpenNotifPrefs={() => document.dispatchEvent(new CustomEvent("open-notification-prefs"))}
      onLogout={handleLogout}
    />
    </div>
  {/if}
  {#if !railMode && !viewport.isMobile && !viewport.isTablet}
    <div class="sidebar-resizer" class:dragging={resizing} role="separator" aria-orientation="vertical" aria-label="Resize sidebar (drag; double-click resets)" title="Drag to resize — double-click resets" bind:this={resizerEl} onpointerdown={startResize} onpointermove={onResizeMove} onpointerup={endResize} onpointercancel={endResize} ondblclick={resetSidebarWidth}></div>
  {/if}
</div>

<CreateStreamModal
  isOpen={ui.showCreateStream}
  onClose={() => (ui.showCreateStream = false)}
  onSuccess={(streamId) => {
    ui.showCreateStream = false;
    void data.loadStreams();
    goto(`/streams/${streamId}`);
  }}
/>

<style>
  /* Sidebar Container. The vertical divider is drawn by ::after starting
     BELOW the unified top strip (--topbar-h) so the logo block and the
     TopBar read as ONE seamless bar across the full width — no separator
     cuts through them. */
  .sidebar {
    /* Draggable width (desktop expanded): 264px default, 512px max — the
       --sidebar-w var is written by the width drag handle and persisted in
       sidebar-state. The rail-mode/mobile overrides below win over it. */
    width: var(--sidebar-w, 264px);
    min-width: var(--sidebar-w, 264px);
    /* Frosted glass is composed by a ::before carrier (the app's canonical
       pattern, documented in frost-base.css), NEVER by a backdrop-filter on
       this element. Three reasons, all measured:
         · a backdrop-filter makes this element a containing block for
           position:fixed descendants and a render surface for its own text —
           on macOS/Windows Chromium that alone drops the whole subtree from
           subpixel to grayscale AA (thinner glyphs);
         · frost themes already blur .sidebar via `html[data-frost]
           .sidebar::before`, so the element-level filter was a SECOND blur on
           the same backdrop (runtime: blur(22px) saturate(1.15) on the
           element plus blur(30px) saturate(1.6) on the carrier);
         · on classic themes --popover-tint resolves to the opaque fallback
           here, so the filter blurred nothing and only cost the surface.
       The tint stays on the element; the blur lives on the carrier. Glass
       and animated themes layer a DEDICATED, louder rail recipe on top of
       this (deeper blur + scrim + specular sheen): frost-base.css's
       `--sidebar-frost-*` block for the data-frost family. */
    background: var(--popover-tint, color-mix(in srgb, var(--bg-deepest) 55%, var(--bg-deep)));
    position: relative;
    /* The carrier is a z-index:-1 child, so the rail needs its own stacking
       context (isolation) to keep the frost above this tint and below the
       rows — and an explicit level so the rail flyout (z 450, inside this
       context) never paints BELOW .main-content, which comes later in DOM. */
    isolation: isolate;
    z-index: 450;
    display: flex;
    flex-direction: column;
    height: 100%;
    overflow: hidden;
    /* Close/open animation (2026-11 user ask): the pane glides between the
       264px tree and the 56px rail (the swapped branch fades in — see
       .swap-anim below). Only width properties transition; the frost
       carrier and content are untouched. */
    transition:
      width 0.24s var(--ease-out-soft, cubic-bezier(0.16, 1, 0.3, 1)),
      min-width 0.24s var(--ease-out-soft, cubic-bezier(0.16, 1, 0.3, 1));
  }

  /* Branch hosts — the two `{#if ui.sidebarCollapsed}` branches each live
     in one flex-column wrapper so a built-in `in:fly` can play on the
     branch as a whole (SidebarRail itself has multiple root elements, and
     Svelte transitions need one). Fixed widths keep the outgoing/incoming
     content from squish-rewrapping while the pane width glides: the
     expanded host is clipped by .sidebar's overflow:hidden during the
     56→264px reveal. No `out:` transition — the outgoing branch swaps
     instantly and the width glide carries the close animation. */
  .branch-host {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
    flex-shrink: 0;
    overflow: hidden;
  }

  .branch-rail {
    width: 56px;
    /* the rail's hover flyout panel renders OUTSIDE this host */
    overflow: visible;
  }

  .branch-expanded {
    width: var(--sidebar-w, 264px);
  }

  /* Svelte's built-in transitions (fly/fade on the branches and trees)
     already no-op under prefers-reduced-motion; only the CSS width
     transition needs an explicit guard. */
  @media (prefers-reduced-motion: reduce) {
    .sidebar {
      transition: none;
    }
  }

  /* Frost carrier for the non-frost (classic/vibrant/neon) themes: identical
     recipe to the popover token pair it replaces. In frost themes
     frost-base's `html[data-frost] .sidebar::before` out-ranks this rule and
     supplies the theme's own blur + saturate, so the backdrop is blurred
     exactly once either way. */
  .sidebar::before {
    content: "";
    position: absolute;
    inset: 0;
    z-index: -1;
    pointer-events: none;
    backdrop-filter: blur(var(--popover-blur, 22px)) saturate(var(--frost-saturate, 1.15));
    -webkit-backdrop-filter: blur(var(--popover-blur, 22px)) saturate(var(--frost-saturate, 1.15));
  }

  .sidebar::after {
    content: "";
    position: absolute;
    top: var(--topbar-h, 40px);
    bottom: 0;
    right: 0;
    width: 1px;
    background: var(--border-subtle);
    pointer-events: none;
  }

  /* ── F5: collapsed rail (the rail chrome itself lives in SidebarRail) ── */
  .sidebar.rail-mode {
    width: 56px;
    min-width: 56px;
    /* the hover flyout must be able to escape the 56px column */
    overflow: visible;
  }

  /* While the width handle is dragging, the pane must track the pointer
     1:1 — the rail↔tree width glide would fight the pointermove. */
  .sidebar.resizing {
    transition: none;
  }

  /* Width drag handle — a 7px hit strip inside the right edge (the
     divider ::after stays the visible 1px line). Desktop expanded only:
     the rail and the mobile drawer keep their own fixed widths. */
  .sidebar-resizer {
    position: absolute;
    top: var(--topbar-h, 40px);
    bottom: 0;
    right: 0;
    width: 7px;
    cursor: col-resize;
    z-index: 460;
    touch-action: none;
  }

  .sidebar-resizer::after {
    content: "";
    position: absolute;
    top: 0;
    bottom: 0;
    left: 3px;
    width: 2px;
    border-radius: 1px;
    background: transparent;
    transition: background 0.15s;
  }

  .sidebar-resizer:hover::after,
  .sidebar-resizer.dragging::after {
    background: var(--accent);
  }

  /* Organization Header — same height + background + bottom border as the
     TopBar (--topbar-h), so logo and bar align into ONE continuous strip. */
  .org-header {
    height: var(--topbar-h, 40px);
    padding: 0 12px 0 10px;
    background: var(--bg-surface);
    border-bottom: 1px solid var(--border-subtle);
    display: flex;
    align-items: center;
    gap: 8px;
    flex-shrink: 0;
  }

  .org-logo {
    width: 24px;
    height: 24px;
    border-radius: 6px;
    object-fit: contain;
    display: block;
    flex-shrink: 0;
    /* Dark app-icon plate (--logo-plate-* in app.css): the mark's pale
       orbit ring needs dark behind it — on light themes it vanished. */
    background: var(--logo-plate-bg);
    border: var(--logo-plate-border);
    box-shadow: var(--logo-plate-shadow);
    padding: 2px;
  }

  .org-name {
    font-size: 12.5px;
    font-weight: var(--font-semibold);
    color: var(--text-primary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .rail-toggle-btn {
    width: 22px;
    height: 22px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border: none;
    border-radius: 6px;
    background: transparent;
    color: var(--text-tertiary);
    font-size: 14px;
    cursor: pointer;
    flex-shrink: 0;
    transition: background 0.15s, color 0.15s;
  }

  /* The drawer ✕ exists only while an off-canvas drawer is open (≤1024px
     band, .drawer-open on the pane) — never on the desktop column/rail. */
  .drawer-close-btn {
    display: none;
  }
  @media (max-width: 1024px) {
    .sidebar.drawer-open .drawer-close-btn {
      display: inline-flex;
    }
  }

  .rail-toggle-btn:hover {
    background: var(--bg-elevated);
    color: var(--text-primary);
  }

  /* org-header hosts the collapse button now */
  .org-header .rail-toggle-btn {
    margin-left: auto;
  }

  /* Sidebar Content — overflow-x hidden guards against fractional-pixel
     horizontal scrollbars (badge/padding rounding at any zoom).
     overflow-anchor off: the FLIP lift reorders big DOM chunks — Chrome's
     scroll anchoring would fight the glide by compensating scrollTop on
     its own. */
  .sidebar-content {
    flex: 1;
    overflow-y: auto;
    overflow-x: hidden;
    overflow-anchor: none;
    padding: 8px 0;
  }

  .sidebar-section {
    margin-bottom: 4px;
  }

  .section-header {
    padding: 6px 12px 3px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
  }

  .section-header-tools {
    display: inline-flex;
    align-items: center;
    gap: 4px;
  }

  .section-title {
    font-size: 11px;
    font-weight: var(--font-semibold);
    color: var(--text-tertiary);
    letter-spacing: 0.06em;
    text-transform: uppercase;
  }

  /* ── F2: demoted stream filter (STREAMS header) ── */
  .section-tool-btn {
    width: 18px;
    height: 18px;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    border: none;
    border-radius: 5px;
    background: transparent;
    color: var(--text-tertiary);
    font-size: 12px;
    line-height: 1;
    cursor: pointer;
    transition: background 0.15s, color 0.15s;
  }

  .section-tool-btn:hover,
  .section-tool-btn.on {
    background: var(--bg-elevated);
    color: var(--text-primary);
  }

  .section-tool-btn.on {
    color: var(--accent);
  }

  .stream-filter-row {
    display: flex;
    align-items: center;
    gap: 6px;
    margin: 2px 12px 6px;
    padding: 5px 8px;
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: var(--rounded-sm, 6px);
  }

  .stream-filter-row .filter-icon {
    font-size: 13px;
    color: var(--text-tertiary);
    flex-shrink: 0;
  }

  .stream-filter-input {
    flex: 1;
    min-width: 0;
    background: transparent;
    border: none;
    outline: none;
    color: var(--text-primary);
    font-size: 12px;
  }

  .stream-filter-input::placeholder {
    color: var(--text-tertiary);
  }

  /* Stream Items — the list hosts one .stream-group panel per stream
     (the row + its open tree, rendered by SidebarStreamRow/StreamTree). */
  .stream-list {
    display: flex;
    flex-direction: column;
  }

  /* ── Stream group panels (2026-10 visual hierarchy) ──
     The stream row + its open tree are ONE unit. An open tree wears a
     faint neutral panel (its children visibly belong to it — group
     captions like COMPLETED sit inside the panel instead of floating
     ambiguously above the next stream); the ACTIVE stream's group wears
     an accent-tinted panel plus a full-height accent bar spanning the row
     AND every child, so the selected stream's whole subtree is clearly
     one thing. (The old accent bar sat beside the stream row only, so an
     open tree read as detached from its selected parent.) */
  .stream-group {
    position: relative;
    border-radius: 8px;
    transition: background 0.15s;
  }

  /* The accordion wrapper. display:flow-root is load-bearing for the
     treeSlide transition: it turns the div into a BFC so the inner
     .topics-list margins are CONTAINED in the measured offsetHeight —
     the keyframes then end on the exact natural height and the style
     release after the animation can't snap. (Without it the child
     margins collapse through the unstyled wrapper: a 2-5px jump at
     animation end.) Same total occupied space either way. */
  .tree-slide {
    display: flow-root;
  }

  .stream-group.tree-open {
    background: color-mix(in srgb, var(--bg-elevated) 42%, transparent);
  }

  .stream-group.active {
    background: color-mix(in srgb, var(--accent) 8%, transparent);
  }

  .stream-group.active::before {
    content: '';
    position: absolute;
    left: 0;
    top: 4px;
    bottom: 4px;
    width: 3px;
    border-radius: 0 2px 2px 0;
    background: var(--accent);
    pointer-events: none;
  }

  /* Left focus-zone ring — `[` puts the keyboard in the sidebar */
  .sidebar.kb-zone {
    outline: 2px solid var(--accent);
    outline-offset: -2px;
  }

  .empty-state {
    padding: 10px 12px;
    font-size: 11.5px;
    color: var(--text-tertiary);
  }

  .see-more-streams {
    padding: 6px 12px;
    font-size: 11px;
    color: var(--accent);
    cursor: pointer;
    text-align: center;
    transition: color 0.15s;
    /* see-more-streams is a real button now (group captions size via flex
       stretch — see .group-caption in SidebarStreamTree; no width:100% here) */
    background: transparent;
    border: none;
    width: 100%;
    font-family: inherit;
  }

  .see-more-streams:hover {
    color: var(--accent-hover);
    text-decoration: underline;
  }

  /* "?" pill on the see-more link (2026-10): unread PRESENCE in the hidden
     streams, never a count (their topics aren't loaded — no honest total).
     Accent pill family so it reads as mail at a glance; own class because
     .unread-badge is reserved for exact unread counts. */
  .see-more-unread {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    min-width: 14px;
    height: 14px;
    padding: 0 4px;
    margin-left: 6px;
    border-radius: 999px;
    background: var(--accent);
    color: #fff;
    font-size: 9px;
    font-weight: 700;
    line-height: 1;
    vertical-align: 1px;
  }

  /* ══ Mobile (≤767px): the sidebar becomes an OFF-CANVAS DRAWER ══
     A 264px column on a 360px phone was ~40% of the screen for chrome —
     the whole point of the "screen estate is very limited" complaint. The
     drawer slides over the content (z above the TopBar), the backdrop tap
     closes it, and it always shows the full tree (no rail on touch).

     The tablet band (768–1024px) shares the SAME geometry: the in-flow
     pane is the 56px rail, and opening the hamburger overlays this full
     tree on top — a permanent 264px column there squeezed the chat. */
  @media (max-width: 1024px) {
    .drawer-backdrop {
      position: fixed;
      inset: 0;
      z-index: 590;
      background: color-mix(in srgb, var(--bg-deepest, #0a0a0c) 62%, transparent);
    }
    .sidebar.mobile-drawer {
      position: fixed;
      top: 0;
      bottom: 0;
      left: 0;
      width: min(84vw, 320px);
      min-width: 0;
      z-index: 600;
      transform: translateX(-103%);
      transition: transform 0.26s var(--ease-out-soft, cubic-bezier(0.16, 1, 0.3, 1));
      box-shadow: 12px 0 48px rgba(0, 0, 0, 0.45);
    }
    .sidebar.mobile-drawer.drawer-open {
      transform: translateX(0);
    }
    /* No width glide while overlaying — the transform is the animation. */
    .sidebar.mobile-drawer,
    .sidebar.mobile-drawer .branch-host,
    .sidebar.mobile-drawer .branch-expanded {
      transition: none;
      width: 100%;
      min-width: 0;
    }
    .sidebar.mobile-drawer .org-header {
      height: calc(var(--topbar-h, 48px) + var(--safe-top, 0px));
      padding-top: var(--safe-top, 0px);
    }
    /* The ✕ sits where the hamburger is, so the two affordances mirror. */
    .sidebar.mobile-drawer .org-header .drawer-close-btn {
      order: -1;
      width: 34px;
      height: 34px;
      font-size: 17px;
      margin-left: -4px;
    }
  }

</style>
