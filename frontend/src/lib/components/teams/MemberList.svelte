<!--
	MemberList.svelte — the member management chunk of TeamManagement: the
	team's member rows with role switch (MEMBER/ADMIN), kick (D3 rejoin
	approval) and hard remove; owner rows rendered read-only.

	D2: role DEMOTION of an admin is refused by the server for non-owner
	admins — the surfaced error says "Contact the owner".
-->
<script lang="ts">
	import Select from "$lib/components/Select.svelte";
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import type { TeamMemberRow } from "./teams-helpers";

	interface Props {
		members: TeamMemberRow[];
		onrolechange: (member: TeamMemberRow, role: string) => void;
		onremove: (member: TeamMemberRow) => void;
		onkick?: (member: TeamMemberRow) => void;
	}

	let { members, onrolechange, onremove, onkick }: Props = $props();
</script>

<div class="members-section">
	<h3 class="section-title">Team Members</h3>
	{#if members && members.length > 0}
		<div class="members-list">
			{#each members as member (member.user_id)}
				<div class="member-item">
					<UserAvatar
						name={member.user_name || member.user_email}
						avatarUrl={member.avatar_url}
						size={32}
						title={member.user_name || member.user_email}
						colorKey={member.user_id}
						profileUser={{ id: member.user_id, name: member.user_name, email: member.user_email, avatar_url: member.avatar_url }}
					/>
					<div class="member-info">
						<div class="member-name">
							{member.user_name}
							{#if member.role === 'ADMIN'}<span class="team-admin-badge" title="Admin of this team">◆ ADMIN</span>{/if}
						</div>
						<div class="member-email">{member.user_email}</div>
					</div>
					<div class="member-actions">
						{#if !member.is_owner}
							<!-- values must match the backend enum (MEMBER/ADMIN) -->
							<Select
								value={member.role}
								controlled
								options={[
									{ value: "MEMBER", label: "Member" },
									{ value: "ADMIN", label: "Admin" },
								]}
								ariaLabel={`Role for ${member.user_name || member.user_email}`}
								onchange={(v) => onrolechange(member, v as string)}
							/>
							<button class="btn btn-kick btn-sm" onclick={() => onkick?.(member)} title="Remove now — they can request to rejoin">
								Kick…
							</button>
							<button class="btn btn-danger btn-sm" onclick={() => onremove(member)}>
								Remove
							</button>
						{:else}
							<span class="owner-badge">Owner</span>
						{/if}
					</div>
				</div>
			{/each}
		</div>
	{:else}
		<div class="empty-state">No members yet. Add the first member!</div>
	{/if}
</div>

<style>
	.members-section {
		margin-top: 24px;
	}

	.section-title {
		font-size: 13px;
		font-weight: 600;
		color: var(--text-tertiary);
		text-transform: uppercase;
		letter-spacing: 0.04em;
		margin: 0 0 16px 0;
	}

	.members-list {
		display: flex;
		flex-direction: column;
		gap: 12px;
	}

	.member-item {
		display: flex;
		justify-content: space-between;
		align-items: center;
		gap: 12px;
		padding: 12px;
		background: var(--bg-elevated);
		border-radius: 8px;
	}

	.member-info {
		display: flex;
		flex-direction: column;
		gap: 2px;
		flex: 1;
		min-width: 0;
	}

	.member-name {
		font-size: 13px;
		font-weight: 500;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	/* Same quiet role-badge language as RoleBadges.svelte — violet outline. */
	.team-admin-badge {
		font-size: 9px;
		font-weight: 600;
		letter-spacing: 0.05em;
		color: var(--accent);
		opacity: 0.85;
		background: transparent;
		border: 1px solid color-mix(in srgb, var(--accent) 40%, transparent);
		border-radius: 4px;
		padding: 0.5px 5px;
		margin-left: 6px;
		vertical-align: 1px;
	}

	.member-email {
		font-size: 11px;
		color: var(--text-tertiary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.member-actions {
		display: flex;
		gap: 8px;
		align-items: center;
	}

	.owner-badge {
		font-size: 11px;
		font-weight: 600;
		color: var(--accent);
		background: rgba(110, 86, 207, 0.1);
		padding: 4px 8px;
		border-radius: 4px;
	}

	.btn {
		padding: 8px 16px;
		border-radius: 6px;
		font-size: 13px;
		font-weight: 500;
		cursor: pointer;
		transition: all 0.15s;
		border: none;
	}

	.btn-danger {
		background: var(--status-blocked);
		color: white;
	}

	.btn-danger:hover {
		background: #e53e3e;
	}

	.btn-kick {
		background: transparent;
		color: var(--text-secondary);
		border: 1px solid var(--border-subtle);
	}
	.btn-kick:hover {
		border-color: var(--status-blocked);
		color: var(--status-blocked);
	}

	.btn-sm {
		padding: 6px 12px;
		font-size: 12px;
	}

	.empty-state {
		text-align: center;
		padding: 40px;
		color: var(--text-tertiary);
		font-style: italic;
	}
	@media (max-width: 767px) {
		.member-item { display: grid; grid-template-columns: 32px minmax(0, 1fr); align-items: start; }
		.member-name, .member-email { white-space: normal; overflow: visible; overflow-wrap: anywhere; }
		.member-actions { grid-column: 2; flex-wrap: wrap; }
	}
</style>
