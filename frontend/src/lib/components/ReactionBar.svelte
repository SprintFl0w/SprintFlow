<!--
	ReactionBar.svelte — aggregated reaction CHIPS under a message.

	Highlights chips the current user has added; clicking a chip toggles it.
	Renders NOTHING when the message has no reactions — the action buttons
	(add reaction / save / pin) live in the message actions strip via
	ReactionActions, so reaction-less messages no longer reserve a gap row.
	Toggling is delegated to the parent via ontoggle(emoji) — ChatBox owns
	the API calls and optimistic state updates.
-->
<script lang="ts">
	import type { Message, ReactionAggregate } from "$lib/types";

	interface Props {
		message: Message;
		currentUserId: string;
		ontoggle: (emoji: string) => void;
	}

	let { message, currentUserId, ontoggle }: Props = $props();

	const groups = $derived.by(() => {
		const out = new Map<string, ReactionAggregate>();
		for (const r of message.reactions ?? []) {
			const g = out.get(r.emoji) ?? { emoji: r.emoji, count: 0, users: [], user_ids: [] };
			g.count += 1;
			g.users.push(r.user_name ?? "someone");
			g.user_ids.push(r.user_id);
			out.set(r.emoji, g);
		}
		return [...out.values()];
	});

	function mine(emoji: string): boolean {
		return !!currentUserId && (message.reactions ?? []).some(
			(r) => r.emoji === emoji && r.user_id === currentUserId,
		);
	}

	function titleFor(g: ReactionAggregate): string {
		return `${g.users.join(", ")} reacted with ${g.emoji}`;
	}
</script>

{#if groups.length > 0}
	<div class="reaction-bar" data-testid="reaction-bar">
		{#each groups as g (g.emoji)}
			<button
				class="reaction-chip"
				class:mine={mine(g.emoji)}
				onclick={() => ontoggle(g.emoji)}
				title={titleFor(g)}
				data-testid={"reaction-chip-" + g.emoji}
			>
				<span class="chip-emoji">{g.emoji}</span>
				<span class="chip-count">{g.count}</span>
			</button>
		{/each}
	</div>
{/if}

<style>
	.reaction-bar {
		display: flex;
		align-items: center;
		gap: 5px;
		flex-wrap: wrap;
		margin-top: 4px;
	}
	.reaction-chip {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		border: 1px solid var(--border, rgba(255, 255, 255, 0.08));
		background: var(--bg-elevated, rgba(255, 255, 255, 0.02));
		border-radius: 999px;
		padding: 2px 8px;
		cursor: pointer;
		transition: border-color 120ms ease, background 120ms ease, transform 120ms ease;
	}
	.reaction-chip:hover {
		border-color: var(--accent, #6e56cf);
		transform: translateY(-1px);
	}
	.reaction-chip.mine {
		border-color: var(--accent, #6e56cf);
		background: color-mix(in srgb, var(--accent, #6e56cf) 16%, transparent);
	}
	.chip-emoji {
		font-size: 12.5px;
		line-height: 1;
	}
	.chip-count {
		font-size: 11px;
		font-variant-numeric: tabular-nums;
		color: var(--text-secondary, #8b8fa3);
	}
	.reaction-chip.mine .chip-count {
		color: var(--text-primary, #f0f0f3);
	}
</style>
