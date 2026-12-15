<script lang="ts">
	/**
	 * SidebarAdminSection — ADMIN section (superusers only): the three
	 * management links. Styles are scoped here (Svelte parent rules never
	 * reach child markup).
	 */
	import { page } from "$app/state";

	interface Props {
		isAdmin: boolean;
	}

	let { isAdmin }: Props = $props();
</script>

<!-- Admin Section (superusers only) -->
{#if isAdmin}
	<div class="sidebar-section admin-section">
		<div class="section-header">
			<span class="section-title">ADMIN</span>
		</div>
		<a
			href="/admin/users"
			class="admin-link {page.url.pathname.startsWith('/admin/users') ? 'active' : ''}"
			aria-current={page.url.pathname.startsWith('/admin/users') ? "page" : undefined}
		>
			<span class="ph ph-user-gear" aria-hidden="true"></span>
			<span>User management</span>
		</a>
		<a
			href="/admin/teams"
			class="admin-link {page.url.pathname.startsWith('/admin/teams') ? 'active' : ''}"
			aria-current={page.url.pathname.startsWith('/admin/teams') ? "page" : undefined}
		>
			<span class="ph ph-users-three" aria-hidden="true"></span>
			<span>Team management</span>
		</a>
		<a
			href="/admin/streams"
			class="admin-link {page.url.pathname.startsWith('/admin/streams') ? 'active' : ''}"
			aria-current={page.url.pathname.startsWith('/admin/streams') ? "page" : undefined}
		>
			<span class="ph ph-hash" aria-hidden="true"></span>
			<span>Stream management</span>
		</a>
	</div>
{/if}

<style>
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

	.section-title {
		font-size: 11px;
		font-weight: var(--font-semibold);
		color: var(--text-tertiary);
		letter-spacing: 0.06em;
		text-transform: uppercase;
	}

	/* Admin section (superusers only) */
	.admin-section {
		margin-top: 8px;
		padding-top: 8px;
		border-top: 1px solid var(--border-subtle);
	}

	.admin-link {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 6px 12px;
		font-size: 12px;
		color: var(--text-secondary);
		text-decoration: none;
		cursor: pointer;
		transition: background 0.15s, color 0.15s;
	}

	.admin-link .ph {
		font-size: 14px;
		color: var(--text-tertiary);
		transition: color 0.15s;
	}

	.admin-link:hover {
		background: var(--bg-elevated);
		color: var(--text-primary);
	}

	.admin-link:hover .ph {
		color: var(--text-primary);
	}

	.admin-link.active {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.admin-link.active .ph {
		color: var(--accent);
	}
</style>
