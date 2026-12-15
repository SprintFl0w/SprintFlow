<script lang="ts">
	import { browser } from "$app/environment";
	import type { User } from "$lib/types";
	import Select from "$lib/components/Select.svelte";
	import Spinner from "$lib/components/Spinner.svelte";
	import EmptyState from "$lib/components/EmptyState.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import { getSessionUser } from "$lib/services/session";
	import UserEditModal from "./UserEditModal.svelte";
	import { createUsersState } from "./users-state.svelte";
	import { formatDate, teamsOfUser } from "./users-helpers";

	interface Props {
		user: User;
		token: string;
	}

	let { user, token }: Props = $props();

	// Fallback: the legacy <slot {user}/> passthrough from the admin layout can
	// deliver `undefined` here (the same quirk the token fallback works
	// around) — without it the delete button's `{#if user && …}` never rendered
	// and NO user could be deleted from the admin UI. The API route is fine.
	const effectiveUser = $derived(user ?? getSessionUser());

	// The token is read through a getter closure so each request sees the live
	// prop (and the compiler doesn't flag a one-shot top-level snapshot);
	// falls back to localStorage when the layout didn't forward a token.
	const store = createUsersState(() =>
		token || (browser ? localStorage.getItem("token") || "" : "")
	);

	$effect(() => {
		store.loadUsers();
		store.loadTeams();
	});
</script>

