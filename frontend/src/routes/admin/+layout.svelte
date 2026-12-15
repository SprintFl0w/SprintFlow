<script lang="ts">
import { browser } from "$app/environment";
import { goto } from "$app/navigation";
import { clearMobileSession } from "$lib/services/native/secure-session";
import { page } from "$app/stores";
import { startAutoRefresh, stopAutoRefresh } from "$lib/services/api";
import { buildOmniPath } from "$lib/services/omni-path";
import { refreshSubscribedStreams, subscribedStreams, mutedStreamIds } from "$lib/services/subscribed-streams";
import { settingsStore } from "$lib/utils/sound";
import { startAndroidBackgroundNotifications } from "$lib/services/native/background-notifications";
import type { User } from "$lib/types";
// Global app chrome — admin pages keep the left sidebar (or its rail) and the
// topbar so the user can navigate back into the app from anywhere.
import Sidebar from "$lib/components/Sidebar.svelte";
import TopBar from "$lib/components/TopBar.svelte";

let user = $state<User | null>(null);
let token = $state<string | null>(null);
let isChecking = $state(true);

// Load user from localStorage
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

// Superuser guard: redirect non-superusers to dashboard
// Commented out to allow all authenticated users to access admin pages
// $effect(() => {
// 	if (browser && user && token && !user.isSuperuser) {
// 		goto("/dashboard");
// 	}
// });

// Redirect if not authenticated at all
$effect(() => {
	if (browser && !token) {
		goto("/login");
	}
});

$effect(() => {
	if (browser && token && user) {
		isChecking = false;
		startAutoRefresh();
		refreshSubscribedStreams(0);
	}
});

$effect(() => {
	if (!browser || !user?.id || !token) return;
	const eligible = $subscribedStreams.filter((s) => !s.is_muted && !$mutedStreamIds.has(s.stream_id)).map((s) => s.stream_id);
	const path = buildOmniPath({ userId: user.id, subscribedStreamIds: eligible });
	if (path) void startAndroidBackgroundNotifications(path, user.id, token,
		$settingsStore.desktop_notifications, $settingsStore.desktop_messages, $settingsStore.desktop_dm, $settingsStore.desktop_calls);
});

export async function handleLogout() {
	await clearMobileSession().catch((err) => console.error("Could not revoke mobile session", err));
	user = null;
	token = null;
	stopAutoRefresh();
	localStorage.removeItem("user");
	localStorage.removeItem("token");
	goto("/login");
}
</script>

