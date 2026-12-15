<script lang="ts">
	/**
	 * TopicHeaderDmActions — the DM header's conversation menu (2026-11
	 * user asks): Close · Delete for me · Delete for everyone.
	 *
	 * - Close hides the thread in the caller's sidebar (Slack-style); it
	 *   reopens automatically when anyone posts into it.
	 * - Delete for me is a sticky hide (the peer keeps everything).
	 * - Delete for everyone hard-deletes the thread + every message for
	 *   BOTH participants — the destructive option gets the danger confirm.
	 *
	 * Every action navigates away: a closed/deleted thread is no longer a
	 * place to keep reading.
	 */
	import { goto } from "$app/navigation";
	import { dmsApi } from "$lib/services/api";
	import { confirmDialog } from "$lib/services/dialogs.svelte";
	import OptionMenu from "$lib/components/OptionMenu.svelte";

	interface Props {
		topicId: string;
	}

	let { topicId }: Props = $props();

	let triggerEl: HTMLButtonElement | null = $state(null);
	let menuOpen = $state(false);
	let busy = $state(false);

	const items = [
		{ value: "close", label: "Close conversation" },
		{ value: "me", label: "Delete for me" },
		{ value: "all", label: "Delete for everyone…" },
	];

	function toggleMenu() {
		menuOpen = !menuOpen;
	}

	async function onPick(value: string) {
		menuOpen = false;
		if (busy) return;
		try {
			if (value === "close") {
				busy = true;
				await dmsApi.close(topicId);
				void goto("/dashboard");
				return;
			}
			if (value === "me") {
				const ok = await confirmDialog({
					title: "Delete conversation for me",
					message:
						"The conversation disappears from your list. The other person keeps their copy — it only comes back if you open the thread again.",
					confirmText: "Delete for me",
				});
				if (!ok) return;
				busy = true;
				await dmsApi.remove(topicId, "me");
				void goto("/dashboard");
				return;
			}
			if (value === "all") {
				const ok = await confirmDialog({
					title: "Delete conversation for everyone",
					message:
						"Every message in this conversation is permanently deleted for both people. This cannot be undone.",
					confirmText: "Delete for everyone",
					danger: true,
				});
				if (!ok) return;
				busy = true;
				await dmsApi.remove(topicId, "all");
				void goto("/dashboard");
				return;
			}
		} catch (e: any) {
			console.error("DM action failed:", e);
			await confirmDialog({
				title: "Action failed",
				message: e?.message || "The conversation could not be updated.",
				confirmText: "OK",
			});
		} finally {
			busy = false;
		}
	}
</script>

<div class="dm-actions" role="group" aria-label="Conversation actions">
	<button
		bind:this={triggerEl}
		class="dm-menu-btn"
		class:open={menuOpen}
		onclick={toggleMenu}
		disabled={busy}
		title="Conversation actions — close or delete"
		aria-label="Conversation actions"
		aria-expanded={menuOpen}
	>
		<span class="ph {busy ? "ph-circle-notch spin" : "ph-dots-three-vertical"}" aria-hidden="true"></span>
	</button>
	<OptionMenu
		open={menuOpen}
		trigger={triggerEl}
		onclose={() => (menuOpen = false)}
		{items}
		onpick={onPick}
	/>
</div>

<style>
	.dm-actions {
		position: relative;
		display: inline-flex;
		flex-shrink: 0;
	}

	.dm-menu-btn {
		width: 26px;
		height: 26px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		padding: 0;
		border: none;
		border-radius: 6px;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 14px;
		cursor: pointer;
		transition: background 0.15s, color 0.15s;
	}

	.dm-menu-btn:hover,
	.dm-menu-btn.open {
		background: var(--bg-highlight);
		color: var(--text-primary);
	}

	.dm-menu-btn:disabled {
		opacity: 0.6;
		cursor: default;
	}

	.spin {
		animation: dm-spin 0.9s linear infinite;
	}

	@keyframes dm-spin {
		to {
			transform: rotate(360deg);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.spin {
			animation: none;
		}
	}
</style>