<div class="admin-page">
  <div class="page-header">
    <div>
      <h1 class="page-title">Users</h1>
      <p class="page-subtitle">Manage users and their permissions.</p>
    </div>
    <button class="btn btn-primary" onclick={() => store.openCreateModal()}>
      + Add User
    </button>
  </div>

  {#if store.error}
    <div class="error-banner">{store.error}</div>
  {/if}

  <!-- Filters -->
  <div class="filters-bar">
    <div class="search-input">
      <span class="search-icon"><span class="ph ph-magnifying-glass" aria-hidden="true"></span></span>
      <input
        type="text"
        placeholder="Search by email, username, or name..."
        bind:value={store.filters.search}
      />
    </div>

    <div class="filter-group">
      <label for="user-filter-status">Status:</label>
      <Select
        id="user-filter-status"
        bind:value={store.filters.status}
        fullWidth
        ariaLabel="Filter by status"
        options={[
          { value: "all", label: "All" },
          { value: "active", label: "Active" },
          { value: "inactive", label: "Inactive" },
        ]}
      />
    </div>

    <div class="filter-group">
      <label for="user-filter-role">Role:</label>
      <Select
        id="user-filter-role"
        bind:value={store.filters.role}
        fullWidth
        ariaLabel="Filter by role"
        options={[
          { value: "all", label: "All" },
          { value: "superuser", label: "Superuser" },
          { value: "regular", label: "Regular" },
        ]}
      />
    </div>
  </div>

  <!-- User Table -->
  {#if store.loading}
    <div class="loading-container">
      <Spinner size={40} stroke={3} />
      <p>Loading users...</p>
    </div>
  {:else if store.filteredUsers.length === 0}
    <EmptyState icon="ph ph-users" title="No users found" subtitle="Try adjusting your filters or add a new user." />
  {:else}
    <div class="table-container">
      <table class="user-table">
        <thead>
          <tr>
            <th>User</th>
            <th>Email</th>
            <th>Username</th>
            <th>Status</th>
            <th>Role</th>
            <th>Teams</th>
            <th>Joined</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody>
          {#each store.filteredUsers as u}
            <tr class:inactive={!u.isActive}>
              <td>
                <div class="user-cell">
                  <UserAvatar name={u.name || u.email} avatarUrl={u.avatarUrl} size={32} colorKey={u.id} profileUser={u} />
                  <div class="user-info">
                    <div class="user-name">{u.name || 'N/A'}</div>
                    {#if u.isVerified}
                      <span class="badge verified"><span class="ph ph-check" aria-hidden="true"></span> Verified</span>
                    {/if}
                  </div>
                </div>
              </td>
              <td class="email" data-label="Email">{u.email}</td>
              <td class="username" data-label="Username">{u.username || '-'}</td>
              <td data-label="Status">
                <button
                  class="status-toggle {u.isActive ? 'active' : 'inactive'}"
                  onclick={() => store.toggleActive(u)}
                  title={u.isActive ? 'Click to deactivate' : 'Click to activate'}
                >
                  {u.isActive ? 'Active' : 'Inactive'}
                </button>
              </td>
              <td data-label="Role">
                <button
                  class="role-toggle {u.isSuperuser ? 'superuser' : 'regular'}"
                  onclick={() => store.toggleSuperuser(u)}
                  title={u.isSuperuser ? 'Click to make regular user' : 'Click to make superuser'}
                >
                  {#if u.isSuperuser}<span class="ph ph-crown" aria-hidden="true"></span> Superuser{:else}User{/if}
                </button>
              </td>
              <td class="teams-cell" data-label="Teams">
                {#if teamsOfUser(u.id, store.allTeams).length === 0}
                  <span class="muted">—</span>
                {:else}
                  {#each teamsOfUser(u.id, store.allTeams).slice(0, 3) as t (t.teamId)}
                    <a class="team-chip" href="/admin/teams" title="Manage in Teams">
                      {#if t.logoUrl}
                        <img class="team-chip-logo" src={t.logoUrl} alt="" />
                      {:else}
                        <span class="team-chip-logo team-chip-logo-fallback">{t.teamName.charAt(0).toUpperCase()}</span>
                      {/if}
                      {t.teamName}
                    </a>
                  {/each}
                  {#if teamsOfUser(u.id, store.allTeams).length > 3}
                    <span class="muted">+{teamsOfUser(u.id, store.allTeams).length - 3}</span>
                  {/if}
                {/if}
              </td>
              <td class="date" data-label="Joined">{formatDate(u.createdAt)}</td>
              <td class="actions" data-label="Actions">
                <button class="btn-icon" onclick={() => store.openEditModal(u)} title="Edit">
                  <span class="ph ph-pencil-simple" aria-hidden="true"></span>
                </button>
                {#if effectiveUser && u.id !== effectiveUser.id}
                  <button
                    class="btn-icon danger"
                    onclick={() => store.askDelete(u, effectiveUser?.id)}
                    title="Delete"
                  >
                    <span class="ph ph-trash" aria-hidden="true"></span>
                  </button>
                {/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
  {/if}

  <!-- Create/Edit Modal -->
  {#if store.showCreateModal || store.editingUser}
    <UserEditModal {store} />
  {/if}
</div>

<style>
  .admin-page {
    width: 100%;
    max-width: none;
  }

  .page-header {
    display: flex;
    justify-content: space-between;
    align-items: center;
    gap: 16px;
    margin-bottom: 24px;
  }

  .page-title {
    font-size: 19px;
    font-weight: 600;
    color: var(--text-primary);
    margin: 0 0 4px;
  }

  .page-subtitle {
    font-size: 13px;
    color: var(--text-secondary);
    margin: 0;
  }

  .btn {
    padding: 10px 20px;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 500;
    cursor: pointer;
    transition: all 0.15s;
    border: none;
  }

  .btn-primary {
    background: var(--accent);
    color: white;
  }

  .btn-primary:hover {
    background: var(--accent-hover);
  }

  .filters-bar {
    display: flex;
    gap: 16px;
    margin-bottom: 20px;
    flex-wrap: wrap;
    align-items: center;
  }

  .search-input {
    flex: 1;
    min-width: 250px;
    position: relative;
  }

  .search-input input {
    width: 100%;
    padding: 10px 12px 10px 36px;
    background: var(--bg-surface);
    border: 1px solid var(--border-default);
    border-radius: 8px;
    color: var(--text-primary);
    font-size: 13px;
    outline: none;
    transition: all 0.15s;
  }

  .search-input input:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(110, 86, 207, 0.15);
  }

  .search-icon {
    position: absolute;
    left: 12px;
    top: 50%;
    transform: translateY(-50%);
    font-size: 13px;
    opacity: 0.6;
  }

  .filter-group {
    display: flex;
    align-items: center;
    gap: 8px;
  }

  .filter-group label {
    font-size: 12px;
    color: var(--text-secondary);
    white-space: nowrap;
  }

  /* The reusable Select trigger fills the filter row like the old native
     select did (scoped styles don't reach child components — :global). */
  .filter-group :global(.sf-select) {
    min-width: 130px;
  }

  .table-container {
    width: 100%;
    background: var(--bg-surface);
    border: 1px solid var(--border-subtle);
    border-radius: 12px;
    height: calc(100vh - 220px);
    min-height: 420px;
    overflow: auto;
    position: relative;
  }

  .user-table {
    width: 100%;
    min-width: 760px;
    border-collapse: collapse;
  }

  .user-table th {
    position: sticky;
    top: 0;
    z-index: 1;
    text-align: left;
    padding: 14px 16px;
    background: var(--bg-elevated);
    border-bottom: 1px solid var(--border-subtle);
    font-size: 11px;
    font-weight: 600;
    color: var(--text-tertiary);
    text-transform: uppercase;
    letter-spacing: 0.04em;
  }

  .user-table td {
    padding: 14px 16px;
    border-bottom: 1px solid var(--border-subtle);
    color: var(--text-primary);
    font-size: 12px;
  }

  .user-table tbody tr:hover {
    background: var(--bg-highlight);
  }

  .user-table tbody tr.inactive {
    opacity: 0.6;
  }

  .user-cell {
    display: flex;
    align-items: center;
    gap: 12px;
  }

  .user-info {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .user-name {
    font-weight: 500;
    color: var(--text-primary);
  }

  .badge {
    font-size: 10px;
    padding: 2px 8px;
    border-radius: 12px;
    display: inline-block;
  }

  .badge.verified {
    background: rgba(52, 211, 153, 0.15);
    color: #34d399;
  }

  .email {
    color: var(--text-secondary);
  }

  .username {
    font-family: var(--font-mono, ui-monospace, monospace);
    font-size: 11px;
    color: var(--text-secondary);
  }

  .teams-cell {
    max-width: 180px;
  }
  .team-chip {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 2px 8px 2px 3px;
    margin: 1px 3px 1px 0;
    border-radius: 999px;
    background: color-mix(in srgb, var(--accent) 15%, transparent);
    color: var(--text-primary);
    font-size: 10.5px;
    text-decoration: none;
    border: 1px solid color-mix(in srgb, var(--accent) 35%, transparent);
    vertical-align: middle;
  }
  .team-chip:hover {
    background: color-mix(in srgb, var(--accent) 28%, transparent);
  }
  /* team logo inside the chip — same rounded-square treatment as the
     Team Management sidebar rows */
  .team-chip-logo {
    width: 16px;
    height: 16px;
    border-radius: 4px;
    object-fit: contain;
    background: var(--bg-elevated);
    flex-shrink: 0;
  }
  .team-chip-logo-fallback {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 9px;
    font-weight: var(--font-semibold);
    color: white;
    background: var(--accent);
  }
  .muted {
    color: var(--text-tertiary);
  }

  .status-toggle, .role-toggle {
    padding: 6px 12px;
    border-radius: 6px;
    font-size: 11px;
    font-weight: 500;
    cursor: pointer;
    border: none;
    transition: all 0.15s;
  }

  .status-toggle.active {
    background: rgba(52, 211, 153, 0.15);
    color: #34d399;
  }

  .status-toggle.inactive {
    background: rgba(248, 113, 113, 0.15);
    color: #f87171;
  }

  .role-toggle.superuser {
    background: rgba(251, 191, 36, 0.15);
    color: #fbbf24;
  }

  .role-toggle.regular {
    background: var(--bg-elevated);
    color: var(--text-secondary);
  }

  .date {
    color: var(--text-tertiary);
    font-size: 11px;
  }

  .actions {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
  }

  .btn-icon {
    background: transparent;
    border: none;
    font-size: 15px;
    cursor: pointer;
    padding: 4px 8px;
    border-radius: 6px;
    transition: all 0.15s;
  }

  .btn-icon:hover {
    background: var(--bg-elevated);
  }

  .btn-icon.danger:hover {
    background: rgba(239, 68, 68, 0.15);
  }

  .loading-container {
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 64px 24px;
    color: var(--text-secondary);
  }

  /* spinner + empty state now come from the shared Spinner/EmptyState
     components */

  @media (max-width: 1024px) {
    .table-container { height: auto; min-height: 0; overflow: visible; }
    .user-table, .user-table tbody, .user-table tr, .user-table td { display: block; width: 100%; min-width: 0; }
    .user-table thead { display: none; }
    .user-table tr { padding: 12px 16px; border-bottom: 1px solid var(--border-subtle); }
    .user-table td { display: flex; align-items: center; gap: 12px; padding: 5px 0; border: 0; overflow-wrap: anywhere; }
    .user-table td[data-label]::before { content: attr(data-label); flex: 0 0 74px; color: var(--text-secondary); font-size: 11px; }
    .user-table td:first-child { padding-bottom: 10px; }
    .user-table .user-info { min-width: 0; }
    .page-header {
      flex-direction: column;
      align-items: stretch;
    }

    .page-header .btn {
      width: 100%;
    }

    .filters-bar {
      flex-direction: column;
      align-items: stretch;
    }

    .search-input {
      width: 100%;
      min-width: 0;
    }

    .filter-group {
      justify-content: space-between;
      width: 100%;
    }

    .filter-group :global(.sf-select) {
      flex: 1;
      min-width: 0;
    }
  }
</style>
