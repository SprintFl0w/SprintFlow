<!--
	StreamModerationPanel.svelte — the owner's moderation overview (2026-12):
	active restrictions (mutes/timeouts/DM-blocks) + the ban list, with
	lift/unban. Rendered inside EditStreamModal for owner/superusers; bans
	and lifting re-check server-side (the UI is display-level only).

	Loading is keyed on the stream id so re-opening the modal refetches.
-->
<script lang="ts">
	import { alertDialog, confirmDialog } from "$lib/services/dialogs.svelte";
	import { moderationApi, type ModerationBan, type ModerationRestriction } from "$lib/services/api";

	interface Props {
		streamId: string;
	}

	let { streamId }: Props = $props();

	let restrictions = $state<ModerationRestriction[]>([]);
	let bans = $state<ModerationBan[]>([]);
	let loading = $state(false);
	let error = $state("");

	$effect(() => {
		void streamId;
		void load();
	});

	async function load() {
		if (!streamId) return;
		loading = true;
		error = "";
		try {
			const [r, b] = await Promise.all([moderationApi.listRestrictions(streamId), moderationApi.listBans(streamId)]);
			restrictions = r.restrictions;
			bans = b.bans;
		} catch (e: any) {
			error = e?.message || "Failed to load moderation state";
		} finally {
			loading = false;
		}
	}

	function untilLabel(iso?: string | null): string {
		if (!iso) return "until lifted";
		const d = new Date(iso);
		if (Number.isNaN(d.getTime())) return "timed out";
		return `until ${d.toLocaleString()}`;
	}

	async function lift(userId: string, userName?: string | null) {
		const ok = await confirmDialog({
			title: `Lift restriction — ${userName || "member"}`,
			message: "They will be able to post in this stream again.",
			confirmText: "Lift",
		});
		if (!ok) return;
		try {
			await moderationApi.liftRestriction(streamId, userId);
			await load();
		} catch (e: any) {
			void alertDialog({ title: "Failed to lift", message: e?.message || String(e), tone: "error" });
		}
	}

	async function unban(userId: string, userName?: string | null) {
		const ok = await confirmDialog({
			title: `Unban ${userName || "member"}?`,
			message: "They can join and be invited again.",
			confirmText: "Unban",
		});
		if (!ok) return;
		try {
			await moderationApi.unban(streamId, userId);
			await load();
		} catch (e: any) {
			void alertDialog({ title: "Failed to unban", message: e?.message || String(e), tone: "error" });
		}
	}
</script>

<div class="mod-panel">
	<div class="group-label">Moderation</div>
	{#if loading}
		<div class="mod-empty">Loading…</div>
	{:else}
		{#if error}<div class="mod-empty mod-error">{error}</div>{/if}
		{#if restrictions.length === 0 && bans.length === 0}
			<div class="mod-empty">No active restrictions or bans.</div>
		{:else}
			{#each restrictions as r (r.user_id)}
				<div class="mod-row">
					<div class="mod-text">
						<span class="mod-title">🔇 {r.user_name || r.user_id}</span>
						<span class="mod-hint">
							{r.dm_blocked ? "DMs restricted" : "Cannot post"} {untilLabel(r.muted_until)}
							{#if r.reason}— {r.reason}{/if}
						</span>
					</div>
					<button type="button" class="btn" onclick={() => lift(r.user_id, r.user_name)}>Lift</button>
				</div>
			{/each}
			{#each bans as b (b.user_id)}
				<div class="mod-row banned">
					<div class="mod-text">
						<span class="mod-title">⛔ {b.user_name || b.user_id}</span>
						<span class="mod-hint">Banned{b.reason ? ` — ${b.reason}` : ""}</span>
					</div>
					<button type="button" class="btn" onclick={() => unban(b.user_id, b.user_name)}>Unban</button>
				</div>
			{/each}
		{/if}
	{/if}
</div>

<style>
	.mod-panel {
		border: 1px solid var(--border-subtle);
		border-radius: 8px;
		padding: 12px;
		margin-bottom: 16px;
		display: flex;
		flex-direction: column;
		gap: 8px;
	}
	.group-label {
		font-size: 11px;
		font-weight: 600;
		text-transform: uppercase;
		letter-spacing: 0.05em;
		color: var(--text-tertiary);
	}
	.mod-row {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: 12px;
	}
	.mod-row.banned .mod-title {
		color: var(--status-blocked);
	}
	.mod-text {
		display: flex;
		flex-direction: column;
		gap: 1px;
		min-width: 0;
	}
	.mod-title {
		font-size: 12.5px;
		font-weight: 500;
		color: var(--text-primary);
	}
	.mod-hint {
		font-size: 11px;
		color: var(--text-tertiary);
	}
	.mod-empty {
		font-size: 11.5px;
		color: var(--text-tertiary);
	}
	.mod-error {
		color: var(--status-blocked);
	}
</style>
