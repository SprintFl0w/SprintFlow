<!--
	RejoinRequests.svelte — the D3 approval queue of TeamManagement: kicked
	members who asked to come back. Approve re-adds them at MEMBER (never
	restores a prior admin/owner role — that is a fresh decision); deny
	leaves the request in the log.
-->
<script lang="ts">
	import UserAvatar from "$lib/components/UserAvatar.svelte";
	import type { RejoinRequestRow } from "$lib/services/api";

	interface Props {
		requests: RejoinRequestRow[];
		loading?: boolean;
		ondecide: (request: RejoinRequestRow, approve: boolean) => void;
	}

	let { requests, loading = false, ondecide }: Props = $props();
</script>

{#if loading}
	<div class="rejoin-empty">Loading requests…</div>
{:else if requests.length > 0}
	<div class="rejoin-section">
		<h3 class="section-title">Rejoin Requests</h3>
		<div class="rejoin-list">
			{#each requests as req (req.id)}
				<div class="rejoin-item">
					<UserAvatar
						name={req.user_name || req.user_id}
						size={28}
						title={req.user_name || req.user_id}
						colorKey={req.user_id}
						profileUser={{ id: req.user_id, name: req.user_name }}
					/>
					<div class="rejoin-info">
						<span class="rejoin-name">{req.user_name || req.user_id}</span>
						{#if req.message}<span class="rejoin-msg" title={req.message}>“{req.message}”</span>{/if}
					</div>
					<div class="rejoin-actions">
						<button class="btn btn-approve btn-sm" onclick={() => ondecide(req, true)}>Approve</button>
						<button class="btn btn-deny btn-sm" onclick={() => ondecide(req, false)}>Deny</button>
					</div>
				</div>
			{/each}
		</div>
	</div>
{/if}

<style>
	.rejoin-section {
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
	.rejoin-list {
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.rejoin-item {
		display: flex;
		align-items: center;
		gap: 10px;
		padding: 10px 12px;
		background: var(--bg-elevated);
		border: 1px solid color-mix(in srgb, var(--status-in-progress, var(--accent)) 25%, transparent);
		border-radius: 8px;
	}
	.rejoin-info {
		flex: 1;
		min-width: 0;
		display: flex;
		flex-direction: column;
		gap: 1px;
	}
	.rejoin-name {
		font-size: 12.5px;
		font-weight: 500;
		color: var(--text-primary);
	}
	.rejoin-msg {
		font-size: 11px;
		color: var(--text-tertiary);
		white-space: nowrap;
		overflow: hidden;
		text-overflow: ellipsis;
	}
	.rejoin-actions {
		display: flex;
		gap: 6px;
	}
	.rejoin-empty {
		padding: 0 0 4px;
		font-size: 11px;
		color: var(--text-tertiary);
	}
	.btn {
		padding: 5px 10px;
		border-radius: 6px;
		font-size: 11.5px;
		font-weight: 500;
		cursor: pointer;
		border: none;
		transition: all 0.15s;
	}
	.btn-approve {
		background: color-mix(in srgb, var(--status-completed, #48bb78) 22%, transparent);
		color: var(--status-completed, #48bb78);
	}
	.btn-deny {
		background: transparent;
		color: var(--text-secondary);
		border: 1px solid var(--border-subtle);
	}
	.btn-deny:hover {
		border-color: var(--status-blocked);
		color: var(--status-blocked);
	}
	.btn-sm {
		font-size: 11.5px;
	}
</style>
