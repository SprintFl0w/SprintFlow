<script lang="ts">
	import type { Snippet } from "svelte";

	let { children }: { children: Snippet } = $props();
</script>

<span class="notification-icon">
	{@render children()}
	<img class="brand-badge" src="/pwa-icon-192.png" alt="" aria-hidden="true" width="14" height="14" />
</span>

<style>
	.notification-icon {
		position: relative;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		width: 32px;
		height: 32px;
		flex-shrink: 0;
	}

	.brand-badge {
		position: absolute;
		right: -2px;
		bottom: -2px;
		border-radius: 3px;
		box-shadow: 0 0 0 1px var(--bg-surface);
	}
</style>
