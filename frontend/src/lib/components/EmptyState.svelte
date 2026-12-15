<!--
	EmptyState.svelte — THE shared empty-state block (icon + title + subtitle).

	Replaces the 7 near-identical `.empty-state` triples (flex column,
	47px emoji, muted title/subtitle) copy-pasted across ChatBox, the
	stream board, TopicView, StreamLobby, admin users, saved and inbox.
	One-liner inline empties stay as plain muted text — this component is
	for the page-section block.

	Usage:
		<EmptyState icon="📭" title="No messages" subtitle="Say hello to get things going" />
		<EmptyState icon="🔄" title="Failed to load" subtitle="The feed could not be reached">
			<button class="btn" onclick={retry}>Retry</button>
		</EmptyState>
-->
<script lang="ts">
	interface Props {
		/** Emoji or Phosphor class ("ph ph-tray"). */
		icon: string;
		title: string;
		subtitle?: string;
		/** Optional action area (retry button, CTA…). */
		children?: import("svelte").Snippet;
	}

	let { icon, title, subtitle, children }: Props = $props();
	const isPhosphor = $derived(icon.startsWith("ph"));
</script>

<div class="sf-empty">
	{#if isPhosphor}
		<span class="{icon} sf-empty-icon"></span>
	{:else}
		<span class="sf-empty-icon">{icon}</span>
	{/if}
	<div class="sf-empty-title">{title}</div>
	{#if subtitle}
		<div class="sf-empty-subtitle">{subtitle}</div>
	{/if}
	{#if children}
		<div class="sf-empty-actions">{@render children()}</div>
	{/if}
</div>

<style>
	.sf-empty {
		flex: 1;
		display: flex;
		flex-direction: column;
		align-items: center;
		justify-content: center;
		gap: 8px;
		padding: 60px 24px;
		text-align: center;
	}

	.sf-empty-icon {
		font-size: 44px;
		line-height: 1;
		opacity: 0.55;
		margin-bottom: 4px;
	}

	.sf-empty-title {
		font-size: 14px;
		font-weight: var(--font-semibold);
		color: var(--text-secondary);
	}

	.sf-empty-subtitle {
		font-size: 11.5px;
		color: var(--text-tertiary);
		max-width: 340px;
	}

	.sf-empty-actions {
		margin-top: 10px;
		display: flex;
		gap: 8px;
	}
	@media (max-width: 767px) {
		.sf-empty { min-width: 0; }
		.sf-empty-title, .sf-empty-subtitle { max-width: 100%; overflow-wrap: anywhere; }
		.sf-empty-actions { max-width: 100%; flex-wrap: wrap; justify-content: center; }
	}
</style>
