<script lang="ts">
	/**
	 * Grouped roster (stream view): one section per assigned team (its
	 * ACTIVE members with live presence, sorted Active→Away→Offline),
	 * then subscribers outside any team under "No team". Rows are the
	 * shared one-line UserListRow.
	 */
	import UserListRow from "./UserListRow.svelte";
	import type { MemberGroup } from "./userlist-helpers";
	import type { User } from "$lib/types";

	interface Props {
		groups: MemberGroup[];
		currentUser?: User | null;
		ownerId?: string | null;
		teamAdminIds?: string[] | null;
		canManage?: boolean;
		/** Moderation (2026-12): caller may moderate this stream. */
		canModerate?: boolean;
		/** Caller is owner/SU — the Moderate menu shows the ban entry too. */
		canBan?: boolean;
		streamId?: string | null;
		busy?: boolean;
		dmAllowed?: boolean;
		callsAvailable?: boolean;
		onDm: (userId: string) => void;
		onCall: (userId: string) => void;
		onRemove: (userId: string) => void;
	}

	let {
		groups,
		currentUser = null,
		ownerId = null,
		teamAdminIds = null,
		canManage = false,
		canModerate = false,
		canBan = false,
		streamId = null,
		busy = false,
		dmAllowed = false,
		callsAvailable = false,
		onDm,
		onCall,
		onRemove,
	}: Props = $props();
</script>

{#if groups.every((g) => g.members.length === 0)}
	<div class="empty">No members yet</div>
{:else}
	{#each groups as group (group.key)}
		<div class="section-title group-title" class:team={group.isTeam}>
			{#if group.isTeam}<span class="ph ph-users-three group-icon"></span>{/if}
			<span class="group-name" title={group.title}>{group.title}</span>
			<span class="group-count">{group.members.length}</span>
		</div>
		{#if group.members.length === 0}
			<div class="empty group-empty">No members</div>
		{:else}
			<div class="user-list">
				{#each group.members as member (member.user_id)}
					<UserListRow
						userId={member.user_id}
						name={member.name}
						email={member.email}
						avatarUrl={member.avatar_url}
						isSuperuser={member.is_superuser}
						currentUser={currentUser}
						ownerId={ownerId}
						teamAdminIds={teamAdminIds}
						showRemove={canManage && !!member.subscription_id}
						showModerate={canModerate}
						{canBan}
						{streamId}
						{busy}
						{dmAllowed}
						{callsAvailable}
						{onDm}
						{onCall}
						{onRemove}
					/>
				{/each}
			</div>
		{/if}
	{/each}
{/if}

<style>
	.section-title {
		font-size: 9.5px;
		font-weight: 600;
		text-transform: uppercase;
		letter-spacing: 0.4px;
		color: var(--text-tertiary);
		margin: 8px 12px 3px;
	}

	.empty {
		text-align: center;
		color: var(--text-tertiary);
		padding: 24px 16px;
		font-style: italic;
		font-size: 11.5px;
	}

	.user-list {
		display: flex;
		flex-direction: column;
		gap: 1px;
	}

	.group-title {
		display: flex;
		align-items: center;
		gap: 4px;
	}

	.group-title.team {
		color: var(--text-secondary);
	}

	.group-icon {
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.group-name {
		min-width: 0;
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.group-count {
		flex-shrink: 0;
		margin-left: auto;
		font-weight: 500;
		color: var(--text-tertiary);
	}

	@media (max-width: 767px) {
		.group-name { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
	}

	.group-empty {
		padding: 6px 12px;
		text-align: left;
	}
</style>
