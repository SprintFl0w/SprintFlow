<script lang="ts">
	/**
	 * LobbyNarrowBanner — the "Narrowed to <topic>" banner, extracted from
	 * StreamLobby.svelte (phase-3 modularization). Renders only while the
	 * lobby is narrowed to one topic; offers Open topic + Clear.
	 */
	import { browser } from "$app/environment";
	import { viewport } from "$lib/utils/viewport.svelte";
	import type { Topic } from "$lib/types";
	import type { LobbyState } from "./lobby-state.svelte";
	import type { FeedTopic } from "./lobby-helpers";

	interface Props {
		lobby: LobbyState;
		topics: Topic[];
		feedTopics: FeedTopic[];
		/** Navigate to the narrowed topic (parent owns routing). */
		onOpenTopic: (topicId: string) => void;
	}

	let { lobby, topics, feedTopics, onOpenTopic }: Props = $props();

	/** Narrowed subject — stream topics first, feed-only topics as fallback. */
	const subject = $derived(
		topics.find((t) => t.id === lobby.narrowTopicId)?.subject ??
			feedTopics.find((t) => t.id === lobby.narrowTopicId)?.subject ??
			"topic",
	);

	// ── Mobile text clamp (≤767px): long subjects clamp to 3 lines with a
	//    more/less expander instead of wrapping the banner into a wall. ──
	let textEl: HTMLElement | null = $state(null);
	let clampable = $state(false);
	let expanded = $state(false);

	$effect(() => {
		void lobby.narrowTopicId;
		expanded = false;
	});

	$effect(() => {
		if (!textEl || !browser || !viewport.isMobile || expanded) return;
		clampable = textEl.scrollHeight > textEl.clientHeight + 1;
	});
</script>

{#if lobby.narrowTopicId}
	<div class="narrow-banner">
		<i class="ph ph-eye"></i>
		<span class="narrow-text" class:clamped={!expanded} bind:this={textEl}>
			Narrowed to
			<b>{subject}</b>
			— showing only this topic's activity
		</span>
		<span class="act">
			{#if clampable || expanded}
				<button class="clamp-toggle" onclick={() => (expanded = !expanded)}>
					{expanded ? "less" : "more"}
				</button>
			{/if}
			<button onclick={() => lobby.narrowTopicId && onOpenTopic(lobby.narrowTopicId)}>Open topic →</button>
			<button class="clear" onclick={() => lobby.clearNarrow()}>✕ Clear</button>
		</span>
	</div>
{/if}

<style>
	.narrow-banner {
		display: flex;
		align-items: center;
		gap: 10px;
		margin: 0 16px 8px;
		background: var(--accent-dim);
		border: 1px solid var(--border-focus);
		border-radius: 8px;
		padding: 7px 12px;
		font-size: 11px;
		color: var(--tag-text-accent);
	}
	.narrow-banner b {
		color: var(--text-primary);
	}
	.narrow-banner .act {
		margin-left: auto;
		display: flex;
		gap: 8px;
	}
	.narrow-banner button {
		font-size: 10px;
		background: transparent;
		border: 1px solid rgba(110, 86, 207, 0.4);
		color: var(--tag-text-accent);
		border-radius: 6px;
		padding: 4px 9px;
		cursor: pointer;
	}
	.narrow-banner button:hover {
		background: rgba(110, 86, 207, 0.2);
	}
	.narrow-banner .clear {
		color: var(--text-secondary);
		border-color: var(--border-default);
	}

	/* ── Mobile (≤767px) ─────────────────────────────────────────────── */
	.narrow-text {
		min-width: 0;
	}

	@media (max-width: 767px) {
		.narrow-banner {
			flex-wrap: wrap;
			margin: 0 12px 8px;
			font-size: 12px;
			row-gap: 2px;
		}

		.narrow-text {
			overflow-wrap: anywhere;
		}

		.narrow-text.clamped {
			display: -webkit-box;
			-webkit-box-orient: vertical;
			-webkit-line-clamp: 3;
			line-clamp: 3;
			overflow: hidden;
		}

		.narrow-banner .act {
			margin-left: 0;
			width: 100%;
			justify-content: flex-end;
		}

		.narrow-banner button {
			min-height: var(--tap-min, 40px);
			padding: 0 12px;
			font-size: 12px;
		}
	}

	@media (min-width: 768px) {
		/* Desktop: the toggle never renders (clampable is mobile-only). */
		.clamp-toggle {
			display: none;
		}
	}
</style>
