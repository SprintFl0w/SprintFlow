<!--
	TeamManagement.svelte — page shell for team administration.

	Modularized under `teams/`:
	  - teams-state.svelte.ts — all page state + mutations (runes class)
	  - teams-helpers.ts      — pure response normalization / permissions
	  - TeamHeaderCard.svelte — team editor header (logo, DM-policy switch)
	  - MemberPicker.svelte   — multi-select add-member chunk
	  - MemberList.svelte     — member rows, role + remove flows

	The team DM switch PATCHes `allowDms` (camelCase) and mirrors its
	checkbox so a failed save snaps back to the server value.
-->
<script lang="ts">
	import CreateTeamModal from "$lib/components/CreateTeamModal.svelte";
	import ImageCropModal from "$lib/components/ImageCropModal.svelte";
	import MemberList from "$lib/components/teams/MemberList.svelte";
	import MemberPicker from "$lib/components/teams/MemberPicker.svelte";
	import RejoinRequests from "$lib/components/teams/RejoinRequests.svelte";
	import TeamHeaderCard from "$lib/components/teams/TeamHeaderCard.svelte";
	import { TeamsState } from "$lib/components/teams/teams-state.svelte";

	const teams = new TeamsState();

	$effect(() => {
		void teams.loadData();
	});

	$effect(() => {
		// Update selectedTeam whenever the selection or the loaded data changes
		teams.refreshSelected();
	});

	$effect(() => {
		teams.allowDmsDraft = teams.selectedTeam?.allow_dms ?? true;
	});

	// D3: load the rejoin queue whenever the selection changes (and once on
	// mount — the effect re-fires because selectedTeamId is read inside).
	$effect(() => {
		void teams.selectedTeamId;
		void teams.loadRejoinRequests();
	});

	function toggleAddMember() {
		teams.showAddMember = !teams.showAddMember;
		teams.pickedUserIds = {};
		teams.pickerQuery = "";
	}
</script>

