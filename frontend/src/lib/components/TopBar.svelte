<script module lang="ts">
	/**
	 * Last route that was NOT /saved or /inbox — module-scoped so it
	 * survives TopBar remounts across navigations. The Saved/Inbox
	 * shortcuts TOGGLE: activating the one you are on returns here.
	 */
	let lastContentRoute = "/dashboard";
</script>

<script lang="ts">
import { browser } from "$app/environment";
import { goto } from "$app/navigation";
import { page } from "$app/stores";
import { callStore } from "$lib/services/calls.svelte";
import CreateStreamModal from "$lib/components/CreateStreamModal.svelte";
import CreateTopicModal from "$lib/components/CreateTopicModal.svelte";
import CreateUserModal from "$lib/components/CreateUserModal.svelte";
import CreateTeamModal from "$lib/components/CreateTeamModal.svelte";
import SettingsDialog from "$lib/components/SettingsDialog.svelte";
import ModeBadge from "$lib/components/ModeBadge.svelte";
import OptionMenu from "$lib/components/OptionMenu.svelte";
import type { OptionMenuItem } from "$lib/components/OptionMenu.svelte";
import TopBarOmnibox from "$lib/components/topbar/TopBarOmnibox.svelte";
import TopBarNotifications from "$lib/components/topbar/TopBarNotifications.svelte";
import { NotifState } from "$lib/components/topbar/topbar-state.svelte";
import { badgeCount, unreadCount, type NotifPanel } from "$lib/components/topbar/topbar-omni";
import { fetchNotifications, notificationsStore } from "$lib/services/notifications";
import { mobileShell } from "$lib/stores/mobile-shell.svelte";
import { viewport } from "$lib/utils/viewport.svelte";

interface Props {
	currentView: "dashboard" | "topic" | "inbox" | "saved";
	selectedStream?: string | null;
	selectedTopic?: string | null;
	detailPanelOpen?: boolean;
	onToggleDetailPanel?: () => void;
	userListPanelOpen?: boolean;
	onToggleUserListPanel?: () => void;
	hideUserList?: boolean;
}

let { currentView, selectedStream = null, selectedTopic = null, detailPanelOpen = false, onToggleDetailPanel = () => {}, userListPanelOpen = false, onToggleUserListPanel = () => {}, hideUserList = false }: Props =
	$props();

// The /search page's empty state asks TopBar (mounted in its shell) to open
// the create-topic dialog prefilled with the failed query.
$effect(() => {
	const open = (e: Event) => {
		const detail = (e as CustomEvent).detail as { subject?: string } | undefined;
		dialogPreFill = { subject: detail?.subject ?? "" };
		showCreateTopic = true;
	};
	document.addEventListener("sf-create-topic", open);
	return () => document.removeEventListener("sf-create-topic", open);
});

// Notification bar/popover state — the trigger buttons below bind the
// element refs; the popover renders in TopBarNotifications (top layer).
const notif = new NotifState();

let loggingOut = $state(false);
let showCreateTopic = $state(false);
let showCreateStream = $state(false);
let showCreateUser = $state(false);
let showCreateTeam = $state(false);
let showSettings = $state(false);
let settingsSection = $state<"appearance" | "alerts" | "sidebar">("appearance");
function openSettings(section: "appearance" | "alerts" | "sidebar" = "appearance") {
	settingsSection = section;
	showSettings = true;
}

// Saved/Inbox shortcuts live beside the bell. They toggle: pressing the
// active one returns to the last content route (tracked module-wide).
const routePath = $derived($page.url.pathname);
$effect(() => {
	if (routePath !== "/saved" && routePath !== "/inbox") {
		lastContentRoute = routePath;
	}
});
function toggleQuicklink(target: "saved" | "inbox") {
	if (routePath === `/${target}`) {
		goto(lastContentRoute || "/dashboard");
	} else {
		goto(`/${target}`);
	}
}

let dialogPreFill = $state({});

/** Open (or toggle) one notification surface; each button shows its own type. */
function toggleNotifications(panel: NotifPanel) {
	if (notif.showNotifications && notif.notifPanel === panel) {
		notif.showNotifications = false;
		return;
	}
	notif.notifPanel = panel;
	notif.showNotifications = true;
	void fetchNotifications();
}

