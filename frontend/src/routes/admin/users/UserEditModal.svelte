<script lang="ts">
	import Dialog from "$lib/components/Dialog.svelte";
	import type { UsersState } from "./users-state.svelte";
	import { buildInitialForm, pickableTeams, type UserFormState } from "./users-helpers";

	let { store }: { store: UsersState } = $props();

	const editing = $derived(store.editingUser);

	// The page mounts this component fresh on every open ({#if showCreateModal ||
	// editingUser}), so snapshotting the form once at mount reproduces the old
	// openCreateModal reset / openEditModal prefill. The pre-checked team set
	// comes from the teams list (initialTeamIdsFor falls back to the embedded
	// membership rows — the LIST endpoint has no `teams` field).
	// The one-time store read is intentional — hence the ignore below.
	// svelte-ignore state_referenced_locally
	const initialForm = buildInitialForm(store.editingUser, store.allTeams);
	let form = $state<UserFormState>(initialForm);

	// team picker — same UX as Team Management's add-member picker: search box,
	// scrollable option rows (logo + name + member count), custom-drawn
	// checkboxes, Clear action.
	let teamPickerQuery = $state("");

	const pickable = $derived(pickableTeams(store.allTeams, teamPickerQuery));

	function togglePickedTeam(teamId: string, checked: boolean) {
		form.teamIds = checked
			? [...form.teamIds, teamId]
			: form.teamIds.filter((id) => id !== teamId);
	}

	function clearPickedTeams() {
		form.teamIds = [];
	}

	async function handleSubmit() {
		await store.submitForm(form);
	}

	/** On modal open, bring the first pre-checked team into view — the user's
	 *  current teams may sit far down an unchanged list. (The page remounts
	 *  this modal per open, so a mount-time effect replaces the old modal-key
	 *  bookkeeping; the element lookup runs inside rAF and is untracked, same
	 *  as before.) */
	let teamPickerEl = $state<HTMLElement | null>(null);
	$effect(() => {
		requestAnimationFrame(() => {
			teamPickerEl
				?.querySelector(".team-option input:checked")
				?.closest(".team-option")
				?.scrollIntoView({ block: "nearest" });
		});
	});
</script>

<Dialog
	open
	title={editing ? 'Edit User' : 'Create New User'}
	width="md"
	maxWidth={520}
	showMaximizeButton={false}
	onClose={() => store.closeModal()}
