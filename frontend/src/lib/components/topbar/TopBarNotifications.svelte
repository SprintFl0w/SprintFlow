<!--
	TopBarNotifications.svelte — the notification popover of the TopBar:
	one shared Popover switching three panels (mentions / general / calls,
	`notif.notifPanel`), the grouped ongoing-calls list and the call
	activity history.

	The trigger buttons (bell / @ / phone) stay on TopBar — they bind
	`bellTrigger`/`mentionTrigger`/`phoneTrigger` on the SHARED
	`NotifState` instance passed in as the `notif` prop, and the popover
	anchors to whichever button opened it (`notifTrigger`).

	⚠ MODAL BEHAVIOR (do not change): this popover is modal (top-layer
	 dialog) — its Join handler MUST close `showNotifications` first or
	 the open dialog blocks the CallDock after joining. Same for opening
	 a notification and for the settings entry (TopBar's `openSettings`).
-->
<script lang="ts">
	import { goto } from "$app/navigation";
	import Popover from "$lib/components/Popover.svelte";
	import SprintyAvatar from "$lib/components/SprintyAvatar.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import NotificationIcon from "$lib/components/NotificationIcon.svelte";
	import { callStore, truncateCallLabel } from "$lib/services/calls.svelte";
	import { joinLiveCall } from "$lib/services/call-join";
	import {
		markAllNotificationsRead,
		markNotificationRead,
		markPanelNotificationsRead,
		notificationRoute,
		notificationsStore,
	} from "$lib/services/notifications";
	import type { Notification } from "$lib/types";
	import type { NotifState } from "./topbar-state.svelte";
	import { isoChipTitle } from "$lib/utils/date-chip";
	import {
		NOTIF_ICONS,
		notifsForPanel,
		unreadCount,
		notifCategory,
		notifTime,
	} from "./topbar-omni";

	interface Props {
		/** Shared notification panel state — trigger elements live on TopBar's buttons. */
		notif: NotifState;
		/** Mobile overflow button anchors panels whose own buttons are hidden. */
		trigger?: HTMLElement | null;
		/** Entry into the full Settings dialog (Alerts section). */
		onOpenSettings?: () => void;
	}

	let { notif, trigger = null, onOpenSettings = () => {} }: Props = $props();

const liveCallsList = $derived(callStore.liveCallList());

/** Calls grouped by their stream (topic calls under their stream,
 * DMs together) — the phone button's "where do I join?" list. */
const callGroups = $derived(callStore.groupedLiveCalls());

// ── Per-panel notification rows + unread counts ───────────────────────
const mentionNotifs = $derived(notifsForPanel($notificationsStore.items, "mentions"));
const generalNotifs = $derived(notifsForPanel($notificationsStore.items, "general"));
const callNotifs = $derived(notifsForPanel($notificationsStore.items, "calls"));
const mentionUnread = $derived(unreadCount($notificationsStore.items, "mentions"));
const generalUnread = $derived(unreadCount($notificationsStore.items, "general"));
const callUnread = $derived(unreadCount($notificationsStore.items, "calls"));

function openNotification(n: { topic_id?: string | null; stream_id?: string | null; resource_type?: string | null; resource_id?: string | null; id: string; is_read: boolean }) {
	if (!n.is_read) void markNotificationRead(n.id);
	notif.showNotifications = false;
	// topic first — a topic-tied row NEVER lands on the board (2026-10);
	// stream-only families (stream_added, raids…) fall back to the stream.
	const route = notificationRoute(n);
	if (route) void goto(route);
}
</script>

<Popover bind:open={notif.showNotifications} trigger={trigger ?? notif.notifTrigger} align="right" width={360} maxHeight={560}>
  <div class="notif-dropdown">
    <div class="notif-header">
      <h3>
        {notif.notifPanel === "mentions" ? "Mentions" : notif.notifPanel === "calls" ? "Calls" : "Notifications"}
      </h3>
      {#if notif.notifPanel === "calls"}
        <!-- QA 2026-10-24: the calls panel had no unread count and no way
             to clear its rows — same header affordances as the other
             panels, scoped to the call notifications only (the backend
             read-all has no category filter, so the panel's unread rows
             are marked through the per-row endpoint) -->
        <span class="notif-count">{callUnread} unread</span>
        <span class="notif-count">{liveCallsList.length} live</span>
        <span
          class="notif-mark"
          role="button"
          tabindex="0"
          onclick={() => void markPanelNotificationsRead(callNotifs)}
          onkeydown={(e) => e.key === "Enter" && void markPanelNotificationsRead(callNotifs)}
        >Mark all read</span>
      {:else}
        <span class="notif-count">{notif.notifPanel === "mentions" ? mentionUnread : generalUnread} unread</span>
        {#if notif.notifPanel === "general"}
          <span
            class="notif-mark"
            role="button"
            tabindex="0"
            onclick={() => markAllNotificationsRead()}
            onkeydown={(e) => e.key === "Enter" && markAllNotificationsRead()}
          >Mark all read</span>
        {/if}
      {/if}
    </div>

    {#if notif.notifPanel === "calls"}
      <!-- Ongoing calls grouped by their stream/topic — the "where do I
           join?" list when several calls run at once -->
      {#if callGroups.length > 0}
        <div class="live-call-list">
          <div class="live-call-caption">Ongoing calls</div>
          {#each callGroups as group (group.key)}
            <div class="live-call-group" class:dm={group.isDm}>{group.title}</div>
            {#each group.calls as call (call.room)}
              <button
                class="live-call-item"
                type="button"
                onclick={() => {
                  // close first: the modal popover would otherwise sit in
                  // the top layer and block the dock after joining
                  notif.showNotifications = false;
                  // MEETING-ONLY: every join (bell included) is a meeting
                  // join — joinEndpoint upgrades the mode.
                  joinLiveCall(call);
                }}
                title={call.label
                  ? `${call.label} — join the meeting`
                  : "Join the meeting"}
              >
                <span class="ph ph-phone-call live-call-phone"></span>
                <span class="live-call-label">
                  <span class="live-call-name">
                    {call.topicId ? (truncateCallLabel(call.label) || "Topic call") : "Lobby call"}
                  </span>
                  <span class="live-call-meta">
                    {call.mode === "meeting" ? "Meeting" : "Voice"}
                    · {call.count} {call.count === 1 ? "person" : "people"}
                  </span>
                </span>
                <span class="live-call-join">Join →</span>
              </button>
            {/each}
          {/each}
        </div>
      {:else}
        <div class="notif-empty">No ongoing calls</div>
      {/if}
    {/if}

    <div class="notif-list">
      {#if notif.notifPanel !== "calls"}
        {#if $notificationsStore.loading && $notificationsStore.items.length === 0}
          <div class="notif-empty">Loading notifications…</div>
        {:else if (notif.notifPanel === "mentions" ? mentionNotifs : generalNotifs).length === 0}
          <div class="notif-empty">
            {notif.notifPanel === "mentions" ? "No mentions yet — @someone in a message" : "No notifications yet"}
          </div>
        {:else}
          {#each (notif.notifPanel === "mentions" ? mentionNotifs : generalNotifs) as n (n.id)}
            {@render notifItem(n)}
          {/each}
        {/if}
      {:else}
        <!-- Call activity: raid rings + other call notifications -->
        {#if callNotifs.length > 0}
          <div class="live-call-caption call-activity-caption">Call activity</div>
          {#each callNotifs as n (n.id)}
            {@render notifItem(n)}
          {/each}
        {:else if callGroups.length === 0}
          <div class="notif-empty">No call activity</div>
        {/if}
      {/if}
    </div>

    {#if notif.notifPanel === "general"}
    <button class="notif-settings-link" type="button" onclick={() => onOpenSettings()}>
      <span class="ph ph-gear" aria-hidden="true"></span>
      <span>Notification &amp; sidebar settings</span>
      <span class="ph ph-caret-right notif-settings-caret" aria-hidden="true"></span>
    </button>
        {/if}
  </div>
</Popover>

{#snippet notifItem(n: Notification)}
  <div
    class="notif-item {n.is_read ? '' : 'unread'}"
    role="button"
    tabindex="0"
    onclick={() => openNotification(n)}
    onkeydown={(e) => e.key === "Enter" && openNotification(n)}
  >
    <NotificationIcon>
      {#if n.actor?.is_bot}
        <span class="notif-icon notif-icon-bot"><SprintyAvatar size={22} badge title="Sprinty" /></span>
      {:else if n.actor}
        <!-- initials fallback (unique hue per actor UUID) when no image -->
        <span class="notif-icon notif-icon-user"><UserAvatar name={n.actor?.name || n.actor?.email} avatarUrl={n.actor?.avatar_url} size={22} colorKey={n.actor?.id} profileUser={n.actor} /></span>
      {:else if n.type === "mention"}
        <span class="notif-icon notif-icon-at">@</span>
      {:else if notifCategory(n.type) === "calls"}
        <span class="notif-icon"><i class="ph ph-phone-call"></i></span>
      {:else}
        <span class="notif-icon">{NOTIF_ICONS[n.type] || "🔔"}</span>
      {/if}
    </NotificationIcon>
    <div class="notif-content">
      <div class="notif-text"><strong>{n.title}</strong>{n.body ? ` — ${n.body}` : ""}</div>
      <!-- Hover = full ISO datetime (date-chip contract) -->
      <div class="notif-time" title={isoChipTitle(n.created_at)}>{notifTime(n.created_at)}</div>
    </div>
  </div>
{/snippet}

<style>
  .live-call-list {
    border-bottom: 1px solid var(--border-subtle);
  }

  .live-call-caption {
    font-size: 10px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.08em;
    color: var(--accent);
    padding: 8px 12px 2px;
  }

  .call-activity-caption {
    padding-top: 10px;
    color: var(--text-tertiary);
  }

  /* Stream/topic group header inside the calls list ("which stream is
     ringing?") */
  .live-call-group {
    font-size: 9.5px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--text-tertiary);
    padding: 7px 12px 1px;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .live-call-group.dm {
    color: var(--accent);
  }

  .live-call-item {
    display: flex;
    width: 100%;
    text-align: left;
    align-items: center;
    gap: 8px;
    padding: 8px 12px;
    cursor: pointer;
    font-size: 12px;
    font-family: inherit;
    background: none;
    border: none;
    color: var(--text-secondary);
  }

  .live-call-item:hover {
    background: var(--bg-highlight);
  }

  .live-call-phone {
    color: var(--accent);
    font-size: 15px;
    animation: call-nav-blink 1.3s ease-in-out infinite;
  }

  /* Scoped copy of TopBar's phone-button blink — Svelte scopes keyframes
     per component, so every component referencing the animation owns a
     duplicate of this block (the phone BUTTON's copy lives in TopBar). */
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

  .live-call-label {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    gap: 1px;
  }

  /* Calling place (stream / topic / DM peer) — hard-capped to 50 chars
     via truncateCallLabel, ellipsized by CSS as a second safety net */
  .live-call-name {
    font-weight: 600;
    color: var(--text-primary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .live-call-meta {
    font-size: 11px;
    color: var(--text-secondary);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .live-call-join {
    font-size: 11px;
    font-weight: 600;
    color: var(--accent);
    flex-shrink: 0;
  }

  .notif-dropdown {
    /* panel visuals (opaque background, border, shadow, position) come
       from the Popover <dialog> in the top layer */
    width: min(360px, calc(100vw - 16px));
    border-radius: 10px;
    overflow: hidden;
    /* one clamped column: ONLY the list scrolls — header, live calls and
       footer stay put instead of fighting the popover-inner scrollbar */
    display: flex;
    flex-direction: column;
    max-height: min(540px, calc(100vh - 120px));
  }
  
  .notif-header {
    padding: 12px 16px;
    border-bottom: 1px solid var(--border-subtle);
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
  }
  .notif-header h3 {
    font-size: 12px;
    font-weight: 600;
    color: var(--text-primary);
  }
  .notif-mark {
    font-size: 10px;
    color: var(--accent);
    cursor: pointer;
  }

  /* entry into the full Settings dialog (Appearance / Alerts / Sidebar) */
  .notif-settings-link {
    display: flex;
    align-items: center;
    gap: 8px;
    width: calc(100% - 24px);
    margin: 4px 12px 10px;
    padding: 8px 10px;
    border: 1px solid var(--border-subtle);
    border-radius: var(--rounded-sm, 6px);
    background: transparent;
    color: var(--text-secondary);
    font-family: inherit;
    font-size: 11px;
    text-align: left;
    cursor: pointer;
    transition: border-color 0.15s, color 0.15s, background 0.15s;
  }
  .notif-settings-link:hover {
    border-color: var(--accent);
    color: var(--accent);
    background: var(--bg-elevated);
  }
  .notif-settings-link .ph {
    font-size: 12px;
  }
  .notif-settings-caret {
    margin-left: auto;
    color: var(--text-tertiary);
  }
  
  .notif-list {
    flex: 1 1 auto;
    min-height: 0;
    overflow-y: auto;
    overscroll-behavior: contain;
  }

  .notif-empty {
    padding: 24px 16px;
    text-align: center;
    font-size: 11px;
    color: var(--text-tertiary);
  }

  .notif-item {
    padding: 10px 16px;
    display: flex;
    gap: 10px;
    cursor: pointer;
    transition: background 0.12s;
    border-bottom: 1px solid var(--border-subtle);
  }
  .notif-item:hover {
    background: var(--bg-highlight);
  }
  .notif-item.unread {
    background: var(--accent-dim);
  }
  
  .notif-icon {
    font-size: 15px;
    flex-shrink: 0;
    margin-top: 2px;
  }

  .notif-icon-bot {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    margin-top: 0;
  }

  .notif-icon-user {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    margin-top: 0;
  }

  .notif-icon-user :global(.user-avatar-pic),
  .notif-icon-user :global(.user-avatar-fallback) {
    border-radius: 50%;
  }

  /* Mention rows carry the same (@) mark as their notification button */
  .notif-icon-at {
    font-weight: 800;
    color: var(--accent);
    font-size: 14px;
  }

  .notif-content {
    flex: 1;
    min-width: 0;
  }
  
  .notif-text {
    font-size: 11px;
    color: var(--text-primary);
    line-height: 1.4;
    margin-bottom: 3px;
    overflow-wrap: anywhere;
  }
  .notif-text strong {
    font-weight: 500;
  }
  
  .notif-time {
    font-size: 9.5px;
    color: var(--text-tertiary);
  }
  
  .notif-count {
    font-size: 10px;
    color: var(--text-tertiary);
  }
</style>
