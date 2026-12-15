<!--
	SettingsChat — the Chat section (message layout + sender name colors).

	Every option card carries a LIVE mini chat demo rendered in that exact
	mode (ChatPreviewDemo uses the same senderNameStyle() helper the real
	feed uses), and the section hero previews the CURRENT combination —
	pick a card and the hero flips instantly. What you see is what chat
	will do.
-->
<script lang="ts">
	import ChatPreviewDemo from "./ChatPreviewDemo.svelte";
	import type { MessageGroupingMode } from "$lib/components/chat/message-grouping.svelte";
	import type { NameColorMode } from "$lib/components/chat/name-colors.svelte";

	interface Props {
		currentMessageGrouping: MessageGroupingMode;
		onSelectMessageGrouping: (mode: MessageGroupingMode) => void;
		currentNameColors: NameColorMode;
		onSelectNameColors: (mode: NameColorMode) => void;
	}

	let {
		currentMessageGrouping,
		onSelectMessageGrouping,
		currentNameColors,
		onSelectNameColors,
	}: Props = $props();

	const GROUPING_CARDS: { mode: MessageGroupingMode; label: string; desc: string }[] = [
		{
			mode: "off",
			label: "Separate lines",
			desc: "Every message keeps its own full header line — no repeated user icons.",
		},
		{
			mode: "merged",
			label: "Merge consecutive",
			desc: "Same-sender runs show the avatar once; every line keeps its own meta.",
		},
		{
			mode: "inline",
			label: "Inline meta",
			desc: "Name once per run; every line carries its own timestamp + #id (default).",
		},
	];

	const NAME_CARDS: { mode: NameColorMode; label: string; desc: string }[] = [
		{
			mode: "multi",
			label: "Multi color",
			desc: "Every name gets its own color — yours stays your accent (default).",
		},
		{
			mode: "duotone",
			label: "Duo tone",
			desc: "Two colors — your name bright, everyone else one shared color.",
		},
		{
			mode: "single",
			label: "Single color",
			desc: "One color for everyone — your own name is bolded instead.",
		},
	];
</script>

<p class="sc-subtitle">
	How chat rows are laid out and colored — topics, DMs and the lobby at
	once. Every card previews itself live; the big panel shows the current
	combination.
</p>

<!-- HERO: the current combination, live -->
<div class="sc-hero">
	<div class="sc-hero-head">
		<span class="sc-hero-label">Live preview</span>
		<span class="sc-hero-combo">
			{GROUPING_CARDS.find((c) => c.mode === currentMessageGrouping)?.label}
			<span class="sc-hero-x">×</span>
			{NAME_CARDS.find((c) => c.mode === currentNameColors)?.label}
		</span>
	</div>
	<ChatPreviewDemo grouping={currentMessageGrouping} nameColors={currentNameColors} variant="full" />
</div>

<!-- Message layout -->
<h3 class="sc-category">Message layout</h3>
<div class="sc-card-grid" role="radiogroup" aria-label="Message layout">
	{#each GROUPING_CARDS as card (card.mode)}
		<button
			class="sc-card {currentMessageGrouping === card.mode ? 'selected' : ''}"
			role="radio"
			aria-checked={currentMessageGrouping === card.mode}
			onclick={() => onSelectMessageGrouping(card.mode)}
			aria-label="{card.label} — {card.desc}"
		>
			<div class="sc-card-demo">
				<ChatPreviewDemo grouping={card.mode} nameColors={currentNameColors} />
			</div>
			<span class="sc-card-name">{card.label}</span>
			<span class="sc-card-desc">{card.desc}</span>
			{#if currentMessageGrouping === card.mode}
				<span class="sc-active">Active</span>
			{/if}
		</button>
	{/each}
</div>

<!-- Name colors -->
<h3 class="sc-category">Name colors</h3>
<div class="sc-card-grid" role="radiogroup" aria-label="Sender name colors">
	{#each NAME_CARDS as card (card.mode)}
		<button
			class="sc-card {currentNameColors === card.mode ? 'selected' : ''}"
			role="radio"
			aria-checked={currentNameColors === card.mode}
			onclick={() => onSelectNameColors(card.mode)}
			aria-label="{card.label} — {card.desc}"
		>
			<div class="sc-card-demo">
				<ChatPreviewDemo grouping={currentMessageGrouping} nameColors={card.mode} />
			</div>
			<span class="sc-card-name">{card.label}</span>
			<span class="sc-card-desc">{card.desc}</span>
			{#if currentNameColors === card.mode}
				<span class="sc-active">Active</span>
			{/if}
		</button>
	{/each}
</div>

<style>
	.sc-subtitle {
		color: var(--text-secondary);
		font-size: 12px;
		margin: 0 0 18px 0;
		line-height: 1.5;
	}

	.sc-hero {
		background: var(--bg-elevated);
		border: 1px solid var(--border-subtle);
		border-radius: 12px;
		padding: 12px 14px;
		margin-bottom: 24px;
	}
	.sc-hero-head {
		display: flex;
		align-items: baseline;
		justify-content: space-between;
		margin-bottom: 10px;
	}
	.sc-hero-label {
		font-size: 9px;
		font-weight: 700;
		letter-spacing: 0.08em;
		text-transform: uppercase;
		color: var(--text-tertiary);
	}
	.sc-hero-combo {
		font-size: 11px;
		color: var(--text-secondary);
	}
	.sc-hero-x {
		color: var(--text-tertiary);
		padding: 0 3px;
	}

	.sc-category {
		font-size: 10px;
		font-weight: 600;
		text-transform: uppercase;
		letter-spacing: 0.06em;
		color: var(--text-tertiary);
		margin: 0 0 10px 0;
	}

	.sc-card-grid {
		display: grid;
		grid-template-columns: repeat(3, 1fr);
		gap: 10px;
		margin-bottom: 24px;
	}

	.sc-card {
		position: relative;
		display: flex;
		flex-direction: column;
		gap: 5px;
		text-align: left;
		background: var(--bg-surface);
		border: 1px solid var(--border-default);
		border-radius: 10px;
		padding: 10px 12px 12px;
		cursor: pointer;
		font-family: inherit;
		color: inherit;
		transition: border-color 0.15s, background 0.15s;
	}
	.sc-card:hover {
		border-color: var(--border-focus);
	}
	.sc-card.selected {
		border-color: var(--accent);
		background: var(--accent-dim);
	}

	.sc-card-demo {
		margin: 0 0 4px;
		pointer-events: none;
	}

	.sc-card-name {
		font-size: 12px;
		font-weight: 700;
		color: var(--text-primary);
	}
	.sc-card-desc {
		font-size: 10.5px;
		line-height: 1.45;
		color: var(--text-secondary);
	}

	.sc-active {
		position: absolute;
		top: 8px;
		right: 8px;
		font-size: 8px;
		font-weight: 700;
		letter-spacing: 0.06em;
		text-transform: uppercase;
		color: var(--accent);
		background: var(--bg-elevated);
		border: 1px solid var(--accent);
		border-radius: 4px;
		padding: 1.5px 6px;
	}

	@media (max-width: 900px) {
		.sc-card-grid {
			grid-template-columns: 1fr;
		}
	}
</style>