function toggleDetailPanel() {
	document.dispatchEvent(new CustomEvent("toggle-detail-panel"));
}

function openCommandPalette() {
	document.dispatchEvent(new CustomEvent("open-command-palette"));
}

$effect(() => {
	function handleKeydown(e: KeyboardEvent) {
		if ((e.metaKey || e.ctrlKey) && e.key === "k") {
			e.preventDefault();
			openCommandPalette();
		}
	}

	window.addEventListener("keydown", handleKeydown);
	return () => window.removeEventListener("keydown", handleKeydown);
});

// Sidebar user-bar menu entry point ("Notification preferences"): opens the
// full Settings dialog straight onto the Alerts section.
$effect(() => {
	function handler() {
		openSettings("alerts");
	}
	document.addEventListener("open-notification-prefs", handler);
	return () => document.removeEventListener("open-notification-prefs", handler);
});

const liveCallsList = $derived(callStore.liveCallList());

/** Blink the phone button only while OTHER calls are live somewhere —
 * a user who joined a call has answered; notifications stop for them
 * and the dock takes over. */
const incomingCallAlert = $derived(callStore.hasIncomingCallAlert);

// ── Per-button unread badges (one notification button per type) ───────
const mentionUnread = $derived(unreadCount($notificationsStore.items, "mentions"));
const generalUnread = $derived(unreadCount($notificationsStore.items, "general"));
const callUnread = $derived(unreadCount($notificationsStore.items, "calls"));

// ── Mobile (≤767px): ONE overflow menu holds the low-priority chrome ──
// The bar itself keeps only: hamburger · Home · omnibox · bell · ⋮.
let mobileMenuTrigger = $state<HTMLElement | null>(null);
let mobileMenuOpen = $state(false);
const mobileMenuItems = $derived<OptionMenuItem[]>([
	{ value: "mentions", label: `Mentions${mentionUnread > 0 ? ` (${badgeCount(mentionUnread)})` : ""}`, emoji: "ph ph-at" },
	{ value: "calls", label: liveCallsList.length > 0 ? `Ongoing calls (${liveCallsList.length})` : "Calls", emoji: "ph ph-phone-call" },
	{ value: "saved", label: "Saved messages", emoji: "ph ph-bookmark-simple" },
	{ value: "inbox", label: "Inbox / Activity", emoji: "ph ph-tray" },
	...(hideUserList ? [] : [{ value: "people", label: "People", emoji: "ph ph-users" }]),
	{ value: "new-topic", label: "New topic", emoji: "ph ph-plus" },
	{ value: "new-stream", label: "New stream", emoji: "ph ph-plus-circle" },
	{ value: "settings", label: "Settings", emoji: "ph ph-gear" },
]);
function pickMobileMenu(value: string) {
	mobileMenuOpen = false;
	switch (value) {
		case "mentions": toggleNotifications("mentions"); break;
		case "calls": toggleNotifications("calls"); break;
		case "saved": toggleQuicklink("saved"); break;
		case "inbox": toggleQuicklink("inbox"); break;
		case "people": onToggleUserListPanel(); break;
		case "new-topic": document.dispatchEvent(new CustomEvent("sf-create-topic")); break;
		case "new-stream": showCreateStream = true; break;
		case "settings": openSettings("appearance"); break;
	}
}
</script>

