<!--
	SlashCommandSuggestions — the shared "/" command autocomplete dropdown
	(2026-10 overhaul).

	Used by ChatBox, the StreamLobby composer and the omnibar's command
	route. Behavior (unchanged contract):
	  • rows highlight with ArrowUp/ArrowDown (selectedIndex, -1 = none)
	  • click a row → complete it
	  • Tab / Enter complete the highlighted (or first) row — handled by the
	    surface's keydown hook, this component only renders + clicks
	  • Esc closes — handled by the surface's keydown hook
	  • ✕ button closes the dropdown outright

	Visual contract: commands render in GROUPED sections (Sprinty first —
	/ask is the headline row with Sprinty's avatar). With one group among
	the matches the headers stay hidden (a plain list for "/do…"), with
	several they label the vocabulary. The Ask Sprinty row is client-handled:
	picking it completes the composer text, sending runs in the browser.
-->
<script lang="ts">
	import SprintyAvatar from "$lib/components/SprintyAvatar.svelte";
	import {
		groupCommands,
		type ChatCommand,
	} from "$lib/utils/chat-commands";

	interface Props {
		suggestions: ChatCommand[];
		selectedIndex?: number;
		onPick: (cmd: ChatCommand) => void;
		onClose: () => void;
		/** 2026-12 user spec: POP OUT of the compose box — position:absolute,
		 *  base snapped to the TOP of `.input-container` (its position:relative
		 *  ancestor), instead of in-flow inside the pill. */
		popOut?: boolean;
	}

	let { suggestions, selectedIndex = -1, onPick, onClose, popOut = false }: Props = $props();

	const sections = $derived(groupCommands(suggestions));
	const multiGroup = $derived(sections.length > 1);

	/** Running flat index per section so the keyboard highlight maps back. */
	const sectionStarts = $derived.by(() => {
		const starts: number[] = [];
		let at = 0;
		for (const section of sections) {
			starts.push(at);
			at += section.items.length;
		}
		return starts;
	});
</script>

<div class="command-suggestions" class:pop-out={popOut} role="listbox" aria-label="Slash command suggestions">
	<div class="suggestions-head">
		<span class="head-label"><i class="ph ph-terminal-window"></i> Commands</span>
		<span class="head-hint"><kbd>↑↓</kbd> navigate · <kbd>Tab</kbd> complete · <kbd>Esc</kbd> close</span>
		<button
			class="suggestions-close"
			title="Close suggestions (Esc)"
			aria-label="Close command suggestions"
			onclick={onClose}
		>
			<span class="ph ph-x"></span>
		</button>
	</div>

	<div class="suggestions-body">
		{#each sections as section, sIndex (section.key)}
			{#if multiGroup}
				<div class="group-head">
					<i class="ph {section.icon}"></i>
					<span>{section.label}</span>
				</div>
			{/if}
			{#each section.items as suggestion, i (suggestion.name + sectionStarts[sIndex] + i)}
				{@const flatIndex = sectionStarts[sIndex] + i}
				{@const isSelected = flatIndex === selectedIndex}
				<div
					class="suggestion-item"
					class:selected={isSelected}
					class:headline={suggestion.name === "/ask"}
					onclick={() => onPick(suggestion)}
					onkeydown={(e) => {
						if (e.key === "Enter" || e.key === " ") {
							e.preventDefault();
							onPick(suggestion);
						}
					}}
					role="option"
					aria-selected={isSelected}
					tabindex="-1"
				>
					{#if suggestion.name === "/ask"}
						<span class="row-avatar"><SprintyAvatar size={20} title="Sprinty — system assistant" /></span>
					{:else}
						<span class="row-icon"><i class="ph {suggestion.icon ?? section.icon}"></i></span>
					{/if}
					<span class="suggestion-name">{suggestion.name}</span>
					{#if suggestion.params}
						<span class="suggestion-params">{suggestion.params}</span>
					{/if}
					<span class="suggestion-desc">{suggestion.description}</span>
					{#if suggestion.example}
						<span class="suggestion-example">{suggestion.example}</span>
					{/if}
				</div>
			{/each}
		{/each}
	</div>

	{#if suggestions.some((c) => c.clientHandled)}
		<div class="suggestions-foot">
			<i class="ph ph-paw-print"></i>
			<span><b>/ask</b> sends straight to your Sprinty DM — its own session, no @mention needed</span>
		</div>
	{/if}
</div>

<style>
	.command-suggestions {
		position: relative;
		margin-bottom: 6px;
		/* OPAQUE popup rule (2026-10) — alpha-1 popover tint per theme */
		background: var(--popover-tint, var(--bg-elevated));
		border: 1px solid var(--border-default);
		border-radius: 12px;
		box-shadow: 0 12px 32px rgba(0, 0, 0, 0.4);
		overflow: hidden;
	}
	/* POP OUT (2026-12 user spec): leave the pill's flow — anchor to the
	   pill's TOP edge (its position:relative containing block), full pill
	   width, above every banner. The pill no longer grows when it opens. */
	.command-suggestions.pop-out {
		position: absolute;
		bottom: calc(100% + 6px);
		left: 0;
		right: 0;
		margin-bottom: 0;
		max-height: 320px;
		overflow-y: auto;
		z-index: 40;
	}

	.suggestions-head {
		display: flex;
		align-items: center;
		gap: 8px;
		padding: 7px 12px;
		border-bottom: 1px solid var(--border-subtle);
		background: var(--bg-surface);
	}

	.head-label {
		display: inline-flex;
		align-items: center;
		gap: 5px;
		font-size: 10px;
		font-weight: var(--font-semibold, 600);
		letter-spacing: 0.06em;
		text-transform: uppercase;
		color: var(--text-tertiary);
	}

	.head-label .ph {
		font-size: 12px;
		color: var(--accent);
	}

	.head-hint {
		margin-left: auto;
		display: inline-flex;
		align-items: center;
		gap: 6px;
		font-size: 9.5px;
		color: var(--text-tertiary);
		white-space: nowrap;
	}

	.head-hint kbd {
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		border-radius: 3px;
		padding: 0.5px 4px;
		font-size: 8.5px;
		font-family: inherit;
	}

	.suggestions-close {
		width: 18px;
		height: 18px;
		display: inline-flex;
		align-items: center;
		justify-content: center;
		border: none;
		border-radius: 50%;
		background: transparent;
		color: var(--text-tertiary);
		font-size: 10px;
		line-height: 1;
		cursor: pointer;
		flex-shrink: 0;
		transition:
			background 0.12s,
			color 0.12s;
	}
	.suggestions-close:hover {
		background: var(--bg-hover, rgba(255, 255, 255, 0.08));
		color: var(--text-primary);
	}

	.suggestions-body {
		max-height: 320px;
		overflow-y: auto;
		padding: 4px 0 6px;
	}

	.group-head {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 8px 12px 3px;
		font-size: 9px;
		font-weight: var(--font-semibold, 600);
		letter-spacing: 0.07em;
		text-transform: uppercase;
		color: var(--text-tertiary);
	}

	.group-head .ph {
		font-size: 11px;
		color: var(--text-tertiary);
	}

	.suggestion-item {
		display: flex;
		align-items: baseline;
		gap: 8px;
		padding: 6px 12px 6px 10px;
		cursor: pointer;
		font-size: 11px;
		transition: background 0.1s;
		border-left: 2px solid transparent;
	}
	.suggestion-item:hover,
	.suggestion-item.selected {
		background: var(--bg-hover, rgba(255, 255, 255, 0.06));
		border-left-color: var(--accent);
	}

	.row-icon {
		width: 20px;
		height: 20px;
		border-radius: 5px;
		background: var(--bg-highlight);
		border: 1px solid var(--border-subtle);
		display: inline-flex;
		align-items: center;
		justify-content: center;
		flex-shrink: 0;
		align-self: center;
	}

	.row-icon .ph {
		font-size: 11px;
		color: var(--text-secondary);
	}

	.row-avatar {
		width: 20px;
		height: 20px;
		flex-shrink: 0;
		align-self: center;
		display: inline-flex;
		align-items: center;
		justify-content: center;
	}

	.suggestion-name {
		font-weight: 700;
		color: var(--accent);
		min-width: 92px;
		flex-shrink: 0;
		font-family: var(--font-mono, ui-monospace, monospace);
		font-size: 10.5px;
	}

	.suggestion-params {
		color: var(--text-tertiary);
		font-size: 9.5px;
		flex-shrink: 0;
		font-family: var(--font-mono, ui-monospace, monospace);
	}

	.suggestion-desc {
		color: var(--text-primary);
		flex: 1;
		min-width: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.suggestion-example {
		color: var(--text-tertiary);
		font-size: 10px;
		flex-shrink: 0;
		max-width: 40%;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		font-family: var(--font-mono, ui-monospace, monospace);
	}

	/* The Ask Sprinty headline row: paw avatar + accent-tinted backdrop so
	   the assistant entry is the first thing the menu shows off. */
	.suggestion-item.headline {
		background: color-mix(in srgb, var(--accent) 7%, transparent);
		padding-top: 8px;
		padding-bottom: 8px;
	}

	.suggestion-item.headline .suggestion-desc {
		color: var(--text-primary);
	}

	.suggestion-item.headline:hover,
	.suggestion-item.headline.selected {
		background: color-mix(in srgb, var(--accent) 12%, transparent);
	}

	.suggestions-foot {
		display: flex;
		align-items: center;
		gap: 6px;
		padding: 6px 12px;
		border-top: 1px solid var(--border-subtle);
		background: var(--bg-surface);
		font-size: 9.5px;
		color: var(--text-tertiary);
	}

	.suggestions-foot .ph {
		color: var(--accent);
		font-size: 11px;
	}

	.suggestions-foot b {
		color: var(--accent);
	}

	@media (max-width: 720px) {
		.suggestion-item {
			display: grid;
			grid-template-columns: 20px auto minmax(0, 1fr);
			align-items: start;
			row-gap: 2px;
		}
		.suggestion-name { min-width: 0; }
		.suggestion-params { min-width: 0; overflow-wrap: anywhere; }
		.suggestion-desc {
			grid-column: 2 / -1;
			white-space: normal;
			overflow: visible;
			overflow-wrap: anywhere;
		}
		.suggestion-example,
		.head-hint {
			display: none;
		}
	}
</style>