>
	{#if store.error}
		<div class="error-banner">{store.error}</div>
	{/if}

	<div class="form-row">
		<div class="form-group">
			<label for="email">Email <span class="required">*</span></label>
			<input
				type="email"
				id="email"
				bind:value={form.email}
				placeholder="user@example.com"
				class="form-input"
				disabled={!!editing}
			/>
			{#if editing}
				<span class="hint">Email cannot be changed</span>
			{/if}
		</div>

		<div class="form-group">
			<label for="username">Username <span class="required">*</span></label>
			<input
				type="text"
				id="username"
				bind:value={form.username}
				placeholder="johndoe"
				class="form-input"
			/>
		</div>
	</div>

	<div class="form-group">
		<label for="name">Display Name</label>
		<input
			type="text"
			id="name"
			bind:value={form.name}
			placeholder="John Doe"
			class="form-input"
		/>
	</div>

	<div class="form-group">
		<label for="password">
			Password
			{#if !editing}
				<span class="required">*</span>
			{:else}
				<span class="hint">(Leave empty to keep current)</span>
			{/if}
		</label>
		<input
			type="password"
			id="password"
			bind:value={form.password}
			placeholder={editing ? '••••••••' : 'Minimum 8 characters'}
			class="form-input"
			autocomplete={editing ? 'new-password' : 'off'}
		/>
	</div>

	<div class="form-group">
		<label for="team-picker-search">Teams {#if form.teamIds.length > 0}<span class="picked-pill">{form.teamIds.length} selected</span>{/if}</label>
		<input
			id="team-picker-search"
			type="text"
			bind:value={teamPickerQuery}
			placeholder="Search teams by name..."
			class="form-input picker-search"
		/>
		{#if store.teamsLoading}
			<div class="picker-empty">Loading teams...</div>
		{:else if store.allTeams.length === 0}
			<div class="picker-empty">No teams available yet.</div>
		{:else if pickable.length === 0}
			<div class="picker-empty">No teams match your search.</div>
		{:else}
			<div class="team-picker" bind:this={teamPickerEl}>
				{#each pickable as team (team.teamId)}
					<label class="team-option">
						<input
							type="checkbox"
							checked={form.teamIds.includes(team.teamId)}
							onchange={(e) => togglePickedTeam(team.teamId, (e.target as HTMLInputElement).checked)}
						/>
						{#if team.logoUrl}
							<img class="team-option-logo" src={team.logoUrl} alt="" />
						{:else}
							<span class="team-option-logo team-option-logo-fallback">{team.teamName.charAt(0).toUpperCase()}</span>
						{/if}
						<span class="team-option-name">{team.teamName}</span>
						<span class="team-option-meta">{team.members?.length || 0} {team.members?.length === 1 ? 'member' : 'members'}</span>
					</label>
				{/each}
			</div>
			<div class="picker-actions">
				<span class="picker-count">
					{form.teamIds.length > 0
						? `${form.teamIds.length} team${form.teamIds.length > 1 ? 's' : ''} selected`
						: 'No teams selected'}
				</span>
				<button
					type="button"
					class="picker-clear"
					onclick={clearPickedTeams}
					disabled={form.teamIds.length === 0}
				>
					Clear
				</button>
			</div>
		{/if}
		<p class="hint">Assign user to one or more teams</p>
	</div>

	<div class="form-row">
		<div class="form-group checkbox">
			<label>
				<input
					type="checkbox"
					bind:checked={form.isActive}
				/>
				<span>Active</span>
			</label>
			<p class="hint">User can log in (Initial state: {form.isActive ? 'ON' : 'OFF'})</p>
		</div>

		<div class="form-group checkbox">
			<label>
				<input
					type="checkbox"
					bind:checked={form.isSuperuser}
				/>
				<span>Superuser</span>
			</label>
			<p class="hint">Full admin access (Initial state: {form.isSuperuser ? 'ON' : 'OFF'})</p>
		</div>
	</div>

	{#snippet footer()}
		<button class="btn btn-secondary" onclick={() => store.closeModal()}>Cancel</button>
		<button class="btn btn-primary" onclick={handleSubmit}>
			{editing ? 'Save Changes' : 'Create User'}
		</button>
	{/snippet}
</Dialog>

<style>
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

  .btn-secondary {
    background: var(--bg-highlight);
    color: var(--text-primary);
  }

  .btn-secondary:hover {
    background: var(--bg-elevated);
  }

  .form-row {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 16px;
  }

  .form-group {
    margin-bottom: 16px;
  }

  .form-group.checkbox {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .form-group.checkbox label {
    display: flex;
    align-items: center;
    gap: 8px;
    cursor: pointer;
    font-size: 13px;
    color: var(--text-primary);
  }

  .form-group.checkbox input[type="checkbox"] {
    width: 18px;
    height: 18px;
    cursor: pointer;
  }

  .form-group label {
    display: block;
    font-size: 12px;
    font-weight: 600;
    color: var(--text-tertiary);
    margin-bottom: 6px;
  }

  .required {
    color: var(--status-blocked);
  }

  .form-input {
    width: 100%;
    padding: 10px 12px;
    background: var(--bg-elevated);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    color: var(--text-primary);
    font-size: 13px;
    outline: none;
    transition: all 0.15s;
  }

  .form-input:focus {
    border-color: var(--accent);
    box-shadow: 0 0 0 2px rgba(110, 86, 207, 0.15);
  }

  .form-input:disabled {
    background: var(--bg-surface);
    opacity: 0.7;
    cursor: not-allowed;
  }

  .hint {
    font-size: 10px;
    color: var(--text-tertiary);
    margin-top: 4px;
    display: block;
  }

  /* ---- multi-team assignment picker — mirrors Team Management's
     add-member picker: search box, scrollable rows (logo + name + member
     count), custom-drawn checkboxes, Clear action ---- */
  .picker-search {
    margin-bottom: 10px;
  }

  .picked-pill {
    display: inline-block;
    font-size: 10px;
    font-weight: 600;
    color: var(--accent);
    background: color-mix(in srgb, var(--accent) 14%, transparent);
    border: 1px solid color-mix(in srgb, var(--accent) 35%, transparent);
    border-radius: 999px;
    padding: 1px 8px;
    margin-left: 6px;
    vertical-align: 1px;
  }

  .picker-empty {
    color: var(--text-tertiary);
    font-size: 12px;
    padding: 14px;
    text-align: center;
    background: var(--bg-elevated);
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
  }

  .team-picker {
    max-height: 180px;
    overflow-y: auto;
    display: flex;
    flex-direction: column;
    gap: 2px;
    border: 1px solid var(--border-subtle);
    border-radius: 6px;
    background: var(--bg-elevated);
    padding: 4px;
  }

  /* label.team-option: element+class beats `.form-group label`'s
     display:block (same specificity, later in source wins the tie) —
     without it the option rows stack vertically. */
  label.team-option {
    display: flex;
    align-items: center;
    gap: 10px;
    padding: 7px 8px;
    border-radius: 6px;
    cursor: pointer;
    font-size: 13px;
    margin: 0;
    transition: background 0.12s;
  }

  .team-option:hover {
    background: var(--bg-highlight);
  }

  /* ⚠️ app.css sets `input { appearance: none }` GLOBALLY — a checkbox with
     no explicit styles renders as a barely-visible dot (the "little green
     dot"). Draw the full box + checkmark explicitly, same pattern as
     CreateStreamModal's team checkboxes. */
  .team-option input[type="checkbox"] {
    appearance: none;
    -webkit-appearance: none;
    width: 18px;
    height: 18px;
    flex-shrink: 0;
    margin: 0;
    cursor: pointer;
    border: 1px solid var(--border-default);
    border-radius: 4px;
    background: var(--bg-deep);
    display: grid;
    place-content: center;
    transition: background 0.15s, border-color 0.15s;
  }
  .team-option input[type="checkbox"]:checked {
    background: var(--accent);
    border-color: var(--accent);
  }
  .team-option input[type="checkbox"]:checked::after {
    /* Phosphor "check" glyph (\f33e) — emojis banned on admin surfaces */
    font-family: "Phosphor";
    content: "\f33e";
    color: var(--text-inverse, #fff);
    font-size: 12px;
    line-height: 1;
  }

  .team-option-logo {
    width: 28px;
    height: 28px;
    border-radius: 8px;
    object-fit: contain;
    background: var(--bg-surface);
    flex-shrink: 0;
  }

  .team-option-logo-fallback {
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 13px;
    font-weight: var(--font-semibold);
    color: white;
    background: var(--accent);
  }

  .team-option-name {
    color: var(--text-primary);
    font-weight: var(--font-medium, 500);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
    min-width: 0;
  }

  .team-option-meta {
    margin-left: auto;
    color: var(--text-tertiary);
    font-size: 11px;
    white-space: nowrap;
    flex-shrink: 0;
  }

  .picker-actions {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 10px;
    margin-top: 10px;
  }

  .picker-count {
    font-size: 11px;
    color: var(--text-tertiary);
  }

  .picker-clear {
    background: var(--bg-highlight);
    color: var(--text-primary);
    border: 1px solid var(--border-default);
    border-radius: 6px;
    padding: 6px 14px;
    font-size: 12px;
    font-weight: 500;
    cursor: pointer;
    transition: all 0.15s;
  }
  .picker-clear:hover:not(:disabled) {
    background: var(--bg-elevated);
  }
  .picker-clear:disabled {
    opacity: 0.5;
    cursor: not-allowed;
  }

  @media (max-width: 768px) {
    .form-row {
      grid-template-columns: 1fr;
      gap: 0;
    }
  }

  @media (max-width: 560px) {
    .team-picker {
      max-height: 180px;
    }
  }
</style>