<div class="top-bar">
  <div class="top-bar-left">
    <!-- Off-canvas band (≤1024px): the sidebar tree is a drawer; this is
         its handle. Desktop keeps the permanent column/rail — no handle. -->
    {#if viewport.isOverlayChrome}
      <button
        class="top-btn-icon"
        onclick={() => mobileShell.toggleSidebar()}
        aria-label="Open navigation"
        title="Navigation"
      >
        <span class="ph ph-list" aria-hidden="true"></span>
      </button>
    {/if}
    <a class="top-bar-icon" href="/dashboard" aria-label="Go home" title="Home">
      <span class="ph ph-house" aria-hidden="true"></span>
    </a>
  </div>
  
  <TopBarOmnibox
    {selectedStream}
    {selectedTopic}
    onCreateTopic={(preFill) => {
      if (preFill) dialogPreFill = preFill;
      showCreateTopic = true;
    }}
    onCreateStream={() => { showCreateStream = true; }}
    onCreateUser={() => { showCreateUser = true; }}
    onCreateTeam={() => { showCreateTeam = true; }}
  />

  <!-- Keyboard mode indicator — global (every dashboard page), pinned
       to the right edge of the expanded search box -->
  <div class="kb-mode-slot" aria-hidden="true">
    <ModeBadge />
  </div>

  {#if showCreateTopic}
    <CreateTopicModal
      isOpen={showCreateTopic}
      streamId={selectedStream}
      preFill={dialogPreFill}
      onClose={() => {
        showCreateTopic = false;
        dialogPreFill = {};
      }}
      onSuccess={(topicId) => {
        showCreateTopic = false;
        dialogPreFill = {};
        goto(`/streams/${selectedStream}/topics/${topicId}`);
      }}
    />
  {/if}
  
  {#if showCreateStream}
    <CreateStreamModal
      isOpen={showCreateStream}
      preFill={dialogPreFill}
      onClose={() => {
        showCreateStream = false;
        dialogPreFill = {};
      }}
      onSuccess={(streamId) => {
        showCreateStream = false;
        dialogPreFill = {};
        goto(`/streams/${streamId}`);
      }}
    />
  {/if}

  {#if showCreateUser}
    <CreateUserModal
      isOpen={showCreateUser}
      onClose={() => {
        showCreateUser = false;
      }}
      onSuccess={(userId) => {
        showCreateUser = false;
        console.log("User created:", userId);
      }}
    />
  {/if}

  {#if showCreateTeam}
    <CreateTeamModal
      isOpen={showCreateTeam}
      onClose={() => {
        showCreateTeam = false;
      }}
      onSuccess={(teamId) => {
        showCreateTeam = false;
        console.log("Team created:", teamId);
      }}
    />
  {/if}

  {#if showSettings}
    <SettingsDialog
      isOpen={showSettings}
      section={settingsSection}
      onClose={() => showSettings = false}
    />
  {/if}
  
  <div class="top-bar-actions">
    <div class="top-btn-icon hide-mobile medium-hide" onclick={() => document.dispatchEvent(new CustomEvent('sf-create-topic'))} role="button" tabindex="0" aria-label="Create new topic">
      <span class="ph ph-plus"></span>
    </div>

    <!-- (@) Mentions — only messages that @mentioned this user -->
    <div
      bind:this={notif.mentionTrigger}
      class="top-btn-icon hide-mobile medium-hide"
      class:active={notif.showNotifications && notif.notifPanel === "mentions"}
      onclick={() => toggleNotifications("mentions")}
      onkeydown={(e) => e.key === "Enter" && toggleNotifications("mentions")}
      role="button"
      tabindex="0"
      aria-label="Mentions"
      title="Mentions — messages that @mentioned you"
    >
      <span class="ph ph-at"></span>
      {#if mentionUnread > 0}
        <span class="notif-badge">{badgeCount(mentionUnread)}</span>
      {/if}
    </div>

    <!-- (bell) General — assignments, invites, sprint starts, status
         changes, bot alerts, … everything that is not a mention/call -->
    <div
      bind:this={notif.bellTrigger}
      class="top-btn-icon"
      class:active={notif.showNotifications && notif.notifPanel === "general"}
      onclick={() => toggleNotifications("general")}
      onkeydown={(e) => e.key === "Enter" && toggleNotifications("general")}
      role="button"
      tabindex="0"
      aria-label="Notifications"
      title="Notifications"
    >
      <span class="ph ph-bell"></span>
      {#if generalUnread > 0}
        <span class="notif-badge">{badgeCount(generalUnread)}</span>
      {/if}
    </div>

    <!-- (phone) Calls — ongoing calls grouped by stream/topic + call
         activity; the button itself rings while a call is live somewhere -->
    <div
      bind:this={notif.phoneTrigger}
      class="top-btn-icon hide-mobile medium-hide"
      class:live-call-nav={incomingCallAlert}
      class:active={notif.showNotifications && notif.notifPanel === "calls"}
      onclick={() => toggleNotifications("calls")}
      onkeydown={(e) => e.key === "Enter" && toggleNotifications("calls")}
      role="button"
      tabindex="0"
      aria-label="Calls"
      title={
        liveCallsList.length > 0
          ? `${liveCallsList.length} ongoing call${liveCallsList.length === 1 ? "" : "s"} — click to see where to join`
          : "Calls"
      }
    >
      <span class="ph ph-phone-call"></span>
      {#if liveCallsList.length > 0}
        <span class="notif-badge call-badge">{liveCallsList.length}</span>
      {:else if callUnread > 0}
        <span class="notif-badge">{badgeCount(callUnread)}</span>
      {/if}
    </div>

    <button
      class="top-btn-icon hide-mobile medium-hide"
      class:active={currentView === "saved"}
      role="button"
      tabindex="0"
      aria-label="Saved messages"
      title={currentView === "saved" ? "Saved — press again to go back" : "Saved messages"}
      onclick={() => toggleQuicklink("saved")}
    >
      <span class="ph ph-bookmark-simple"></span>
    </button>
    <button
      class="top-btn-icon hide-mobile medium-hide"
      class:active={currentView === "inbox"}
      role="button"
      tabindex="0"
      aria-label="Inbox / Activity"
      title={currentView === "inbox" ? "Inbox — press again to go back" : "Inbox / Activity"}
      onclick={() => toggleQuicklink("inbox")}
    >
      <span class="ph ph-tray"></span>
    </button>
    {#if !hideUserList}<div class="top-btn-icon hide-mobile medium-hide" onclick={() => onToggleUserListPanel()} role="button" tabindex="0" aria-label="Toggle user list" class:active={userListPanelOpen}>
      <span class="ph ph-users"></span>
    </div>
    {/if}
    {#if selectedTopic}<div class="top-btn-icon hide-mobile medium-hide" onclick={toggleDetailPanel} role="button" tabindex="0" aria-label="Topic details" title="Topic details — content, files, recordings" class:active={detailPanelOpen}>
      <span class="ph ph-info"></span>
    </div>
    {/if}
    <div class="top-btn-icon theme-btn hide-mobile medium-hide" onclick={() => openSettings("appearance")} role="button" tabindex="0" aria-label="Settings">
      <span class="ph ph-gear"></span>
    </div>

    <!-- Overflow menu: everything low-priority collapses in here so the
         bar stays ONE row on phones AND tablets (≤1024px). Calls opens the
         same panel here while its separate phone button is hidden there. -->
    {#if viewport.isOverlayChrome}
      <div class="top-btn-icon" bind:this={mobileMenuTrigger} class:on={mobileMenuOpen} role="button" tabindex="0" aria-label="More" aria-expanded={mobileMenuOpen} onclick={() => (mobileMenuOpen = !mobileMenuOpen)}>
        <span class="ph ph-dots-three-vertical" aria-hidden="true"></span>
      </div>
    {/if}
    <OptionMenu
      open={mobileMenuOpen}
      trigger={mobileMenuTrigger}
      onclose={() => (mobileMenuOpen = false)}
      items={mobileMenuItems}
      align="right"
      onpick={pickMobileMenu}
    />
  </div>
</div>

<TopBarNotifications {notif} trigger={viewport.isOverlayChrome && notif.notifPanel !== "general" ? mobileMenuTrigger : null} onOpenSettings={() => openSettings("alerts")} />

<style>
  /* Top Bar - Linear-style header. ONE icon height, shared with the
     sidebar's logo block (--topbar-h) so the strip reads as a single
     seamless bar across the full width. */
  .top-bar {
    background: var(--bg-surface);
    border-bottom: 1px solid var(--border-subtle);
    /* The bar hosts popups (omni suggestions, notification dropdown):
       without an explicit z-index a stacking context here (e.g. frost
       isolation) paints in DOM order and page content sinks them. */
    z-index: 400;
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 20px;
    flex-shrink: 0;
    height: var(--topbar-h, 40px);
  }
  
  .top-bar-left {
    display: flex;
    align-items: center;
    gap: 12px;
    flex-shrink: 0;
  }

  .kb-mode-slot {
    display: flex;
    align-items: center;
    flex-shrink: 0;
  }

  @media (max-width: 1100px) {
    .kb-mode-slot {
      display: none;
    }
  }

  .top-bar-icon {
    width: 28px;
    height: 28px;
    border-radius: 4px;
    display: flex;
    align-items: center;
    justify-content: center;
    color: var(--text-tertiary);
    font-size: 15px;
    cursor: pointer;
    transition: all 0.15s;
  }
  .top-bar-icon:hover {
    background: var(--bg-highlight);
    color: var(--text-secondary);
  }

  .top-bar-actions {
    display: flex;
    align-items: center;
    gap: 6px;
  }
  
  .top-btn-icon {
    width: 28px;
    height: 28px;
    border-radius: 4px;
    display: flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    transition: all 0.15s;
    color: var(--text-tertiary);
    position: relative;
    font-size: 13px;
  }
  .top-btn-icon:hover {
    background: var(--bg-highlight);
    color: var(--text-secondary);
  }
  .top-btn-icon.active {
    background: var(--accent);
    color: white;
  }

  /* Overflow-menu trigger lit while its menu is open — any band (the ⋮
     exists on phones AND the tablet band). */
  .top-btn-icon.on,
  .top-btn-icon.on:hover {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }
  
  /* Per-button unread badge: one notification button per type (@, bell,
     phone) — each carries the unread count of ITS category only. */
  .notif-badge {
    position: absolute;
    top: -4px;
    right: -4px;
    min-width: 14px;
    height: 14px;
    padding: 0 3px;
    border-radius: 999px;
    background: #F87171;
    border: 1.5px solid var(--bg-surface);
    color: #fff;
    font-size: 9px;
    font-weight: 700;
    line-height: 11px;
    text-align: center;
    pointer-events: none;
  }

  /* The phone button's count rides the accent (calls are presence, not
     unread mail) and inherits the blink from .live-call-nav. */
  .notif-badge.call-badge {
    background: var(--accent);
  }

  /* Ringing phone button while a call is live somewhere: open it to see
     + join the grouped call list */
  .live-call-nav {
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 14%, transparent);
    animation: call-nav-blink 1.3s ease-in-out infinite;
  }

  /* Scoped copy — Svelte scopes keyframes per component; the notification
     popover's .live-call-phone owns its own duplicate of this block. */
  @keyframes call-nav-blink {
    0%,
    100% {
      opacity: 1;
      box-shadow: 0 0 6px color-mix(in srgb, var(--accent) 35%, transparent);
    }
    50% {
      opacity: 0.45;
      box-shadow: 0 0 12px color-mix(in srgb, var(--accent) 65%, transparent);
    }
  }

  /* ── Mobile (≤767px): ONE row, never wrapping. Hamburger · Home ·
     omnibox · bell · ⋮. Safe-area top inset rides the bar; targets grow to
     --tap-min. The old wrap-to-two-rows layout (icons below the search)
     was the "screen estate is very limited" complaint. */
  @media (max-width: 767px) {
    .top-bar {
      height: calc(var(--topbar-h, 48px) + var(--safe-top, 0px));
      padding: var(--safe-top, 0px) 6px 0;
      gap: 4px;
      flex-wrap: nowrap;
    }
    .top-bar-left { gap: 2px; }
    .top-bar-icon,
    .top-btn-icon {
      width: var(--tap-min, 40px);
      height: var(--tap-min, 40px);
      font-size: 19px;
      border-radius: 8px;
    }
    .top-btn-icon.on,
    .top-btn-icon.on:hover {
      background: var(--bg-highlight);
      color: var(--text-primary);
    }
    .top-bar-actions { gap: 2px; flex-shrink: 0; }
    .notif-badge { top: 1px; right: 0; }
  }
</style>
