<script lang="ts">

    import { browser } from "$app/environment";

    import { goto } from "$app/navigation";

    import { clearMobileSession, isNativeSession } from "$lib/services/native/secure-session";

    import { page } from "$app/stores";

    import "../../app.css";

    import {

        fetchNotifications,

        hookNotificationRealtime,

        hookMessageSounds,

        resetNotifications,

    } from "$lib/services/notifications";

    import { featureFlags } from "$lib/services/features.svelte";

    import {

        hookSubscriptionRealtime,

        refreshSubscribedStreams,

        resetSubscribedStreams,

        subscribedStreamIds,
        subscribedStreams,
        mutedStreamIds,

    } from "$lib/services/subscribed-streams";

    import {

        handleDesktopNotificationClicks,

        initDesktopNotifications,

    } from "$lib/services/desktop-notifications";

    import { startAutoRefresh, stopAutoRefresh, streamsApi, topicsApi } from "$lib/services/api";

    import { hydrateSessionUser } from "$lib/services/session";

    import CommandPalette from "$lib/components/CommandPalette.svelte";

    import KeyboardCheatSheet from "$lib/components/KeyboardCheatSheet.svelte";

    import NotificationPermissionNudge from "$lib/components/dashboard/NotificationPermissionNudge.svelte";
    import UserProfileCard from "$lib/components/user/UserProfileCard.svelte";
    import InAppNotificationToast from "$lib/components/dashboard/InAppNotificationToast.svelte";

    import Sidebar from "$lib/components/Sidebar.svelte";

    import TopBar from "$lib/components/TopBar.svelte";

    import TopicDetailsPanel from "$lib/components/TopicDetailsPanel.svelte";

    import UserListPanel from "$lib/components/UserListPanel.svelte";

    import CallDock from "$lib/components/CallDock.svelte";
    import MeetingStage from "$lib/components/calls/MeetingStage.svelte";
    import DockControls from "$lib/components/calls/DockControls.svelte";
    import { dock } from "$lib/components/calls/dock-state.svelte";

    import RightRail from "$lib/components/panel/RightRail.svelte";

    import { desktopUiMode } from "$lib/utils/ui-mode.svelte";

    import { viewport } from "$lib/utils/viewport.svelte";

    import RaidBanner from "$lib/components/RaidBanner.svelte";

    import { wsService } from "$lib/services/websocket";

    import { buildOmniPath } from "$lib/services/omni-path";

    import { getSessionUserId } from "$lib/services/session";

    import { showUserListPanel, toggleUserListPanel } from "$lib/stores/user-list";

    import { sprintyTopicId } from "$lib/stores/sprinty-topic";

    import { getApiUrl } from "$lib/api/config";
    import { settingsStore } from "$lib/utils/sound";
    import { startAndroidBackgroundNotifications } from "$lib/services/native/background-notifications";

    import { uiPrefBool, uiPrefSetBool } from "$lib/utils/ui-prefs";

    import {

        callModeFromQuery,

        registerCallEvents,

        joinStreamCall,

        joinTopicCall,

    } from "$lib/services/call-join";

    import { callStore } from "$lib/services/calls.svelte";

    import { installKeyboardRouter } from "$lib/utils/keyboard-mode.svelte";

    import type { User } from "$lib/types";



    // Central keyboard router (normal/insert mode, staged Esc, `?` help).

    // ONE window keydown listener dispatches to every registered surface.

    $effect(() => {

        if (browser) installKeyboardRouter();

    });



    let user = $state<User | null>(null);

    let token = $state<string | null>(null);



    // Load from localStorage on mount

    if (browser) {

        token = localStorage.getItem("token");

        const storedUser = localStorage.getItem("user");

        if (storedUser) {

            try {

                user = JSON.parse(storedUser);

            } catch {

                user = null;

                localStorage.removeItem("user");

            }

        }

    }



    // Redirect to login if not authenticated

    $effect(() => {

        if (browser && !token) {

            // Remember the EXACT url the user wanted — invite links carry

            // `?call=meeting` (the link-capability auto-join), and a

            // recipient who wasn't logged in used to lose it here: the

            // restore-after-login reader existed but nothing ever wrote

            // the key, so login always dumped them on the dashboard and

            // the shared link silently died. Login restores path + query.

            const wanted = $page.url.pathname + $page.url.search;

            if (wanted.startsWith("/") && !wanted.startsWith("//")) {

                localStorage.setItem("sprintflow-last-route", wanted);

            }

            goto("/login");

        }

    });



    // Self-heal sessions stored by older builds: the login response carries

    // only tokens, so those users have no `id` in localStorage — without it

    // the omni socket never subscribes to user/{id} and personal-channel

    // pings (mentions, assignments, invites) never arrive.

    $effect(() => {

        if (!browser || !user || !token || user.id) return;

        void hydrateSessionUser(token, user.email).then((me) => {

            // SessionUser allows optional fields; User requires id — gate on it

            if (me?.id) user = me as unknown as User;

        });

    });



    // Notifications + realtime wiring: hook once per login, load initial

    // data, register the service worker for desktop notifications.

    $effect(() => {

        if (!browser || !user || !token) return;

        hookNotificationRealtime();

        hookMessageSounds();

        hookSubscriptionRealtime();

        initDesktopNotifications();

        refreshSubscribedStreams(0);

        void fetchNotifications();

        void featureFlags.refresh(); // gate Enterprise surfaces at boot

        startAutoRefresh(); // sliding sessions: refresh token before it ages out

        // Desktop notification clicks deep-link back into the app (SPA nav).

        const unhookClicks = handleDesktopNotificationClicks((url) => void goto(url));

        return () => {

            resetNotifications();

            resetSubscribedStreams();

            stopAutoRefresh();

            unhookClicks();

        };

    });



    // ── Persistent app chrome ────────────────────────────────────────────

    // The Sidebar, TopBar and docked panels are owned by THIS layout, so they

    // mount exactly once per session and every navigation (dashboard ↔ stream

    // ↔ inbox ↔ saved ↔ search ↔ profile) only swaps the page inside the

    // content area — no shell teardown, no streams refetch flash, no socket

    // churn. Route-specific state is derived from `$page`.



    let currentStreamId = $derived(($page.params.streamId as string | undefined) ?? null);

    let currentTopicId = $derived(($page.params.topicId as string | undefined) ?? null);



    let currentView = $derived<"dashboard" | "topic" | "inbox" | "saved">(

        $page.url.pathname.startsWith("/inbox")

            ? "inbox"

            : $page.url.pathname.startsWith("/saved")

                ? "saved"

                : currentTopicId

                    ? "topic"

                    : "dashboard",

    );



    // Topic details panel — persisted (localStorage `sprintflow.ui.detailPanel`)

    // so a reload reopens it for whoever was reading it. TopBar's details toggle

    // dispatches a global `toggle-detail-panel` event (it never calls the prop),

    // so this layout listens for it and routes it through the persisted setter.

    let showTopicDetails = $state(browser ? uiPrefBool("detailPanel", false) : false);

    function setTopicDetails(open: boolean) {

        showTopicDetails = open;

        uiPrefSetBool("detailPanel", open);

    }

    $effect(() => {

        if (!browser) return;

        const handler = () => setTopicDetails(!showTopicDetails);

        document.addEventListener("toggle-detail-panel", handler);

        return () => document.removeEventListener("toggle-detail-panel", handler);

    });

    // ── Right-rail docking (Settings → Appearance: compact / minimal) ──
    // In those densities the right panels dock to the RightRail strip by
    // default: switching density closes them (their persisted prefs belong
    // to the density they were opened under) and the rail becomes the
    // one-click switch strip. Expert keeps the user's panel prefs as-is.
    $effect(() => {

        if (!browser) return;

        if ($desktopUiMode === "expert") return;

        showUserListPanel.set(false);

        setTopicDetails(false);

    });



    // Members panel — global store shared with TopicHeader's dock affordance.

    let showUserList = $state(false);

    $effect(() => {

        const unsubscribe = showUserListPanel.subscribe((value) => {

            showUserList = value;

        });

        return unsubscribe;

    });

    // ── NON-MAXIMIZED CALLS LIVE IN THE BOTTOM USER LIST (2026-10-29) ──
    // While a call is live and the dock is NOT maximized, the call dock
    // must be part of the right sidebar's bottom user list — the list that
    // carries the meetings list and the participants — never a separate
    // floating panel. The panel is therefore present on EVERY surface for
    // the duration (dashboard and DMs included); when the call ends or the
    // stage maximizes, the panel returns to the user's own toggle pref.
    // Phones are excluded: their calls are clamped to the maximized rail
    // stage and the panel is a fullscreen drawer there.

    const callDockLive = $derived(
        (callStore.active || callStore.connecting) && !dock.maximized && !viewport.isMobile,
    );

    // Tablet band: a live call must NOT pin the right panel open — there
    // the panel is an off-canvas drawer, and pinning would slam a dim
    // backdrop over the content the moment a call connects. The CallDock
    // overlays the edge on its own in that band.
    let panelOpen = $derived(showUserList || (callDockLive && !viewport.isTablet));



    // SECURITY GATE: an unauthorized user landing on a private/team-restricted

    // stream URL (e.g. via a stale bell Join before the calls list was access-

    // filtered) sees an access-denied panel instead of the stream page. The

    // backend 403s every stream data endpoint for callers without access; we

    // probe once per stream id and gate the page content. The verdict is

    // cached per stream id — moving between topics inside a stream never

    // re-probes it, and the chrome (sidebar/topbar) stays navigable.

    //

    // ⚠️ DM topics are EXCLUDED: every DM lives in one hidden host stream

    // (`slug="direct-messages"`), so a 403 on the host stream would show this

    // panel for the user's OWN conversation. The topic is resolved FIRST (one

    // shared request with the members-panel check below) and the stream probe

    // is skipped outright for `topic_type === "dm"` — reading a DM is never

    // revoked, and the topic page's own fetches are the authority there.

    let accessDenied = $state(false);

    // Whether the open topic is a direct message (hides the members panel).

    let currentTopicIsDm = $state(false);

    let probedStreamId: string | null = null;

    let probedDenied = false;



    $effect(() => {

        const sid = currentStreamId;

        const tid = currentTopicId;

        accessDenied = false;

        currentTopicIsDm = false;

        if (!sid && !tid) return;

        let cancelled = false;

        const stored = localStorage.getItem("token") || token || "";

        const headers: Record<string, string> = stored

            ? { Authorization: `Bearer ${stored}` }

            : {};

        (async () => {

            if (tid) {

                let topicType: string | null = null;

                try {

                    // Cached service call (perf 2026-10): the boot burst raw-fetched
                    // this per probe; now it coalesces with the topic page and the
                    // details panel. Non-OK throws — probe semantics unchanged
                    // (non-OK = not visible → not a DM).

                    const topic = await topicsApi.getById(tid);

                    if (cancelled) return;

                    topicType = topic?.topic_type ?? null;

                } catch {

                    // non-OK or network error — treated as not visible; the page's
                    // own fetches surface the real failure

                }

                currentTopicIsDm = topicType === "dm";

                if (topicType === "dm") return;

            }

            if (!sid) return;

            if (probedStreamId === sid) {

                accessDenied = probedDenied;

                return;

            }

            try {

                // Cached service call (perf 2026-10): coalesces with the stream
                // page's own getById — one GET /streams/{id} per boot, not two.

                await streamsApi.getById(sid);

                if (cancelled) return;

                probedStreamId = sid;

                probedDenied = false;

                accessDenied = false;

            } catch {

                // Non-OK or network failure. The service error carries no status,
                // and ONLY a 403 denies — re-probe once with raw fetch so the
                // verdict stays byte-for-byte the same (404/500 stay not-denied,
                // and a network error still doesn't memoize the sid).

                try {

                    const res = await fetch(getApiUrl(`/streams/${sid}`), { headers });

                    if (cancelled) return;

                    probedStreamId = sid;

                    probedDenied = res.status === 403;

                    accessDenied = probedDenied;

                } catch {

                    // transient network error — the page's own fetches surface it

                }

            }

        })();

        return () => {

            cancelled = true;

        };

    });



    // Members/details panels and their TopBar toggles only make sense inside a

    // stream. Since 2026-11 they ALSO open on a DM topic: the panel renders a

    // DM variant then (the conversation's two participants + the thread's own

    // activity feed) instead of the hidden host container's membership.

    let hideUserList = $derived(!currentStreamId);



    // ── ONE omni socket for the whole app ────────────────────────────────

    // This layout owns the WebSocket connection for every dashboard-group

    // page: the path carries the current route (stream/topic channels), the

    // personal user channel (notification pings) and every subscribed stream

    // (message events + sounds while browsing elsewhere). Previously the

    // dashboard page and the stream layout EACH owned a connect effect and

    // the dashboard disconnected on destroy — every cross-page navigation

    // tore the socket down and re-opened it, dropping publishes that landed

    // in an unsubscribe window.

    //

    // ⚠️ Path-change guard: the subscription store emits a fresh Set on every

    // refresh and every (re)connect triggers a refresh — without this guard

    // the effect tears down and reconnects in an infinite loop (\~700ms churn).

    // Only connect when the PATH actually changes. The layout lives for the

    // whole session; the zero-dep cleanup below disconnects once on logout.

    // Keep an independently authenticated native connection alive while Android
    // suspends the WebView. Only subscribed, unmuted streams belong here.
    $effect(() => {
        if (!browser || !user?.id || !token) return;
        const eligible = $subscribedStreams.filter((s) => !s.is_muted && !$mutedStreamIds.has(s.stream_id)).map((s) => s.stream_id);
        const path = buildOmniPath({ userId: user.id, subscribedStreamIds: eligible });
        if (path) void startAndroidBackgroundNotifications(path, user.id, token,
            $settingsStore.desktop_notifications, $settingsStore.desktop_messages, $settingsStore.desktop_dm, $settingsStore.desktop_calls);
    });

    let lastOmniPath: string | null = null;

    $effect(() => {

        // SECURITY: never subscribe the omni socket to a stream the user

        // cannot access (the backend now drops unauthorized subscriptions —

        // don't even attempt them)

        if (accessDenied) {

            if (lastOmniPath !== null) {

                lastOmniPath = null;

                wsService.disconnect();

            }

            return;

        }

        const resourcePath = buildOmniPath({

            userId: getSessionUserId(),

            streamId: currentStreamId,

            topicId: currentTopicId,

            subscribedStreamIds: $subscribedStreamIds,

            extraTopicIds: [
                // The active call's meeting place — the maximized view's
                // thread + compose must hear `message.created` for its
                // topic while the user is elsewhere in the app.
                ...(callStore.active && callStore.topicId ? [callStore.topicId] : []),
                ...($sprintyTopicId ? [$sprintyTopicId] : []),
            ],

        });

        if (resourcePath && resourcePath !== lastOmniPath) {

            lastOmniPath = resourcePath;

            wsService.connect(resourcePath);

        }

    });

    $effect(() => {

        // no reactive deps — runs once, disconnects when the layout dies (logout)

        return () => {

            wsService.disconnect();

        };

    });



    // LiveKit call lifecycle events flow through the same omni socket

    // (idempotent registration, exactly one for the whole app now).

    registerCallEvents(wsService);



    // Tell the call store what the user is looking at — incoming call rings

    // fire for the open topic / open stream lobby (plus DMs and subscribed

    // stream lobbies anywhere in the app).

    $effect(() => {

        callStore.setViewContext(currentTopicId, currentStreamId);

    });


    // Safari/WebKit can suspend LiveKit remote audio until a real user gesture.
    // Keep a session-wide unlock hook in the persistent layout: the next click,
    // touch or key press resumes the active LiveKit room without requiring the
    // user to leave/rejoin the meeting.
    $effect(() => {
        if (!browser) return;

        const unlockLiveKitAudio = () => {
            const room = callStore._room;
            if (!room || room.canPlaybackAudio) return;

            void room.startAudio().catch((err) => {
                console.debug("[calls] Safari LiveKit audio unlock deferred:", err);
            });
        };

        const resumeWhenVisible = () => {
            if (document.hidden) return;
            const room = callStore._room;
            if (!room || room.canPlaybackAudio) return;

            // Best effort only — if WebKit still requires a gesture, one of the
            // pointer/touch/key handlers below will retry.
            void room.startAudio().catch(() => {});
        };

        window.addEventListener("pointerdown", unlockLiveKitAudio, { passive: true });
        window.addEventListener("touchend", unlockLiveKitAudio, { passive: true });
        window.addEventListener("keydown", unlockLiveKitAudio);
        document.addEventListener("visibilitychange", resumeWhenVisible);

        return () => {
            window.removeEventListener("pointerdown", unlockLiveKitAudio);
            window.removeEventListener("touchend", unlockLiveKitAudio);
            window.removeEventListener("keydown", unlockLiveKitAudio);
            document.removeEventListener("visibilitychange", resumeWhenVisible);
        };
    });



    // Invite links carry `?call=voice|meeting` — auto-join the anchored call

    // once, then strip the param so reloads don't rejoin.

    //

    // ⚠️ This runs even while the access probe is denying the page: the

    // join endpoint does its OWN authorization, and for DM calls the topic

    // UUID in the link IS the capability card ("anyone with the link can

    // join the meeting") — a stranger the link was shared with is often

    // NOT a participant of the hidden host stream, so waiting for (or

    // gating on) the stream probe would break the invite for exactly the

    // people it was copied for. Refusals surface in the dock's error strip

    // with the server's real reason.

    $effect(() => {

        if (!currentStreamId) return;

        const callMode = callModeFromQuery(new URLSearchParams($page.url.search));

        if (!callMode) return;

        const streamId = currentStreamId;

        const topicId = currentTopicId;

        // strip first — joining navigates nowhere (the dock is in this layout)

        history.replaceState(history.state, "", $page.url.pathname);

        (async () => {

            try {

                if (topicId) await joinTopicCall(topicId, callMode);

                else await joinStreamCall(streamId, callMode);

            } catch (e: any) {

                console.error("Invite-link call join failed:", e);

                callStore.error = e?.message || "Could not join the call";

                callStore.connecting = false;

            }

        })();

    });



    export async function handleLogout() {

        // Revoke the SERVER session first (the cookie-based refresh token):
        // without this call the token family stayed valid after "logout",
        // and the timesheet auto check-out hook (org switch
        // auto_checkout_on_logout) never fired. Best-effort — a failed
        // revoke must never trap the user on the dashboard. Native sessions
        // revoke through clearMobileSession below instead.
        if (!isNativeSession()) {
            try {
                await fetch(getApiUrl("/access/logout"), { method: "POST", credentials: "include" });
            } catch (err) {
                console.error("Could not reach the logout endpoint", err);
            }
        }

        await clearMobileSession().catch((err) => console.error("Could not revoke mobile session", err));

        user = null;

        token = null;

        stopAutoRefresh();

        localStorage.removeItem("user");

        localStorage.removeItem("token");

        localStorage.removeItem("sprintflow-last-route");

        resetNotifications();

        goto("/login");

    }

    // Global command palette (omnibar) — available on every dashboard page

    let showCommandPalette = $state(false);

    $effect(() => {

        if (!browser) return;

        const openHandler = () => {

            showCommandPalette = true;

        };

        const keyHandler = (e: KeyboardEvent) => {

            if ((e.ctrlKey || e.metaKey) && e.key === "k") {

                e.preventDefault();

                showCommandPalette = true;

            }

        };

        document.addEventListener("open-command-palette", openHandler);

        window.addEventListener("keydown", keyHandler);

        return () => {

            document.removeEventListener("open-command-palette", openHandler);

            window.removeEventListener("keydown", keyHandler);

        };

    });

