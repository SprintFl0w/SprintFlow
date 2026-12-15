<!--
	TeamHeaderCard.svelte — the team editor header chunk of TeamManagement:
	logo (crop-editor entry point), name/description, the Add-Members toggle
	and the team DM-policy switch.
-->
<script lang="ts">
	import { renderMarkdown } from "$lib/utils/markdown";
	import type { TeamWithMembers } from "./teams-helpers";

	interface Props {
		team: TeamWithMembers;
		/** Rendered ONLY for the roles that may change the DM switch
		 *  (PATCH /api/teams/{id} is guarded by `requires_team_admin`:
		 *  superuser, owner, team ADMIN) — anyone else would just get a 403. */
		canManage: boolean;
		canManageLogo: boolean;
		savingDms: boolean;
		/** Mirrored checkbox state — parent owns it so a failed save snaps back. */
		allowDmsDraft: boolean;
		uploadingLogo: boolean;
		showAddMember: boolean;
		ontoggleadd: () => void;
		/** Save the DM switch (`checked` read from the click itself). */
		ontoggledms: (checked: boolean) => void;
		/** A logo file was picked (images detour through the crop editor). */
		onlogofile: (file: File) => void;
		onremovelogo: () => void;
	}

	let {
		team,
		canManage,
		canManageLogo,
		savingDms,
		allowDmsDraft = $bindable(true),
		uploadingLogo,
		showAddMember,
		ontoggleadd,
		ontoggledms,
		onlogofile,
		onremovelogo,
	}: Props = $props();

	let logoInput: HTMLInputElement | null = $state(null);

	function pickLogo() {
		logoInput?.click();
	}

	function handleLogoChange(event: Event) {
		const input = event.target as HTMLInputElement;
		const file = input.files?.[0];
		input.value = "";
		if (!file) return;
		onlogofile(file);
	}

	function handleToggleDms(event: Event) {
		// read the click itself — `bind:checked` + the snap-back share it
		ontoggledms((event.currentTarget as HTMLInputElement).checked);
	}
</script>

<div class="team-details-header">
	<div class="team-details-id">
		<div class="team-logo-wrap">
			{#if team.logo_url}
				<img class="team-logo" src={team.logo_url} alt={`${team.name} logo`} />
			{:else}
				<span class="team-logo team-logo-fallback">{team.name.charAt(0).toUpperCase()}</span>
			{/if}
			{#if canManageLogo}
				<button
					type="button"
					class="team-logo-edit"
					onclick={pickLogo}
					title="Upload team logo (PNG/SVG)"
					disabled={uploadingLogo}
				>
					<span class="ph ph-{uploadingLogo ? 'spinner-gap' : 'camera'}" aria-hidden="true"></span>
				</button>
				<input
					bind:this={logoInput}
					type="file"
					accept="image/png,image/svg+xml"
					style="display:none"
					onchange={handleLogoChange}
					aria-label="Upload team logo"
				/>
			{/if}
		</div>
		<div>
			<h2 class="team-name">{team.name}</h2>
			{#if team.description}
				<!-- Description composers accept markdown (images/files) — render it -->
				<div class="team-description md-gfm">
					<!-- eslint-disable-next-line svelte/no-at-html-tags -- markdown rendered with escaping -->
					{@html renderMarkdown(team.description)}
				</div>
			{/if}
			{#if canManageLogo && team.logo_url}
				<button type="button" class="logo-remove" onclick={onremovelogo}>Remove logo</button>
			{/if}
		</div>
	</div>
	<button class="btn btn-primary" onclick={ontoggleadd}>
		{#if showAddMember}Cancel{:else}+ Add Members{/if}
	</button>
</div>

<!-- Team DM switch. Rendered ONLY for the roles that may change it —
     see the `canManage` gate on Props. -->
{#if canManage}
	<div class="team-messaging-row">
		<label class="team-messaging-toggle">
			<input
				type="checkbox"
				bind:checked={allowDmsDraft}
				disabled={savingDms}
				onchange={handleToggleDms}
			/>
			<span>Allow direct messages</span>
			{#if savingDms}<span class="team-messaging-hint">· saving…</span>{/if}
		</label>
		<p class="team-messaging-hint">
			Members of this team cannot start or continue direct messages.
		</p>
	</div>
{/if}

<style>
	.team-details-header {
		display: flex;
		justify-content: space-between;
		align-items: flex-start;
		margin-bottom: 24px;
		padding-bottom: 24px;
		border-bottom: 1px solid var(--border-subtle);
	}

	.team-name {
		font-size: 19px;
		font-weight: 600;
		color: var(--text-primary);
		margin: 0 0 8px 0;
	}

	.team-description {
		font-size: 13px;
		color: var(--text-secondary);
		margin: 0;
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

	.team-details-id {
		display: flex;
		align-items: center;
		gap: 14px;
		min-width: 0;
	}

	.team-logo-wrap {
		position: relative;
		width: 52px;
		height: 52px;
		flex-shrink: 0;
	}

	.team-logo {
		width: 52px;
		height: 52px;
		border-radius: 12px;
		object-fit: contain;
		background: var(--bg-elevated);
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 22px;
		font-weight: var(--font-semibold);
		color: white;
	}

	.team-logo-fallback {
		background: var(--accent);
	}

	.team-logo-edit {
		position: absolute;
		right: -6px;
		bottom: -6px;
		width: 22px;
		height: 22px;
		border-radius: var(--rounded-full);
		border: 2px solid var(--bg-surface);
		background: var(--accent);
		color: white;
		display: flex;
		align-items: center;
		justify-content: center;
		font-size: 11px;
		cursor: pointer;
		opacity: 0;
		transition: opacity 0.15s;
		padding: 0;
	}

	.team-logo-wrap:hover .team-logo-edit {
		opacity: 1;
	}

	.logo-remove {
		background: transparent;
		border: none;
		color: var(--text-tertiary);
		font-size: 11px;
		cursor: pointer;
		padding: 0;
		margin-top: 4px;
		text-decoration: underline;
	}

	.logo-remove:hover {
		color: var(--status-blocked);
	}

	/* Team DM switch — same elevated-card language as the add-member form. */
	.team-messaging-row {
		background: var(--bg-elevated);
		padding: 12px 14px;
		border-radius: 8px;
		margin-bottom: 24px;
		display: flex;
		flex-direction: column;
		gap: 4px;
	}

	.team-messaging-toggle {
		display: flex;
		align-items: center;
		gap: 8px;
		cursor: pointer;
		font-size: 13px;
		font-weight: 500;
		color: var(--text-primary);
	}

	.team-messaging-toggle input[type="checkbox"] {
		appearance: auto;
		width: 16px;
		height: 16px;
		cursor: pointer;
		accent-color: var(--accent);
	}

	.team-messaging-toggle input[type="checkbox"]:disabled {
		cursor: not-allowed;
		opacity: 0.6;
	}

	.team-messaging-hint {
		font-size: 11px;
		color: var(--text-tertiary);
		margin: 0;
	}
	@media (max-width: 767px) {
		.team-details-header { flex-direction: column; gap: 16px; }
		.team-details-id { width: 100%; }
		.team-details-id > div:last-child { min-width: 0; }
		.team-name, .team-description { overflow-wrap: anywhere; }
		.team-logo-edit { opacity: 1; }
	}
</style>
