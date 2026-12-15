<script lang="ts">
import { onMount } from "svelte";
import { authApi } from "$lib/services/api";
import type { User } from "$lib/types";
import Dialog from "$lib/components/Dialog.svelte";
import UserAvatar from "$lib/components/UserAvatar.svelte";

interface Props {
	open: boolean;
	onClose: () => void;
}

let { open, onClose }: Props = $props();

let users = $state<User[]>([]);
let loading = $state(true);

$effect(() => {
	if (open) {
		loadUsers();
	}
});

async function loadUsers() {
	try {
		loading = true;
		users = await authApi.getAllUsers();
	} catch (e) {
		console.error("Failed to load users:", e);
	} finally {
		loading = false;
	}
}
</script>

<Dialog open={open} title="Users" onClose={onClose} width="md" showMaximizeButton={false}>
	<div class="modal-content">
		{#if loading}
			<div class="loading">Loading users...</div>
		{:else if users.length === 0}
			<div class="empty">No users found</div>
		{:else}
			<div class="user-list">
				{#each users as user}
					<div class="user-item">
						<UserAvatar name={user.name || user.email} avatarUrl={(user as any).avatar_url ?? (user as any).avatarUrl} size={36} colorKey={user.id} profileUser={user as any} />
						<div class="user-details">
							<div class="user-name">{user.name || user.email}</div>
							<div class="user-email">{user.email}</div>
							{#if user.isSuperuser}
								<span class="badge superuser">Admin</span>
							{/if}
							{#if user.isActive}
								<span class="badge active">Active</span>
							{:else}
								<span class="badge inactive">Inactive</span>
							{/if}
						</div>
					</div>
				{/each}
			</div>
		{/if}
	</div>
</Dialog>

<style>
	.modal-content {
		padding: 20px;
		overflow-y: auto;
		flex: 1;
	}

	.loading,
	.empty {
		text-align: center;
		color: var(--text-tertiary);
		padding: 40px 20px;
	}

	.user-list {
		display: flex;
		flex-direction: column;
		gap: 12px;
	}

	.user-item {
		display: flex;
		align-items: center;
		gap: 12px;
		padding: 12px;
		background: var(--bg-surface);
		border-radius: 6px;
		transition: background 0.15s;
	}

	.user-item:hover {
		background: var(--bg-elevated);
	}

	.user-details {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	.user-name {
		font-size: 13px;
		font-weight: 600;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.user-email {
		font-size: 11px;
		color: var(--text-secondary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.badge {
		display: inline-block;
		padding: 2px 8px;
		border-radius: 12px;
		font-size: 9.5px;
		font-weight: 600;
		text-transform: uppercase;
	}

	.badge.superuser {
		background: #6E56CF22;
		color: #6E56CF;
	}

	.badge.active {
		background: #34D39922;
		color: #34D399;
	}

	.badge.inactive {
		background: #6B728022;
		color: #6B7280;
	}
</style>
