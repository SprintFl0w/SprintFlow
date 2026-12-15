<script lang="ts">
	/**
	 * SprintyAvatar — the mascot avatar for Sprinty, SprintFlow's system bot.
	 *
	 * Renders the inline SVG mascot (white shepherd pup inspired by Bolt,
	 * lightning mark + red collar) at any size, with an optional bot dot.
	 */
	import sprintySvg from '$lib/assets/sprinty.svg?raw';

	interface Props {
		/** Rendered diameter in px. */
		size?: number;
		/** Show the little "bot" dot in the corner. */
		badge?: boolean;
		title?: string;
	}

	let { size = 32, badge = false, title = 'Sprinty' }: Props = $props();
</script>

<span
	class="sprinty-avatar"
	class:has-badge={badge}
	style="--sprinty-size: {size}px"
	title={title}
	aria-label={title}
>
	<!-- eslint-disable-next-line svelte/no-at-html-tags — static, bundled asset -->
	{@html sprintySvg}
	{#if badge}
		<span class="bot-dot" aria-hidden="true"></span>
	{/if}
</span>

<style>
	.sprinty-avatar {
		position: relative;
		display: inline-flex;
		flex-shrink: 0;
		width: var(--sprinty-size);
		height: var(--sprinty-size);
		user-select: none;
	}

	.sprinty-avatar :global(svg) {
		display: block;
		width: 100%;
		height: 100%;
		border-radius: 50%;
	}

	.bot-dot {
		position: absolute;
		right: -1px;
		bottom: -1px;
		width: 34%;
		height: 34%;
		min-width: 9px;
		min-height: 9px;
		background: var(--accent, #f59e0b);
		border: 2px solid var(--bg-deep, #131826);
		border-radius: 50%;
		box-shadow: 0 0 6px var(--accent, #f59e0b);
	}
</style>
