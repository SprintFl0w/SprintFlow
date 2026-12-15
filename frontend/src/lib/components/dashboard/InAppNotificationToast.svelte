<!--
	InAppNotificationToast — bottom-right card stack for MENTIONS and
	REPLIES (2026-12 user ask). Each card: actor + title + snippet, click
	deep-links to the topic (replies land on the ?message= row), auto-
	dismisses after 7s, × to dismiss now. Toggles live in Settings →
	Alerts ("In-app popups": Mentions / Replies).
-->
<script lang="ts">
	import { inAppToasts, dismissInAppToast } from "$lib/services/inapp-notifications.svelte";
	import { goto } from "$app/navigation";

	function open(t: { url: string | null }) {
		if (t.url) void goto(t.url);
	}
</script>

{#if $inAppToasts.length > 0}
	<div class="inapp-toast-stack" role="region" aria-label="Notifications">
		{#each $inAppToasts as t (t.id)}
			<div
				class="inapp-toast"
				class:reply={t.type === "reply"}
				class:sprinty={t.type === "sprinty"}
				role="button"
				tabindex="0"
				onclick={() => { dismissInAppToast(t.id); open(t); }}
				onkeydown={(e) => { if (e.key === "Enter") { dismissInAppToast(t.id); open(t); } }}
			>
				<i class="ph {t.type === 'reply' ? 'ph-chat-centered-dots' : t.type === 'sprinty' ? 'ph-paw-print' : t.type === 'topic_assigned' ? 'ph-user-plus' : t.type === 'sprint_started' ? 'ph-rocket-launch' : t.type === 'message_new' ? 'ph-cards' : 'ph-at'}" aria-hidden="true"></i>
				<div class="it-body">
					<span class="it-title">{t.title}</span>
					{#if t.body}<span class="it-snippet">{t.body}</span>{/if}
				</div>
				<button
					type="button"
					class="it-close"
					aria-label="Dismiss"
					onclick={(e) => { e.stopPropagation(); dismissInAppToast(t.id); }}
				>
					<span class="ph ph-x"></span>
				</button>
			</div>
		{/each}
	</div>
{/if}

<style>
	.inapp-toast-stack {
		position: fixed;
		right: 20px;
		top: 20px;
		z-index: 1250; /* above the permission nudge (1200) */
		display: flex;
		flex-direction: column;
		gap: 8px;
		max-width: 380px;
	}
	.inapp-toast {
		display: flex;
		align-items: flex-start;
		gap: 10px;
		padding: 12px 14px;
		border-radius: 12px;
		background: var(--popover-tint, var(--bg-surface));
		border: 1px solid var(--border-default);
		box-shadow: 0 12px 34px rgba(0, 0, 0, 0.32);
		cursor: pointer;
		animation: it-in 0.22s ease;
	}
	@keyframes it-in {
		from { opacity: 0; transform: translateY(-8px); }
		to { opacity: 1; transform: none; }
	}
	.inapp-toast > .ph {
		font-size: 19px;
		color: var(--accent);
		margin-top: 1px;
	}
	.inapp-toast.reply > .ph { color: var(--status-in_progress, #60a5fa); }
	.inapp-toast.sprinty > .ph { color: var(--status-completed, #34d399); }
	.it-body {
		display: flex;
		flex-direction: column;
		gap: 2px;
		min-width: 0;
		flex: 1;
	}
	.it-title {
		font-size: 13px;
		font-weight: 700;
		color: var(--text-primary);
	}
	.it-snippet {
		font-size: 12px;
		color: var(--text-secondary);
		overflow: hidden;
		text-overflow: ellipsis;
		display: -webkit-box;
		-webkit-line-clamp: 2;
		-webkit-box-orient: vertical;
	}
	.it-close {
		background: none;
		border: none;
		color: var(--text-tertiary);
		cursor: pointer;
		padding: 2px;
		font-size: 13px;
	}
	.it-close:hover { color: var(--text-primary); }
</style>