<div class="team-management">
	<div class="tm-header">
		<div>
			<h1 class="tm-title">Team Management</h1>
			<p class="tm-subtitle">Manage team memberships and roles</p>
		</div>
		<button class="btn-create-team" onclick={() => (teams.showCreateTeam = true)}>
			＋ New Team
		</button>
	</div>

	{#if teams.error}
		<div class="error-banner">{teams.error}</div>
	{/if}

	{#if teams.loading}
		<div class="loading-state">Loading teams...</div>
	{:else}
		<div class="tm-content">
			<!-- Teams Sidebar -->
			<div class="tm-teams-sidebar">
				<div class="sidebar-header">
					<h2>Teams</h2>
					<button
						class="sidebar-add-team"
						onclick={() => (teams.showCreateTeam = true)}
						title="Create a new team"
						aria-label="Create a new team"
					>＋</button>
				</div>
				<div class="teams-list">
					{#each teams.teams as team (team.id)}
						<button
							class="team-item {teams.selectedTeamId === team.id ? 'active' : ''}"
							onclick={() => (teams.selectedTeamId = team.id)}
						>
							{#if team.logo_url}
								<img class="team-item-logo" src={team.logo_url} alt="" />
							{:else}
								<span class="team-item-logo team-item-logo-fallback">{team.name.charAt(0).toUpperCase()}</span>
							{/if}
							<div class="team-item-main">
								<span class="team-item-name">{team.name}</span>
								<span class="team-item-count">{team.members?.length || 0} members</span>
							</div>
						</button>
					{/each}
				</div>
			</div>

			<!-- Team Details -->
			<div class="tm-details">
				{#if teams.selectedTeamId}
					{#if teams.selectedTeam}
						<TeamHeaderCard
							team={teams.selectedTeam}
							canManage={teams.canManageTeam(teams.selectedTeam)}
							canManageLogo={teams.canManageLogo(teams.selectedTeam)}
							savingDms={teams.savingDms}
							bind:allowDmsDraft={teams.allowDmsDraft}
							uploadingLogo={teams.uploadingLogo}
							showAddMember={teams.showAddMember}
							ontoggleadd={toggleAddMember}
							ontoggledms={(checked) => teams.toggleAllowDms(checked)}
							onlogofile={(file) => teams.pickLogoFile(file)}
							onremovelogo={() => teams.removeLogo()}
						/>

						{#if teams.notice}
							<div class="notice-banner">{teams.notice}</div>
						{/if}

						{#if teams.showAddMember}
							<MemberPicker
								users={teams.getAddableUsers()}
								bind:pickerQuery={teams.pickerQuery}
								picked={teams.pickedUserIds}
								adding={teams.addingMembers}
								ontogglepick={(userId, checked) => teams.togglePicked(userId, checked)}
								onadd={() => teams.addMembers()}
								onclear={() => (teams.pickedUserIds = {})}
							/>
						{/if}

						<MemberList
							members={teams.selectedTeam.members}
							onrolechange={(member, role) => teams.changeRole(member, role)}
							onremove={(member) => teams.removeMember(member)}
							onkick={(member) => teams.kickMember(member)}
						/>

						<RejoinRequests
							requests={teams.rejoinRequests}
							loading={teams.loadingRejoin}
							ondecide={(req, approve) => teams.decideRejoin(req.id, approve)}
						/>
					{:else}
						<div class="empty-state">Select a team to manage members</div>
					{/if}
				{:else}
					<div class="empty-state">Select a team to manage members</div>
				{/if}
			</div>
		</div>
	{/if}

	<CreateTeamModal
		isOpen={teams.showCreateTeam}
		onClose={() => (teams.showCreateTeam = false)}
		onSuccess={async () => {
			teams.showCreateTeam = false;
			await teams.loadData();
		}}
	/>
</div>

{#if teams.pendingLogoCrop}
	<ImageCropModal
		file={teams.pendingLogoCrop}
		title="Set team logo"
		shape="rect"
		maxSize={512}
		confirmLabel="Crop & set logo"
		secondaryLabel="Use original"
		busy={teams.uploadingLogo}
		onconfirm={(cropped) => {
			teams.pendingLogoCrop = null;
			void teams.uploadLogoFile(cropped);
		}}
		onuseoriginal={(original) => {
			teams.pendingLogoCrop = null;
			void teams.uploadLogoFile(original);
		}}
		oncancel={() => (teams.pendingLogoCrop = null)}
	/>
{/if}

<style>
	.team-management {
		/* Fill the admin content area EXACTLY (48px = admin-content's 24px
		   top + 24px bottom padding) so the page itself never scrolls —
		   the pane scrollbar + card scrollbar "dual scroll" looked broken.
		   Both cards scroll INTERNALLY instead. */
		height: calc(100vh - 48px);
		padding: 24px;
		max-width: 1200px;
		margin: 0 auto;
		display: flex;
		flex-direction: column;
	}

	.tm-header {
		margin-bottom: 24px;
		display: flex;
		align-items: flex-end;
		justify-content: space-between;
		gap: 16px;
	}

	/* Create team — primary action (native <dialog> via CreateTeamModal) */
	.btn-create-team {
		background: var(--accent);
		border: 1px solid var(--accent);
		border-radius: 8px;
		color: #fff;
		font-size: 12px;
		font-weight: 600;
		padding: 8px 14px;
		cursor: pointer;
		transition: background 0.15s, transform 0.15s;
		white-space: nowrap;
	}
	.btn-create-team:hover {
		background: var(--accent-hover);
	}
	.sidebar-add-team {
		background: transparent;
		border: 1px dashed var(--border-default);
		border-radius: 6px;
		color: var(--text-tertiary);
		font-size: 13px;
		line-height: 1;
		padding: 2px 7px;
		cursor: pointer;
		transition: border-color 0.15s, color 0.15s;
	}
	.sidebar-add-team:hover {
		border-color: var(--accent);
		color: var(--accent);
	}

	.tm-title {
		font-size: 23px;
		font-weight: 600;
		color: var(--text-primary);
		margin: 0 0 4px 0;
	}

	.tm-subtitle {
		font-size: 13px;
		color: var(--text-secondary);
		margin: 0;
	}

	.tm-content {
		display: grid;
		grid-template-columns: 280px 1fr;
		/* ⚠️ minmax(0, 1fr) — an AUTO grid row never shrinks below its
		   content, so the cards could never become shorter than their
		   content and their inner scrolls could never engage. This forces
		   the row to exactly the pane height; the cards (min-height: 0)
		   then scroll INTERNALLY. */
		grid-template-rows: minmax(0, 1fr);
		gap: 24px;
		flex: 1;
		/* let the cards shrink so their INNER scrolls engage instead of
		   pushing the page taller */
		min-height: 0;
	}

	.tm-teams-sidebar {
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		border-radius: 12px;
		overflow: hidden;
		display: flex;
		flex-direction: column;
		min-height: 0;
	}

	.sidebar-header {
		padding: 16px;
		border-bottom: 1px solid var(--border-subtle);
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 8px;
		flex-shrink: 0;
	}
	.sidebar-header h2 {
		font-size: 13px;
		font-weight: 600;
		color: var(--text-tertiary);
		text-transform: uppercase;
		letter-spacing: 0.04em;
		margin: 0;
	}

	.teams-list {
		/* Inner scroll #1 — the list fills the card below its header and
		   scrolls within it; the page/pane never scrolls. */
		flex: 1;
		min-height: 0;
		overflow-y: auto;
	}

	.team-item {
		width: 100%;
		padding: 12px 16px;
		background: transparent;
		border: none;
		border-bottom: 1px solid var(--border-subtle);
		cursor: pointer;
		text-align: left;
		transition: background 0.15s;
		display: flex;
		align-items: center;
		gap: 10px;
	}

	.team-item-logo {
		width: 28px;
		height: 28px;
		border-radius: 8px;
		object-fit: contain;
		background: var(--bg-elevated);
		flex-shrink: 0;
	}

	.team-item-logo-fallback {
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 13px;
		font-weight: var(--font-semibold);
		color: white;
		background: var(--accent);
	}

	.team-item:hover {
		background: var(--bg-elevated);
	}

	.team-item.active {
		background: var(--bg-highlight);
		border-left: 3px solid var(--accent);
	}

	.team-item-main {
		display: flex;
		flex-direction: column;
		gap: 2px;
	}

	.team-item-name {
		font-size: 13px;
		font-weight: 500;
		color: var(--text-primary);
	}

	.team-item-count {
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.tm-details {
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		border-radius: 12px;
		padding: 24px;
		/* Inner scroll #2 — header, forms and the member list scroll inside
		   the card; the page/pane never scrolls. */
		overflow-y: auto;
		min-height: 0;
	}

	.notice-banner {
		background: rgba(52, 211, 153, 0.12);
		color: var(--status-completed);
		padding: 10px 14px;
		border-radius: 6px;
		font-size: 12px;
		border: 1px solid rgba(52, 211, 153, 0.3);
		margin-bottom: 8px;
	}

	.loading-state,
	.empty-state {
		text-align: center;
		padding: 40px;
		color: var(--text-tertiary);
		font-style: italic;
	}

  @media (max-width: 767px) {
    .team-management { height: auto; min-height: 100%; padding: 0; }
    .tm-header { flex-wrap: wrap; gap: 12px; }
    .tm-content { grid-template-columns: minmax(0, 1fr); grid-template-rows: auto auto; gap: 12px; }
    .tm-teams-sidebar { max-height: 240px; }
    .tm-details { min-width: 0; }
  }
</style>
