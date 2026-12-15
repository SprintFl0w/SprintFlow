<script lang="ts">
	/**
	 * Invite picker (can_manage only): checkbox lists of active users and
	 * assigned teams + a send button. Pick state is LOCAL — the box is
	 * mounted only while open, so picks reset on every open, and the send
	 * handler lives with the panel's membership state.
	 */
	import type { User } from "$lib/types";

	interface Props {
		users: User[];
		teams: { id: string; name: string; slug?: string }[];
		busy?: boolean;
		result?: string;
		/** Current user — never offered themselves. */
		currentUserId?: string | null;
		onSend: (userIds: string[], teamIds: string[]) => void;
	}

	let { users, teams, busy = false, result = "", currentUserId = null, onSend }: Props = $props();

	let pickedUserIds = $state<Record<string, boolean>>({});
	let pickedTeamIds = $state<Record<string, boolean>>({});

	function send() {
		const userIds = Object.entries(pickedUserIds).filter(([, v]) => v).map(([k]) => k);
		const teamIds = Object.entries(pickedTeamIds).filter(([, v]) => v).map(([k]) => k);
		if (!userIds.length && !teamIds.length) return;
		onSend(userIds, teamIds);
	}
</script>

<div class="invite-box">
	<div class="invite-section">
		<div class="invite-label">Users</div>
		{#each users as user (user.id)}
			{#if user.isActive && user.id !== currentUserId}
				<label
					class="pick-row {pickedUserIds[user.id] ? 'picked' : ''}"
				>
					<input
						type="checkbox"
						checked={pickedUserIds[user.id] ?? false}
						onchange={(e) => pickedUserIds[user.id] = e.currentTarget.checked}
					/>
					<span class="pick-name">{user.name || user.email}</span>
					{#if pickedUserIds[user.id]}
						<span class="pick-check">✓</span>
					{/if}
				</label>
			{/if}
		{/each}
	</div>
	{#if teams.length}
		<div class="invite-section">
			<div class="invite-label">Teams</div>
			{#each teams as team (team.id)}
				<label
					class="pick-row {pickedTeamIds[team.id] ? 'picked' : ''}"
				>
					<input
						type="checkbox"
						checked={pickedTeamIds[team.id] ?? false}
						onchange={(e) => pickedTeamIds[team.id] = e.currentTarget.checked}
					/>
					<span class="pick-name">👥 {team.name}</span>
					{#if pickedTeamIds[team.id]}
						<span class="pick-check">✓</span>
					{/if}
				</label>
			{/each}
		</div>
	{/if}
	<button class="btn primary send" disabled={busy} onclick={send}>
		{busy ? "Inviting…" : "Send invites"}
	</button>
	{#if result}<div class="invite-result">{result}</div>{/if}
</div>

<style>
	.btn {
		border: 1px solid var(--border-subtle);
		background: transparent;
		color: var(--text-primary);
		border-radius: 5px;
		font-size: 10.5px;
		padding: 3px 8px;
		cursor: pointer;
		transition: all 0.15s;
		white-space: nowrap;
	}

	.btn.primary {
		background: #6e56cf;
		border-color: #6e56cf;
		color: #fff;
	}

	.btn.primary:hover:not(:disabled) {
		background: #7c66d9;
	}

	.btn:disabled {
		opacity: 0.5;
		cursor: not-allowed;
	}

	.invite-box {
		background: var(--bg-surface);
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 8px;
		margin: 0 12px 8px;
		max-height: 240px;
		overflow-y: auto;
	}

	.invite-section {
		margin-bottom: 6px;
	}

	.invite-label {
		font-size: 9.5px;
		text-transform: uppercase;
		color: var(--text-tertiary);
		margin-bottom: 3px;
	}

	.pick-row {
		display: flex;
		align-items: center;
		gap: 7px;
		padding: 3px 6px;
		margin: 0 -3px;
		border-radius: 5px;
		border: 1px solid transparent;
		cursor: pointer;
		transition:
			background 0.12s,
			border-color 0.12s;
	}

	.pick-row:hover {
		background: var(--bg-elevated);
	}

	/* Selected rows must be unmistakable */
	.pick-row.picked {
		background: color-mix(in srgb, var(--accent) 16%, transparent);
		border-color: var(--accent);
	}

	.pick-row input {
		accent-color: var(--accent);
		width: 13px;
		height: 13px;
		margin: 0;
		cursor: pointer;
	}

	.pick-check {
		margin-left: auto;
		color: var(--accent);
		font-size: 11px;
		font-weight: 700;
	}

	.pick-name {
		font-size: 11.5px;
		color: var(--text-primary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.btn.send {
		width: 100%;
		margin-top: 4px;
	}

	@media (max-width: 767px) {
		.pick-row input, .pick-check { flex-shrink: 0; }
		.pick-name { min-width: 0; white-space: normal; overflow: visible; overflow-wrap: anywhere; }
	}

	.invite-result {
		font-size: 10.5px;
		color: #34d399;
		margin-top: 6px;
	}
</style>
