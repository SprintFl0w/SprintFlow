<!--
	MemberPicker.svelte — the multi-select add-member chunk of TeamManagement:
	search box, checkbox list of addable users, Clear/Add actions. Adding is
	one batched request for every picked user.
-->
<script lang="ts">
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import type { User } from "$lib/types";

	interface Props {
		/** Candidate users: humans, active, not members yet, query-filtered. */
		users: User[];
		pickerQuery: string;
		picked: Record<string, boolean>;
		adding: boolean;
		ontogglepick: (userId: string, checked: boolean) => void;
		onadd: () => void;
		onclear: () => void;
	}

	let { users, pickerQuery = $bindable(""), picked, adding, ontogglepick, onadd, onclear }: Props =
		$props();

	function getPickedCount(): number {
		return Object.values(picked).filter(Boolean).length;
	}
</script>

<div class="add-member-form">
	<input
		type="text"
		bind:value={pickerQuery}
		placeholder="Search users by name or email..."
		class="search-input picker-search"
	/>
	{#if users.length === 0}
		<div class="picker-empty">
			{pickerQuery.trim() ? 'No users match your search.' : 'Everyone is already on this team!'}
		</div>
	{:else}
		<div class="user-picker">
			{#each users as user (user.id)}
				<label class="user-option">
					<input
						type="checkbox"
						checked={picked[user.id] === true}
						onchange={(e) => ontogglepick(user.id, (e.target as HTMLInputElement).checked)}
					/>
					<UserAvatar name={user.name || user.email} avatarUrl={user.avatar_url} size={22} colorKey={user.id} profileUser={{ id: user.id, name: user.name, email: user.email, avatar_url: user.avatar_url }} />
					<span class="user-option-name">{user.name || user.email}</span>
					<span class="user-option-email">{user.email}</span>
				</label>
			{/each}
		</div>
	{/if}
	<div class="picker-actions">
		<button class="btn btn-secondary" onclick={onclear} disabled={adding || getPickedCount() === 0}>
			Clear
		</button>
		<button class="btn btn-primary" onclick={onadd} disabled={adding || getPickedCount() === 0}>
			{adding ? 'Adding…' : `Add ${getPickedCount() || ''} selected`}
		</button>
	</div>
</div>

<style>
	.btn {
		padding: 8px 16px;
		border-radius: 6px;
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

	.btn-primary:hover:not(:disabled) {
		background: var(--accent-hover);
	}

	.btn-primary:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	.btn-secondary {
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		color: var(--text-secondary);
	}

	.btn-secondary:hover:not(:disabled) {
		border-color: var(--accent);
		color: var(--text-primary);
	}

	.add-member-form {
		background: var(--bg-elevated);
		padding: 16px;
		border-radius: 8px;
		margin-bottom: 24px;
	}

	.search-input {
		width: 100%;
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		border-radius: 6px;
		padding: 10px 12px;
		color: var(--text-primary);
		font-size: 13px;
		outline: none;
	}

	.search-input:focus {
		border-color: var(--accent);
	}

	.picker-search {
		width: 100%;
		margin-bottom: 10px;
	}

	.picker-empty {
		color: var(--text-tertiary);
		font-size: 12px;
		padding: 14px;
		text-align: center;
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
	}

	.user-picker {
		max-height: 220px;
		overflow-y: auto;
		display: flex;
		flex-direction: column;
		gap: 2px;
		border: 1px solid var(--border-subtle);
		border-radius: 6px;
		background: var(--bg-surface);
		padding: 4px;
		width: 100%;
	}

	.user-option {
		display: flex;
		align-items: center;
		gap: 10px;
		padding: 7px 8px;
		border-radius: 6px;
		cursor: pointer;
		font-size: 13px;
		transition: background 0.12s;
	}

	.user-option:hover {
		background: var(--bg-elevated);
	}

	.user-option input[type="checkbox"] {
		appearance: auto;
		width: 18px;
		height: 18px;
		accent-color: var(--accent);
		flex-shrink: 0;
	}

	.user-option-name {
		color: var(--text-primary);
		font-weight: var(--font-medium);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		max-width: 45%;
	}

	.user-option-email {
		color: var(--text-tertiary);
		font-size: 11px;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
		flex: 1;
		min-width: 0;
	}

	.picker-actions {
		display: flex;
		justify-content: flex-end;
		gap: 10px;
		margin-top: 12px;
	}
	@media (max-width: 767px) {
		.user-option { display: grid; grid-template-columns: 18px 22px minmax(0, 1fr); gap: 3px 8px; }
		.user-option input[type="checkbox"] { grid-column: 1; grid-row: 1 / 3; }
		.user-option :global(.user-avatar-wrap),
		.user-option :global(.user-avatar-pic),
		.user-option :global(.user-avatar-fallback) { grid-column: 2; grid-row: 1 / 3; }
		.user-option-name, .user-option-email {
			grid-column: 3;
			max-width: none;
			min-width: 0;
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}
		.user-option-name { grid-row: 1; }
		.user-option-email { grid-row: 2; }
		.picker-actions { flex-wrap: wrap; }
	}
</style>