{#if !isChecking && user && token}
  <div class="admin-shell">
    <!-- Global app chrome: left sidebar (streams/DMs/admin rail) + topbar -->
    <Sidebar />
    <div class="admin-body">
      <TopBar currentView="dashboard" hideUserList />

      <div class="admin-layout">
        <!-- Admin Sidebar -->
        <aside class="admin-sidebar">
          <label class="mobile-admin-nav">
            <span>Admin</span>
            <select aria-label="Admin section" value={$page.url.pathname} onchange={(event) => goto(event.currentTarget.value)}>
              <option value="/admin/users">Users</option>
              <option value="/admin/teams">Teams</option>
              <option value="/admin/streams">Streams</option>
              <option value="/admin/timesheets">Timesheets — Enterprise</option>
              <option value="/admin/payroll">Payroll — Enterprise</option>
              <option value="/admin/integrations">Integrations</option>
              <option value="/admin/bots">AI Bots</option>
              <option value="/admin/settings">Settings</option>
              <option value="/dashboard">Back to Dashboard</option>
            </select>
          </label>
          <div class="admin-sidebar-header">
            <div class="admin-logo">
              <span class="logo-icon"><span class="ph ph-gear-six" aria-hidden="true"></span></span>
              <span class="logo-text">Admin</span>
            </div>
          </div>

          <nav class="admin-nav">
            <a
              href="/admin/users"
              class="nav-item {$page.url.pathname === '/admin/users' ? 'active' : ''}"
            >
              <span class="nav-icon"><span class="ph ph-user" aria-hidden="true"></span></span>
              <span class="nav-label">Users</span>
            </a>
            <a
              href="/admin/teams"
              class="nav-item {$page.url.pathname === '/admin/teams' ? 'active' : ''}"
            >
              <span class="nav-icon"><span class="ph ph-users-three" aria-hidden="true"></span></span>
              <span class="nav-label">Teams</span>
            </a>
            <a
              href="/admin/streams"
              class="nav-item {$page.url.pathname.startsWith('/admin/streams') ? 'active' : ''}"
            >
              <span class="nav-icon"><span class="ph ph-hash" aria-hidden="true"></span></span>
              <span class="nav-label">Streams</span>
            </a>
            <a
              href="/admin/timesheets"
              class="nav-item {$page.url.pathname.startsWith('/admin/timesheets') ? 'active' : ''}"
            >
              <span class="nav-icon"><span class="ph ph-clock" aria-hidden="true"></span></span>
              <span class="nav-label">Timesheets</span>
              <span class="nav-lock" title="SprintFlow Enterprise edition"><span class="ph ph-lock-simple" aria-hidden="true"></span></span>
            </a>
            <a
              href="/admin/payroll"
              class="nav-item {$page.url.pathname.startsWith('/admin/payroll') ? 'active' : ''}"
            >
              <span class="nav-icon ph ph-money"></span>
              <span class="nav-label">Payroll</span>
              <span class="nav-lock" title="SprintFlow Enterprise edition"><span class="ph ph-lock-simple" aria-hidden="true"></span></span>
            </a>
            <a
              href="/admin/integrations"
              class="nav-item {$page.url.pathname === '/admin/integrations' ? 'active' : ''}"
            >
              <span class="nav-icon"><span class="ph ph-plugs-connected" aria-hidden="true"></span></span>
              <span class="nav-label">Integrations</span>
            </a>
            <a
              href="/admin/bots"
              class="nav-item {$page.url.pathname.startsWith('/admin/bots') ? 'active' : ''}"
            >
              <span class="nav-icon"><span class="ph ph-robot" aria-hidden="true"></span></span>
              <span class="nav-label">AI Bots</span>
            </a>
            <a
              href="/admin/settings"
              class="nav-item {$page.url.pathname === '/admin/settings' ? 'active' : ''}"
            >
              <span class="nav-icon ph ph-gear-six"></span>
              <span class="nav-label">Settings</span>
            </a>
          </nav>

          <div class="admin-sidebar-footer">
            <a href="/dashboard" class="back-link">
              <span class="nav-icon"><span class="ph ph-arrow-left" aria-hidden="true"></span></span>
              <span class="nav-label">Back to Dashboard</span>
            </a>
          </div>
        </aside>

        <!-- Main Content -->
        <main class="admin-main">
          <div class="admin-content">
            <slot {user} {token} />
          </div>
        </main>
      </div>
    </div>
  </div>
{:else}
  <div class="loading">Loading...</div>
{/if}

<style>
  .mobile-admin-nav { display: none; }
  /* Global chrome shell: [app Sidebar] [column: TopBar + admin layout] */
  .admin-shell {
    display: flex;
    height: 100vh;
    overflow: hidden;
    background: var(--bg-deep);
    /* Absolutely-positioned descendants must resolve against the shell, not
       the root — otherwise they escape the clip and grow the ROOT scroller
       (the settings-page toggles bug). No effect on position:fixed popups. */
    position: relative;
  }

  .admin-body {
    flex: 1;
    min-width: 0;
    min-height: 0;
    display: flex;
    flex-direction: column;
  }

  .admin-layout {
    display: flex;
    flex: 1;
    min-height: 0;
  }

  /* Sidebar */
  .admin-sidebar {
    width: 240px;
    min-width: 240px;
    /* Fills the row between the topbar and the viewport bottom; the MAIN
       column is the scroll container, so no sticky/100vh here anymore. */
    overflow-y: auto;
    background: var(--bg-surface);
    border-right: 1px solid var(--border-subtle);
    display: flex;
    flex-direction: column;
    padding: 16px 0;
    box-sizing: border-box;
  }

  .admin-sidebar-header {
    padding: 0 16px 16px;
    border-bottom: 1px solid var(--border-subtle);
  }

  .admin-logo {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .logo-icon {
    width: 32px;
    height: 32px;
    display: flex;
    align-items: center;
    justify-content: center;
    background: var(--accent);
    border-radius: 8px;
    font-size: 15px;
    color: white;
  }

  .logo-text {
    font-size: 15px;
    font-weight: 600;
    color: var(--text-primary);
  }

  /* Navigation */
  .admin-nav {
    flex: 1;
    padding: 12px 8px;
    display: flex;
    flex-direction: column;
    gap: 2px;
  }

  .nav-item {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 12px;
    border-radius: 6px;
    color: var(--text-secondary);
    text-decoration: none;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    transition: all 0.15s;
  }

  .nav-item:hover {
    background: var(--bg-elevated);
    color: var(--text-primary);
  }

  .nav-item.active {
    background: var(--accent);
    color: white;
  }

  .nav-item.active .nav-icon {
    opacity: 1;
  }

  .nav-icon {
    font-size: 15px;
    width: 20px;
    text-align: center;
  }

  .nav-label {
    font-size: 12px;
  }

  /* Community edition: these routes render a locked "Enterprise edition"
     state — the small lock marks them without hiding the entries. */
  .nav-lock {
    margin-left: auto;
    font-size: 10px;
    color: var(--text-tertiary);
    opacity: 0.7;
  }

  .nav-item.active .nav-lock {
    opacity: 1;
  }

  /* Sidebar footer */
  .admin-sidebar-footer {
    padding: 12px 8px;
    border-top: 1px solid var(--border-subtle);
  }

  .back-link {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 8px 12px;
    border-radius: 6px;
    color: var(--text-secondary);
    text-decoration: none;
    font-size: 12px;
    cursor: pointer;
    transition: all 0.15s;
  }

  .back-link:hover {
    background: var(--bg-elevated);
    color: var(--text-primary);
  }

  /* Main content */
  .admin-main {
    flex: 1;
    display: flex;
    flex-direction: column;
    min-width: 0;
    /* The shell is height:100vh — without this the main column CLIPS any
       page taller than the viewport (e.g. a team with many members) and
       nothing can scroll. Main is the scroll container; the sidebar stays
       pinned. */
    min-height: 0;
    overflow-y: auto;
  }  .admin-content {
    flex: 1;
    padding: 24px 32px;
    overflow: visible;
  }

  .loading {
    display: flex;
    align-items: center;
    justify-content: center;
    min-height: 100vh;
    color: var(--text-primary);
  }

  @media (max-width: 1024px) {
    .admin-shell { height: 100dvh; }
    .admin-body { min-height: 0; }
    .admin-layout { flex-direction: column; }
    .admin-sidebar { width: 100%; min-width: 0; flex-shrink: 0; }
    .admin-sidebar-header, .admin-nav, .admin-sidebar-footer { display: none; }
    .mobile-admin-nav { display: flex; align-items: center; gap: 12px; padding: 8px 12px; color: var(--text-primary); font-weight: 600; }
    .mobile-admin-nav select { appearance: auto; min-width: 0; flex: 1; color: var(--text-primary); background: var(--bg-elevated); border: 1px solid var(--border-default); border-radius: 8px; padding: 8px; }
    .admin-content { padding: 16px 12px; min-width: 0; }
    .admin-content :global(.page-header),
    .admin-content :global(.table-controls),
    .admin-content :global(.header-actions),
    .admin-content :global(.tsa-head),
    .admin-content :global(.tsa-filters),
    .admin-content :global(.pa-head),
    .admin-content :global(.pa-card-head),
    .admin-content :global(.pa-run-head),
    .admin-content :global(.pa-slip),
    .admin-content :global(.pa-form-row) { flex-wrap: wrap; gap: 8px; }
    .admin-content :global(.table-wrap),
    .admin-content :global(.tsa-table),
    .admin-content :global(.pa-table) { max-width: 100%; overflow-x: auto; }
    .admin-content :global(.search) { min-width: 0; width: 100%; }
    .admin-content :global(.pa-method-picker) { grid-template-columns: minmax(0, 1fr); }
  }
</style>