</script>



{#if user && token}

  <div class="dashboard-layout">

    <!-- Left Sidebar — streams & topics (or the collapsed rail). Mounted

         ONCE here; navigations never remount it. ⚠️ The route props MUST

         be passed: ad863a1 briefly mounted the sidebar bare, which silently

         broke the active-stream highlight AND the per-stream tree

         auto-expand (the tree only opened for manual chevron clicks —

         hiding the lobby/topic rows where live meetings are shown). -->

    <Sidebar

      currentStreamId={currentStreamId ?? undefined}

      currentTopicId={currentTopicId ?? undefined}

    />



    <div class="main-content">

      <TopBar

        currentView={currentView}

        selectedStream={currentStreamId}

        selectedTopic={currentTopicId}

        detailPanelOpen={showTopicDetails}

        onToggleDetailPanel={() => setTopicDetails(!showTopicDetails)}

        userListPanelOpen={showUserList}

        onToggleUserListPanel={toggleUserListPanel}

        hideUserList={hideUserList}

      />



      <div class="content-wrapper">

        <div class="content-area">

          {#if callStore.active && !accessDenied && !dock.isMobile && dock.viewStage === "inline"}
            <!-- ── STAGE 1 · INLINE MEETING (2026-10-29 user spec): the
                 meeting REPLACES the chatbox space — the app rails
                 (sidebar, docked panel, top bar) stay exactly where they
                 are. The dock column shows its own chrome alongside. ── -->
            <div class="inline-meeting">
              <MeetingStage />
              <div class="inline-meeting-controls">
                <DockControls />
              </div>
            </div>
          {/if}

          {#if accessDenied}

            <!-- SECURITY gate: shown instead of the page when the backend

                 refuses the stream (403). The chrome stays navigable. -->

            <div class="access-denied">

              <div class="ad-card">

                <span class="ad-icon ph ph-lock-simple"></span>

                <h2>No access to this stream</h2>

                <p>This stream is limited to its assigned teams and subscribers.</p>

                <button class="ad-back" onclick={() => history.back()}>← Go back</button>

              </div>

            </div>

          {:else}

            <slot {user} {token} />

          {/if}



          {#if !accessDenied && showTopicDetails && currentTopicId}

            <TopicDetailsPanel

              topicId={currentTopicId}

              onClose={() => setTopicDetails(false)}

            />

          {/if}

        </div>



        {#if !accessDenied && panelOpen}

          <!-- The bottom user list is present on EVERY surface while a
               non-maximized call is live (panelOpen pins it): the dock
               below docks into ITS bottom 40%, and the list carries the
               meetings list + the participants. Without a live call the
               user's own toggle pref drives it (stream pages keep their
               membership view; non-stream pages get the plain users
               list). UserListPanel gates all stream fetches off in DM
               mode. -->

          <UserListPanel
            open={panelOpen}
            streamId={currentStreamId}
            currentUser={user}
            topicId={currentTopicId}
            topicIsDm={currentTopicIsDm}
          />

        {/if}



        {#if !accessDenied}

          <!-- ⚠️ The CallDock MUST stay INSIDE .content-wrapper: this row is

               the flex sibling chain (.content-area | panels | dock) that

               renders it as a 264px RIGHT SIDEBAR column. Commit ad863a1

               briefly mounted it as a child of .main-content (a COLUMN flex

               container), which turned the dock into a 264px-wide strip at

               the BOTTOM of the chat box — "the call sidebar collapsed to

               the bottom of the chat". It is global now (mounted once, call

               UI follows every navigation: streams, topics, DMs, dashboard).

               `docked` consolidates it into the bottom user list — which
               panelOpen keeps present on every surface for the duration
               of a non-maximized call. -->

          <!-- The dock owns its icon rail ONLY while a stage owns the
               screen (maximized theater) — in the chat stage the panel is
               the whole dock (`.call-dock.chat-stage` 264px) and a rail
               would duplicate its header buttons + control rows. -->
          <CallDock docked={panelOpen} />

          <!-- RightRail: in compact/minimal densities the right panels dock

               to this slim strip (visible only there — expert keeps today's

               chrome). Buttons toggle the panels in place; the panels open

               AFTER the CallDock sibling so the strip stays the window's
               right edge; the docked consolidation offsets itself by the
               rail's 44px (CallDock .rail-docked). -->

          <RightRail

            detailOpen={showTopicDetails}

            onToggleDetails={() => setTopicDetails(!showTopicDetails)}

            dockOpen={showUserList}

            onToggleDock={toggleUserListPanel}

          />


        {:else}

          <!-- Access-denied pages still render the dock WHEN A CALL IS LIVE:

               an invite-link joiner ("anyone with the link can join the

               meeting") often lands here — the THREAD stays closed to them,

               but the call they joined must be visible and leaveable. The

               dock itself renders nothing while idle, so the denied page

               looks unchanged otherwise. -->

          <CallDock docked={false} />

        {/if}

      </div>



      <RaidBanner />

    </div>

  </div>



  <!-- User profile card (2026-12) — mounted ONCE for the whole dashboard:
       every avatar/name/mention surface opens it through the shared
       profileCard store (open + anchor + per-surface ctx). -->
  <UserProfileCard />

  <!-- One-time desktop-permission nudge (default permission only) -->

  <NotificationPermissionNudge />

  <!-- In-app popups: mentions, replies, unfocused DMs -->

  <InAppNotificationToast />



  <CommandPalette

    isOpen={showCommandPalette}

    onClose={() => (showCommandPalette = false)}

  />



  <KeyboardCheatSheet />

{:else}

  <div class="loading">Loading...</div>

{/if}



<style>

  .loading {

    display: flex;

    align-items: center;

    justify-content: center;

    min-height: 100vh;

    color: var(--text-primary);

  }



  /* ── Persistent app shell (owned by this layout) ── */

  .dashboard-layout {

    display: flex;

    height: 100vh;

    overflow: hidden;

    background: var(--bg-deep);

  }



  .main-content {

    flex: 1;

    display: flex;

    flex-direction: column;

    overflow: hidden;

    min-width: 0;

  }



  .content-wrapper {

    flex: 1;

    display: flex;

    overflow: hidden;

    position: relative;

  }



  /* ── STAGE 1 · INLINE MEETING (2026-10-29): the meeting stage fills
     the chatbox space; the app rails stay. Sits above the chat body,
     below nothing else in this container. ── */
  .inline-meeting {
    position: absolute;
    inset: 0;
    z-index: 20;
    display: flex;
    flex-direction: column;
    background: rgb(from var(--bg-surface) r g b / 1);
  }

  .inline-meeting :global(.meeting-stage) {
    flex: 1;
    min-height: 0;
  }

  .inline-meeting-controls {
    border-top: 1px solid var(--border-subtle);
    padding: 8px 0;
  }

  /* one centered cluster of controls — not a full-width scatter */
  .inline-meeting-controls :global(.ctl-row) {
    max-width: 520px;
    margin: 0 auto;
  }

  .content-area {

    flex: 1;

    overflow: hidden;

    position: relative;

    min-width: 0;

  }



  /* Access-denied panel fills the content area (chrome stays navigable). */

  .access-denied {

    height: 100%;

    display: flex;

    align-items: center;

    justify-content: center;

  }



  .ad-card {

    display: flex;

    flex-direction: column;

    align-items: center;

    gap: 10px;

    text-align: center;

    padding: 32px 40px;

    border: 1px solid var(--border-subtle);

    border-radius: 12px;

    background: var(--bg-surface);

  }



  .ad-icon {

    font-size: 34px;

    color: var(--text-tertiary);

  }



  .ad-card h2 {

    font-size: 16px;

    color: var(--text-primary);

  }



  .ad-card p {

    font-size: 12px;

    color: var(--text-secondary);

  }



  .ad-back {

    margin-top: 6px;

    border: 1px solid var(--border-default);

    border-radius: 8px;

    background: var(--bg-highlight);

    color: var(--text-primary);

    font-size: 12px;

    padding: 7px 14px;

    cursor: pointer;

  }



  .ad-back:hover {

    border-color: var(--accent);

  }


  @media (max-width: 767px) {
    .dashboard-layout { height: 100dvh; }
    .main-content { min-height: 0; }
    .content-wrapper { min-height: 0; }
    .content-area { min-height: 0; }
    .ad-card { margin: 12px; padding: 24px 16px; }
  }
</style>
